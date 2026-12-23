#!/usr/bin/env python3
"""L2 里程计连续性、扫描时刻 TF 同步与负 time_increment 兼容性验收脚本。

支持：
1. 离线/单元测试校验里程计序列连续性（时间戳单调、帧间隔 <= max_gap_s、无位姿瞬移跳变）；
2. 校验每条含负 time_increment 的激光扫描时间窗口是否被 odom -> base_link 缓冲完整覆盖；
3. ROS 2 运行态检查入口（--ros），核验实时 /scan 与 odom -> base_link -> laser_link TF 链路。
"""

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_driver"))

from bot_driver.odometry import OdomSample, check_scan_time_window


def check_odom_continuity(
    samples: List[OdomSample],
    max_gap_s: float = 0.1,
    max_step_m: float = 0.25,
) -> Dict[str, Any]:
    """校验里程计样本时间戳单调性、连续性与无位姿跳变。"""
    if len(samples) < 2:
        return {"ok": False, "reason": "insufficient_samples", "count": len(samples)}

    max_gap = 0.0
    max_step = 0.0
    non_monotonic = 0
    for prev, cur in zip(samples, samples[1:]):
        dt = (cur.stamp_ns - prev.stamp_ns) / 1e9
        if dt <= 0.0:
            non_monotonic += 1
        else:
            max_gap = max(max_gap, dt)
        step = math.hypot(cur.x - prev.x, cur.y - prev.y)
        max_step = max(max_step, step)

    ok = non_monotonic == 0 and max_gap <= max_gap_s and max_step <= max_step_m
    return {
        "ok": ok,
        "count": len(samples),
        "non_monotonic": non_monotonic,
        "max_gap_s": round(max_gap, 4),
        "max_step_m": round(max_step, 4),
        "reason": "pass" if ok else "continuity_violation",
    }


def check_scans_against_odom(
    scans_meta: List[Dict[str, Any]],
    odom_samples: List[OdomSample],
) -> Dict[str, Any]:
    """逐帧校验激光扫描（含负 time_increment）起止时间窗口是否均被里程计 TF 覆盖。"""
    if not scans_meta or len(odom_samples) < 2:
        return {"ok": False, "reason": "missing_scans_or_odom"}

    tf_start = odom_samples[0].stamp_ns
    tf_end = odom_samples[-1].stamp_ns
    covered = 0
    neg_count = 0
    failures = []
    for i, sc in enumerate(scans_meta):
        res = check_scan_time_window(
            stamp_ns=int(sc["stamp_ns"]),
            bins=int(sc["bins"]),
            time_increment=float(sc["time_increment"]),
            tf_start_ns=tf_start,
            tf_end_ns=tf_end,
        )
        if res["negative_time_increment"]:
            neg_count += 1
        if res["ok"]:
            covered += 1
        else:
            failures.append({"index": i, **res})

    return {
        "ok": len(failures) == 0,
        "total_scans": len(scans_meta),
        "covered_scans": covered,
        "negative_time_increment_scans": neg_count,
        "failures": failures[:5],
    }


def run_ros_live_check(duration_s: float = 10.0) -> int:
    """在 ROS 2 环境下实时检查 /scan、odom -> base_link -> laser_link 及负 time_increment 查询。"""
    import time
    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from rclpy.time import Time
    from sensor_msgs.msg import LaserScan
    from tf2_ros import Buffer, TransformListener

    rclpy.init()
    node = rclpy.create_node("check_odom_and_sync")
    tf_buf = Buffer()
    listener = TransformListener(tf_buf, node)
    checked = 0
    tf_ok_count = 0
    neg_inc = 0

    def on_scan(msg: LaserScan):
        nonlocal checked, tf_ok_count, neg_inc
        checked += 1
        if msg.time_increment < 0.0:
            neg_inc += 1
        t0_ns = Time.from_msg(msg.header.stamp).nanoseconds
        t1_ns = t0_ns + round((len(msg.ranges) - 1) * msg.time_increment * 1e9)
        ok0 = tf_buf.can_transform("odom", msg.header.frame_id, Time(nanoseconds=max(0, t0_ns)))
        ok1 = tf_buf.can_transform("odom", msg.header.frame_id, Time(nanoseconds=max(0, t1_ns)))
        if ok0 and ok1:
            tf_ok_count += 1

    node.create_subscription(LaserScan, "/scan", on_scan, qos_profile_sensor_data)
    try:
        end = time.monotonic() + duration_s
        while time.monotonic() < end and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.1)
        ok = checked >= 10 and tf_ok_count == checked
        print(json.dumps({
            "ok": ok,
            "checked_scans": checked,
            "tf_covered_scans": tf_ok_count,
            "negative_time_increment_scans": neg_inc,
        }, ensure_ascii=False))
        return 0 if ok else 1
    finally:
        listener.unregister()
        node.destroy_node()
        rclpy.try_shutdown()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="L2 里程计与扫描时序同步检查工具")
    parser.add_argument("--ros", action="store_true", help="在 ROS 2 实时图中运行在线 TF 同步校验")
    parser.add_argument("--duration", type=float, default=10.0, help="在线采集秒数")
    args = parser.parse_args(argv)
    if args.ros:
        return run_ros_live_check(args.duration)
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
