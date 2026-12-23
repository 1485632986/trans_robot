"""MCU 串口协议有界解析器与安全失效状态机。

严格遵循 02_interfaces/mcu_serial_protocol.md v0.1 契约：
- 帧格式：UTF-8 JSON Lines，仅以 LF（\\n）分帧，单帧上限 512 字节（含 LF）；
- 序号：0..2^32-1 无符号模 2^32 比较，支持重复去重、乱序拒绝与回绕；
- 安全失效：上电/复位/急停/驱动故障/心跳超时（默认 500 ms）/断线均强制禁能归零，
  故障或急停解除后绝不自动恢复旧速度，必须显式重新授权复位。
"""

from dataclasses import dataclass
import json
import math
import time
from typing import Any, Dict, List, Optional, Tuple

PROTOCOL_VERSION = "0.1"
MAX_FRAME_BYTES = 512
SEQ_MODULO = 1 << 32
SEQ_HALF = 1 << 31
VALID_TYPES = frozenset({"hello", "heartbeat", "cmd_vel", "stop", "status", "ack"})


@dataclass
class SerialFrame:
    """校验通过的串口协议帧。"""

    version: str
    seq: int
    msg_type: str
    payload: Dict[str, Any]


def encode_frame(seq: int, msg_type: str, payload: Dict[str, Any],
                 version: str = PROTOCOL_VERSION) -> bytes:
    """将协议消息编码为 UTF-8 JSON Lines（LF 结尾，无 CR）。"""
    if not isinstance(seq, int) or isinstance(seq, bool) or not (0 <= seq < SEQ_MODULO):
        raise ValueError(f"seq 超出 0..2^32-1 范围: {seq!r}")
    body = {
        "version": version,
        "seq": seq,
        "type": msg_type,
        "payload": payload,
    }
    raw = (json.dumps(body, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    if len(raw) > MAX_FRAME_BYTES:
        raise ValueError(f"编码帧长度 {len(raw)} 超过上限 {MAX_FRAME_BYTES}")
    return raw


def seq_compare(seq: int, last_seq: int) -> int:
    """无符号模 2^32 序号比较：返回 1（更新）、0（重复）、-1（乱序旧帧）。"""
    diff = (seq - last_seq) % SEQ_MODULO
    if diff == 0:
        return 0
    if diff < SEQ_HALF:
        return 1
    return -1


def _is_finite_number(val: Any) -> bool:
    """判断是否为有限数值（排除 bool、NaN、Inf）。"""
    return (
        not isinstance(val, bool)
        and isinstance(val, (int, float))
        and math.isfinite(float(val))
    )


class BoundedLineParser:
    """有界串口字节流解析器，防止分包/粘包/超长帧撑爆缓冲区。"""

    def __init__(self, max_frame_bytes: int = MAX_FRAME_BYTES) -> None:
        self.max_frame_bytes = max_frame_bytes
        self._buf = bytearray()
        self._discarding = False
        self.dropped_oversize = 0
        self.dropped_invalid = 0
        self.parsed_ok = 0

    @property
    def buffer_size(self) -> int:
        """当前内部缓冲字节数（恒 <= max_frame_bytes）。"""
        return len(self._buf)

    def reset(self) -> None:
        """清空缓冲（断线重连时调用）。"""
        self._buf.clear()
        self._discarding = False

    def feed(self, chunk: bytes) -> List[SerialFrame]:
        """喂入任意长度串口字节块，返回本次完整解析且合法的帧列表。"""
        frames: List[SerialFrame] = []
        for byte in chunk:
            if self._discarding:
                if byte == 0x0A:  # 遇到 LF 结束当前超长废帧
                    self._discarding = False
                continue

            if byte == 0x0A:  # LF 分帧
                if len(self._buf) + 1 > self.max_frame_bytes:
                    self.dropped_oversize += 1
                    self._buf.clear()
                    continue
                raw_line = bytes(self._buf)
                self._buf.clear()
                frame = self._parse_line(raw_line)
                if frame is not None:
                    self.parsed_ok += 1
                    frames.append(frame)
                else:
                    self.dropped_invalid += 1
            else:
                # 若再追加本字节后即使立即加 LF 也会超上限，则进入丢弃模式
                if len(self._buf) + 2 > self.max_frame_bytes:
                    self._buf.clear()
                    self._discarding = True
                    self.dropped_oversize += 1
                    continue
                self._buf.append(byte)
        return frames

    def _parse_line(self, raw_line: bytes) -> Optional[SerialFrame]:
        """校验单行 UTF-8、JSON 结构、版本、序号范围与 payload 合法性。"""
        if not raw_line or b"\r" in raw_line:
            return None
        try:
            text = raw_line.decode("utf-8")
            obj = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

        if not isinstance(obj, dict):
            return None
        if set(obj.keys()) != {"version", "seq", "type", "payload"}:
            return None

        version = obj.get("version")
        seq = obj.get("seq")
        msg_type = obj.get("type")
        payload = obj.get("payload")

        if version != PROTOCOL_VERSION:
            return None
        if isinstance(seq, bool) or not isinstance(seq, int) or not (0 <= seq < SEQ_MODULO):
            return None
        if msg_type not in VALID_TYPES:
            return None
        if not isinstance(payload, dict):
            return None

        if msg_type == "cmd_vel":
            if set(payload.keys()) != {"linear_mps", "angular_rps"}:
                return None
            if not (_is_finite_number(payload["linear_mps"]) and _is_finite_number(payload["angular_rps"])):
                return None
        elif msg_type == "hello":
            if not isinstance(payload.get("protocol_version"), str):
                return None
            if payload["protocol_version"] != PROTOCOL_VERSION:
                return None
        elif msg_type == "heartbeat":
            if payload != {}:
                return None
        elif msg_type == "stop":
            if not isinstance(payload.get("reason"), str) or not payload["reason"]:
                return None

        return SerialFrame(version=version, seq=seq, msg_type=msg_type, payload=payload)


class McuSafetyController:
    """下位机安全失效与会话状态机（SIL 仿真与驱动复用核心）。"""

    def __init__(
        self,
        watchdog_timeout_s: float = 0.5,
        max_linear: float = 0.8,
        max_angular: float = 1.5,
    ) -> None:
        self.watchdog_timeout_s = float(watchdog_timeout_s)
        self.max_linear = float(max_linear)
        self.max_angular = float(max_angular)

        self.state: str = "disabled"  # disabled | ready | running | fault | estop
        self.enabled: bool = False
        self.handshake_done: bool = False
        self.estop_active: bool = False
        self.driver_fault_active: bool = False
        self.fault_code: Optional[str] = None

        self.linear_mps: float = 0.0
        self.angular_rps: float = 0.0

        self.last_seq: Optional[int] = None
        self.last_heartbeat_mono: Optional[float] = None
        self.duplicate_count: int = 0
        self.out_of_order_count: int = 0
        self.executed_cmd_count: int = 0

    def _force_disable(self, state: str, fault_code: Optional[str]) -> None:
        """强制禁能并归零速度输出。"""
        self.enabled = False
        self.linear_mps = 0.0
        self.angular_rps = 0.0
        self.state = state
        self.fault_code = fault_code

    def on_disconnect(self) -> None:
        """串口断线：清空会话并禁能输出，重连后须重新 hello 且不恢复旧速度。"""
        self.handshake_done = False
        self.last_seq = None
        self.last_heartbeat_mono = None
        self._force_disable("disabled", "link_disconnected")

    def on_estop(self, active: bool) -> None:
        """独立急停输入变化：触发即锁存 estop；释放后不自动恢复旧速度。"""
        self.estop_active = bool(active)
        if self.estop_active:
            self._force_disable("estop", "hardware_estop")
        # 释放急停时保持禁能与零速，等待显式 reauthorize()

    def on_driver_fault(self, fault_code: Optional[str]) -> None:
        """驱动器报警输入：置位即锁存故障并禁能归零；清除后须显式重新授权。"""
        if fault_code:
            self.driver_fault_active = True
            self._force_disable("fault", str(fault_code))
        else:
            self.driver_fault_active = False

    def reauthorize(self, now_mono: Optional[float] = None) -> bool:
        """显式重新授权复位：仅当急停与驱动故障均已清除且已完成 hello 时允许进入 ready。"""
        if self.estop_active or self.driver_fault_active or not self.handshake_done:
            return False
        now = time.monotonic() if now_mono is None else float(now_mono)
        self.fault_code = None
        self.enabled = True
        self.state = "ready"
        self.linear_mps = 0.0
        self.angular_rps = 0.0
        self.last_heartbeat_mono = now
        return True

    def tick(self, now_mono: Optional[float] = None) -> None:
        """单调时钟看门狗检查：心跳超时立即禁能归零并锁存故障。"""
        if not self.enabled or self.last_heartbeat_mono is None:
            return
        now = time.monotonic() if now_mono is None else float(now_mono)
        if now - self.last_heartbeat_mono > self.watchdog_timeout_s:
            self._force_disable("fault", "watchdog_timeout")

    def handle_frame(self, frame: SerialFrame, now_mono: Optional[float] = None) -> Tuple[str, str]:
        """处理合法协议帧，返回 (result, reason) 供 ack 响应。"""
        now = time.monotonic() if now_mono is None else float(now_mono)

        # hello 建立新会话并重置序号基准（断线重连语义）
        if frame.msg_type == "hello":
            self.handshake_done = True
            self.last_seq = frame.seq
            self.last_heartbeat_mono = now
            # 重连后保持禁能与零速，绝不自动恢复旧速度
            self.linear_mps = 0.0
            self.angular_rps = 0.0
            if not self.estop_active and not self.driver_fault_active:
                self.enabled = False
                self.state = "disabled"
                self.fault_code = None
            return ("accepted", "hello_ok")

        if not self.handshake_done:
            return ("rejected", "handshake_required")

        # 无符号模 2^32 序号去重与乱序检查
        if self.last_seq is not None:
            cmp_res = seq_compare(frame.seq, self.last_seq)
            if cmp_res == 0:
                self.duplicate_count += 1
                return ("accepted", "duplicate_ignored")
            if cmp_res < 0:
                self.out_of_order_count += 1
                return ("rejected", "out_of_order")
        self.last_seq = frame.seq

        # stop 优先于普通运动命令，随时生效
        if frame.msg_type == "stop":
            self.linear_mps = 0.0
            self.angular_rps = 0.0
            if self.enabled:
                self.state = "ready"
            self.last_heartbeat_mono = now
            return ("accepted", f"stopped:{frame.payload['reason']}")

        if frame.msg_type == "heartbeat":
            self.last_heartbeat_mono = now
            return ("accepted", "heartbeat_ok")

        if frame.msg_type == "cmd_vel":
            if self.estop_active or self.driver_fault_active or not self.enabled:
                self.linear_mps = 0.0
                self.angular_rps = 0.0
                return ("rejected", f"not_enabled:{self.state}")
            # 顺带先检查心跳是否已超时
            self.tick(now)
            if not self.enabled:
                return ("rejected", "watchdog_timeout")
            v = float(frame.payload["linear_mps"])
            w = float(frame.payload["angular_rps"])
            if abs(v) > self.max_linear or abs(w) > self.max_angular:
                self.linear_mps = 0.0
                self.angular_rps = 0.0
                return ("rejected", "velocity_out_of_bounds")
            self.linear_mps = v
            self.angular_rps = w
            self.last_heartbeat_mono = now
            self.state = "running" if (abs(v) > 0.0 or abs(w) > 0.0) else "ready"
            self.executed_cmd_count += 1
            return ("accepted", "cmd_vel_applied")

        return ("accepted", "ignored_type")
