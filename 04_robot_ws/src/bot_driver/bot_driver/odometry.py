"""差速轮式里程计运动学积分与激光扫描时间窗口同步检查。

纯 Python 实现，无 ROS 依赖，供 bot_driver ROS 2 节点与 L2 验收测试共用：
- 依据左右轮转速（left_rpm / right_rpm，对接 serial_protocol.py status 帧）
  与单调时间步长 dt 积分 odom -> base_link 位姿；
- 显式处理顺时针雷达（lidar_node.py）产生的负 time_increment：
  ranges[0] 对应最晚采集时刻 stamp，ranges[-1] 对应最早采集时刻
  stamp + (bins - 1) * time_increment，校验整个扫描窗口均被 TF 覆盖。
"""

from dataclasses import dataclass
import math
from typing import Dict, Tuple


def normalize_angle(angle_rad: float) -> float:
    """将弧度角归一化至 (-pi, pi]。"""
    return (angle_rad + math.pi) % math.tau - math.pi


def yaw_to_quaternion(yaw_rad: float) -> Tuple[float, float, float, float]:
    """平面偏航角转四元数 (x, y, z, w)。"""
    half = 0.5 * yaw_rad
    return (0.0, 0.0, math.sin(half), math.cos(half))


@dataclass
class OdomSample:
    """单帧里程计状态。"""

    stamp_ns: int
    x: float
    y: float
    yaw: float
    vx: float
    vyaw: float

    @property
    def quaternion(self) -> Tuple[float, float, float, float]:
        return yaw_to_quaternion(self.yaw)


class DiffDriveOdometry:
    """两轮差速底盘里程计积分器（中点龙格-库塔近似）。"""

    def __init__(
        self,
        wheel_radius: float = 0.065,
        wheel_separation: float = 0.35,
        max_dt_s: float = 0.5,
    ) -> None:
        if wheel_radius <= 0.0 or wheel_separation <= 0.0:
            raise ValueError("wheel_radius 与 wheel_separation 必须大于 0")
        self.wheel_radius = float(wheel_radius)
        self.wheel_separation = float(wheel_separation)
        self.max_dt_s = float(max_dt_s)
        self.x = 0.0
        self.y = 0.0
        self.yaw = 0.0
        self.vx = 0.0
        self.vyaw = 0.0
        self.last_stamp_ns = None

    def reset(self, stamp_ns: int = 0) -> None:
        """重置里程计原点与时间戳。"""
        self.x = 0.0
        self.y = 0.0
        self.yaw = 0.0
        self.vx = 0.0
        self.vyaw = 0.0
        self.last_stamp_ns = int(stamp_ns)

    def update_rpm(self, left_rpm: float, right_rpm: float, stamp_ns: int) -> OdomSample:
        """输入左右轮转速（RPM）与单调纳秒时间戳，更新并返回当前里程计状态。"""
        stamp_ns = int(stamp_ns)
        if not (math.isfinite(left_rpm) and math.isfinite(right_rpm)):
            raise ValueError("轮速必须为有限数值")
        v_left = (float(left_rpm) / 60.0) * math.tau * self.wheel_radius
        v_right = (float(right_rpm) / 60.0) * math.tau * self.wheel_radius
        return self.update_wheel_velocities(v_left, v_right, stamp_ns)

    def update_wheel_velocities(self, v_left: float, v_right: float, stamp_ns: int) -> OdomSample:
        """输入左右轮线速度（m/s）与单调纳秒时间戳，积分位姿。"""
        stamp_ns = int(stamp_ns)
        if self.last_stamp_ns is None:
            self.last_stamp_ns = stamp_ns
            self.vx = 0.5 * (v_left + v_right)
            self.vyaw = (v_right - v_left) / self.wheel_separation
            return OdomSample(stamp_ns, self.x, self.y, self.yaw, self.vx, self.vyaw)

        if stamp_ns <= self.last_stamp_ns:
            raise ValueError(f"非单调时间戳: {stamp_ns} <= {self.last_stamp_ns}")

        dt = (stamp_ns - self.last_stamp_ns) / 1e9
        if dt > self.max_dt_s:
            raise ValueError(f"里程计帧间隔超时: dt={dt:.3f}s > {self.max_dt_s:.3f}s")

        vx = 0.5 * (v_left + v_right)
        vyaw = (v_right - v_left) / self.wheel_separation
        ds = vx * dt
        dtheta = vyaw * dt
        mid_yaw = self.yaw + 0.5 * dtheta

        self.x += ds * math.cos(mid_yaw)
        self.y += ds * math.sin(mid_yaw)
        self.yaw = normalize_angle(self.yaw + dtheta)
        self.vx = vx
        self.vyaw = vyaw
        self.last_stamp_ns = stamp_ns
        return OdomSample(stamp_ns, self.x, self.y, self.yaw, self.vx, self.vyaw)


def compute_scan_time_window(
    stamp_ns: int,
    bins: int,
    time_increment: float,
) -> Tuple[int, int]:
    """计算 LaserScan 的最早与最晚光束采集时刻 (earliest_ns, latest_ns)。

    当顺时针雷达输出负 time_increment 时：
    - ranges[0] 位于 stamp_ns（最晚）
    - ranges[bins - 1] 位于 stamp_ns + (bins - 1) * time_increment（最早）
    """
    if bins < 1:
        raise ValueError("bins 必须 >= 1")
    span_ns = round((bins - 1) * float(time_increment) * 1e9)
    t_first = int(stamp_ns)
    t_last = t_first + span_ns
    return (min(t_first, t_last), max(t_first, t_last))


def check_scan_time_window(
    stamp_ns: int,
    bins: int,
    time_increment: float,
    tf_start_ns: int,
    tf_end_ns: int,
) -> Dict[str, object]:
    """校验单帧扫描（含负 time_increment）的完整起止时间窗口是否落在 TF 缓冲区间内。"""
    earliest_ns, latest_ns = compute_scan_time_window(stamp_ns, bins, time_increment)
    covered = (tf_start_ns <= earliest_ns) and (latest_ns <= tf_end_ns)
    return {
        "ok": covered,
        "negative_time_increment": float(time_increment) < 0.0,
        "earliest_ns": earliest_ns,
        "latest_ns": latest_ns,
        "span_ms": round((latest_ns - earliest_ns) / 1e6, 3),
        "tf_start_ns": int(tf_start_ns),
        "tf_end_ns": int(tf_end_ns),
        "underflow_ms": round(max(0, tf_start_ns - earliest_ns) / 1e6, 3),
        "overflow_ms": round(max(0, latest_ns - tf_end_ns) / 1e6, 3),
    }
