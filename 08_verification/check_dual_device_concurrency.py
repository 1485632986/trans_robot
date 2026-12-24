#!/usr/bin/env python3
"""H4 可复用双设备（雷达 ROS 节点 + MCU ROS 节点）同域并发验收工具。

设计要点：
1. 在同一 ROS 2 图下分别启动两个独立子进程：
   - `ros2 run bot_driver lidar_node`（支持配置端口与 send_start）；
   - `ros2 run bot_driver mcu_bridge_node`（独立进程，10Hz 心跳、ACK 校验、严禁伪造轮速）；
2. 本工具作为同域 ROS 2 观测节点，同时订阅 `/scan`、`/mcu/status`、`/mcu/connected`，
   可选按固定节拍向 `/cmd_vel` 发布受控低速预览指令（`--preview-cmd`），并在结束前发布 `/mcu/stop`；
3. 周期性采样两个独立节点的 CPU 占比与 RSS 内存（读 `/proc/<pid>/stat` 与 `/proc/<pid>/status`）；
4. 退出时优雅发送 SIGINT 终止两个子进程、释放串口并输出结构化 JSON 报告。
"""

import argparse
import json
import math
import os
from pathlib import Path
import signal
from statistics import median
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple


def _collect_tree_pids(root_pid: int) -> List[int]:
    """收集 root_pid 及其所有后代子进程 PID（用于穿透 ros2 run 包装进程）。"""
    pids = [root_pid]
    children_map: Dict[int, List[int]] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat_text = (entry / "stat").read_text(encoding="utf-8")
            rparen = stat_text.rfind(")")
            ppid = int(stat_text[rparen + 2:].split()[1])
            children_map.setdefault(ppid, []).append(int(entry.name))
        except (OSError, IndexError, ValueError):
            continue
    queue = [root_pid]
    while queue:
        cur = queue.pop(0)
        for ch in children_map.get(cur, []):
            pids.append(ch)
            queue.append(ch)
    return pids


def _read_proc_cpu_rss(pid: int) -> Tuple[Optional[float], Optional[float]]:
    """读取指定进程树的累计 CPU 时间（秒）与总 RSS 内存（MiB）。"""
    clk_tck = os.sysconf(os.sysconf_names["SC_CLK_TCK"])
    total_cpu = 0.0
    total_rss_kb = 0
    found = False
    for p in _collect_tree_pids(pid):
        try:
            stat_text = Path(f"/proc/{p}/stat").read_text(encoding="utf-8")
            rparen = stat_text.rfind(")")
            fields = stat_text[rparen + 2:].split()
            total_cpu += (int(fields[11]) + int(fields[12])) / float(clk_tck)
            for line in Path(f"/proc/{p}/status").read_text(encoding="utf-8").splitlines():
                if line.startswith("VmRSS:"):
                    total_rss_kb += int(line.split()[1])
                    break
            found = True
        except (OSError, IndexError, ValueError):
            continue
    if not found:
        return None, None
    return total_cpu, total_rss_kb / 1024.0


def _parse_lidar_log_counters(log_path: Path) -> Dict[str, int]:
    """从 lidar_node 输出日志中解析最新 packets/crc_errors/dropped/overlaps 计数。"""
    out = {"packets": 0, "crc_errors": 0, "dropped": 0, "overlaps": 0}
    if not log_path.exists():
        return out
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "scans=" in line and "packets=" in line:
            for token in line.split():
                for key in out:
                    prefix = f"{key}="
                    if token.startswith(prefix):
                        try:
                            out[key] = int(token[len(prefix):])
                        except ValueError:
                            pass
    return out


