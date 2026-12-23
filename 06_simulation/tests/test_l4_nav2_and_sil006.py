#!/usr/bin/env python3
"""L4 定位/Nav2 参数校验与主仓 SIL-006（多点路线、避障重规划、不可达拒绝、返回起点）测试。"""

import ast
import math
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_nav"))

from bot_nav.route_planner import GridMap2D, GridRoutePlanner


def _build_datacenter_grid() -> GridMap2D:
    """构建与机房一致的 12x8 m（5 cm 分辨率、10 机柜、四面外墙）占用栅格图。"""
    # x: [-6, 6], y: [-4, 4] -> 240 x 160 格
    grid = GridMap2D(width=240, height=160, resolution=0.05, origin_x=-6.0, origin_y=-4.0)
    # 外墙（0.10 m 厚）
    grid.mark_rect_world(-6.0, -4.0, 6.0, -3.9, 100)
    grid.mark_rect_world(-6.0, 3.9, 6.0, 4.0, 100)
    grid.mark_rect_world(-6.0, -4.0, -5.9, 4.0, 100)
    grid.mark_rect_world(5.9, -4.0, 6.0, 4.0, 100)
    # 北排与南排各 5 台机柜（1.2 x 0.8 m，中心 y=±2.0，x=-4,-2,0,2,4）
    for rx in (-4.0, -2.0, 0.0, 2.0, 4.0):
        grid.mark_rect_world(rx - 0.6, 1.6, rx + 0.6, 2.4, 100)
        grid.mark_rect_world(rx - 0.6, -2.4, rx + 0.6, -1.6, 100)
    return grid


class TestL4Nav2AndSIL006(unittest.TestCase):
    """L4 定位与 Nav2 离线规划 + SIL-006 验收测试集。"""

    def test_nav2_params_align_with_urdf_footprint(self):
        """校验 nav2_params.yaml 轮廓尺寸与 inspection_robot.urdf（0.45 x 0.35 m）完全一致。"""
        urdf_path = REPO_ROOT / "04_robot_ws" / "src" / "bot_description" / "urdf" / "inspection_robot.urdf"
        root = ET.parse(str(urdf_path)).getroot()
        box = root.find("./link[@name='base_link']/collision/geometry/box")
        self.assertIsNotNone(box)
        length, width, _ = [float(v) for v in box.attrib["size"].split()]

        params_path = REPO_ROOT / "04_robot_ws" / "src" / "bot_nav" / "config" / "nav2_params.yaml"
        params = yaml.safe_load(params_path.read_text(encoding="utf-8"))
        for section in ("local_costmap", "global_costmap"):
            fp_str = params[section][section]["ros__parameters"]["footprint"]
            fp = ast.literal_eval(fp_str)
            xs = [p[0] for p in fp]
            ys = [p[1] for p in fp]
            self.assertAlmostEqual(max(xs) - min(xs), length, places=3)
            self.assertAlmostEqual(max(ys) - min(ys), width, places=3)

        self.assertEqual(params["amcl"]["ros__parameters"]["base_frame_id"], "base_link")
        self.assertEqual(params["amcl"]["ros__parameters"]["global_frame_id"], "map")
        self.assertLessEqual(params["controller_server"]["ros__parameters"]["FollowPath"]["max_vel_x"], 0.5)

    def test_sil006_patrol_route_obstacle_reroute_and_return_home(self):
        """SIL-006：多巡检点路线规划、走廊临时障碍物重规划绕障与返回起点。"""
        grid = _build_datacenter_grid()
        planner = GridRoutePlanner(grid, robot_length_m=0.45, robot_width_m=0.35, safety_margin_m=0.04)

        home = (0.0, 0.0)
        # 命名巡检站位（距柜前缘 1.6m 留有安全余量：y=±1.15m）
        patrol_pts = [(-4.0, 1.15), (0.0, 1.15), (4.0, 1.15), (4.0, -1.15), (-4.0, -1.15)]
        res = planner.plan_patrol_route(home, patrol_pts, return_home=True)
        self.assertTrue(res.reachable, f"patrol route failed: {res}")
        self.assertGreater(res.length_m, 20.0)
        # 校验返回起点误差 <= 1 栅格（0.05m）
        end_x, end_y = res.path_xy[-1]
        self.assertLessEqual(math.hypot(end_x - home[0], end_y - home[1]), 0.06)

        # 在主走廊中心放置临时障碍物（0.8 x 0.8 m，中心 (1.5, 0.0)），验证仍可绕障到达 (4.0, 0.0)
        grid.mark_rect_world(1.1, -0.4, 1.9, 0.4, 100)
        planner.rebuild_costmap()
        reroute = planner.plan_path((0.0, 0.0), (4.0, 0.0))
        self.assertTrue(reroute.reachable, f"obstacle reroute failed: {reroute}")
        # 验证规划路径确实绕开障碍物并保持全路径无碰撞
        self.assertTrue(any(abs(py) > 0.5 for _, py in reroute.path_xy))
        for px, py in reroute.path_xy:
            self.assertTrue(planner.is_pose_valid(px, py))

    def test_l4_unreachable_goals_and_relocalization_validation(self):
        """L4：不可达目标（机柜内/墙外/被完全封堵）精准拒绝，重定位位姿合法性校验。"""
        grid = _build_datacenter_grid()
        planner = GridRoutePlanner(grid, robot_length_m=0.45, robot_width_m=0.35, safety_margin_m=0.04)

        # 重定位位姿合法性：走廊自由点合法，机柜内/贴墙膨胀区非法
        self.assertTrue(planner.is_pose_valid(0.0, 0.0))
        self.assertFalse(planner.is_pose_valid(0.0, 2.0))   # 机柜内部
        self.assertFalse(planner.is_pose_valid(5.85, 0.0))  # 贴墙膨胀禁区

        # 不可达目标 1：机柜内部
        r_rack = planner.plan_path((0.0, 0.0), (2.0, 2.0))
        self.assertFalse(r_rack.reachable)
        # 不可达目标 2：墙外
        r_out = planner.plan_path((0.0, 0.0), (7.5, 0.0))
        self.assertFalse(r_out.reachable)
        # 不可达目标 3：在 x=2.5 处拉一道横贯南北的临时路障完全封死东侧区域
        grid.mark_rect_world(2.4, -4.0, 2.6, 4.0, 100)
        planner.rebuild_costmap()
        r_blocked = planner.plan_path((0.0, 0.0), (4.5, 0.0))
        self.assertFalse(r_blocked.reachable)
        self.assertEqual(r_blocked.reason, "no_collision_free_path")


if __name__ == "__main__":
    unittest.main(verbosity=2)
