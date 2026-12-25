#!/usr/bin/env python3
"""RK3588 真机全栈安全控制链闭环验证工具（无电机 0.1.1-bench 台架）。

在 RK3588 ARM64 ROS 2 Jazzy 容器内同域并发拉起真实硬件与安全控制全栈：
- lidar_node (/dev/inspection_lidar -> /scan)
- mcu_bridge_node (/dev/inspection_mcu, forward_cmd_vel:=true -> /mcu/status, /mcu/connected)
- cmd_vel_mux_node (/cmd_vel_teleop + /cmd_vel_nav -> /cmd_vel_muxed)
- safety_supervisor_node (/cmd_vel_muxed + /scan + /mcu/* -> /cmd_vel + /mcu/stop)
- mission_node (/mission/state)

真机验证 3 项核心闭环：
1. Case 1（真实硬件链路 + 安全监督与后退脱困）：
   持续向 /cmd_vel_nav 发布 0.20 m/s，观测 /safety/status 与真实 ESP32-S3 /mcu/status：
   - 若前向空旷（clear/slowdown），验证真实 MCU 进入 preview 且 left_target_rpm > 0；
   - 若实机周围本就有近距障碍（stop_obstacle），验证前进被安全监督阻断（0.0），
     且随后发 -0.15 m/s 后退脱困指令能穿透驱动真实 MCU 进入负向 preview（left_target_rpm < -15）。
2. Case 2（人工点动优先级抢占 Nav2）：
   同时向 /cmd_vel_nav 与 /cmd_vel_teleop 发指令，确认 /cmd_vel_mux/active_source == "teleop"。
3. Case 3（真实雷达断流触发安全急停锁存）：
   对 lidar_node 进程树发 SIGKILL 模拟雷达断流，等待 > 0.8s，确认 safety_supervisor
   进入 latched_fault(scan_timeout) 并自动发布 /mcu/stop，真实 ESP32-S3 切入 stopped 锁存态
   且目标归零（0.0 / 0.0）；继续发 /cmd_vel_nav 1.0s 仍保持 stopped 且无伪造轮速。
"""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time
from typing import Any, Dict, List, Optional


def _collect_tree_pids(root_pid: int) -> List[int]:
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


