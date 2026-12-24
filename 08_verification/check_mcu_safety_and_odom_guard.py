#!/usr/bin/env python3
"""H2 实板异常、急停锁存与防伪造里程计验证工具。

验证三项真机安全边界（连接真实 ESP32-S3 0.1.1-bench）：
- Case A（防伪造里程计 + 预览验证）：
  并发启动 mcu_bridge_node(forward_cmd_vel:=true) 与 odom_node，发送 /cmd_vel(0.2, 0.0)
  持续 3s，验证 MCU 进入 preview、feedback_valid=false、enabled=false、left_target_rpm > 25，
  同时 /odom 收到 0 帧、/tf 中 odom -> base_link 收到 0 帧。
- Case B（急停锁存 + 显式恢复）：
  发送 /mcu/stop 后等待 MCU 进入 stopped 且目标转速归零；随后 1.2s 内继续发送 /cmd_vel，
  验证桥接层保持 stopped_latched=true、session_active=false、MCU 保持 stopped 且目标为 0；
  随后发布 /mcu/resume，验证恢复 session_active=true、state 为 idle/disabled 且目标仍为 0。
- Case C（强杀断联超时保护 + 重启不恢复旧速度）：
  先发 /cmd_vel(0.2, 0.0) 进入 preview，随后对 mcu_bridge_node 进程树发 SIGKILL（绕过优雅 stop），
  静默等待 0.9s（> 500ms 固件超时看门狗），再重启 mcu_bridge_node（不再发 /cmd_vel），
  验证重启后建立新会话且目标转速为 0.0、未自动恢复旧预览速度。
"""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional


def _collect_tree_pids(root_pid: int) -> List[int]:
    """收集 root_pid 及其全部后代子进程 PID（用于穿透 ros2 run 包装进程）。"""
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


def _terminate_graceful(proc: Optional[subprocess.Popen]) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=6.0)
    except subprocess.TimeoutExpired:
        for pid in reversed(_collect_tree_pids(proc.pid)):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            _hard_kill_tree(proc)


