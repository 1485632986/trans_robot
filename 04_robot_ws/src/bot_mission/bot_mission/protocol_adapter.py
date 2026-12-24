"""主仓标准契约（cloud_mqtt_schema.json）与仿真契约（pt/robot/r1/...）双向协议适配器。

职责边界：
- 内部以 02_interfaces/cloud_mqtt_schema.json（robots/{robot_id}/{kind}）为唯一标准模型；
- 提供严格指令校验（schema_version=='0.1'、expires_at 过期拦截）；
- 提供到现网仿真网关（pt/robot/r1/... 与 REST /api/v1/tasks）的双向无损映射，
  不修改现网仿真协议也不重写已有边缘 MQTT 网关。
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import uuid

SCHEMA_VERSION = "0.1"


def _parse_iso8601(ts: str) -> datetime:
    s = str(ts).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ValueError("时间戳必须包含时区信息（RFC 3339）")
    return dt.astimezone(timezone.utc)


def _utc_now_iso(now_utc: Optional[datetime] = None) -> str:
    dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


class ProtocolAdapter:
    """主仓标准 MQTT 信封与仿真平台契约双向适配器。"""

    def __init__(self, robot_id: str = "r1") -> None:
        self.robot_id = str(robot_id)

    # ==================== 主仓标准信封构建（严格符合 cloud_mqtt_schema.json） ====================
    def build_telemetry(
        self,
        *,
        state: str,
        task_id: Optional[str] = None,
        battery_v: Optional[float] = None,
        battery_pct: Optional[float] = None,
        fault_code: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        payload: Dict[str, Any] = {"state": state}
        if task_id:
            payload["task_id"] = str(task_id)
        if battery_v is not None:
            payload["battery_v"] = round(float(battery_v), 3)
        if battery_pct is not None:
            payload["battery_pct"] = round(max(0.0, min(100.0, float(battery_pct))), 2)
        if fault_code:
            payload["fault_code"] = str(fault_code)
        env = {
            "schema_version": SCHEMA_VERSION,
            "robot_id": self.robot_id,
            "message_id": f"tel-{uuid.uuid4().hex[:12]}",
            "timestamp": _utc_now_iso(now_utc),
            "kind": "telemetry",
            "payload": payload,
        }
        return f"robots/{self.robot_id}/telemetry", env

    def build_ack(
        self,
        *,
        command_id: str,
        result: str,
        reason: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        payload: Dict[str, Any] = {"command_id": str(command_id), "result": str(result)}
        if reason is not None:
            payload["reason"] = str(reason)[:2048]
        env = {
            "schema_version": SCHEMA_VERSION,
            "robot_id": self.robot_id,
            "message_id": f"ack-{uuid.uuid4().hex[:12]}",
            "timestamp": _utc_now_iso(now_utc),
            "kind": "ack",
            "payload": payload,
        }
        return f"robots/{self.robot_id}/ack", env

    def build_alarm(
        self,
        *,
        alarm_id: str,
        severity: str,
        code: str,
        description: str,
        task_id: Optional[str] = None,
        point_id: Optional[str] = None,
        image_uri: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        payload: Dict[str, Any] = {
            "alarm_id": str(alarm_id),
            "severity": str(severity),
            "code": str(code),
            "description": str(description)[:2048],
        }
        if task_id:
            payload["task_id"] = str(task_id)
        if point_id:
            payload["point_id"] = str(point_id)
        if image_uri:
            payload["image_uri"] = str(image_uri)
        env = {
            "schema_version": SCHEMA_VERSION,
            "robot_id": self.robot_id,
            "message_id": f"alm-{uuid.uuid4().hex[:12]}",
            "timestamp": _utc_now_iso(now_utc),
            "kind": "alarm",
            "payload": payload,
        }
        return f"robots/{self.robot_id}/alarm", env

    # ==================== 主仓指令校验（含 expires_at 过期拦截） ====================
    def parse_standard_command(
        self,
        envelope: Dict[str, Any],
        *,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """校验标准 command 信封：验证版本、robot_id、kind、字段及 expires_at 过期时间。"""
        if not isinstance(envelope, dict):
            return False, "invalid_envelope_type", None
        if envelope.get("schema_version") != SCHEMA_VERSION:
            return False, "unsupported_schema_version", None
        if envelope.get("robot_id") != self.robot_id:
            return False, "robot_id_mismatch", None
        if envelope.get("kind") != "command":
            return False, "unexpected_kind", None

        payload = envelope.get("payload")
        if not isinstance(payload, dict):
            return False, "missing_payload", None
        action = payload.get("action")
        task_id = payload.get("task_id")
        expires_at = payload.get("expires_at")
        if action not in ("start_task", "cancel_task") or not task_id or not expires_at:
            return False, "invalid_command_fields", None

        try:
            exp_dt = _parse_iso8601(str(expires_at))
        except ValueError:
            return False, "invalid_expires_at", None

        now_dt = datetime.now(timezone.utc) if now_utc is None else now_utc.astimezone(timezone.utc)
        if now_dt > exp_dt:
            return False, "command_expired", None

        return True, "ok", {
            "command_id": str(envelope.get("message_id", "")),
            "action": str(action),
            "task_id": str(task_id),
        }

    # ==================== 与仿真契约（pt/robot/r1/... & REST）双向映射 ====================
    def sim_rest_task_from_standard(self, points: List[str], *, loop: bool = False) -> Dict[str, Any]:
        """将标准点位列表转为 192.168.3.189 POST /api/v1/tasks 请求体。"""
        return {"points": [str(p) for p in points], "loop": bool(loop)}

    def standard_telemetry_from_sim_status(
        self,
        sim_status: Dict[str, Any],
        *,
        task_id: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Tuple[str, Dict[str, Any]]:
        """将仿真 pt/robot/r1/status 载荷映射为主仓标准 telemetry 信封。"""
        raw_state = str(sim_status.get("state") or sim_status.get("status") or "idle").lower()
        if raw_state in ("estop", "stopped"):
            mapped = "estop"
        elif raw_state in ("fault", "error"):
            mapped = "fault"
        elif raw_state in ("running", "navigating", "moving", "busy"):
            mapped = "running"
        elif raw_state == "paused":
            mapped = "paused"
        else:
            mapped = "idle"
        batt_pct = sim_status.get("battery")
        return self.build_telemetry(
            state=mapped,
            task_id=task_id or sim_status.get("task_id"),
            battery_pct=float(batt_pct) if isinstance(batt_pct, (int, float)) else None,
            now_utc=now_utc,
        )
