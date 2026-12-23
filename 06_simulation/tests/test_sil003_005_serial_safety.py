#!/usr/bin/env python3
"""SIL-003 / SIL-004 / SIL-005 串口协议与安全失效自动化测试。

覆盖 08_verification/02_sil_test_report.md：
- SIL-003：经真实 Linux PTY 虚拟串口验证分包、粘包、超长帧（>512B）与非法值；
- SIL-004：验证重复帧去重、乱序旧帧拒绝、2^32-1 -> 0 序号回绕与断线重连会话重置；
- SIL-005：验证 500ms 心跳中断、驱动器故障、急停输入触发禁能归零，且解除后绝不自动恢复旧速度。
"""

import os
import pty
import select
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_driver"))

from bot_driver.serial_protocol import (
    MAX_FRAME_BYTES,
    SEQ_MODULO,
    BoundedLineParser,
    McuSafetyController,
    encode_frame,
)


def _pty_roundtrip(master_fd: int, slave_fd: int, chunks):
    """通过真实 PTY 逐块写入字节并从另一端读取，模拟串口链路。"""
    received = bytearray()
    for ch in chunks:
        os.write(master_fd, ch)
        while True:
            r, _, _ = select.select([slave_fd], [], [], 0.02)
            if not r:
                break
            data = os.read(slave_fd, 4096)
            if not data:
                break
            received.extend(data)
    return bytes(received)


