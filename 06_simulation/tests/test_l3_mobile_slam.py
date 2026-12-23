#!/usr/bin/env python3
"""L3 移动 SLAM 配置合规性、地图重影检测与闭环误差单元测试。"""

import math
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "08_verification"))

from check_mobile_slam import (
    evaluate_loop_closure,
    evaluate_saved_map,
    validate_mobile_slam_config,
)


def _write_test_map(directory: Path, width: int, height: int, pixels: list) -> Path:
    pgm_path = directory / "test_map.pgm"
    yaml_path = directory / "test_map.yaml"
    header = f"P5\n{width} {height}\n255\n".encode("ascii")
    pgm_path.write_bytes(header + bytes(pixels))
    yaml_path.write_text(
        "image: test_map.pgm\nresolution: 0.05\norigin: [-2.0, -2.0, 0.0]\n"
        "negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n",
        encoding="utf-8",
    )
    return yaml_path


class TestL3MobileSlam(unittest.TestCase):
    """L3 移动建图离线验收测试集。"""

    def test_mapping_yaml_and_launch_compliance(self):
        """验证 bot_nav/config/mapping.yaml 与 mapping.launch.py 满足移动建图要求。"""
        cfg = REPO_ROOT / "04_robot_ws" / "src" / "bot_nav" / "config" / "mapping.yaml"
        res = validate_mobile_slam_config(cfg)
        self.assertTrue(res["ok"], f"mapping.yaml check failed: {res}")

        launch_text = (REPO_ROOT / "04_robot_ws" / "src" / "bot_nav" / "launch" / "mapping.launch.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('default_value="false"', launch_text)
        self.assertIn('"use_sim_time"', launch_text)
        self.assertIn("if bench:", launch_text)

    def test_clean_map_and_good_loop_closure_pass(self):
        """清晰单层墙体地图 + 往返误差 0.04m / 1.2° 闭环通过验收。"""
        w, h = 60, 60
        pixels = [205] * (w * h)  # 未知
        for y in range(10, 50):
            for x in range(10, 50):
                pixels[y * w + x] = 254  # 空闲
        # 清晰单层矩形外墙
        for x in range(10, 50):
            pixels[10 * w + x] = 0
            pixels[49 * w + x] = 0
        for y in range(10, 50):
            pixels[y * w + 10] = 0
            pixels[y * w + 49] = 0

        with tempfile.TemporaryDirectory() as tmp:
            yaml_path = _write_test_map(Path(tmp), w, h, pixels)
            m_res = evaluate_saved_map(yaml_path)
            self.assertTrue(m_res["ok"], f"clean map failed: {m_res}")
            self.assertLess(m_res["ghost_ratio"], 0.05)

        lc_res = evaluate_loop_closure((0.0, 0.0, 0.0), (0.03, -0.025, math.radians(1.2)))
        self.assertTrue(lc_res["ok"], f"good loop closure failed: {lc_res}")

    def test_ghosting_map_and_large_drift_rejected(self):
        """负例：双影重影墙体地图与 0.45m 闭环漂移必须判定不通过。"""
        w, h = 60, 60
        pixels = [254] * (w * h)
        # 构造严重“占-空-占”双影墙体
        for y in range(10, 50):
            pixels[y * w + 10] = 0
            pixels[y * w + 12] = 0
            pixels[y * w + 46] = 0
            pixels[y * w + 48] = 0

        with tempfile.TemporaryDirectory() as tmp:
            yaml_path = _write_test_map(Path(tmp), w, h, pixels)
            m_res = evaluate_saved_map(yaml_path, max_ghost_ratio=0.25)
            self.assertFalse(m_res["ok"])
            self.assertGreater(m_res["ghost_ratio"], 0.4)

        lc_bad = evaluate_loop_closure((0.0, 0.0, 0.0), (0.45, 0.10, math.radians(8.5)))
        self.assertFalse(lc_bad["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
