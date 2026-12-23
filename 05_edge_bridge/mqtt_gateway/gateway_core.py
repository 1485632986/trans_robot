"""主仓 MQTT 边缘网关核心逻辑（契约校验、过期拒绝、幂等去重与断网缓存补传）。

严格遵循 02_interfaces/cloud_mqtt_schema.json v0.1：
- 入站/出站消息均通过 JSON Schema Draft 2020-12 + FormatChecker 校验；
- command 消息校验 expires_at（UTC），过期命令直接拒绝并返回 rejected 回执；
- 按 message_id 进行幂等去重，重复命令不重复触发任务并返回一致回执；
- 断网期间出站消息持久化写入 JSONL 队列，重连后按 FIFO 顺序完整补传。
"""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import uuid

from jsonschema import Draft202012Validator, FormatChecker


def parse_iso_utc(value: str) -> datetime:
    """解析 RFC3339 / ISO-8601 UTC 时间戳字符串为带时区 datetime。"""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_iso_utc(dt: Optional[datetime] = None) -> str:
    """格式化 UTC 时间为标准 Z 结尾 ISO-8601 字符串。"""
    current = datetime.now(timezone.utc) if dt is None else dt.astimezone(timezone.utc)
    return current.replace(microsecond=0).isoformat().replace("+00:00", "Z")


class MqttGatewayCore:
    """边缘 MQTT 网关核心状态机与弱网缓存器。"""

    def __init__(
        self,
        schema_path: Path,
        robot_id: str = "inspection-001",
        spool_path: Optional[Path] = None,
    ) -> None:
        self.schema_path = Path(schema_path)
        self.robot_id = robot_id
        self.spool_path = Path(spool_path) if spool_path is not None else None

        schema = json.loads(self.schema_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        self.validator = Draft202012Validator(schema, format_checker=FormatChecker())

        self._processed_acks: Dict[str, Dict[str, Any]] = {}
        self._mem_spool: List[Tuple[str, Dict[str, Any]]] = []
        self.rejected_invalid_count = 0
        self.rejected_expired_count = 0
        self.duplicate_command_count = 0
        self.executed_command_count = 0

        if self.spool_path is not None and self.spool_path.exists():
            self._load_spool()

    def validate_envelope(self, envelope: Dict[str, Any]) -> Optional[str]:
        """校验消息是否符合 cloud_mqtt_schema.json，合法返回 None，否则返回首条错误。"""
        errors = list(self.validator.iter_errors(envelope))
        if errors:
            return errors[0].message
        return None

    def build_ack(
        self,
        command_id: str,
        result: str,
        reason: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """构造符合契约的 ack 消息封包。"""
        payload: Dict[str, Any] = {"command_id": command_id, "result": result}
        if reason is not None:
            payload["reason"] = reason
        envelope = {
            "schema_version": "0.1",
            "robot_id": self.robot_id,
            "message_id": f"ack-{uuid.uuid4().hex[:12]}",
            "timestamp": format_iso_utc(now_utc),
            "kind": "ack",
            "payload": payload,
        }
        err = self.validate_envelope(envelope)
        if err is not None:
            raise ValueError(f"生成的 ack 不符合契约: {err}")
        return envelope

    def handle_incoming(
        self,
        raw_payload: str,
        on_command: Optional[Callable[[Dict[str, Any]], Tuple[str, str]]] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[bool, Optional[Dict[str, Any]], str]:
        """处理入站消息。

        返回 (accepted, ack_envelope_or_none, status_reason)。
        """
        now = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
        try:
            envelope = json.loads(raw_payload)
        except json.JSONDecodeError as exc:
            self.rejected_invalid_count += 1
            return (False, None, f"invalid_json:{exc}")

        if not isinstance(envelope, dict):
            self.rejected_invalid_count += 1
            return (False, None, "invalid_envelope_type")

        err = self.validate_envelope(envelope)
        if err is not None:
            self.rejected_invalid_count += 1
            return (False, None, f"schema_error:{err}")

        if envelope["kind"] != "command":
            return (True, None, f"non_command:{envelope['kind']}")

        msg_id = envelope["message_id"]
        # 1) 幂等去重：同 message_id 不重复执行，返回缓存回执
        if msg_id in self._processed_acks:
            self.duplicate_command_count += 1
            return (True, self._processed_acks[msg_id], "duplicate_command_ignored")

        # 2) 有效期校验：过期命令拒绝执行并生成 rejected 回执
        expires_dt = parse_iso_utc(envelope["payload"]["expires_at"])
        if expires_dt <= now:
            self.rejected_expired_count += 1
            ack = self.build_ack(msg_id, "rejected", "command expired", now_utc=now)
            self._processed_acks[msg_id] = ack
            return (False, ack, "command_expired")

        # 3) 执行合法新命令
        result, reason = ("accepted", "dispatched")
        if on_command is not None:
            result, reason = on_command(envelope)
        self.executed_command_count += 1
        ack = self.build_ack(msg_id, result, reason, now_utc=now)
        self._processed_acks[msg_id] = ack
        return (result == "accepted", ack, f"command_{result}")

    def publish_or_spool(
        self,
        topic: str,
        envelope: Dict[str, Any],
        is_connected: bool,
        publisher_fn: Callable[[str, str], bool],
    ) -> str:
        """在线直接发布；断网或发布失败时持久化写入本地缓存队列。"""
        err = self.validate_envelope(envelope)
        if err is not None:
            raise ValueError(f"拒绝发送非法出站消息: {err}")

        if is_connected:
            raw = json.dumps(envelope, separators=(",", ":"), ensure_ascii=False)
            if publisher_fn(topic, raw):
                return "published"

        self._append_spool(topic, envelope)
        return "spooled"

    def flush_spool(self, publisher_fn: Callable[[str, str], bool]) -> int:
        """重连后按 FIFO 顺序补传全部本地缓存消息；若中途失败则保留剩余队列。"""
        sent = 0
        remaining: List[Tuple[str, Dict[str, Any]]] = []
        failed = False
        for topic, envelope in self._mem_spool:
            if failed:
                remaining.append((topic, envelope))
                continue
            raw = json.dumps(envelope, separators=(",", ":"), ensure_ascii=False)
            if publisher_fn(topic, raw):
                sent += 1
            else:
                failed = True
                remaining.append((topic, envelope))
        self._mem_spool = remaining
        self._rewrite_spool()
        return sent

    @property
    def spool_size(self) -> int:
        """当前待补传的本地缓存消息条数。"""
        return len(self._mem_spool)

    def _append_spool(self, topic: str, envelope: Dict[str, Any]) -> None:
        self._mem_spool.append((topic, envelope))
        if self.spool_path is not None:
            self.spool_path.parent.mkdir(parents=True, exist_ok=True)
            with self.spool_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"topic": topic, "envelope": envelope}, ensure_ascii=False) + "\n")

    def _load_spool(self) -> None:
        assert self.spool_path is not None
        self._mem_spool.clear()
        for line in self.spool_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            self._mem_spool.append((item["topic"], item["envelope"]))

    def _rewrite_spool(self) -> None:
        if self.spool_path is None:
            return
        if not self._mem_spool:
            if self.spool_path.exists():
                self.spool_path.unlink()
            return
        with self.spool_path.open("w", encoding="utf-8") as fh:
            for topic, envelope in self._mem_spool:
                fh.write(json.dumps({"topic": topic, "envelope": envelope}, ensure_ascii=False) + "\n")
