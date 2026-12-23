#!/usr/bin/env python3
"""L3 移动 SLAM 配置合规性、地图重影检测与往返闭环误差验收脚本。

支持：
1. 校验 mapping.yaml 移动建图必选参数（禁止静止参数误用）；
2. 离线读取保存的 PGM + YAML 地图，统计占用/空闲/未知比例并计算墙体双影（ghosting）粗检指标；
3. 计算往返起点轨迹的闭环位置误差与航向误差；
4. ROS 2 运行态检查入口（--ros），核验 map -> odom -> base_link -> laser_link 四级 TF 链且无 bench_odom 残留。
"""

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple
import yaml


def validate_mobile_slam_config(yaml_path: Path) -> Dict[str, Any]:
    """校验移动 SLAM 配置文件 mapping.yaml 的核心参数。"""
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    params = (data or {}).get("slam_toolbox", {}).get("ros__parameters", {})
    checks = {
        "mode_mapping": params.get("mode") == "mapping",
        "map_frame": params.get("map_frame") == "map",
        "odom_frame": params.get("odom_frame") == "odom",
        "base_frame": params.get("base_frame") == "base_link",
        "scan_matching_on": params.get("use_scan_matching") is True,
        "loop_closing_on": params.get("do_loop_closing") is True,
        "resolution_valid": 0.01 <= float(params.get("resolution", 0)) <= 0.1,
    }
    return {"ok": all(checks.values()), "checks": checks}


def load_pgm_binary(pgm_path: Path) -> Tuple[int, int, List[int]]:
    """解析二进制 P5 或 ASCII P2 格式灰度 PGM 地图文件。"""
    raw = pgm_path.read_bytes()
    idx = 0

    def next_token() -> bytes:
        nonlocal idx
        n = len(raw)
        while idx < n:
            if raw[idx:idx + 1] == b"#":
                nl = raw.find(b"\n", idx)
                idx = n if nl == -1 else nl + 1
            elif raw[idx] in b" \t\r\n":
                idx += 1
            else:
                break
        start = idx
        while idx < n and raw[idx] not in b" \t\r\n#":
            idx += 1
        return raw[start:idx]

    magic = next_token()
    width = int(next_token())
    height = int(next_token())
    maxval = int(next_token())
    if maxval > 255:
        raise ValueError(f"不支持 16-bit PGM: maxval={maxval}")

    if magic == b"P5":
        # 跳过头部后的单个空白分隔字节
        idx += 1
        pixels = list(raw[idx:idx + width * height])
    elif magic == b"P2":
        pixels = [int(next_token()) for _ in range(width * height)]
    else:
        raise ValueError(f"不支持的 PGM 格式: {magic!r}")

    if len(pixels) != width * height:
        raise ValueError(f"PGM 像素数不匹配: {len(pixels)} != {width * height}")
    return width, height, pixels


def evaluate_saved_map(
    map_yaml_path: Path,
    max_ghost_ratio: float = 0.25,
) -> Dict[str, Any]:
    """评估保存的 YAML + PGM 地图基本完整性与墙体孤立重影/噪点比例。

    重影粗检：统计在 8 邻域内缺少连续墙体支撑（邻域占用格 <= 1）的孤立/毛刺占用格占比，
    以及并行双层薄墙间隙特征（占-空-占夹层）比例。
    """
    meta = yaml.safe_load(map_yaml_path.read_text(encoding="utf-8"))
    img_path = Path(meta["image"])
    if not img_path.is_absolute():
        img_path = map_yaml_path.parent / img_path
    width, height, pixels = load_pgm_binary(img_path)

    occ_thresh = float(meta.get("occupied_thresh", 0.65))
    free_thresh = float(meta.get("free_thresh", 0.25))
    negate = int(meta.get("negate", 0))

    occupied_mask = [False] * (width * height)
    free_mask = [False] * (width * height)
    occ_cnt = free_cnt = unk_cnt = 0
    for i, px in enumerate(pixels):
        p = (px / 255.0) if negate else ((255.0 - px) / 255.0)
        if p > occ_thresh:
            occupied_mask[i] = True
            occ_cnt += 1
        elif p < free_thresh:
            free_mask[i] = True
            free_cnt += 1
        else:
            unk_cnt += 1

    # 检测重影特征：孤立噪点或紧邻 2 格平行的“占-空-占”双影墙体
    ghost_cells = 0
    for y in range(1, height - 1):
        row = y * width
        for x in range(1, width - 1):
            idx = row + x
            if not occupied_mask[idx]:
                continue
            neigh_occ = sum(
                1
                for dy in (-1, 0, 1)
                for dx in (-1, 0, 1)
                if (dx != 0 or dy != 0) and occupied_mask[(y + dy) * width + (x + dx)]
            )
            horiz_double = (
                x >= 2 and x < width - 2
                and free_mask[idx + 1] and occupied_mask[idx + 2]
            )
            vert_double = (
                y >= 2 and y < height - 2
                and free_mask[idx + width] and occupied_mask[idx + 2 * width]
            )
            if neigh_occ == 0 or horiz_double or vert_double:
                ghost_cells += 1

    ghost_ratio = (ghost_cells / occ_cnt) if occ_cnt > 0 else 1.0
    ok = occ_cnt > 0 and free_cnt > 0 and ghost_ratio <= max_ghost_ratio
    return {
        "ok": ok,
        "width": width,
        "height": height,
        "resolution": float(meta.get("resolution", 0.0)),
        "occupied": occ_cnt,
        "free": free_cnt,
        "unknown": unk_cnt,
        "ghost_cells": ghost_cells,
        "ghost_ratio": round(ghost_ratio, 4),
    }


