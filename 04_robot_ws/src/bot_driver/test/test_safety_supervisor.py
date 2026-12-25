"""P0-1 运行期激光近障与链路健康安全监督器回归测试。"""

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot_driver.safety_supervisor import SafetySupervisor


def _make_scan(front_dist: float, side_dist: float = 3.0, bins: int = 360):
    """构造 [-pi, pi) 均匀扫描，前向 ±20° 放置 front_dist 障碍。"""
    angle_min = -math.pi
    inc = math.tau / bins
    ranges = []
    for i in range(bins):
        ang = angle_min + i * inc
        if abs(ang) <= math.radians(20.0):
            ranges.append(front_dist)
        else:
            ranges.append(side_dist)
    return ranges, angle_min, inc


class TestSafetySupervisor(unittest.TestCase):
    """验证停障/减速分级、允许后退脱困、断流/失联锁存及防自动恢复。"""

    def _ready_sup(self, now: float = 10.0) -> SafetySupervisor:
        sup = SafetySupervisor(stop_dist_m=0.35, slowdown_dist_m=0.70, min_slowdown_ratio=0.30)
        sup.update_mcu_connected(True, now)
        sup.update_mcu_status({"state": "idle", "fault_code": "none"}, now)
        return sup

    def test_clear_slowdown_and_stop_zones(self):
        sup = self._ready_sup(10.0)
        # 1) 空旷区：透传
        r, amin, inc = _make_scan(1.50)
        sup.update_scan(r, amin, inc, 0.05, 10.0, 10.0)
        d1 = sup.evaluate(0.40, 0.20, 10.1)
        self.assertEqual(d1.zone, "clear")
        self.assertAlmostEqual(d1.linear_x, 0.40, places=4)
        self.assertFalse(d1.trigger_mcu_stop)

        # 2) 减速区中点 0.525 m：缩放系数 = 0.30 + 0.70 * 0.5 = 0.65
        r, amin, inc = _make_scan(0.525)
        sup.update_scan(r, amin, inc, 0.05, 10.0, 10.2)
        d2 = sup.evaluate(0.40, 0.20, 10.25)
        self.assertEqual(d2.zone, "slowdown")
        self.assertAlmostEqual(d2.linear_x, 0.26, places=3)

        # 3) 停障区 0.25 m：前进被阻断为 0，后退与转向允许脱困
        r, amin, inc = _make_scan(0.25)
        sup.update_scan(r, amin, inc, 0.05, 10.0, 10.3)
        d3 = sup.evaluate(0.30, 0.40, 10.35)
        self.assertEqual(d3.zone, "stop_obstacle")
        self.assertEqual(d3.linear_x, 0.0)
        self.assertAlmostEqual(d3.angular_z, 0.40, places=4)

        d_back = sup.evaluate(-0.15, 0.0, 10.36)
        self.assertAlmostEqual(d_back.linear_x, -0.15, places=4)

    def test_scan_timeout_and_mcu_disconnect_latch(self):
        sup = self._ready_sup(10.0)
        r, amin, inc = _make_scan(2.0)
        sup.update_scan(r, amin, inc, 0.05, 10.0, 10.0)

        # 激光断流超过 0.60s -> 锁存并首次触发 /mcu/stop
        d_to = sup.evaluate(0.30, 0.0, 10.75)
        self.assertTrue(d_to.latched)
        self.assertTrue(d_to.trigger_mcu_stop)
        self.assertEqual(d_to.linear_x, 0.0)
        self.assertEqual(d_to.reason, "scan_timeout")

        # 即使雷达重新恢复，未显式 clear_latch 前绝不自动恢复运动，且不重复刷 stop
        sup.update_scan(r, amin, inc, 0.05, 10.0, 10.80)
        sup.update_mcu_connected(True, 10.80)
        d_still = sup.evaluate(0.30, 0.0, 10.85)
        self.assertTrue(d_still.latched)
        self.assertFalse(d_still.trigger_mcu_stop)
        self.assertEqual(d_still.linear_x, 0.0)

        # 显式解除锁存后恢复正常
        sup.clear_latch()
        d_ok = sup.evaluate(0.30, 0.0, 10.90)
        self.assertFalse(d_ok.latched)
        self.assertAlmostEqual(d_ok.linear_x, 0.30, places=4)

    def test_mcu_fault_triggers_latch(self):
        sup = self._ready_sup(10.0)
        r, amin, inc = _make_scan(2.0)
        sup.update_scan(r, amin, inc, 0.05, 10.0, 10.0)
        sup.update_mcu_status({"state": "fault", "fault_code": "driver_alarm"}, 10.1)
        d = sup.evaluate(0.2, 0.0, 10.15)
        self.assertTrue(d.latched)
        self.assertTrue(d.trigger_mcu_stop)
        self.assertEqual(d.linear_x, 0.0)


    def test_startup_arming_prevents_premature_stop_latch(self):
        sup = SafetySupervisor(stop_dist_m=0.35, slowdown_dist_m=0.70, min_slowdown_ratio=0.30)
        # 启动初期尚未连接 MCU 与雷达：恒输出零速、不触发 /mcu/stop、不锁存
        sup.update_mcu_connected(False, 1.0)
        d0 = sup.evaluate(0.4, 0.2, 1.05)
        self.assertEqual(d0.zone, "arming")
        self.assertFalse(d0.latched)
        self.assertFalse(d0.trigger_mcu_stop)
        self.assertEqual(d0.linear_x, 0.0)
        self.assertEqual(d0.angular_z, 0.0)

        # 首次同时收到 /scan 与 /mcu/connected=true 后进入armed 运行态
        r, amin, inc = _make_scan(2.0)
        sup.update_scan(r, amin, inc, 0.05, 10.0, 1.2)
        sup.update_mcu_connected(True, 1.2)
        d1 = sup.evaluate(0.4, 0.0, 1.25)
        self.assertEqual(d1.zone, "clear")
        self.assertAlmostEqual(d1.linear_x, 0.4, places=4)

        # 进入运行态后再掉线必须立刻锁存并触发 /mcu/stop
        sup.update_mcu_connected(False, 1.3)
        d2 = sup.evaluate(0.4, 0.0, 1.35)
        self.assertTrue(d2.latched)
        self.assertTrue(d2.trigger_mcu_stop)
        self.assertEqual(d2.reason, "mcu_disconnected")


if __name__ == "__main__":
    unittest.main(verbosity=2)