def _terminate_proc(proc: Optional[subprocess.Popen], name: str) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=8.0)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="H4 雷达 + MCU 双 ROS 2 节点同域并发验收工具")
    parser.add_argument("--lidar-port", required=True, help="雷达串口路径（如 /dev/inspection_lidar）")
    parser.add_argument("--mcu-port", required=True, help="MCU 串口路径（如 /dev/inspection_mcu）")
    parser.add_argument("--duration", type=float, default=60.0, help="并发观测持续时长（秒）")
    parser.add_argument("--send-start", action="store_true", help="启动雷达时发送启动帧")
    parser.add_argument("--preview-cmd", action="store_true", help="并发期间向 /cmd_vel 发送 5Hz 受控预览指令")
    parser.add_argument("--report-out", type=Path, default=None, help="JSON 报告保存路径")
    parser.add_argument("--scan-ndjson-out", type=Path, default=None, help="可选保存收到的 /scan 精简流用于离线复查")
    args = parser.parse_args(argv)

    import rclpy
    from geometry_msgs.msg import Twist
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import Bool, String

    lidar_log = Path("/tmp/h4_lidar_node.log")
    mcu_log = Path("/tmp/h4_mcu_bridge.log")
    lidar_fh = lidar_log.open("w", encoding="utf-8")
    mcu_fh = mcu_log.open("w", encoding="utf-8")

    lidar_cmd = [
        "ros2", "run", "bot_driver", "lidar_node",
        "--ros-args",
        "-p", f"port:={args.lidar_port}",
        "-p", f"send_start:={'true' if args.send_start else 'false'}",
    ]
    mcu_cmd = [
        "ros2", "run", "bot_driver", "mcu_bridge_node",
        "--ros-args",
        "-p", f"port:={args.mcu_port}",
        "-p", "baudrate:=115200",
        "-p", "heartbeat_hz:=10.0",
        "-p", "require_bench_mode:=true",
        "-p", f"forward_cmd_vel:={'true' if args.preview_cmd else 'false'}",
    ]

    lidar_proc = subprocess.Popen(lidar_cmd, stdout=lidar_fh, stderr=subprocess.STDOUT)
    mcu_proc = subprocess.Popen(mcu_cmd, stdout=mcu_fh, stderr=subprocess.STDOUT)

    rclpy.init()
    node = rclpy.create_node("dual_concurrency_observer")
    pub_cmd = node.create_publisher(Twist, "/cmd_vel", 10)
    pub_stop = node.create_publisher(String, "/mcu/stop", 10)

    scan_stamps_ns: List[int] = []
    scan_arrivals_mono: List[float] = []
    scan_valid_counts: List[int] = []
    mcu_statuses: List[dict] = []
    mcu_connected_states: List[bool] = []
    forged_feedback_seen = False
    preview_sent = 0
    ndjson_fh = args.scan_ndjson_out.open("w", encoding="utf-8") if args.scan_ndjson_out else None

    def on_scan(msg: LaserScan) -> None:
        now_m = time.monotonic()
        stamp_ns = msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec
        scan_stamps_ns.append(stamp_ns)
        scan_arrivals_mono.append(now_m)
        valid = sum(1 for r in msg.ranges if math.isfinite(r) and msg.range_min <= r <= msg.range_max)
        scan_valid_counts.append(valid)
        if ndjson_fh is not None:
            rec = {
                "stamp_ns": stamp_ns,
                "frame": msg.header.frame_id,
                "start": msg.angle_min,
                "step": msg.angle_increment,
                "mm": [round(r * 1000) if math.isfinite(r) and msg.range_min <= r <= msg.range_max else None for r in msg.ranges],
            }
            ndjson_fh.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def on_mcu_status(msg: String) -> None:
        nonlocal forged_feedback_seen
        try:
            data = json.loads(msg.data)
        except ValueError:
            return
        if data.get("feedback_valid") is False and ("left_rpm" in data or "right_rpm" in data):
            forged_feedback_seen = True
        mcu_statuses.append(data)

    def on_mcu_connected(msg: Bool) -> None:
        mcu_connected_states.append(bool(msg.data))

    node.create_subscription(LaserScan, "/scan", on_scan, qos_profile_sensor_data)
    node.create_subscription(String, "/mcu/status", on_mcu_status, 20)
    node.create_subscription(Bool, "/mcu/connected", on_mcu_connected, 10)

    t_wall_start = time.monotonic()
    lidar_cpu0, _ = _read_proc_cpu_rss(lidar_proc.pid)
    mcu_cpu0, _ = _read_proc_cpu_rss(mcu_proc.pid)
    lidar_rss_max = 0.0
    mcu_rss_max = 0.0
    last_cmd_mono = 0.0
    last_proc_sample = 0.0

    try:
        # 先等待最多 6s 让两个节点就绪
        warmup_end = time.monotonic() + 6.0
        while time.monotonic() < warmup_end:
            rclpy.spin_once(node, timeout_sec=0.05)
            if lidar_proc.poll() is not None or mcu_proc.poll() is not None:
                break
            if scan_stamps_ns and any(mcu_connected_states):
                break

        # 正式观测窗口（清零预热计数前的起算基线）
        t_obs_start = time.monotonic()
        lidar_cpu_start, _ = _read_proc_cpu_rss(lidar_proc.pid)
        mcu_cpu_start, _ = _read_proc_cpu_rss(mcu_proc.pid)
        obs_end = t_obs_start + args.duration

        while time.monotonic() < obs_end:
            rclpy.spin_once(node, timeout_sec=0.02)
            now = time.monotonic()
            if lidar_proc.poll() is not None or mcu_proc.poll() is not None:
                break
            if args.preview_cmd and now - last_cmd_mono >= 0.2:
                last_cmd_mono = now
                tw = Twist()
                tw.linear.x = 0.2 if (preview_sent % 2 == 0) else 0.1
                tw.angular.z = 0.0
                pub_cmd.publish(tw)
                preview_sent += 1
            if now - last_proc_sample >= 2.0:
                last_proc_sample = now
                _, lr = _read_proc_cpu_rss(lidar_proc.pid)
                _, mr = _read_proc_cpu_rss(mcu_proc.pid)
                if lr is not None:
                    lidar_rss_max = max(lidar_rss_max, lr)
                if mr is not None:
                    mcu_rss_max = max(mcu_rss_max, mr)

        # 收尾发 /mcu/stop 使 MCU 归零并进入 stopped
        stop_msg = String()
        stop_msg.data = "h4_concurrency_complete"
        pub_stop.publish(stop_msg)
        for _ in range(15):
            rclpy.spin_once(node, timeout_sec=0.05)

        t_obs_end = time.monotonic()
        lidar_cpu_end, _ = _read_proc_cpu_rss(lidar_proc.pid)
        mcu_cpu_end, _ = _read_proc_cpu_rss(mcu_proc.pid)
    finally:
        lidar_alive_at_end = lidar_proc.poll() is None
        mcu_alive_at_end = mcu_proc.poll() is None
        _terminate_proc(lidar_proc, "lidar_node")
        _terminate_proc(mcu_proc, "mcu_bridge_node")
        lidar_fh.close()
        mcu_fh.close()
        if ndjson_fh is not None:
            ndjson_fh.close()
        node.destroy_node()
        rclpy.try_shutdown()

    elapsed_obs = max(0.001, t_obs_end - t_obs_start)
    lidar_cpu_pct = (
        round(((lidar_cpu_end - lidar_cpu_start) / elapsed_obs) * 100.0, 2)
        if (lidar_cpu_start is not None and lidar_cpu_end is not None) else None
    )
    mcu_cpu_pct = (
        round(((mcu_cpu_end - mcu_cpu_start) / elapsed_obs) * 100.0, 2)
        if (mcu_cpu_start is not None and mcu_cpu_end is not None) else None
    )

    lidar_counters = _parse_lidar_log_counters(lidar_log)
    scan_dts_ms = [(b - a) / 1e6 for a, b in zip(scan_stamps_ns, scan_stamps_ns[1:])]
    scan_dur_s = (scan_stamps_ns[-1] - scan_stamps_ns[0]) / 1e9 if len(scan_stamps_ns) > 1 else 0.0
    scan_hz = (len(scan_stamps_ns) - 1) / scan_dur_s if scan_dur_s > 0 else 0.0

    last_mcu = mcu_statuses[-1] if mcu_statuses else {}
    bridge_stats = last_mcu.get("bridge", {}) if isinstance(last_mcu, dict) else {}

    passed = (
        lidar_alive_at_end
        and mcu_alive_at_end
        and len(scan_stamps_ns) >= max(10, int(args.duration * 6.0))
        and lidar_counters["crc_errors"] == 0
        and lidar_counters["dropped"] == 0
        and len(mcu_statuses) >= max(10, int(args.duration * 5.0))
        and not forged_feedback_seen
        and last_mcu.get("feedback_valid") is False
        and last_mcu.get("enabled") is False
        and bridge_stats.get("ack_timeouts", 0) == 0
        and bridge_stats.get("ack_rejected", 0) == 0
    )

    report = {
        "passed": passed,
        "duration_s": round(elapsed_obs, 2),
        "total_wall_s": round(time.monotonic() - t_wall_start, 2),
        "lidar": {
            "alive_at_end": lidar_alive_at_end,
            "scans_received": len(scan_stamps_ns),
            "rate_hz": round(scan_hz, 4),
            "max_stamp_gap_ms": round(max(scan_dts_ms), 2) if scan_dts_ms else None,
            "valid_bins_min": min(scan_valid_counts) if scan_valid_counts else 0,
            "valid_bins_median": int(median(scan_valid_counts)) if scan_valid_counts else 0,
            "valid_bins_max": max(scan_valid_counts) if scan_valid_counts else 0,
            "log_counters": lidar_counters,
            "cpu_pct": lidar_cpu_pct,
            "rss_max_mib": round(lidar_rss_max, 2),
        },
        "mcu": {
            "alive_at_end": mcu_alive_at_end,
            "status_msgs": len(mcu_statuses),
            "connected_seen": any(mcu_connected_states),
            "preview_cmds_sent": preview_sent,
            "forged_feedback_seen": forged_feedback_seen,
            "final_state": last_mcu.get("state"),
            "final_enabled": last_mcu.get("enabled"),
            "final_feedback_valid": last_mcu.get("feedback_valid"),
            "final_fault_code": last_mcu.get("fault_code"),
            "final_left_target_rpm": last_mcu.get("left_target_rpm"),
            "final_right_target_rpm": last_mcu.get("right_target_rpm"),
            "bridge_stats": bridge_stats,
            "cpu_pct": mcu_cpu_pct,
            "rss_max_mib": round(mcu_rss_max, 2),
        },
    }

    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.report_out is not None:
        args.report_out.write_text(text + "\n", encoding="utf-8")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