def evaluate_loop_closure(
    start_pose: Tuple[float, float, float],
    end_pose: Tuple[float, float, float],
    max_pos_err_m: float = 0.15,
    max_yaw_err_deg: float = 5.0,
) -> Dict[str, Any]:
    """计算低速往返起点轨迹的闭环位置误差与航向误差。"""
    pos_err = math.hypot(end_pose[0] - start_pose[0], end_pose[1] - start_pose[1])
    yaw_diff = abs((end_pose[2] - start_pose[2] + math.pi) % math.tau - math.pi)
    yaw_deg = math.degrees(yaw_diff)
    ok = pos_err <= max_pos_err_m and yaw_deg <= max_yaw_err_deg
    return {
        "ok": ok,
        "pos_err_m": round(pos_err, 4),
        "yaw_err_deg": round(yaw_deg, 2),
        "max_pos_err_m": max_pos_err_m,
        "max_yaw_err_deg": max_yaw_err_deg,
    }


def run_ros_live_check(timeout_s: float = 15.0) -> int:
    """在 ROS 2 移动建图运行态下核验 map -> odom -> base_link -> laser_link 四级 TF 链。"""
    import time
    import rclpy
    from tf2_ros import Buffer, TransformListener

    rclpy.init()
    node = rclpy.create_node("check_mobile_slam")
    tf_buf = Buffer()
    listener = TransformListener(tf_buf, node)
    try:
        end = time.monotonic() + timeout_s
        chain_ok = False
        bench_leaked = False
        while time.monotonic() < end and rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.2)
            chain_ok = all(
                tf_buf.can_transform(parent, child, rclpy.time.Time())
                for parent, child in (
                    ("map", "odom"),
                    ("odom", "base_link"),
                    ("base_link", "laser_link"),
                    ("map", "laser_link"),
                )
            )
            bench_leaked = tf_buf.can_transform("map", "bench_odom", rclpy.time.Time())
            if chain_ok:
                break
        ok = chain_ok and not bench_leaked
        print(json.dumps({"ok": ok, "chain_ok": chain_ok, "bench_leaked": bench_leaked}, ensure_ascii=False))
        return 0 if ok else 1
    finally:
        listener.unregister()
        node.destroy_node()
        rclpy.try_shutdown()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="L3 移动 SLAM 配置、地图质量与闭环误差验收脚本")
    parser.add_argument("--config", type=Path, help="校验 mapping.yaml 路径")
    parser.add_argument("--map-yaml", type=Path, help="离线评估保存的地图 yaml 路径")
    parser.add_argument("--ros", action="store_true", help="在线校验四级移动 TF 链")
    args = parser.parse_args(argv)

    if args.ros:
        return run_ros_live_check()

    report: Dict[str, Any] = {}
    ok = True
    if args.config is not None:
        c_res = validate_mobile_slam_config(args.config)
        report["config"] = c_res
        ok = ok and c_res["ok"]
    if args.map_yaml is not None:
        m_res = evaluate_saved_map(args.map_yaml)
        report["map"] = m_res
        ok = ok and m_res["ok"]

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
