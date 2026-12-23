"""离线 2D 栅格代价地图膨胀、重定位位姿校验与 A* 多点巡检规划器。

纯 Python 标准库实现，供 L4 离线验证与主仓 SIL-006 闭环测试使用：
- 依据机器人外接圆半径（由 URDF 轮廓 0.45 x 0.35 m 计算得 0.285 m）+ 安全余量构造膨胀代价图；
- 区分自由空间、未知区域、障碍物与膨胀禁区，准确校验重定位位姿合法性；
- 支持 8 邻域 A* 全局无碰撞路径规划、动态障碍物重规划绕障，以及不可达目标精准拒绝。
"""

from dataclasses import dataclass
import heapq
import math
from typing import Dict, List, Optional, Sequence, Tuple


@dataclass
class PlanResult:
    """单段或多段路径规划结果。"""

    reachable: bool
    path_xy: List[Tuple[float, float]]
    length_m: float
    reason: str


class GridMap2D:
    """2D 占用栅格地图（0=空闲, 100=占用, -1=未知）。"""

    def __init__(
        self,
        width: int,
        height: int,
        resolution: float,
        origin_x: float,
        origin_y: float,
        cells: Optional[List[int]] = None,
    ) -> None:
        self.width = int(width)
        self.height = int(height)
        self.resolution = float(resolution)
        self.origin_x = float(origin_x)
        self.origin_y = float(origin_y)
        self.cells = list(cells) if cells is not None else [0] * (self.width * self.height)
        if len(self.cells) != self.width * self.height:
            raise ValueError("栅格单元数量与宽高不匹配")

    def world_to_grid(self, x: float, y: float) -> Tuple[int, int]:
        gx = int(math.floor((x - self.origin_x) / self.resolution))
        gy = int(math.floor((y - self.origin_y) / self.resolution))
        return (gx, gy)

    def grid_to_world(self, gx: int, gy: int) -> Tuple[float, float]:
        wx = self.origin_x + (gx + 0.5) * self.resolution
        wy = self.origin_y + (gy + 0.5) * self.resolution
        return (wx, wy)

    def in_bounds(self, gx: int, gy: int) -> bool:
        return 0 <= gx < self.width and 0 <= gy < self.height

    def get(self, gx: int, gy: int) -> int:
        return self.cells[gy * self.width + gx]

    def set(self, gx: int, gy: int, value: int) -> None:
        if self.in_bounds(gx, gy):
            self.cells[gy * self.width + gx] = int(value)

    def mark_rect_world(self, x_min: float, y_min: float, x_max: float, y_max: float, value: int = 100) -> None:
        """按世界坐标矩形区域写入障碍或自由空间。"""
        gx0, gy0 = self.world_to_grid(x_min, y_min)
        gx1, gy1 = self.world_to_grid(x_max, y_max)
        for gy in range(max(0, gy0), min(self.height, gy1 + 1)):
            for gx in range(max(0, gx0), min(self.width, gx1 + 1)):
                self.cells[gy * self.width + gx] = int(value)


