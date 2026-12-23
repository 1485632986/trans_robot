#!/usr/bin/env python3
"""L1 雷达标靶标定、近距遮挡复核与 URDF 外参验证工具。

支持：
1. 近距异常回波统计（如 -153 deg / 114 mm），仅报告不屏蔽；
2. 前（0°）、左（+90°）、右（-90°）0.50 m 竖直平板标靶的垂直距离误差、
   零位角度偏差及左右符号一致性校验；
3. URDF 中 base_link -> laser_link 静态外参关节解析与校验；
4. 支持 --replay <scan.ndjson> 离线分析（兼容 bot_driver.scan_stream 格式）。
"""

import argparse
import json
import math
from pathlib import Path
from statistics import median
import sys
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET


def _wrap_deg(angle_deg: float) -> float:
    """将角度归一化至 (-180, 180] 度。"""
    return (angle_deg + 180.0) % 360.0 - 180.0


def _iter_scan_points(scan: Dict[str, Any]) -> List[Tuple[float, float]]:
    """从扫描字典中提取 (angle_deg, range_m) 有效点列表。

    兼容三种输入：
    - bot_driver.scan_stream 格式：start(rad), step(rad), mm(list[int|None])
    - 扩展毫米格式：angle_min(rad), angle_increment(rad), ranges_mm(list[int|None])
    - 标准 LaserScan 字典：angle_min(rad), angle_increment(rad), ranges(list[float])
    """
    a0 = float(scan["start"] if "start" in scan else scan["angle_min"])
    inc = float(scan["step"] if "step" in scan else scan["angle_increment"])
    points: List[Tuple[float, float]] = []
    if "mm" in scan or "ranges_mm" in scan:
        arr = scan["mm"] if "mm" in scan else scan["ranges_mm"]
        for i, val in enumerate(arr):
            if val is None:
                continue
            r_m = float(val) / 1000.0
            if math.isfinite(r_m) and r_m > 0.0:
                points.append((_wrap_deg(math.degrees(a0 + i * inc)), r_m))
    else:
        for i, val in enumerate(scan["ranges"]):
            if val is None:
                continue
            r_m = float(val)
            if math.isfinite(r_m) and r_m > 0.0:
                points.append((_wrap_deg(math.degrees(a0 + i * inc)), r_m))
    return points


def detect_near_echoes(
    scans: List[Dict[str, Any]],
    threshold_m: float = 0.20,
) -> Dict[str, Any]:
    """检测近距遮挡回波（不屏蔽，如实报告中位距离、中心角度与出现帧率）。"""
    if not scans:
        return {"detected": False, "frames_with_near": 0, "total_frames": 0}

    hit_frames = 0
    near_dists_mm: List[float] = []
    sin_sum = 0.0
    cos_sum = 0.0
    for scan in scans:
        pts = [(ang, r) for ang, r in _iter_scan_points(scan) if r < threshold_m]
        if pts:
            hit_frames += 1
            for ang, r in pts:
                near_dists_mm.append(r * 1000.0)
                rad = math.radians(ang)
                sin_sum += math.sin(rad)
                cos_sum += math.cos(rad)

    if not near_dists_mm:
        return {
            "detected": False,
            "frames_with_near": 0,
            "total_frames": len(scans),
            "threshold_mm": round(threshold_m * 1000.0, 1),
        }

    center_deg = _wrap_deg(math.degrees(math.atan2(sin_sum, cos_sum)))
    return {
        "detected": True,
        "frames_with_near": hit_frames,
        "total_frames": len(scans),
        "frame_ratio": round(hit_frames / len(scans), 4),
        "median_distance_mm": round(median(near_dists_mm), 1),
        "center_angle_deg": round(center_deg, 2),
        "threshold_mm": round(threshold_m * 1000.0, 1),
    }


