#!/usr/bin/env python3
"""L1 标靶校验、近距遮挡检测与 URDF base_link -> laser_link 单元测试。"""

import math
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "08_verification"))

from check_lidar_calibration import (
    analyze_planar_target,
    detect_near_echoes,
    verify_urdf_laser_tf,
)


def _synth_planar_scan(
    plane_angle_deg: float,
    plane_dist_m: float = 0.50,
    plane_half_width_m: float = 0.25,
    bins: int = 600,
    near_echo: tuple = None,
) -> dict:
    """合成单圈扫描：指定法向角与距离的竖直平板 + 可选近距遮挡回波。"""
    inc = math.tau / bins
    a0 = -math.pi + inc / 2.0
    phi = math.radians(plane_angle_deg)
    ranges = [3.5] * bins
    for i in range(bins):
        theta = a0 + i * inc
        delta = (theta - phi + math.pi) % math.tau - math.pi
        if abs(delta) < math.radians(40.0):
            cos_d = math.cos(delta)
            if cos_d > 0.1:
                r = plane_dist_m / cos_d
                lateral = abs(r * math.sin(delta))
                if lateral <= plane_half_width_m:
                    ranges[i] = r
        if near_echo is not None:
            ne_ang, ne_dist = near_echo
            ne_delta = (math.degrees(theta) - ne_ang + 180.0) % 360.0 - 180.0
            if abs(ne_delta) <= 2.0:
                ranges[i] = ne_dist
    return {
        "angle_min": a0,
        "angle_increment": inc,
        "ranges": ranges,
    }


class TestL1Calibration(unittest.TestCase):
    """L1 阶段离线验证测试集。"""

    def test_detect_near_echo_minus153_114mm(self):
        """准确检出交接基线记录的 -153° / 114 mm 近距回波，不静默屏蔽。"""
        scans = [_synth_planar_scan(0.0, 0.50, near_echo=(-153.0, 0.114)) for _ in range(10)]
        res = detect_near_echoes(scans, threshold_m=0.20)
        self.assertTrue(res["detected"])
        self.assertEqual(res["frames_with_near"], 10)
        self.assertAlmostEqual(res["median_distance_mm"], 114.0, delta=1.0)
        self.assertAlmostEqual(res["center_angle_deg"], -153.0, delta=1.5)

    def test_front_left_right_targets_pass(self):
        """前（0°）、左（+90°）、右（-90°）0.50 m 平板标靶全部在公差内通过。"""
        for ang in (0.0, 90.0, -90.0):
            scans = [_synth_planar_scan(ang, 0.502) for _ in range(15)]
            res = analyze_planar_target(scans, expected_angle_deg=ang, expected_dist_m=0.50)
            self.assertTrue(res["ok"], f"angle={ang} failed: {res}")
            self.assertLess(abs(res["dist_error_mm"]), 5.0)
            self.assertLess(abs(res["angle_offset_deg"]), 0.5)

    def test_yaw_offset_and_mirror_sign_negative_cases(self):
        """负例：+4° 零位偏置或左右镜像反转必须准确判定失败。"""
        # 1) 零位偏置 +4.0° 超过 2.0° 公差
        shifted_scans = [_synth_planar_scan(4.0, 0.50) for _ in range(10)]
        res_shift = analyze_planar_target(shifted_scans, expected_angle_deg=0.0, expected_dist_m=0.50)
        self.assertFalse(res_shift["ok"])
        self.assertAlmostEqual(res_shift["angle_offset_deg"], 4.0, delta=0.5)

        # 2) 左右符号反转（期望左 +90°，实际出现在右 -90°）
        mirrored_scans = [_synth_planar_scan(-90.0, 0.50) for _ in range(10)]
        res_mirror = analyze_planar_target(mirrored_scans, expected_angle_deg=90.0, expected_dist_m=0.50)
        self.assertFalse(res_mirror["ok"])
        self.assertEqual(res_mirror["reason"], "mirror_sign_reversed")

    def test_urdf_base_to_laser_joint_valid(self):
        """验证 inspection_robot.urdf 存在合法的 base_link -> laser_link 固定关节。"""
        urdf = REPO_ROOT / "04_robot_ws" / "src" / "bot_description" / "urdf" / "inspection_robot.urdf"
        res = verify_urdf_laser_tf(urdf)
        self.assertTrue(res["ok"], f"URDF check failed: {res}")
        self.assertEqual(res["joint_type"], "fixed")
        self.assertEqual(len(res["xyz"]), 3)
        self.assertEqual(len(res["rpy"]), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