class GridRoutePlanner:
    """基于机器人轮廓膨胀半径的 A* 路径规划与可达性校验器。"""

    def __init__(
        self,
        grid: GridMap2D,
        robot_length_m: float = 0.45,
        robot_width_m: float = 0.35,
        safety_margin_m: float = 0.04,
        allow_unknown: bool = False,
    ) -> None:
        self.grid = grid
        self.robot_radius_m = 0.5 * math.hypot(robot_length_m, robot_width_m)
        self.inflation_radius_m = self.robot_radius_m + float(safety_margin_m)
        self.allow_unknown = bool(allow_unknown)
        self._blocked: List[bool] = []
        self.rebuild_costmap()

    def rebuild_costmap(self) -> None:
        """按膨胀半径重构阻塞栅格表（动态加障碍后调用）。"""
        w, h = self.grid.width, self.grid.height
        rad_cells = int(math.ceil(self.inflation_radius_m / self.grid.resolution))
        rad_sq = (self.inflation_radius_m / self.grid.resolution) ** 2
        offsets = [
            (dx, dy)
            for dy in range(-rad_cells, rad_cells + 1)
            for dx in range(-rad_cells, rad_cells + 1)
            if dx * dx + dy * dy <= rad_sq
        ]

        blocked = [False] * (w * h)
        for gy in range(h):
            row = gy * w
            for gx in range(w):
                val = self.grid.cells[row + gx]
                if val >= 50:  # 障碍物并膨胀
                    for dx, dy in offsets:
                        nx, ny = gx + dx, gy + dy
                        if 0 <= nx < w and 0 <= ny < h:
                            blocked[ny * w + nx] = True
                elif val < 0 and not self.allow_unknown:
                    blocked[row + gx] = True
        self._blocked = blocked

    def is_pose_valid(self, x: float, y: float) -> bool:
        """校验世界坐标 (x, y) 是否位于合法无碰撞自由空间（用于重定位与目标初检）。"""
        gx, gy = self.grid.world_to_grid(x, y)
        if not self.grid.in_bounds(gx, gy):
            return False
        return not self._blocked[gy * self.grid.width + gx]

    def plan_path(
        self,
        start_xy: Tuple[float, float],
        goal_xy: Tuple[float, float],
    ) -> PlanResult:
        """8 邻域 A* 规划无碰撞全局路径；起点/目标非法或被封堵时返回 reachable=False。"""
        sx, sy = self.grid.world_to_grid(*start_xy)
        gx, gy = self.grid.world_to_grid(*goal_xy)
        w = self.grid.width

        if not self.grid.in_bounds(sx, sy) or self._blocked[sy * w + sx]:
            return PlanResult(False, [], 0.0, "start_in_collision_or_out_of_bounds")
        if not self.grid.in_bounds(gx, gy) or self._blocked[gy * w + gx]:
            return PlanResult(False, [], 0.0, "goal_in_collision_or_out_of_bounds")
        if (sx, sy) == (gx, gy):
            return PlanResult(True, [start_xy, goal_xy], 0.0, "already_at_goal")

        # 8 邻域移动表（含对角步防穿角检查）
        neighbors = (
            (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
            (1, 1, math.sqrt(2.0)), (1, -1, math.sqrt(2.0)),
            (-1, 1, math.sqrt(2.0)), (-1, -1, math.sqrt(2.0)),
        )
        start_node = (sx, sy)
        goal_node = (gx, gy)
        open_heap: List[Tuple[float, Tuple[int, int]]] = [(0.0, start_node)]
        came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
        g_score: Dict[Tuple[int, int], float] = {start_node: 0.0}
        closed = set()

        while open_heap:
            _, cur = heapq.heappop(open_heap)
            if cur in closed:
                continue
            if cur == goal_node:
                pts = []
                node = cur
                while node in came_from:
                    pts.append(self.grid.grid_to_world(*node))
                    node = came_from[node]
                pts.append(self.grid.grid_to_world(*start_node))
                pts.reverse()
                length = sum(
                    math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:])
                )
                return PlanResult(True, pts, round(length, 3), "ok")
            closed.add(cur)
            cx, cy = cur
            cur_g = g_score[cur]

            for dx, dy, cost in neighbors:
                nx, ny = cx + dx, cy + dy
                if not self.grid.in_bounds(nx, ny):
                    continue
                if self._blocked[ny * w + nx]:
                    continue
                # 对角移动时禁止擦过相邻障碍角点
                if dx != 0 and dy != 0:
                    if self._blocked[cy * w + nx] or self._blocked[ny * w + cx]:
                        continue
                nxt = (nx, ny)
                cand_g = cur_g + cost
                if cand_g < g_score.get(nxt, float("inf")):
                    g_score[nxt] = cand_g
                    came_from[nxt] = cur
                    h = math.hypot(gx - nx, gy - ny)
                    heapq.heappush(open_heap, (cand_g + h, nxt))

        return PlanResult(False, [], 0.0, "no_collision_free_path")

    def plan_patrol_route(
        self,
        start_xy: Tuple[float, float],
        waypoints: Sequence[Tuple[float, float]],
        return_home: bool = True,
    ) -> PlanResult:
        """规划多巡检点闭合/开环路线，任意路段不可达则整体返回失败。"""
        targets = list(waypoints)
        if return_home:
            targets.append(start_xy)

        full_path: List[Tuple[float, float]] = []
        total_len = 0.0
        cur = start_xy
        for idx, tgt in enumerate(targets):
            seg = self.plan_path(cur, tgt)
            if not seg.reachable:
                return PlanResult(False, [], 0.0, f"leg_{idx}_unreachable:{seg.reason}")
            if full_path and seg.path_xy:
                full_path.extend(seg.path_xy[1:])
            else:
                full_path.extend(seg.path_xy)
            total_len += seg.length_m
            cur = tgt
        return PlanResult(True, full_path, round(total_len, 3), "ok")
