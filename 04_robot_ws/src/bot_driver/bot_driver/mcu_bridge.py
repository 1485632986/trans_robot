"""MCU 串口协议客户端核心（对接 ESP32-S3 0.1.1-bench 与后续实车固件）。

核心安全与协议约束（02_interfaces/mcu_serial_protocol.md）：
1. 被动识别守卫：打开串口后先丢弃开机 ROM 非 JSON 文本行，收到合法 status
   且完成版本/模式确认前，禁止向下位机发送任何字节；
2. 递增序号与心跳：hello 建立新会话，随后按固定周期发送递增序号 heartbeat
   （绝不重复发旧序号续期），逐条跟踪 ACK；
3. 失联与异常恢复：超过 status_timeout_s 未收到状态、串口异常或 MCU 报
   fault/stopped 时立即标记会话失效并清零待发速度，重连后必须重新 hello，
   绝不自动恢复断线前旧速度；
4. 严禁伪造反馈：feedback_valid != True 或缺少真实 left_rpm/right_rpm 时，
   绝不把 left_target_rpm/right_target_rpm 填作实测轮速。
"""

from dataclasses import dataclass
import math
import time
from typing import Any, Callable, Dict, Optional

from .serial_protocol import BoundedLineParser, PROTOCOL_VERSION, SEQ_MODULO, SerialFrame, encode_frame

MAX_LINEAR_MPS = 0.8
MAX_ANGULAR_RPS = 1.5


@dataclass
class PendingAck:
    """等待下位机 ACK 确认的在途指令记录。"""

    seq: int
    msg_type: str
    sent_mono: float


