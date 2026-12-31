#!/usr/bin/env python3
"""H2 MCU 串口桥虚拟串口（Linux PTY）全链路集成测试。

验证：
1. 丢弃 ESP32 开机 ROM 垃圾行，被动识别 0.1.1-bench 后才发 hello + 10Hz heartbeat；
2. ACK 序号严格匹配、cmd_vel 预览目标计算、stop 立即归零关闭会话；
3. 失联超时后重置会话并重新握手，绝不自动恢复断线前旧速度；
4. feedback_valid=false 时严守底线：不注入 left_rpm/right_rpm，不伪造里程计。
"""

import json
import math
import os
import pty
import select
import sys
import termios
import threading
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_driver"))

from bot_driver.mcu_bridge import McuSerialClient
from bot_driver.serial_protocol import BoundedLineParser, encode_frame


class _PtyPortAdapter:
    """将 Linux PTY master fd 适配为 pyserial Serial 最小接口。"""

    def __init__(self, fd: int) -> None:
        self.fd = fd

    @property
    def in_waiting(self) -> int:
        r, _, _ = select.select([self.fd], [], [], 0.0)
        return 4096 if r else 0

    def read(self, size: int = 1) -> bytes:
        if size <= 0:
            return b""
        r, _, _ = select.select([self.fd], [], [], 0.0)
        if not r:
            return b""
        return os.read(self.fd, size)

    def write(self, data: bytes) -> int:
        return os.write(self.fd, data)


class _FakeBenchMcu:
    """在后台线程模拟 ESP32-S3 0.1.1-bench 固件串口行为。"""

    def __init__(self, slave_fd: int) -> None:
        self.fd = slave_fd
        self.stop_ev = threading.Event()
        self.mute_status = threading.Event()
        self.parser = BoundedLineParser()
        self.tx_seq = 0
        self.last_rx_seq = None
        self.state = "disabled"
        self.left_target = 0.0
        self.right_target = 0.0
        self.handshake_ok = False
        self.heartbeat_ok = False
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.stop_ev.set()
        self.thread.join(timeout=2.0)

    def _send(self, msg_type: str, payload: dict) -> None:
        raw = encode_frame(self.tx_seq, msg_type, payload)
        self.tx_seq += 1
        os.write(self.fd, raw)

    def _send_status(self) -> None:
        self._send(
            "status",
            {
                "mode": "bench",
                "firmware_version": "0.1.1-bench",
                "state": self.state,
                "fault_code": "none",
                "enabled": False,
                "feedback_valid": False,
                "left_target_rpm": round(self.left_target, 3),
                "right_target_rpm": round(self.right_target, 3),
                "uptime_ms": 1234,
                "tx_dropped": 0,
                "invalid": 0,
                "duplicate": 0,
                "stale": 0,
                "oversize": 0,
            },
        )

    def _run(self) -> None:
        # 模拟 ESP32 开机 ROM 文本噪声行
        os.write(self.fd, b"ESP-ROM:esp32s3-20210327\nBuild:Mar 27 2021\n")
        last_status = 0.0
        while not self.stop_ev.is_set():
            now = time.monotonic()
            if not self.mute_status.is_set() and now - last_status >= 0.05:
                self._send_status()
                last_status = now
            r, _, _ = select.select([self.fd], [], [], 0.01)
            if not r:
                continue
            chunk = os.read(self.fd, 4096)
            for frame in self.parser.feed(chunk):
                t = frame.msg_type
                if t == "hello":
                    self.handshake_ok = True
                    self.heartbeat_ok = False
                    self.last_rx_seq = frame.seq
                    self.state = "disabled"
                    self.left_target = self.right_target = 0.0
                    self._send("ack", {"ack_seq": frame.seq, "result": "accepted", "reason": "hello_ok"})
                elif t == "stop":
                    self.handshake_ok = self.heartbeat_ok = False
                    self.state = "stopped"
                    self.left_target = self.right_target = 0.0
                    self._send("ack", {"ack_seq": frame.seq, "result": "accepted", "reason": "stopped"})
                elif not self.handshake_ok:
                    self._send("ack", {"ack_seq": frame.seq, "result": "rejected", "reason": "handshake_required"})
                elif t == "heartbeat":
                    self.heartbeat_ok = True
                    if self.state == "disabled":
                        self.state = "idle"
                    self._send("ack", {"ack_seq": frame.seq, "result": "accepted", "reason": "heartbeat_ok"})
                elif t == "cmd_vel":
                    if not self.heartbeat_ok:
                        self._send("ack", {"ack_seq": frame.seq, "result": "rejected", "reason": "heartbeat_required"})
                    else:
                        v = float(frame.payload["linear_mps"])
                        w = float(frame.payload["angular_rps"])
                        self.left_target = (v - w * 0.35 / 2.0) * 60.0 / (math.tau * 0.065)
                        self.right_target = (v + w * 0.35 / 2.0) * 60.0 / (math.tau * 0.065)
                        self.state = "preview"
                        self._send("ack", {"ack_seq": frame.seq, "result": "accepted", "reason": "preview_only"})


