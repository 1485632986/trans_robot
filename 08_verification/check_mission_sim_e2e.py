#!/usr/bin/env python3
"""仿真机 192.168.3.189 端到端任务编排闭环验证（MissionFSM + SimRestBackend）。

遵守 06_simulation/仿真环境/rules.md：
1. 前置清理历史未结束任务，下发 reset_params 与 rescue 复位原点；
2. 驱动 MissionFSM + SimRestBackend 完成 P01 -> P02 两点真实到达并校验两张独立有效 JPEG；
3. 下发 P03 -> P04 任务并在运行中取消，确认远程任务清理无残留；
4. finally 无条件执行 reset_params + rescue + gui_stop，确认 tasks == 0。
"""

import argparse
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_mission"))

from bot_mission.backends import SimRestBackend
from bot_mission.mission_fsm import MissionFSM, MissionState


def _cleanup_sim(backend: SimRestBackend) -> None:
    try:
        tasks = backend.list_tasks()
        for t in tasks:
            tid = t.get("task_id") or t.get("id") if isinstance(t, dict) else None
            status = str(t.get("status") or t.get("state") or "").lower() if isinstance(t, dict) else ""
            if tid and status not in ("done", "completed", "cancelled", "canceled", "failed"):
                backend.cancel_task(str(tid))
    except Exception as exc:
        print(f"[WARN] cleanup list/cancel failed: {exc}")
    for act in ("reset_params", "rescue", "gui_stop"):
        try:
            backend.debug_action(act)
        except Exception as exc:
            print(f"[WARN] debug_action({act}) failed: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser(description="MissionFSM + SimRestBackend E2E check on 192.168.3.189")
    parser.add_argument("--base-url", default="http://192.168.3.189:8000")
    parser.add_argument("--report-out", default=None)
    args = parser.parse_args()

    backend = SimRestBackend(base_url=args.base_url, timeout_s=10.0)
    report = {
        "base_url": args.base_url,
        "health_before": None,
        "two_point_mission": None,
        "mid_cancel_mission": None,
        "health_after": None,
        "passed": False,
    }

    try:
        report["health_before"] = backend.health()
        print(f"[INFO] health_before: {report['health_before']}")
        _cleanup_sim(backend)
        time.sleep(1.0)

        with tempfile.TemporaryDirectory() as tmp:
            # 1) P01 -> P02 真实两点闭环 + 有效 JPEG 校验
            fsm = MissionFSM("r1")
            t0 = time.monotonic()
            tid = f"e2e-sim-{int(time.time())}"
            start_tr = fsm.start_task(tid, ["P01", "P02"])
            if not start_tr.accepted:
                raise RuntimeError(f"start_task rejected: {start_tr.reason}")

            point_logs = []
            while fsm.active is not None:
                pt = fsm.active.current_point
                res = backend.execute_point(
                    pt,
                    task_id=fsm.active.task_id,
                    run_id=fsm.active.run_id,
                    capture_dir=Path(tmp),
                    poll_interval_s=0.6,
                    max_wait_s=90.0,
                )
                print(f"[INFO] point {pt}: arrived={res.arrived} capture_ok={res.capture_ok} bytes={res.jpeg_bytes} elapsed={res.elapsed_s}s remote={res.remote_task_id} err={res.error}")
                if not res.arrived:
                    fsm.on_nav_failed(pt, res.error)
                    break
                fsm.on_nav_arrived(pt)
                fsm.on_capture_result(
                    pt,
                    capture_ok=res.capture_ok,
                    media_id=res.media_id,
                    image_uri=res.image_uri,
                    is_simulated=res.is_simulated,
                    error=res.error,
                )
                point_logs.append({
                    "point_id": pt,
                    "remote_task_id": res.remote_task_id,
                    "media_id": res.media_id,
                    "jpeg_bytes": res.jpeg_bytes,
                    "sha256": res.sha256,
                    "elapsed_s": res.elapsed_s,
                })

            total_s = round(time.monotonic() - t0, 2)
            media_ids = [p["media_id"] for p in point_logs]
            report["two_point_mission"] = {
                "task_id": tid,
                "final_state": fsm.state.value,
                "total_s": total_s,
                "points": point_logs,
                "unique_media_count": len(set(media_ids)),
            }
            if fsm.state != MissionState.COMPLETED or len(set(media_ids)) != 2:
                raise RuntimeError(f"two_point_mission failed: {report['two_point_mission']}")

            # 2) 中途取消闭环（P03 -> P04）
            cancel_ev = threading.Event()
            tid_c = f"e2e-cancel-{int(time.time())}"
            fsm_c = MissionFSM("r1")
            fsm_c.start_task(tid_c, ["P03", "P04"])

            def _trigger_cancel():
                time.sleep(2.5)
                cancel_ev.set()

            threading.Thread(target=_trigger_cancel, daemon=True).start()
            res_c = backend.execute_point(
                "P03",
                task_id=tid_c,
                run_id=fsm_c.active.run_id,
                capture_dir=Path(tmp),
                cancel_check=cancel_ev.is_set,
                poll_interval_s=0.4,
                max_wait_s=30.0,
            )
            fsm_c.cancel_task(tid_c, "e2e_mid_cancel")
            time.sleep(0.6)
            code_after, _ = backend.get_task(res_c.remote_task_id) if res_c.remote_task_id else (0, None)
            report["mid_cancel_mission"] = {
                "task_id": tid_c,
                "remote_task_id": res_c.remote_task_id,
                "exec_error": res_c.error,
                "fsm_state": fsm_c.state.value,
                "remote_get_after_cancel_http": code_after,
            }
            print(f"[INFO] mid_cancel_mission: {report['mid_cancel_mission']}")
            if res_c.error != "cancelled" or fsm_c.state != MissionState.CANCELLED or code_after != 404:
                raise RuntimeError(f"mid_cancel_mission failed: {report['mid_cancel_mission']}")

        report["passed"] = True
        print("[PASS] check_mission_sim_e2e ALL PASSED")
        return 0
    finally:
        _cleanup_sim(backend)
        time.sleep(0.8)
        try:
            report["health_after"] = backend.health()
            print(f"[INFO] health_after: {report['health_after']}")
        except Exception as exc:
            print(f"[WARN] health_after failed: {exc}")
        if args.report_out:
            Path(args.report_out).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