def _hard_kill_tree(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    for pid in reversed(_collect_tree_pids(proc.pid)):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        pass


def _terminate_graceful(proc: Optional[subprocess.Popen]) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=6.0)
    except subprocess.TimeoutExpired:
        _hard_kill_tree(proc)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="RK3588 真机安全控制链全栈闭环验证")
    parser.add_argument("--lidar-port", default="/dev/inspection_lidar")
    parser.add_argument("--mcu-port", default="/dev/inspection_mcu")
    parser.add_argument("--send-start", action="store_true", help="向雷达发送启动帧")
    parser.add_argument("--report-out", type=Path, default=None)
    args = parser.parse_args(argv)

    import rclpy
    from geometry_msgs.msg import Twist
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import Bool, String

    procs: Dict[str, subprocess.Popen] = {}
    fhs: List[Any] = []

    def spawn(name: str, cmd: List[str]) -> subprocess.Popen:
        fh = Path(f"/tmp/rk_live_{name}.log").open("w", encoding="utf-8")
        fhs.append(fh)
        p = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT)
        procs[name] = p
        return p

    rclpy.init()
    node = rclpy.create_node("rk3588_live_safety_chain_verifier")
    pub_nav = node.create_publisher(Twist, "/cmd_vel_nav", 10)
    pub_teleop = node.create_publisher(Twist, "/cmd_vel_teleop", 10)
    pub_stop = node.create_publisher(String, "/mcu/stop", 10)

    scans = 0
    mcu_statuses: List[Dict[str, Any]] = []
    safety_statuses: List[Dict[str, Any]] = []
    mux_sources: List[str] = []
    mission_states: List[Dict[str, Any]] = []
    forged_seen = False

    def on_scan(_msg: LaserScan) -> None:
        nonlocal scans
        scans += 1

    def on_mcu_status(msg: String) -> None:
        nonlocal forged_seen
        try:
            data = json.loads(msg.data)
        except ValueError:
            return
        if data.get("feedback_valid") is not False or "left_rpm" in data or "right_rpm" in data:
            forged_seen = True
        mcu_statuses.append(data)

    def on_safety_status(msg: String) -> None:
        try:
            safety_statuses.append(json.loads(msg.data))
        except ValueError:
            pass

    def on_mux_source(msg: String) -> None:
        mux_sources.append(msg.data)

    def on_mission_state(msg: String) -> None:
        try:
            mission_states.append(json.loads(msg.data))
        except ValueError:
            pass

    node.create_subscription(LaserScan, "/scan", on_scan, qos_profile_sensor_data)
    node.create_subscription(String, "/mcu/status", on_mcu_status, 50)
    node.create_subscription(String, "/safety/status", on_safety_status, 20)
    node.create_subscription(String, "/cmd_vel_mux/active_source", on_mux_source, 20)
    node.create_subscription(String, "/mission/state", on_mission_state, 10)

    def spin_send(duration_s: float, *, nav_v: Optional[float] = None, teleop_v: Optional[float] = None) -> None:
        end = time.monotonic() + duration_s
        last_pub = 0.0
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.02)
            now = time.monotonic()
            if now - last_pub >= 0.1:
                last_pub = now
                if nav_v is not None:
                    t = Twist()
                    t.linear.x = float(nav_v)
                    pub_nav.publish(t)
                if teleop_v is not None:
                    t = Twist()
                    t.linear.x = float(teleop_v)
                    pub_teleop.publish(t)

    report: Dict[str, Any] = {"passed": False, "cases": {}}

    try:
        spawn("lidar", ["ros2", "run", "bot_driver", "lidar_node", "--ros-args", "-p", f"port:={args.lidar_port}", "-p", f"send_start:={'true' if args.send_start else 'false'}"])
        spawn("mcu", ["ros2", "run", "bot_driver", "mcu_bridge_node", "--ros-args", "-p", f"port:={args.mcu_port}", "-p", "baudrate:=115200", "-p", "heartbeat_hz:=10.0", "-p", "require_bench_mode:=true", "-p", "forward_cmd_vel:=true"])
        spawn("mux", ["ros2", "run", "bot_driver", "cmd_vel_mux_node"])
        spawn("safety", ["ros2", "run", "bot_driver", "safety_supervisor_node"])
        spawn("mission", ["ros2", "run", "bot_mission", "mission_node", "--ros-args", "-p", "backend_mode:=dry_run"])

        # 预热最多 8s：等待真实雷达 /scan、MCU session_active、safety_status 与 mission_state 全部上线
        t_warm = time.monotonic() + 8.0
        while time.monotonic() < t_warm:
            rclpy.spin_once(node, timeout_sec=0.05)
            if (
                scans >= 5
                and mcu_statuses
                and mcu_statuses[-1].get("bridge", {}).get("session_active") is True
                and safety_statuses
                and not safety_statuses[-1].get("latched", True)
                and mission_states
            ):
                break

        ready = (
            scans >= 5
            and bool(mcu_statuses)
            and mcu_statuses[-1].get("bridge", {}).get("session_active") is True
            and bool(safety_statuses)
            and safety_statuses[-1].get("latched") is False
            and bool(mission_states)
        )

        # ==================== Case 1: 真实安全控制链前向/脱困验证 ====================
        idx_s1 = len(safety_statuses)
        idx_m1 = len(mcu_statuses)
        spin_send(2.0, nav_v=0.20)
        saf_slice1 = safety_statuses[idx_s1:]
        mcu_slice1 = mcu_statuses[idx_m1:]
        last_saf1 = saf_slice1[-1] if saf_slice1 else {}
        zone1 = str(last_saf1.get("zone", "unknown"))
        front_min1 = last_saf1.get("front_min_m")
        max_fwd_rpm = max((float(s.get("left_target_rpm", 0.0)) for s in mcu_slice1), default=0.0)

        reverse_tested = False
        min_rev_rpm = 0.0
        if zone1 == "stop_obstacle":
            # 实机台架周围若有近距障碍（<=0.35m），前进必须被阻断为 0，后退脱困 -0.15 m/s 必须透传
            idx_rev = len(mcu_statuses)
            spin_send(1.8, nav_v=-0.15)
            rev_slice = mcu_statuses[idx_rev:]
            min_rev_rpm = min((float(s.get("left_target_rpm", 0.0)) for s in rev_slice), default=0.0)
            reverse_tested = True
            case1_ok = ready and max_fwd_rpm == 0.0 and min_rev_rpm < -15.0
        else:
            # 前向空旷或减速区：验证前进指令经 mux -> safety -> mcu_bridge 驱动真实 ESP32 进入 preview
            case1_ok = ready and max_fwd_rpm > 5.0

        report["cases"]["case1_live_nav_and_safety_zone"] = {
            "ready": ready,
            "scans_at_warmup": scans,
            "mission_initial_state": mission_states[0].get("mission_state") if mission_states else None,
            "observed_zone": zone1,
            "front_min_m": front_min1,
            "max_fwd_left_target_rpm": round(max_fwd_rpm, 3),
            "reverse_escape_tested": reverse_tested,
            "min_rev_left_target_rpm": round(min_rev_rpm, 3),
            "passed": case1_ok,
        }

        # ==================== Case 2: 人工点动抢占 Nav2 ====================
        idx_mux2 = len(mux_sources)
        spin_send(1.0, nav_v=0.15, teleop_v=-0.10)
        mux_slice2 = mux_sources[idx_mux2:]
        teleop_won = "teleop" in mux_slice2
        report["cases"]["case2_teleop_preempts_nav"] = {
            "observed_sources": sorted(set(mux_slice2)),
            "teleop_won": teleop_won,
            "passed": teleop_won,
        }

        # ==================== Case 3: 强杀 lidar_node 模拟雷达断流 -> 自动触发 /mcu/stop 锁存 ====================
        _hard_kill_tree(procs["lidar"])
        spin_send(1.6, nav_v=0.20)
        last_saf3 = safety_statuses[-1] if safety_statuses else {}
        idx_m3 = len(mcu_statuses)
        # 锁存后再持续发 1.0s nav 指令，确认真实 ESP32 始终保持 stopped 且目标为 0.0
        spin_send(1.0, nav_v=0.20)
        mcu_slice3 = mcu_statuses[idx_m3:]
        all_stopped_zero = bool(mcu_slice3) and all(
            s.get("state") == "stopped"
            and float(s.get("left_target_rpm", 1.0)) == 0.0
            and float(s.get("right_target_rpm", 1.0)) == 0.0
            and bool(s.get("bridge", {}).get("stopped_latched")) is True
            for s in mcu_slice3
        )
        report["cases"]["case3_lidar_loss_triggers_mcu_stop_latch"] = {
            "safety_zone": last_saf3.get("zone"),
            "safety_reason": last_saf3.get("reason"),
            "safety_latched": last_saf3.get("latched"),
            "post_latch_mcu_frames": len(mcu_slice3),
            "all_stopped_zero_and_latched": all_stopped_zero,
            "forged_feedback_seen": forged_seen,
            "passed": (
                last_saf3.get("latched") is True
                and last_saf3.get("reason") == "scan_timeout"
                and all_stopped_zero
                and not forged_seen
            ),
        }

        stop_msg = String()
        stop_msg.data = "rk_live_safety_complete"
        pub_stop.publish(stop_msg)
        spin_send(0.3)

        report["passed"] = all(c["passed"] for c in report["cases"].values())
    finally:
        for p in procs.values():
            _terminate_graceful(p)
        for fh in fhs:
            try:
                fh.close()
            except Exception:
                pass
        node.destroy_node()
        rclpy.try_shutdown()

    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