def _hard_kill_tree(proc: Optional[subprocess.Popen]) -> None:
    """对进程树发送 SIGKILL（绕过优雅退出与 destroy_node stop），模拟异常崩溃。"""
    if proc is None:
        return
    pids = _collect_tree_pids(proc.pid)
    # 先杀子进程再杀父进程，避免残留独占串口的子进程
    for pid in reversed(pids):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        pass


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="H2 实板安全、急停锁存与防伪造里程计验证工具")
    parser.add_argument("--mcu-port", default="/dev/inspection_mcu", help="MCU 串口路径")
    parser.add_argument("--report-out", type=Path, default=None, help="JSON 报告输出路径")
    args = parser.parse_args(argv)

    import rclpy
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from std_msgs.msg import Bool, String
    from tf2_msgs.msg import TFMessage

    def spawn_mcu(log_path: Path) -> tuple:
        fh = log_path.open("w", encoding="utf-8")
        cmd = [
            "ros2", "run", "bot_driver", "mcu_bridge_node",
            "--ros-args",
            "-p", f"port:={args.mcu_port}",
            "-p", "baudrate:=115200",
            "-p", "heartbeat_hz:=10.0",
            "-p", "require_bench_mode:=true",
            "-p", "forward_cmd_vel:=true",
        ]
        return subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT), fh

    def spawn_odom(log_path: Path) -> tuple:
        fh = log_path.open("w", encoding="utf-8")
        cmd = ["ros2", "run", "bot_driver", "odom_node"]
        return subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT), fh

    rclpy.init()
    node = rclpy.create_node("h2_safety_guard_verifier")
    pub_cmd = node.create_publisher(Twist, "/cmd_vel", 10)
    pub_stop = node.create_publisher(String, "/mcu/stop", 10)
    pub_resume = node.create_publisher(String, "/mcu/resume", 10)

    statuses: List[Dict[str, Any]] = []
    connected_vals: List[bool] = []
    odom_msgs = 0
    odom_tf_msgs = 0

    def on_status(msg: String) -> None:
        try:
            statuses.append(json.loads(msg.data))
        except ValueError:
            pass

    def on_connected(msg: Bool) -> None:
        connected_vals.append(bool(msg.data))

    def on_odom(_msg: Odometry) -> None:
        nonlocal odom_msgs
        odom_msgs += 1

    def on_tf(msg: TFMessage) -> None:
        nonlocal odom_tf_msgs
        for tr in msg.transforms:
            if tr.header.frame_id == "odom" and tr.child_frame_id == "base_link":
                odom_tf_msgs += 1

    node.create_subscription(String, "/mcu/status", on_status, 50)
    node.create_subscription(Bool, "/mcu/connected", on_connected, 20)
    node.create_subscription(Odometry, "/odom", on_odom, 20)
    node.create_subscription(TFMessage, "/tf", on_tf, 50)

    def spin_for(duration_s: float, *, send_cmd: Optional[float] = None) -> None:
        end = time.monotonic() + duration_s
        last_cmd = 0.0
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.02)
            now = time.monotonic()
            if send_cmd is not None and now - last_cmd >= 0.2:
                last_cmd = now
                tw = Twist()
                tw.linear.x = float(send_cmd)
                tw.angular.z = 0.0
                pub_cmd.publish(tw)

    def wait_until(predicate, timeout_s: float, *, send_cmd: Optional[float] = None) -> bool:
        end = time.monotonic() + timeout_s
        last_cmd = 0.0
        while time.monotonic() < end:
            rclpy.spin_once(node, timeout_sec=0.02)
            now = time.monotonic()
            if send_cmd is not None and now - last_cmd >= 0.2:
                last_cmd = now
                tw = Twist()
                tw.linear.x = float(send_cmd)
                tw.angular.z = 0.0
                pub_cmd.publish(tw)
            if predicate():
                return True
        return predicate()

    mcu_proc = None
    mcu_fh = None
    odom_proc = None
    odom_fh = None
    report: Dict[str, Any] = {"passed": False, "cases": {}}

    try:
        # 启动 mcu_bridge_node 与 odom_node
        mcu_proc, mcu_fh = spawn_mcu(Path("/tmp/h2_guard_mcu_1.log"))
        odom_proc, odom_fh = spawn_odom(Path("/tmp/h2_guard_odom.log"))

        ready = wait_until(
            lambda: bool(statuses) and bool(statuses[-1].get("bridge", {}).get("session_active")),
            6.0,
        )

        # ==================== Case A: 防伪造里程计 + 预览验证 ====================
        idx_a0 = len(statuses)
        odom_a0 = odom_msgs
        tf_a0 = odom_tf_msgs
        spin_for(3.0, send_cmd=0.2)
        slice_a = statuses[idx_a0:]
        preview_frames_a = [s for s in slice_a if s.get("state") == "preview"]
        max_target_a = max((float(s.get("left_target_rpm", 0.0)) for s in slice_a), default=0.0)
        forged_in_a = any(
            s.get("feedback_valid") is not False
            or s.get("enabled") is not False
            or "left_rpm" in s
            or "right_rpm" in s
            for s in slice_a
        )
        case_a = {
            "ready": ready,
            "status_msgs": len(slice_a),
            "preview_frames": len(preview_frames_a),
            "max_left_target_rpm": round(max_target_a, 3),
            "forged_feedback_seen": forged_in_a,
            "odom_msgs": odom_msgs - odom_a0,
            "odom_tf_msgs": odom_tf_msgs - tf_a0,
            "passed": (
                ready
                and len(preview_frames_a) >= 5
                and max_target_a > 25.0
                and not forged_in_a
                and (odom_msgs - odom_a0) == 0
                and (odom_tf_msgs - tf_a0) == 0
            ),
        }
        report["cases"]["case_a_anti_forged_odom"] = case_a

        # ==================== Case B: 急停锁存 + 显式恢复 ====================
        stop_msg = String()
        stop_msg.data = "h2_guard_stop_latch_test"
        pub_stop.publish(stop_msg)

        stopped_ok = wait_until(
            lambda: bool(statuses)
            and statuses[-1].get("state") == "stopped"
            and float(statuses[-1].get("left_target_rpm", 1.0)) == 0.0
            and float(statuses[-1].get("right_target_rpm", 1.0)) == 0.0
            and bool(statuses[-1].get("bridge", {}).get("stopped_latched")),
            2.0,
        )

        # 锁存观察期 1.2s：持续发 /cmd_vel(0.2, 0.0)，必须全程保持 stopped 且不自动重握手
        idx_b_latch = len(statuses)
        spin_for(1.2, send_cmd=0.2)
        slice_b_latch = statuses[idx_b_latch:]
        latch_all_stopped = bool(slice_b_latch) and all(
            s.get("state") == "stopped"
            and float(s.get("left_target_rpm", 1.0)) == 0.0
            and float(s.get("right_target_rpm", 1.0)) == 0.0
            and bool(s.get("bridge", {}).get("stopped_latched")) is True
            and bool(s.get("bridge", {}).get("session_active")) is False
            for s in slice_b_latch
        )

        # 显式发送 /mcu/resume，等待重新握手完成且目标仍为 0
        resume_msg = String()
        resume_msg.data = "h2_guard_resume_test"
        pub_resume.publish(resume_msg)
        resumed_ok = wait_until(
            lambda: bool(statuses)
            and bool(statuses[-1].get("bridge", {}).get("session_active")) is True
            and bool(statuses[-1].get("bridge", {}).get("stopped_latched")) is False
            and statuses[-1].get("state") in ("idle", "disabled")
            and float(statuses[-1].get("left_target_rpm", 1.0)) == 0.0
            and float(statuses[-1].get("right_target_rpm", 1.0)) == 0.0,
            3.0,
        )
        resumed_last = statuses[-1] if statuses else {}
        case_b = {
            "stopped_ok": stopped_ok,
            "latch_window_status_msgs": len(slice_b_latch),
            "latch_all_stopped_and_zero": latch_all_stopped,
            "resumed_ok": resumed_ok,
            "resumed_state": resumed_last.get("state"),
            "resumed_left_target_rpm": resumed_last.get("left_target_rpm"),
            "resumed_right_target_rpm": resumed_last.get("right_target_rpm"),
            "passed": stopped_ok and latch_all_stopped and resumed_ok,
        }
        report["cases"]["case_b_stop_latch_and_resume"] = case_b

        # ==================== Case C: SIGKILL 强杀触发 MCU 超时保护 + 重启不恢复旧速度 ====================
        preview_before_kill = wait_until(
            lambda: bool(statuses)
            and statuses[-1].get("state") == "preview"
            and float(statuses[-1].get("left_target_rpm", 0.0)) > 25.0,
            2.5,
            send_cmd=0.2,
        )
        pre_kill_rpm = float(statuses[-1].get("left_target_rpm", 0.0)) if statuses else 0.0

        # 强杀 mcu_bridge_node 进程树（绕过 destroy_node 的 send_stop）
        _hard_kill_tree(mcu_proc)
        mcu_proc = None
        if mcu_fh is not None:
            mcu_fh.close()
            mcu_fh = None

        # 静默等待 0.9s（> MCU 500ms 心跳/指令超时保护阈值）
        spin_for(0.9, send_cmd=None)

        # 重启 mcu_bridge_node（不再发任何 /cmd_vel），核对首帧及建立新会话后的目标转速
        idx_c_restart = len(statuses)
        mcu_proc, mcu_fh = spawn_mcu(Path("/tmp/h2_guard_mcu_2.log"))
        reconnected_ok = wait_until(
            lambda: len(statuses) > idx_c_restart
            and bool(statuses[-1].get("bridge", {}).get("session_active")) is True,
            6.0,
        )
        # 重连后再观测 0.6s 确认目标持续为 0 且不恢复 preview
        spin_for(0.6, send_cmd=None)
        slice_c = statuses[idx_c_restart:]
        first_after_restart = slice_c[0] if slice_c else {}
        last_after_restart = slice_c[-1] if slice_c else {}
        all_zero_after_restart = bool(slice_c) and all(
            float(s.get("left_target_rpm", 1.0)) == 0.0
            and float(s.get("right_target_rpm", 1.0)) == 0.0
            and s.get("state") != "preview"
            for s in slice_c
        )
        # 检查是否观测到 MCU 超时归零后的非 preview 首态（fault/disabled/idle）且无伪造里程计
        case_c = {
            "preview_before_kill": preview_before_kill,
            "pre_kill_left_target_rpm": round(pre_kill_rpm, 3),
            "reconnected_ok": reconnected_ok,
            "post_restart_status_msgs": len(slice_c),
            "first_state_after_restart": first_after_restart.get("state"),
            "first_fault_code_after_restart": first_after_restart.get("fault_code"),
            "final_state_after_restart": last_after_restart.get("state"),
            "all_zero_and_not_preview_after_restart": all_zero_after_restart,
            "total_odom_msgs_entire_run": odom_msgs,
            "total_odom_tf_msgs_entire_run": odom_tf_msgs,
            "passed": (
                preview_before_kill
                and reconnected_ok
                and all_zero_after_restart
                and odom_msgs == 0
                and odom_tf_msgs == 0
            ),
        }
        report["cases"]["case_c_sigkill_timeout_and_restart"] = case_c

        # 收尾发 stop
        fin_stop = String()
        fin_stop.data = "h2_guard_complete"
        pub_stop.publish(fin_stop)
        spin_for(0.4)

        report["passed"] = all(c["passed"] for c in report["cases"].values())
    finally:
        _terminate_graceful(mcu_proc)
        _terminate_graceful(odom_proc)
        if mcu_fh is not None:
            mcu_fh.close()
        if odom_fh is not None:
            odom_fh.close()
        node.destroy_node()
        rclpy.try_shutdown()

    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