class TestMcuBridge(unittest.TestCase):
    """H2 MCU 串口桥 PTY 全链路回归测试。"""

    def _open_raw_pty(self):
        m_fd, s_fd = pty.openpty()
        for fd in (m_fd, s_fd):
            attrs = termios.tcgetattr(fd)
            attrs[0] = attrs[1] = attrs[3] = 0
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
        return m_fd, s_fd

    def test_handshake_heartbeat_preview_stop_and_reconnect(self):
        m_fd, s_fd = self._open_raw_pty()
        fake = _FakeBenchMcu(s_fd)
        fake.start()
        statuses = []
        try:
            client = McuSerialClient(
                _PtyPortAdapter(m_fd),
                require_bench_mode=True,
                heartbeat_period_s=0.05,
                status_timeout_s=0.35,
                on_status=lambda p: statuses.append(p),
            )
            # 1) 丢弃开机 ROM 行 -> 被动识别 -> hello -> heartbeat -> session_active
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and not client.session_active:
                client.poll()
                time.sleep(0.01)
            self.assertTrue(client.identified)
            self.assertTrue(client.session_active)
            self.assertGreaterEqual(client.ack_accepted, 2)

            # 2) 下发限幅 cmd_vel 预览并验证目标计算与 feedback_valid=false 无伪造轮速
            seq = client.send_cmd_vel(0.2, 0.0)
            self.assertIsNotNone(seq)
            end = time.monotonic() + 0.5
            while time.monotonic() < end:
                client.poll()
                if client.last_status and client.last_status.get("state") == "preview":
                    break
                time.sleep(0.01)
            self.assertEqual(client.last_status["state"], "preview")
            self.assertFalse(client.last_status["feedback_valid"])
            self.assertNotIn("left_rpm", client.last_status)
            self.assertNotIn("right_rpm", client.last_status)
            self.assertGreater(client.last_status["left_target_rpm"], 25.0)

            # 3) 模拟断链静默超过 status_timeout_s -> 会话复位 -> 恢复后重连绝不恢复旧速度
            fake.mute_status.set()
            end_to = time.monotonic() + 0.5
            while time.monotonic() < end_to and client.identified:
                client.poll()
                time.sleep(0.01)
            self.assertFalse(client.identified)
            self.assertFalse(client.session_active)

            fake.mute_status.clear()
            end_re = time.monotonic() + 1.5
            while time.monotonic() < end_re and not client.session_active:
                client.poll()
                time.sleep(0.01)
            self.assertTrue(client.session_active)
            # 等待重连完成后的至少一条新 status 帧
            rx_after_re = client.status_rx
            end_st_new = time.monotonic() + 0.5
            while time.monotonic() < end_st_new and client.status_rx == rx_after_re:
                client.poll()
                time.sleep(0.01)
            # 重连后新 hello 已归零目标，绝不恢复断线前的 0.2 m/s 预览速度
            self.assertEqual(client.last_status["left_target_rpm"], 0.0)
            self.assertEqual(client.last_status["right_target_rpm"], 0.0)

            # 4) 发送 stop 关闭会话并验证急停锁存（0.65s 内绝不自动重握手，拒绝 cmd_vel）
            client.send_stop("test_done")
            end_st = time.monotonic() + 0.4
            while time.monotonic() < end_st:
                client.poll()
                if client.last_status and client.last_status.get("state") == "stopped":
                    break
                time.sleep(0.01)
            self.assertEqual(client.last_status["state"], "stopped")
            self.assertTrue(client.stopped_latched)
            self.assertFalse(client.session_active)
            self.assertEqual(client.last_status["left_target_rpm"], 0.0)
            self.assertEqual(client.last_status["right_target_rpm"], 0.0)

            # 持续 poll 超过原 0.5s 重握手周期，确认锁存生效且 cmd_vel 被拒
            latch_end = time.monotonic() + 0.65
            while time.monotonic() < latch_end:
                client.poll()
                self.assertIsNone(client.send_cmd_vel(0.2, 0.0))
                time.sleep(0.01)
            self.assertTrue(client.stopped_latched)
            self.assertFalse(client.session_active)
            self.assertEqual(client.last_status["state"], "stopped")
            self.assertEqual(client.last_status["left_target_rpm"], 0.0)
            self.assertEqual(client.last_status["right_target_rpm"], 0.0)

            # 5) 显式 resume_session() 后重新握手，恢复会话且目标保持 0.0
            client.resume_session()
            self.assertFalse(client.stopped_latched)
            end_res = time.monotonic() + 1.5
            while time.monotonic() < end_res and not client.session_active:
                client.poll()
                time.sleep(0.01)
            self.assertTrue(client.session_active)
            rx_after_res = client.status_rx
            end_res_st = time.monotonic() + 0.5
            while time.monotonic() < end_res_st and client.status_rx == rx_after_res:
                client.poll()
                time.sleep(0.01)
            self.assertEqual(client.last_status["left_target_rpm"], 0.0)
            self.assertEqual(client.last_status["right_target_rpm"], 0.0)
        finally:
            fake.stop()
            os.close(m_fd)
            os.close(s_fd)

    def test_forged_feedback_rejected_by_bench_guard(self):
        """若 bench 固件在 feedback_valid=false 时意外包含 left_rpm，桥接端必须拒绝采纳。"""
        m_fd, s_fd = self._open_raw_pty()
        try:
            client = McuSerialClient(_PtyPortAdapter(m_fd), require_bench_mode=True)
            bad = encode_frame(
                0,
                "status",
                {
                    "mode": "bench",
                    "firmware_version": "0.1.1-bench",
                    "state": "idle",
                    "enabled": False,
                    "feedback_valid": False,
                    "left_rpm": 10.0,
                    "right_rpm": 10.0,
                },
            )
            os.write(s_fd, bad)
            time.sleep(0.02)
            client.poll()
            self.assertFalse(client.identified)
        finally:
            os.close(m_fd)
            os.close(s_fd)

    def test_chassis_active_mode_negotiation_and_forged_feedback_guard(self):
        """M5 实车模式 require_bench_mode=False 允许 chassis_active，但仍严禁伪造轮速。"""
        m_fd, s_fd = self._open_raw_pty()
        try:
            # 1) bench_only=True 时必须拒绝 chassis_active 防止误连实车固件
            bench_client = McuSerialClient(_PtyPortAdapter(m_fd), require_bench_mode=True)
            active_status = encode_frame(
                0,
                "status",
                {
                    "mode": "chassis_active",
                    "firmware_version": "0.2.0-chassis",
                    "state": "idle",
                    "fault_code": "none",
                    "enabled": True,
                    "feedback_valid": False,
                    "left_target_rpm": 0.0,
                    "right_target_rpm": 0.0,
                    "left_step_hz": 0,
                    "right_step_hz": 0,
                },
            )
            os.write(s_fd, active_status)
            time.sleep(0.02)
            bench_client.poll()
            self.assertFalse(bench_client.identified)

            # 2) require_bench_mode=False 时接受合法 chassis_active 状态
            chassis_client = McuSerialClient(_PtyPortAdapter(m_fd), require_bench_mode=False)
            os.write(s_fd, active_status)
            time.sleep(0.02)
            chassis_client.poll()
            self.assertTrue(chassis_client.identified)
            self.assertEqual(chassis_client.last_status["mode"], "chassis_active")

            # 3) 即使 require_bench_mode=False，只要 feedback_valid=False 含 left_rpm 仍必须拒收
            forged = encode_frame(
                1,
                "status",
                {
                    "mode": "chassis_active",
                    "firmware_version": "0.2.0-chassis",
                    "state": "active",
                    "enabled": True,
                    "feedback_valid": False,
                    "left_rpm": 12.0,
                    "right_rpm": 12.0,
                },
            )
            chassis_client.session_active = True
            os.write(s_fd, forged)
            time.sleep(0.02)
            chassis_client.poll()
            self.assertFalse(chassis_client.session_active)
        finally:
            os.close(m_fd)
            os.close(s_fd)


if __name__ == "__main__":
    unittest.main(verbosity=2)