class McuSerialClient:
    """MCU JSON Lines 串口协议状态机，支持串口或 PTY 注入以便离线测试。"""

    def __init__(
        self,
        serial_port: Any,
        *,
        require_bench_mode: bool = True,
        expected_firmware_prefix: str = "0.",
        heartbeat_period_s: float = 0.10,
        status_timeout_s: float = 1.0,
        ack_timeout_s: float = 0.5,
        on_status: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_ack: Optional[Callable[[Dict[str, Any], float], None]] = None,
        on_log: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.port = serial_port
        self.require_bench_mode = bool(require_bench_mode)
        self.expected_firmware_prefix = str(expected_firmware_prefix)
        self.heartbeat_period_s = float(heartbeat_period_s)
        self.status_timeout_s = float(status_timeout_s)
        self.ack_timeout_s = float(ack_timeout_s)
        self._on_status = on_status
        self._on_ack = on_ack
        self._on_log = on_log

        self.parser = BoundedLineParser()
        self.tx_seq = 0
        self.last_rx_seq: Optional[int] = None

        self.identified = False
        self.hello_acked = False
        self.session_active = False
        self.stopped_latched = False
        self.last_status: Optional[Dict[str, Any]] = None
        self.last_status_mono: float = 0.0
        self.last_hb_sent_mono: float = 0.0
        self.last_hello_sent_mono: float = 0.0

        self.pending_acks: Dict[int, PendingAck] = {}
        self.status_rx = 0
        self.ack_rx = 0
        self.ack_accepted = 0
        self.ack_rejected = 0
        self.ack_timeouts = 0
        self.rx_seq_gaps = 0
        self.reconnects = 0
        self.last_ack_rtt_ms = 0.0
        self.max_ack_rtt_ms = 0.0

    def _log(self, level: str, msg: str) -> None:
        if self._on_log is not None:
            self._on_log(level, msg)

    def _next_seq(self) -> int:
        seq = self.tx_seq
        self.tx_seq = (self.tx_seq + 1) % SEQ_MODULO
        return seq

    def _write_frame(self, msg_type: str, payload: Dict[str, Any], now: float) -> int:
        seq = self._next_seq()
        raw = encode_frame(seq, msg_type, payload, version=PROTOCOL_VERSION)
        written = self.port.write(raw)
        if written != len(raw):
            raise IOError(f"串口短写: {written}/{len(raw)}")
        self.pending_acks[seq] = PendingAck(seq=seq, msg_type=msg_type, sent_mono=now)
        return seq

    def reset_session(self, reason: str) -> None:
        """关闭当前会话并清空待确认队列，绝不保留或自动恢复旧速度目标。"""
        was_active = self.session_active or self.hello_acked
        self.hello_acked = False
        self.session_active = False
        self.pending_acks.clear()
        self.last_hello_sent_mono = 0.0
        self.last_hb_sent_mono = 0.0
        if was_active:
            self.reconnects += 1
            self._log("warn", f"MCU 会话复位({reason})，重连后将重新握手且不恢复旧速度")

    def poll(self, now_mono: Optional[float] = None) -> None:
        """非阻塞单次轮询：读取串口字节、解包状态与 ACK、维护握手/心跳与失联检查。"""
        now = time.monotonic() if now_mono is None else float(now_mono)

        in_waiting = getattr(self.port, "in_waiting", 0)
        chunk = self.port.read(max(1, min(int(in_waiting), 4096)) if in_waiting else 0)
        if chunk:
            for frame in self.parser.feed(chunk):
                self._handle_frame(frame, now)

        # 检查在途 ACK 超时
        expired_seqs = [
            seq for seq, p in self.pending_acks.items()
            if now - p.sent_mono > self.ack_timeout_s
        ]
        for seq in expired_seqs:
            pend = self.pending_acks.pop(seq)
            self.ack_timeouts += 1
            self._log("warn", f"MCU ACK 超时: seq={seq} type={pend.msg_type}")
            if pend.msg_type in ("hello", "heartbeat"):
                self.reset_session("ack_timeout")

        # 失联看门狗：已识别后若长时间无状态上报，判定链路失联
        if self.identified and self.last_status_mono > 0.0:
            if now - self.last_status_mono > self.status_timeout_s:
                self.identified = False
                self.last_rx_seq = None
                self.reset_session("status_timeout")
                return

        if not self.identified:
            return

        # 急停锁存：收到主动 stop 后禁止自动重新握手，必须由上层显式 resume_session() 解除
        if self.stopped_latched:
            return

        # 已被动识别：若尚未建立会话，发起 hello 握手（节流 0.5s 重试）
        if not self.hello_acked:
            if now - self.last_hello_sent_mono >= 0.5:
                self._write_frame(
                    "hello",
                    {"protocol_version": PROTOCOL_VERSION, "firmware_version": "ros2-bridge"},
                    now,
                )
                self.last_hello_sent_mono = now
            return

        # 已握手：按固定周期发送递增序号 heartbeat
        if now - self.last_hb_sent_mono >= self.heartbeat_period_s:
            self._write_frame("heartbeat", {}, now)
            self.last_hb_sent_mono = now

    def _handle_frame(self, frame: SerialFrame, now: float) -> None:
        if self.last_rx_seq is not None:
            expected = (self.last_rx_seq + 1) % SEQ_MODULO
            if frame.seq != expected:
                self.rx_seq_gaps += 1
                self._log("warn", f"MCU 上行序号跳变: got={frame.seq} expected={expected}")
        self.last_rx_seq = frame.seq

        if frame.msg_type == "status":
            self._handle_status(frame.payload, now)
        elif frame.msg_type == "ack":
            self._handle_ack(frame.payload, now)

    def _handle_status(self, payload: Dict[str, Any], now: float) -> None:
        fw_ver = str(payload.get("firmware_version", ""))
        if self.expected_firmware_prefix and not fw_ver.startswith(self.expected_firmware_prefix):
            self._log("warn", f"忽略非预期固件版本状态帧: firmware_version={fw_ver!r}")
            return
        # 无论 bench 还是实车模式：feedback_valid != True 时严禁出现伪造的实测轮速字段
        if payload.get("feedback_valid") is not True:
            if "left_rpm" in payload or "right_rpm" in payload:
                self._log("error", "检测到 feedback_valid!=true 时含实测轮速字段，拒绝采纳")
                self.reset_session("forged_feedback_guard")
                return
        if self.require_bench_mode:
            if (
                payload.get("mode") != "bench"
                or payload.get("enabled") is not False
                or payload.get("feedback_valid") is not False
            ):
                self._log("error", f"MCU 状态不符合无电机 bench 安全约束: {payload}")
                self.reset_session("bench_guard_violation")
                return
        else:
            if payload.get("mode") not in ("bench", "chassis_active"):
                self._log("error", f"MCU 状态模式不受支持: mode={payload.get('mode')!r}")
                self.reset_session("unsupported_mode_guard")
                return

        self.identified = True
        self.last_status = dict(payload)
        self.last_status_mono = now
        self.status_rx += 1

        state = payload.get("state")
        if self.session_active and state in ("fault", "stopped", "disabled"):
            # MCU 端因超时/故障/停止已关闭会话，桥接端同步复位，等待显式重建
            self.reset_session(f"mcu_state_{state}")

        if self._on_status is not None:
            self._on_status(self.last_status)

    def _handle_ack(self, payload: Dict[str, Any], now: float) -> None:
        self.ack_rx += 1
        ack_seq = payload.get("ack_seq")
        result = payload.get("result")
        reason = str(payload.get("reason", ""))
        rtt_ms = 0.0
        pend = self.pending_acks.pop(ack_seq, None) if isinstance(ack_seq, int) else None
        if pend is not None:
            rtt_ms = (now - pend.sent_mono) * 1000.0
            self.last_ack_rtt_ms = rtt_ms
            if rtt_ms > self.max_ack_rtt_ms:
                self.max_ack_rtt_ms = rtt_ms

        if result == "accepted":
            self.ack_accepted += 1
            if pend is not None and pend.msg_type == "hello" and reason == "hello_ok":
                self.hello_acked = True
                # 立即发首个 heartbeat 进入 idle 会话态
                self._write_frame("heartbeat", {}, now)
                self.last_hb_sent_mono = now
            elif pend is not None and pend.msg_type == "heartbeat" and reason == "heartbeat_ok":
                self.session_active = True
            elif pend is not None and pend.msg_type == "stop":
                self.hello_acked = False
                self.session_active = False
        else:
            self.ack_rejected += 1
            self._log("warn", f"MCU 拒绝指令: ack_seq={ack_seq} reason={reason}")
            if reason in ("handshake_required", "heartbeat_required", "velocity_out_of_bounds"):
                self.reset_session(f"ack_rejected:{reason}")

        if self._on_ack is not None:
            self._on_ack(payload, rtt_ms)

    def send_cmd_vel(self, linear_mps: float, angular_rps: float,
                     now_mono: Optional[float] = None) -> Optional[int]:
        """发送限幅后的 cmd_vel 指令；未完成会话握手与心跳时拒绝发送。"""
        if not (self.identified and self.session_active):
            return None
        if not (math.isfinite(linear_mps) and math.isfinite(angular_rps)):
            return None
        v = max(-MAX_LINEAR_MPS, min(MAX_LINEAR_MPS, float(linear_mps)))
        w = max(-MAX_ANGULAR_RPS, min(MAX_ANGULAR_RPS, float(angular_rps)))
        now = time.monotonic() if now_mono is None else float(now_mono)
        return self._write_frame("cmd_vel", {"linear_mps": round(v, 4), "angular_rps": round(w, 4)}, now)

    def send_stop(self, reason: str = "host_stop", now_mono: Optional[float] = None) -> Optional[int]:
        """发送优先停止指令并关闭当前会话，同时锁存停止态直至显式恢复。"""
        if not self.identified:
            return None
        now = time.monotonic() if now_mono is None else float(now_mono)
        seq = self._write_frame("stop", {"reason": reason or "host_stop"}, now)
        self.stopped_latched = True
        self.hello_acked = False
        self.session_active = False
        return seq

    def resume_session(self) -> None:
        """显式解除急停锁存，允许下一次 poll() 重新发起 hello 握手（目标保持 0）。"""
        if self.stopped_latched:
            self.stopped_latched = False
            self.last_hello_sent_mono = 0.0
            self._log("info", "MCU 急停锁存已显式解除，准备重新发起 hello 握手")

    def stats_dict(self) -> Dict[str, Any]:
        """返回桥接层运行统计快照。"""
        return {
            "identified": self.identified,
            "session_active": self.session_active,
            "stopped_latched": self.stopped_latched,
            "status_rx": self.status_rx,
            "ack_rx": self.ack_rx,
            "ack_accepted": self.ack_accepted,
            "ack_rejected": self.ack_rejected,
            "ack_timeouts": self.ack_timeouts,
            "rx_seq_gaps": self.rx_seq_gaps,
            "reconnects": self.reconnects,
            "dropped_invalid": self.parser.dropped_invalid,
            "dropped_oversize": self.parser.dropped_oversize,
            "last_ack_rtt_ms": round(self.last_ack_rtt_ms, 2),
            "max_ack_rtt_ms": round(self.max_ack_rtt_ms, 2),
        }