class TestSIL003To005SerialSafety(unittest.TestCase):
    """主仓 SIL-003 / SIL-004 / SIL-005 验收测试集。"""

    def test_sil003_pty_fragmentation_sticky_oversize_and_invalid(self):
        """SIL-003：分包、粘包、超长帧与非法值有界解析，错误不触发运动。"""
        master_fd, slave_fd = pty.openpty()
        # 禁用 PTY 行规程转换，保证纯透明字节流（模拟 8N1 串口）
        import termios
        for fd in (master_fd, slave_fd):
            attrs = termios.tcgetattr(fd)
            attrs[0] = 0  # iflag
            attrs[1] = 0  # oflag
            attrs[3] = 0  # lflag
            termios.tcsetattr(fd, termios.TCSANOW, attrs)

        try:
            parser = BoundedLineParser(max_frame_bytes=MAX_FRAME_BYTES)
            ctrl = McuSafetyController()

            f_hello = encode_frame(1, "hello", {"firmware_version": "0.1", "protocol_version": "0.1"})
            f_cmd1 = encode_frame(2, "cmd_vel", {"linear_mps": 0.3, "angular_rps": 0.0})
            f_cmd2 = encode_frame(3, "cmd_vel", {"linear_mps": 0.2, "angular_rps": 0.1})
            f_stop = encode_frame(4, "stop", {"reason": "test_done"})

            # 1) 逐字节分包 + 多帧粘包
            half1, half2 = f_hello[:15], f_hello[15:]
            sticky = f_cmd1 + f_cmd2
            # 2) 超长帧（600 字节）紧跟合法帧
            oversize = b'{"version":"0.1","seq":9,"type":"stop","payload":{"reason":"' + (b"x" * 600) + b'"}}\n'
            # 3) 各类非法帧：错误版本、NaN 速度、未知字段、CR+LF、坏 JSON
            bad_frames = (
                b'{"version":"9.9","seq":5,"type":"cmd_vel","payload":{"linear_mps":0.5,"angular_rps":0.0}}\n'
                b'{"version":"0.1","seq":6,"type":"cmd_vel","payload":{"linear_mps":NaN,"angular_rps":0.0}}\n'
                b'{"version":"0.1","seq":7,"type":"cmd_vel","payload":{"linear_mps":0.5,"angular_rps":0.0,"extra":1}}\n'
                b'{"version":"0.1","seq":8,"type":"cmd_vel","payload":{"linear_mps":0.5,"angular_rps":0.0}}\r\n'
                b'{not-json\n'
            )

            wire = _pty_roundtrip(master_fd, slave_fd, [half1, half2, sticky, oversize, bad_frames, f_stop])
            # 逐 7 字节喂入进一步检验任意分包边界与缓冲区有界性
            frames = []
            for i in range(0, len(wire), 7):
                frames.extend(parser.feed(wire[i:i + 7]))
                self.assertLessEqual(parser.buffer_size, MAX_FRAME_BYTES)

            self.assertEqual([f.seq for f in frames], [1, 2, 3, 4])
            self.assertEqual(parser.dropped_oversize, 1)
            self.assertEqual(parser.dropped_invalid, 5)

            # 验证合法帧生效且未授权前/错误帧绝不触发运动
            self.assertEqual(ctrl.handle_frame(frames[0], now_mono=1.0), ("accepted", "hello_ok"))
            self.assertFalse(ctrl.enabled)
            # 未显式授权时 cmd_vel 拒绝且速度为 0
            self.assertEqual(ctrl.handle_frame(frames[1], now_mono=1.1)[0], "rejected")
            self.assertEqual(ctrl.linear_mps, 0.0)
            # 授权后接受合法 cmd_vel，随后 stop 归零
            self.assertTrue(ctrl.reauthorize(now_mono=1.2))
            self.assertEqual(ctrl.handle_frame(frames[2], now_mono=1.3), ("accepted", "cmd_vel_applied"))
            self.assertAlmostEqual(ctrl.linear_mps, 0.2)
            self.assertEqual(ctrl.handle_frame(frames[3], now_mono=1.4)[0], "accepted")
            self.assertEqual(ctrl.linear_mps, 0.0)
        finally:
            os.close(master_fd)
            os.close(slave_fd)

    def test_sil004_duplicate_out_of_order_wraparound_and_reconnect(self):
        """SIL-004：重复去重、乱序拒绝、2^32 回绕与断线重连恢复。"""
        parser = BoundedLineParser()
        ctrl = McuSafetyController()

        start_seq = SEQ_MODULO - 2  # 0xFFFFFFFE
        f_hello = parser.feed(encode_frame(start_seq, "hello", {"firmware_version": "0.1", "protocol_version": "0.1"}))[0]
        self.assertEqual(ctrl.handle_frame(f_hello, now_mono=10.0), ("accepted", "hello_ok"))
        self.assertTrue(ctrl.reauthorize(now_mono=10.0))

        # 0xFFFFFFFF 正常推进
        f_max = parser.feed(encode_frame(SEQ_MODULO - 1, "cmd_vel", {"linear_mps": 0.3, "angular_rps": 0.0}))[0]
        self.assertEqual(ctrl.handle_frame(f_max, now_mono=10.1), ("accepted", "cmd_vel_applied"))
        self.assertEqual(ctrl.executed_cmd_count, 1)

        # 重复帧（同 seq）被去重，不重复计数
        self.assertEqual(ctrl.handle_frame(f_max, now_mono=10.15), ("accepted", "duplicate_ignored"))
        self.assertEqual(ctrl.executed_cmd_count, 1)
        self.assertEqual(ctrl.duplicate_count, 1)

        # 回绕至 0 与 1 均被识别为更新序号
        f_zero = parser.feed(encode_frame(0, "cmd_vel", {"linear_mps": 0.4, "angular_rps": 0.0}))[0]
        self.assertEqual(ctrl.handle_frame(f_zero, now_mono=10.2), ("accepted", "cmd_vel_applied"))
        self.assertAlmostEqual(ctrl.linear_mps, 0.4)

        f_one = parser.feed(encode_frame(1, "cmd_vel", {"linear_mps": 0.5, "angular_rps": 0.0}))[0]
        self.assertEqual(ctrl.handle_frame(f_one, now_mono=10.3), ("accepted", "cmd_vel_applied"))
        self.assertAlmostEqual(ctrl.linear_mps, 0.5)

        # 乱序旧帧（回绕前的 0xFFFFFFFF 与 0）必须拒绝
        self.assertEqual(ctrl.handle_frame(f_max, now_mono=10.35), ("rejected", "out_of_order"))
        self.assertEqual(ctrl.handle_frame(f_zero, now_mono=10.36), ("rejected", "out_of_order"))
        self.assertEqual(ctrl.out_of_order_count, 2)

        # 断线重连：强制禁能归零；重新 hello 后仍保持零速且不恢复断线前 0.5 m/s
        ctrl.on_disconnect()
        parser.reset()
        self.assertFalse(ctrl.enabled)
        self.assertEqual(ctrl.linear_mps, 0.0)
        f_old = parser.feed(encode_frame(2, "cmd_vel", {"linear_mps": 0.3, "angular_rps": 0.0}))[0]
        self.assertEqual(ctrl.handle_frame(f_old, now_mono=11.0), ("rejected", "handshake_required"))

        f_rehello = parser.feed(encode_frame(100, "hello", {"firmware_version": "0.1", "protocol_version": "0.1"}))[0]
        self.assertEqual(ctrl.handle_frame(f_rehello, now_mono=11.1), ("accepted", "hello_ok"))
        self.assertFalse(ctrl.enabled)
        self.assertEqual(ctrl.linear_mps, 0.0)

    def test_sil005_watchdog_driver_fault_and_estop_no_auto_resume(self):
        """SIL-005：心跳中断、驱动故障、急停输入触发禁能，解除后绝不自动恢复旧速度。"""
        parser = BoundedLineParser()
        ctrl = McuSafetyController(watchdog_timeout_s=0.5)

        f_hello = parser.feed(encode_frame(1, "hello", {"firmware_version": "0.1", "protocol_version": "0.1"}))[0]
        ctrl.handle_frame(f_hello, now_mono=20.0)
        self.assertTrue(ctrl.reauthorize(now_mono=20.0))

        # 1) 正常运行后，心跳超时 > 500ms -> 立即禁能归零
        f_run1 = parser.feed(encode_frame(2, "cmd_vel", {"linear_mps": 0.4, "angular_rps": 0.2}))[0]
        self.assertEqual(ctrl.handle_frame(f_run1, now_mono=20.1), ("accepted", "cmd_vel_applied"))
        self.assertAlmostEqual(ctrl.linear_mps, 0.4)
        ctrl.tick(now_mono=20.55)  # 450ms 未超时
        self.assertTrue(ctrl.enabled)
        ctrl.tick(now_mono=20.65)  # 550ms 超时
        self.assertFalse(ctrl.enabled)
        self.assertEqual(ctrl.state, "fault")
        self.assertEqual(ctrl.fault_code, "watchdog_timeout")
        self.assertEqual(ctrl.linear_mps, 0.0)
        self.assertEqual(ctrl.angular_rps, 0.0)
        # 仅收到新心跳不能自动恢复速度或使能
        f_hb = parser.feed(encode_frame(3, "heartbeat", {}))[0]
        ctrl.handle_frame(f_hb, now_mono=20.7)
        self.assertFalse(ctrl.enabled)
        self.assertEqual(ctrl.linear_mps, 0.0)

        # 显式重新授权后恢复就绪（速度仍为 0）
        self.assertTrue(ctrl.reauthorize(now_mono=20.8))
        self.assertEqual(ctrl.linear_mps, 0.0)

        # 2) 驱动器故障触发 -> 立即禁能归零；故障消失前拒绝授权，消失后须显式授权
        f_run2 = parser.feed(encode_frame(4, "cmd_vel", {"linear_mps": 0.5, "angular_rps": 0.0}))[0]
        ctrl.handle_frame(f_run2, now_mono=20.9)
        ctrl.on_driver_fault("OVERCURRENT_LEFT")
        self.assertFalse(ctrl.enabled)
        self.assertEqual(ctrl.state, "fault")
        self.assertEqual(ctrl.linear_mps, 0.0)
        self.assertFalse(ctrl.reauthorize(now_mono=21.0))
        ctrl.on_driver_fault(None)
        self.assertFalse(ctrl.enabled)  # 不自动恢复
        self.assertEqual(ctrl.linear_mps, 0.0)
        self.assertTrue(ctrl.reauthorize(now_mono=21.1))

        # 3) 独立急停触发 -> 锁存 estop 归零；松开急停后绝不自动恢复旧速度
        f_run3 = parser.feed(encode_frame(5, "cmd_vel", {"linear_mps": 0.6, "angular_rps": -0.3}))[0]
        ctrl.handle_frame(f_run3, now_mono=21.2)
        self.assertAlmostEqual(ctrl.linear_mps, 0.6)
        ctrl.on_estop(True)
        self.assertFalse(ctrl.enabled)
        self.assertEqual(ctrl.state, "estop")
        self.assertEqual(ctrl.linear_mps, 0.0)
        self.assertEqual(ctrl.angular_rps, 0.0)
        self.assertFalse(ctrl.reauthorize(now_mono=21.3))
        ctrl.on_estop(False)
        self.assertFalse(ctrl.enabled)  # 松开急停仍保持禁能
        self.assertEqual(ctrl.linear_mps, 0.0)
        # 必须显式重新授权后才能接受新速度
        self.assertTrue(ctrl.reauthorize(now_mono=21.4))
        self.assertEqual(ctrl.linear_mps, 0.0)
        f_run4 = parser.feed(encode_frame(6, "cmd_vel", {"linear_mps": 0.2, "angular_rps": 0.0}))[0]
        self.assertEqual(ctrl.handle_frame(f_run4, now_mono=21.5), ("accepted", "cmd_vel_applied"))
        self.assertAlmostEqual(ctrl.linear_mps, 0.2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