def analyze_planar_target(
    scans: List[Dict[str, Any]],
    expected_angle_deg: float,
    expected_dist_m: float = 0.50,
    sector_half_deg: float = 15.0,
    max_dist_error_mm: float = 20.0,
    max_angle_offset_deg: float = 2.0,
) -> Dict[str, Any]:
    """分析指定方向（前 0°/左 +90°/右 -90°）竖直平板标靶的距离误差与零位角度偏差。

    原理：竖直平板距旋转中心法向距离为 d、法向角为 phi 时，极坐标满足
    r(theta) = d / cos(theta - phi)，因此最近点方向即法向角 phi，最近距离即 d。
    """
    exp_ang = _wrap_deg(expected_angle_deg)
    min_dists: List[float] = []
    normal_angles: List[float] = []
    # 同时检查对侧镜像扇区是否意外出现标靶（用于识别左右符号反转）
    opp_ang = _wrap_deg(-exp_ang) if abs(exp_ang) > 10.0 else None
    opp_hits = 0

    for scan in scans:
        sector_pts = []
        opp_pts = []
        for ang, r in _iter_scan_points(scan):
            if abs(_wrap_deg(ang - exp_ang)) <= sector_half_deg and abs(r - expected_dist_m) <= 0.15:
                sector_pts.append((ang, r))
            if opp_ang is not None and abs(_wrap_deg(ang - opp_ang)) <= sector_half_deg and abs(r - expected_dist_m) <= 0.15:
                opp_pts.append((ang, r))

        if opp_pts and not sector_pts:
            opp_hits += 1
        if len(sector_pts) < 3:
            continue

        # 线性最小二乘拟合平板直线 x*cos(phi) + y*sin(phi) = d
        xs = [r * math.cos(math.radians(a)) for a, r in sector_pts]
        ys = [r * math.sin(math.radians(a)) for a, r in sector_pts]
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        syy = sum((y - my) ** 2 for y in ys)
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        # 最小特征值对应的特征向量即平板法向量
        phi_rad = 0.5 * math.atan2(2.0 * sxy, sxx - syy) + math.pi / 2.0
        nx, ny = math.cos(phi_rad), math.sin(phi_rad)
        # 统一法向指向标靶一侧（与均值向量同向）
        if nx * mx + ny * my < 0:
            nx, ny = -nx, -ny
        perp_d = nx * mx + ny * my
        normal_deg = _wrap_deg(math.degrees(math.atan2(ny, nx)))
        min_dists.append(perp_d)
        normal_angles.append(normal_deg)

    if not min_dists:
        mirror_suspected = opp_hits > 0
        return {
            "ok": False,
            "reason": "mirror_sign_reversed" if mirror_suspected else "target_not_found",
            "expected_angle_deg": exp_ang,
            "expected_dist_mm": round(expected_dist_m * 1000.0, 1),
            "valid_frames": 0,
            "opposite_sector_hits": opp_hits,
        }

    measured_mm = median(min_dists) * 1000.0
    dist_err_mm = measured_mm - expected_dist_m * 1000.0
    measured_ang = median(normal_angles)
    ang_offset_deg = _wrap_deg(measured_ang - exp_ang)
    ok = abs(dist_err_mm) <= max_dist_error_mm and abs(ang_offset_deg) <= max_angle_offset_deg

    return {
        "ok": ok,
        "reason": "pass" if ok else "out_of_tolerance",
        "expected_angle_deg": exp_ang,
        "expected_dist_mm": round(expected_dist_m * 1000.0, 1),
        "measured_dist_mm": round(measured_mm, 2),
        "dist_error_mm": round(dist_err_mm, 2),
        "measured_angle_deg": round(measured_ang, 2),
        "angle_offset_deg": round(ang_offset_deg, 2),
        "valid_frames": len(min_dists),
        "total_frames": len(scans),
    }


def verify_urdf_laser_tf(urdf_path: Path) -> Dict[str, Any]:
    """解析 URDF 并验证 base_link -> laser_link 固定关节定义。"""
    tree = ET.parse(str(urdf_path))
    root = tree.getroot()
    links = {el.attrib.get("name") for el in root.findall("link")}
    if "base_link" not in links or "laser_link" not in links:
        return {"ok": False, "reason": "missing_base_or_laser_link", "links": sorted(filter(None, links))}

    for joint in root.findall("joint"):
        parent = joint.find("parent")
        child = joint.find("child")
        if (
            parent is not None
            and child is not None
            and parent.attrib.get("link") == "base_link"
            and child.attrib.get("link") == "laser_link"
        ):
            jtype = joint.attrib.get("type", "")
            origin = joint.find("origin")
            xyz = [float(v) for v in origin.attrib.get("xyz", "0 0 0").split()] if origin is not None else [0.0, 0.0, 0.0]
            rpy = [float(v) for v in origin.attrib.get("rpy", "0 0 0").split()] if origin is not None else [0.0, 0.0, 0.0]
            ok = jtype == "fixed" and len(xyz) == 3 and len(rpy) == 3 and all(math.isfinite(v) for v in xyz + rpy)
            return {
                "ok": ok,
                "joint_name": joint.attrib.get("name"),
                "joint_type": jtype,
                "xyz": xyz,
                "rpy": rpy,
            }
    return {"ok": False, "reason": "missing_base_to_laser_joint"}


def load_ndjson_scans(path: Path) -> List[Dict[str, Any]]:
    """读取 scan_stream 录制的 ndjson 扫描帧。"""
    scans = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            scans.append(json.loads(line))
    return scans


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="L1 雷达标靶标定与 URDF 外参验证工具")
    parser.add_argument("--replay", type=Path, help="scan_stream 导出的 ndjson 文件路径")
    parser.add_argument("--target-angle", type=float, default=None, help="标靶预期角度（deg：前 0，左 90，右 -90）")
    parser.add_argument("--target-dist", type=float, default=0.50, help="标靶法向距离（m，默认 0.50）")
    parser.add_argument("--urdf", type=Path, default=None, help="校验指定 URDF 的 base_link -> laser_link")
    args = parser.parse_args(argv)

    report: Dict[str, Any] = {}
    ok = True
    if args.urdf is not None:
        urdf_res = verify_urdf_laser_tf(args.urdf)
        report["urdf"] = urdf_res
        ok = ok and urdf_res["ok"]

    if args.replay is not None:
        scans = load_ndjson_scans(args.replay)
        report["near_echoes"] = detect_near_echoes(scans)
        if args.target_angle is not None:
            tgt = analyze_planar_target(scans, args.target_angle, expected_dist_m=args.target_dist)
            report["target"] = tgt
            ok = ok and tgt["ok"]

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
