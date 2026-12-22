#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
plot_csv.py —— 把点云 CSV 画成极坐标图 + 直角坐标图

支持两种 CSV 表头：
  ld19_viewer.py 输出: host_time_s,lidar_ts_ms,rpm,angle_deg,distance_mm,confidence
  capture_polar.py 输出: ts_ms,angle_deg,dist_mm,confidence

用法:
    python plot_csv.py --csv out/points.csv --out out --range 4000 --min-conf 20
"""
from __future__ import annotations

import argparse
import csv
import math
import os


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f)
        rows = list(rd)
    if not rows:
        return [], []
    cols = {c.strip().lower(): c for c in rows[0].keys()}

    def pick(*names):
        for n in names:
            if n in cols:
                return cols[n]
        return None

    c_ang = pick("angle_deg", "angle")
    c_dis = pick("distance_mm", "dist_mm", "distance", "dist")
    c_cnf = pick("confidence", "conf")
    if not c_ang or not c_dis:
        raise SystemExit(f"CSV 里找不到角度/距离列，实际列: {list(rows[0].keys())}")

    pts = []
    for r in rows:
        try:
            a = float(r[c_ang])
            d = float(r[c_dis])
            c = int(float(r[c_cnf])) if c_cnf and r[c_cnf] not in ("", None) else 255
        except (TypeError, ValueError):
            continue
        pts.append((a, d, c))
    return pts, list(rows[0].keys())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--out", default=None, help="输出目录，默认 CSV 同目录")
    ap.add_argument("--range", dest="rmax", type=float, default=6000.0)
    ap.add_argument("--min-conf", type=int, default=0)
    args = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    pts, header = load(args.csv)
    print(f"[plot] 读入 {len(pts)} 点，列: {header}")
    if not pts:
        raise SystemExit("没有有效点")

    good = [(a, d, c) for a, d, c in pts if c >= args.min_conf and 0 < d <= args.rmax]
    print(f"[plot] 有效 {len(good)} 点（conf>={args.min_conf}, d<={args.rmax}）")
    ds = [d for _, d, _ in good]
    print(f"[plot] 距离 min={min(ds):.0f} max={max(ds):.0f} avg={sum(ds)/len(ds):.0f} mm")

    bins = set(int(a) % 360 for a, _, _ in good)
    print(f"[plot] 角度覆盖 {len(bins)}/360 格 ({len(bins)/3.6:.1f}%)")

    outdir = args.out or os.path.dirname(os.path.abspath(args.csv))
    os.makedirs(outdir, exist_ok=True)

    th = [math.radians(a) for a, _, _ in good]
    r = [d for _, d, _ in good]

    fig = plt.figure(figsize=(9.5, 9.5))
    ax = fig.add_subplot(111, projection="polar")
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    ax.set_ylim(0, args.rmax)
    ax.set_title(f"LIDAR 360  {len(good)} pts  rmax={args.rmax:.0f}mm",
                 pad=20, fontsize=12)
    ax.scatter(th, r, s=4, c=r, cmap="turbo", alpha=0.9)
    p1 = os.path.join(outdir, "cloud_polar.png")
    fig.savefig(p1, dpi=130, bbox_inches="tight")
    print(f"[plot] -> {p1}")

    xs = [d * math.sin(math.radians(a)) for a, d, _ in good]
    ys = [d * math.cos(math.radians(a)) for a, d, _ in good]
    fig2, ax2 = plt.subplots(figsize=(9.5, 9.5))
    ax2.scatter(xs, ys, s=4, c=r, cmap="turbo", alpha=0.9)
    ax2.set_aspect("equal")
    ax2.grid(True, alpha=0.3)
    ax2.set_xlabel("x (mm)")
    ax2.set_ylabel("y (mm)")
    ax2.set_title(f"LIDAR 360 cartesian  {len(good)} pts", fontsize=12)
    p2 = os.path.join(outdir, "cloud_xy.png")
    fig2.savefig(p2, dpi=130, bbox_inches="tight")
    print(f"[plot] -> {p2}")


if __name__ == "__main__":
    main()
