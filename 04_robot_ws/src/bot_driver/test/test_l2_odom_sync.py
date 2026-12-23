#!/usr/bin/env python3
"""L2 差速里程计积分、连续性与负 time_increment 扫描窗口同步单元测试。"""

import math
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_driver"))
sys.path.insert(0, str(REPO_ROOT / "08_verification"))

from bot_driver.odometry import DiffDriveOdometry, OdomSample, check_scan_time_window
from check_odom_and_sync import check_odom_continuity, check_scans_against_odom


class TestL2OdomSync(unittest.TestCase):
    """L2 阶段离线验收测试集。"""

    def test_straight_and_in_place_rotation_integration(self):
        """差速直行 2.0 m 与原地旋转 90° 里程计积分精度验证。"""
        odom = DiffDriveOdometry(wheel_radius=0.065, wheel_separation=0.35)
        t0 = 1_000_000_000_000
        samples = [odom.update_wheel_velocities(0.5, 0.5, t0)]
        # 0.5 m/s 直行 4.0 s -> 预期 x = 2.0 m, y = 0.0 m, yaw = 0.0
        for step in range(1, 81):
            samples.append(odom.update_wheel_velocities(0.5, 0.5, t0 + step * 50_000_000))
        self.assertAlmostEqual(odom.x, 2.0, places=3)
        self.assertAlmostEqual(odom.y, 0.0, places=4)
        self.assertAlmostEqual(odom.yaw, 0.0, places=4)

        # 原地左转 90°（vyaw = pi/2 rad/s，持续 1.0 s -> v_right = -v_left = (pi/2)*0.35/2）
        v_rot = (math.pi / 2.0) * 0.35 / 2.0
        base_t = samples[-1].stamp_ns
        for step in range(1, 21):
            samples.append(odom.update_wheel_velocities(-v_rot, v_rot, base_t + step * 50_000_000))
        self.assertAlmostEqual(odom.x, 2.0, places=3)
        self.assertAlmostEqual(odom.yaw, math.pi / 2.0, places=3)

        cont = check_odom_continuity(samples, max_gap_s=0.1, max_step_m=0.1)
        self.assertTrue(cont["ok"], f"continuity check failed: {cont}")

    def test_non_monotonic_and_gap_rejected(self):
        """负例：时间戳回退或帧间断裂必须被连续性检查拦截。"""
        s1 = OdomSample(1_000_000_000, 0.0, 0.0, 0.0, 0.2, 0.0)
        s2 = OdomSample(1_050_000_000, 0.01, 0.0, 0.0, 0.2, 0.0)
        s3_back = OdomSample(1_040_000_000, 0.02, 0.0, 0.0, 0.2, 0.0)
        res_back = check_odom_continuity([s1, s2, s3_back])
        self.assertFalse(res_back["ok"])
        self.assertEqual(res_back["non_monotonic"], 1)

        s3_gap = OdomSample(1_350_000_000, 0.02, 0.0, 0.0, 0.2, 0.0)
        res_gap = check_odom_continuity([s1, s2, s3_gap], max_gap_s=0.1)
        self.assertFalse(res_gap["ok"])
        self.assertGreater(res_gap["max_gap_s"], 0.25)

    def test_negative_time_increment_scan_window_sync(self):
        """验证顺时针雷达负 time_increment（7Hz, 600 bins）扫描窗口与 TF 区间覆盖关系。"""
        odom = DiffDriveOdometry()
        t_base = 10_000_000_000
        # 20Hz 里程计覆盖 10.0s ~ 12.0s
        samples = [odom.update_wheel_velocities(0.3, 0.3, t_base + i * 50_000_000) for i in range(41)]

        # 模拟 lidar_node.make_message：period=1/7s, clockwise=True -> time_increment < 0
        period = 1.0 / 7.0
        bins = 600
        neg_inc = -period / bins

        # 1) 正常落在 [10.2s, 11.9s] 内的扫描，起止窗口全部被 TF 覆盖
        good_scans = [
            {"stamp_ns": t_base + int((0.25 + k * period) * 1e9), "bins": bins, "time_increment": neg_inc}
            for k in range(10)
        ]
        res_good = check_scans_against_odom(good_scans, samples)
        self.assertTrue(res_good["ok"], f"negative time_increment sync failed: {res_good}")
        self.assertEqual(res_good["negative_time_increment_scans"], 10)

        # 2) 边界负例：stamp 在 10.05s，因负 time_increment 回溯约 0.143s 至 9.907s < 10.0s，必须检出下溢
        res_under = check_scan_time_window(
            stamp_ns=t_base + 50_000_000,
            bins=bins,
            time_increment=neg_inc,
            tf_start_ns=samples[0].stamp_ns,
            tf_end_ns=samples[-1].stamp_ns,
        )
        self.assertFalse(res_under["ok"])
        self.assertTrue(res_under["negative_time_increment"])
        self.assertGreater(res_under["underflow_ms"], 80.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
