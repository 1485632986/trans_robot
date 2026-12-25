#!/usr/bin/env python3
"""ROS 2 全链路安全集成测试（PTY 虚拟 ESP32 + CmdVelMux + SafetySupervisor + McuBridge）。

验证 5 步真实 ROS 2 话题闭环：
1. 正常 /scan(2.0m) + /cmd_vel_nav(0.4m/s) -> 虚拟 ESP32 收到正向 cmd_vel；
2. 叠加 /cmd_vel_teleop(0.2m/s, 0.3rad/s) -> teleop 优先级覆盖 nav；
3. 发布前向近障 /scan(0.25m <= 0.35m) -> SafetySupervisor 阻断前进（linear_x <= 0）；
4. 停止发布 /scan > 0.65s -> 触发 scan_timeout 锁存、发布 /mcu/stop、虚拟 ESP32 收到 stop 且目标归零；
5. 恢复 /scan 与 /cmd_vel_nav -> 锁存期间绝不恢复运动；显式发布 /safety/reset + /mcu/resume 后重新就绪。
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

try:
    import rclpy
    from geometry_msgs.msg import Twist
    from rclpy.executors import MultiThreadedExecutor
    from rclpy.node import Node
    from rclpy.parameter import Parameter
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import String
    HAS_ROS = True
except ImportError:
    HAS_ROS = False

if HAS_ROS:
    import types
    from bot_driver.cmd_vel_mux_node import CmdVelMuxNode
    from bot_driver.safety_supervisor_node import SafetySupervisorNode
    from bot_driver.serial_protocol import BoundedLineParser, encode_frame


class _PtySerialShim:
    """在缺少 pyserial 的离线容器内，将 POSIX PTY 适配为 serial.Serial 最小接口。"""

    def __init__(self, port=None, baudrate=115200, timeout=0, write_timeout=0.5, exclusive=None):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.write_timeout = write_timeout
        self.exclusive = exclusive
        self.dtr = False
        self.rts = False
        self._fd = None

    def open(self):
        self._fd = os.open(self.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attrs = termios.tcgetattr(self._fd)
        attrs[0] = attrs[1] = attrs[3] = 0
        termios.tcsetattr(self._fd, termios.TCSANOW, attrs)

    def reset_input_buffer(self) -> None:
        return None

    @property
    def in_waiting(self) -> int:
        if self._fd is None:
            return 0
        r, _, _ = select.select([self._fd], [], [], 0.0)
        return 4096 if r else 0

    def read(self, size: int = 1) -> bytes:
        if self._fd is None or size <= 0:
            return b""
        r, _, _ = select.select([self._fd], [], [], 0.0)
        if not r:
            return b""
        try:
            return os.read(self._fd, size)
        except BlockingIOError:
            return b""

    def write(self, data: bytes) -> int:
        if self._fd is None:
            return 0
        return os.write(self._fd, data)

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None


class _SafetyChainFakeMcu:
    """在后台线程模拟 ESP32-S3 0.1.1-bench，并记录收到的 cmd_vel 与 stop 次数。"""

    def __init__(self, slave_fd: int) -> None:
        self.fd = slave_fd
        self.stop_ev = threading.Event()
        self.parser = BoundedLineParser()
        self.tx_seq = 0
        self.state = "disabled"
        self.handshake_ok = False
        self.heartbeat_ok = False
        self.lock = threading.Lock()
        self.last_cmd_v = 0.0
        self.last_cmd_w = 0.0
        self.cmd_count = 0
        self.stop_count = 0
        self.left_target = 0.0
        self.right_target = 0.0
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
                "uptime_ms": 2000,
                "tx_dropped": 0,
                "invalid": 0,
                "duplicate": 0,
                "stale": 0,
                "oversize": 0,
            },
        )

    def _run(self) -> None:
        last_status = 0.0
        while not self.stop_ev.is_set():
            now = time.monotonic()
            if now - last_status >= 0.05:
                try:
                    self._send_status()
                except OSError:
                    break
                last_status = now
            r, _, _ = select.select([self.fd], [], [], 0.01)
            if not r:
                continue
            try:
                chunk = os.read(self.fd, 4096)
            except OSError:
                break
            for frame in self.parser.feed(chunk):
                t = frame.msg_type
                if t == "hello":
                    self.handshake_ok = True
                    self.heartbeat_ok = False
                    self.state = "disabled"
                    self.left_target = self.right_target = 0.0
                    self._send("ack", {"ack_seq": frame.seq, "result": "accepted", "reason": "hello_ok"})
                elif t == "stop":
                    with self.lock:
                        self.stop_count += 1
                        self.last_cmd_v = 0.0
                        self.last_cmd_w = 0.0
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
                        with self.lock:
                            self.last_cmd_v = v
                            self.last_cmd_w = w
                            self.cmd_count += 1
                        self.left_target = (v - w * 0.35 / 2.0) * 60.0 / (math.tau * 0.065)
                        self.right_target = (v + w * 0.35 / 2.0) * 60.0 / (math.tau * 0.065)
                        self.state = "preview"
                        self._send("ack", {"ack_seq": frame.seq, "result": "accepted", "reason": "preview_only"})


@unittest.skipUnless(HAS_ROS, "ROS 2 rclpy 未安装，跳过节点级安全链路集成测试")
class TestSafetyChainRos(unittest.TestCase):
    """5 步 ROS 2 安全闭环集成测试。"""

    def _open_raw_pty(self):
        m_fd, s_fd = pty.openpty()
        slave_name = os.ttyname(s_fd)
        for fd in (m_fd, s_fd):
            attrs = termios.tcgetattr(fd)
            attrs[0] = attrs[1] = attrs[3] = 0
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
        return m_fd, s_fd, slave_name

    def _make_scan(self, range_m: float) -> "LaserScan":
        msg = LaserScan()
        msg.angle_min = -math.pi
        msg.angle_max = math.pi
        msg.angle_increment = math.pi / 36.0  # 72 格
        msg.range_min = 0.05
        msg.range_max = 10.0
        msg.ranges = [float(range_m)] * 72
        return msg

    def _make_twist(self, v: float, w: float) -> "Twist":
        t = Twist()
        t.linear.x = float(v)
        t.angular.z = float(w)
        return t

    def test_five_step_safety_chain_over_pty(self):
        orig_serial = sys.modules.get("serial")
        injected_shim = False
        if orig_serial is None:
            try:
                import serial  # noqa: F401
            except ImportError:
                shim_mod = types.ModuleType("serial")
                shim_mod.Serial = _PtySerialShim
                shim_mod.SerialException = OSError
                sys.modules["serial"] = shim_mod
                injected_shim = True

        from bot_driver.mcu_bridge_node import McuBridgeNode

        m_fd, s_fd, master_is_mcu_side = self._open_raw_pty()
        slave_path = master_is_mcu_side
        fake = _SafetyChainFakeMcu(m_fd)
        fake.start()

        rclpy.init()
        mux_node = CmdVelMuxNode()
        sup_node = SafetySupervisorNode()
        mcu_node = McuBridgeNode()
        # 覆写参数以使用 PTY 虚拟串口并开启 forward_cmd_vel
        mcu_node.set_parameters([Parameter("use_sim_time", Parameter.Type.BOOL, False)])

        class _HarnessNode(Node):
            def __init__(self):
                super().__init__("safety_chain_harness")
                self.pub_scan = self.create_publisher(LaserScan, "/scan", qos_profile_sensor_data)
                self.pub_nav = self.create_publisher(Twist, "/cmd_vel_nav", 10)
                self.pub_teleop = self.create_publisher(Twist, "/cmd_vel_teleop", 10)
                self.pub_reset = self.create_publisher(String, "/safety/reset", 10)
                self.pub_resume = self.create_publisher(String, "/mcu/resume", 10)
                self.latest_cmd = None
                self.latest_safety = None
                self.latest_src = ""
                self.create_subscription(Twist, "/cmd_vel", lambda m: setattr(self, "latest_cmd", m), 10)
                self.create_subscription(String, "/safety/status", lambda m: setattr(self, "latest_safety", json.loads(m.data)), 10)
                self.create_subscription(String, "/cmd_vel_mux/active_source", lambda m: setattr(self, "latest_src", m.data), 10)

        harness = _HarnessNode()

        # McuBridgeNode 通过 declare_parameter 读取 port / forward_cmd_vel
        def _start_mcu_with_params():
            orig_declare = mcu_node.declare_parameter

            def _wrapped_declare(name, value, *args, **kwargs):
                overrides = {
                    "port": slave_path,
                    "baudrate": 115200,
                    "heartbeat_hz": 10.0,
                    "require_bench_mode": True,
                    "forward_cmd_vel": True,
                    "status_timeout_s": 1.0,
                }
                return orig_declare(name, overrides.get(name, value), *args, **kwargs)

            mcu_node.declare_parameter = _wrapped_declare
            mcu_node.start()

        _start_mcu_with_params()

        executor = MultiThreadedExecutor(num_threads=4)
        for n in (mux_node, sup_node, mcu_node, harness):
            executor.add_node(n)
        spin_thread = threading.Thread(target=executor.spin, daemon=True)
        spin_thread.start()

        try:
            # 等待 MCU 完成握手并进入 session_active
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline and not (mcu_node.client and mcu_node.client.session_active):
                harness.pub_scan.publish(self._make_scan(2.0))
                time.sleep(0.05)
            self.assertTrue(mcu_node.client.session_active, "MCU 虚拟串口未能完成握手")

            # Step 1: 正常 /scan(2.0m) + /cmd_vel_nav(0.4 m/s) -> 虚拟 ESP32 收到正向 cmd_vel
            for _ in range(16):
                harness.pub_scan.publish(self._make_scan(2.0))
                harness.pub_nav.publish(self._make_twist(0.4, 0.0))
                time.sleep(0.06)
            with fake.lock:
                step1_v = fake.last_cmd_v
                step1_cmds = fake.cmd_count
            self.assertGreater(step1_cmds, 0, "Step 1: 虚拟 ESP32 未收到任何 cmd_vel")
            self.assertGreater(step1_v, 0.15, f"Step 1: 期望正向速度 >0.15，实际 {step1_v}")
            print(f"[PASS] Step 1 nav forward: fake_mcu_v={step1_v:.3f} cmds={step1_cmds}")

            # Step 2: 叠加 /cmd_vel_teleop(0.2, 0.3) -> teleop 覆盖 nav
            for _ in range(12):
                harness.pub_scan.publish(self._make_scan(2.0))
                harness.pub_nav.publish(self._make_twist(0.4, 0.0))
                harness.pub_teleop.publish(self._make_twist(0.2, 0.3))
                time.sleep(0.06)
            self.assertEqual(harness.latest_src, "teleop", f"Step 2: active_source 应为 teleop，实际 {harness.latest_src}")
            with fake.lock:
                step2_w = fake.last_cmd_w
            self.assertGreater(step2_w, 0.1, f"Step 2: 期望 teleop 角速度 >0.1，实际 {step2_w}")
            print(f"[PASS] Step 2 teleop priority: source={harness.latest_src} w={step2_w:.3f}")

            # Step 3: 近障 /scan(0.25m <= 0.35m) -> SafetySupervisor 阻断前进
            for _ in range(10):
                harness.pub_scan.publish(self._make_scan(0.25))
                harness.pub_nav.publish(self._make_twist(0.4, 0.0))
                time.sleep(0.06)
            self.assertIsNotNone(harness.latest_safety)
            self.assertEqual(harness.latest_safety["zone"], "stop_obstacle")
            self.assertLessEqual(harness.latest_cmd.linear.x, 0.0, "Step 3: 近障时严禁前进")
            print(f"[PASS] Step 3 obstacle block: zone={harness.latest_safety['zone']} v={harness.latest_cmd.linear.x}")

            # Step 4: 停止发布 /scan > 0.65s -> scan_timeout 锁存 + /mcu/stop -> 虚拟 ESP32 收到 stop
            stops_before = fake.stop_count
            time.sleep(0.85)
            self.assertTrue(harness.latest_safety["latched"], "Step 4: scan_timeout 必须锁存")
            self.assertEqual(harness.latest_safety["reason"], "scan_timeout")
            self.assertTrue(mcu_node.client.stopped_latched, "Step 4: McuBridgeNode 必须进入 stopped_latched")
            with fake.lock:
                stops_after = fake.stop_count
            self.assertGreater(stops_after, stops_before, "Step 4: 虚拟 ESP32 未收到 stop 帧")
            print(f"[PASS] Step 4 scan_timeout latch: reason={harness.latest_safety['reason']} stops={stops_after - stops_before}")

            # Step 5: 恢复 /scan 与 /cmd_vel_nav -> 锁存期间绝不恢复运动；显式 reset+resume 才就绪
            for _ in range(8):
                harness.pub_scan.publish(self._make_scan(2.0))
                harness.pub_nav.publish(self._make_twist(0.4, 0.0))
                time.sleep(0.06)
            self.assertTrue(harness.latest_safety["latched"], "Step 5a: 恢复 scan 不得自动解锁")
            self.assertEqual(harness.latest_cmd.linear.x, 0.0, "Step 5a: 锁存期间速度必须为 0")

            rst = String()
            rst.data = "operator_reset"
            harness.pub_reset.publish(rst)
            res = String()
            res.data = "operator_resume"
            harness.pub_resume.publish(res)
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                harness.pub_scan.publish(self._make_scan(2.0))
                if not harness.latest_safety["latched"] and mcu_node.client.session_active and not mcu_node.client.stopped_latched:
                    break
                time.sleep(0.05)
            self.assertFalse(harness.latest_safety["latched"], "Step 5b: /safety/reset 后应解锁")
            self.assertFalse(mcu_node.client.stopped_latched, "Step 5b: /mcu/resume 后应解除锁存")
            self.assertTrue(mcu_node.client.session_active, "Step 5b: 应重新握手就绪")
            print("[PASS] Step 5 latch-hold & explicit reset/resume verified")
        finally:
            fake.stop()
            executor.shutdown()
            spin_thread.join(timeout=2.0)
            for n in (harness, mcu_node, sup_node, mux_node):
                try:
                    n.destroy_node()
                except Exception:
                    pass
            rclpy.try_shutdown()
            for fd in (m_fd, s_fd):
                try:
                    os.close(fd)
                except OSError:
                    pass
            if injected_shim:
                sys.modules.pop("serial", None)
                sys.modules.pop("bot_driver.mcu_bridge_node", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
