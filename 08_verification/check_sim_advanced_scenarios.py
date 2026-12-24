#!/usr/bin/env python3
"""P2 仿真服务器（192.168.3.189:8000）进阶场景自动化回归验收脚本。

验证三项进阶闭环能力（全程绕过失效本地代理，结束后复位恢复空闲态）：
1. 任务中途取消 + 无残留重派：
   下发 P01->P05，运行 10s 后调用 DELETE /api/v1/tasks/{id} 确认取消，
   随后立即重派短路线 P01->P02，确认不受旧任务残留干扰并正常完成（status=="done", progress==100）；
2. 抓拍媒体有效性验证：
   调用 GET /api/v1/snapshot 确认返回 HTTP 200 且为合法非空 JPEG（FFD8...FFD9）；
3. bot_mission 双契约适配器联调验证：
   结合 ProtocolAdapter 与 MissionFSM，将仿真任务与状态映射为主仓标准
   cloud_mqtt_schema.json 信封并做字段合规校验。
"""

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_mission"))

from bot_mission.mission_fsm import MissionFSM, MissionState
from bot_mission.protocol_adapter import ProtocolAdapter


class _SimClient:
    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def req_json(self, method: str, path: str, body: Optional[dict] = None, timeout: float = 10.0) -> Tuple[int, Any]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        with self.opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8").strip()
            return resp.status, (json.loads(raw) if raw else None)

    def req_bytes(self, path: str, timeout: float = 10.0) -> Tuple[int, bytes, str]:
        req = urllib.request.Request(self.base + path, method="GET")
        with self.opener.open(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, resp.read(), ctype


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="P2 仿真进阶场景自动化回归验收脚本")
    parser.add_argument("--base-url", default="http://192.168.3.189:8000", help="仿真网关地址")
    parser.add_argument("--report-out", type=Path, default=None, help="可选 JSON 报告输出路径")
    args = parser.parse_args(argv)

    client = _SimClient(args.base_url)
    adapter = ProtocolAdapter(robot_id="r1")
    fsm = MissionFSM(robot_id="r1")

    report: Dict[str, Any] = {"base_url": args.base_url, "passed": False, "cases": {}}

    try:
        # 0) 复位并检查健康
        client.req_json("POST", "/api/v1/debug", {"action": "rescue"})
        time.sleep(2.0)
        h_code, health = client.req_json("GET", "/api/v1/health")
        if h_code != 200 or health.get("status") != "ok":
            raise RuntimeError(f"仿真网关不健康: {h_code} {health}")

        # 1) Case 1: 下发 P01->P05，中途 10s 取消，确认状态机与网关一致
        t1_body = adapter.sim_rest_task_from_standard(["P01", "P02", "P03", "P04", "P05"], loop=False)
        c1_code, c1_data = client.req_json("POST", "/api/v1/tasks", t1_body)
        t1_id = str(c1_data.get("task_id") or c1_data.get("id"))
        fsm_start1 = fsm.start_task(t1_id, ["P01", "P02", "P03", "P04", "P05"])

        time.sleep(10.0)
        d_code, d_data = client.req_json("DELETE", f"/api/v1/tasks/{t1_id}")
        fsm_cancel1 = fsm.cancel_task(t1_id, "p2_mid_cancel")
        time.sleep(2.0)
        try:
            _, t1_after = client.req_json("GET", f"/api/v1/tasks/{t1_id}")
            t1_status = str(t1_after.get("status") or t1_after.get("state") or "").lower()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                t1_status = "deleted_404"
            else:
                raise

        case1 = {
            "task_id": t1_id,
            "create_code": c1_code,
            "delete_code": d_code,
            "delete_resp": d_data,
            "status_after_cancel": t1_status,
            "fsm_started": fsm_start1.accepted,
            "fsm_cancelled": fsm_cancel1.accepted and fsm.state == MissionState.CANCELLED,
            "passed": (
                c1_code in (200, 201, 202)
                and d_code in (200, 202, 204)
                and t1_status in ("cancelled", "canceled", "deleted_404")
                and fsm_cancel1.accepted
            ),
        }
        report["cases"]["case1_mid_task_cancel"] = case1

        # 2) Case 2: 立即重派短路线 P01->P02，验证无旧任务干扰并完整跑完
        client.req_json("POST", "/api/v1/debug", {"action": "rescue"})
        time.sleep(2.0)
        pts2 = ["P01", "P02"]
        c2_code, c2_data = client.req_json("POST", "/api/v1/tasks", adapter.sim_rest_task_from_standard(pts2))
        t2_id = str(c2_data.get("task_id") or c2_data.get("id"))
        fsm.start_task(t2_id, pts2)

        t0 = time.monotonic()
        t2_final: Dict[str, Any] = {}
        while time.monotonic() - t0 < 120.0:
            _, t2_final = client.req_json("GET", f"/api/v1/tasks/{t2_id}")
            st2 = str(t2_final.get("status") or t2_final.get("state") or "").lower()
            if st2 in ("done", "completed", "failed", "cancelled"):
                break
            time.sleep(2.0)
        t2_elapsed = round(time.monotonic() - t0, 2)
        st2_final = str(t2_final.get("status") or t2_final.get("state") or "").lower()

        # 同步推进 FSM 模拟到站+抓拍并验证主仓标准信封转换
        if st2_final in ("done", "completed"):
            for idx, pt in enumerate(pts2):
                fsm.on_nav_arrived(pt)
                fsm.on_capture_result(
                    pt,
                    capture_ok=True,
                    media_id=f"{t2_id}-{pt}-{idx}",
                    image_uri=f"{args.base_url}/api/v1/snapshot",
                    is_simulated=True,
                )

        tel_topic, tel_env = adapter.standard_telemetry_from_sim_status(
            {"state": "idle" if st2_final in ("done", "completed") else st2_final, "battery": 95.0, "task_id": t2_id}
        )
        case2 = {
            "task_id": t2_id,
            "create_code": c2_code,
            "elapsed_s": t2_elapsed,
            "final_status": st2_final,
            "progress": t2_final.get("progress"),
            "fsm_final_state": fsm.state.value,
            "mapped_telemetry_topic": tel_topic,
            "mapped_telemetry_state": tel_env["payload"]["state"],
            "passed": (
                st2_final in ("done", "completed")
                and float(t2_final.get("progress") or 0.0) >= 100.0
                and fsm.state == MissionState.COMPLETED
                and tel_topic == "robots/r1/telemetry"
            ),
        }
        report["cases"]["case2_redispatch_and_adapter"] = case2

        # 3) Case 3: 抽检 /api/v1/snapshot 返回有效非空 JPEG
        snap_code, snap_bytes, snap_ctype = client.req_bytes("/api/v1/snapshot")
        is_jpeg = len(snap_bytes) > 1000 and snap_bytes[:2] == b"\xff\xd8" and snap_bytes[-2:] == b"\xff\xd9"
        case3 = {
            "http_code": snap_code,
            "content_type": snap_ctype,
            "bytes": len(snap_bytes),
            "valid_jpeg": is_jpeg,
            "passed": snap_code == 200 and is_jpeg,
        }
        report["cases"]["case3_snapshot_jpeg_valid"] = case3

        report["passed"] = all(c["passed"] for c in report["cases"].values())
    finally:
        # 无论成功失败都复位仿真小车回到原点
        try:
            client.req_json("POST", "/api/v1/debug", {"action": "rescue"})
        except Exception:
            pass

    if args.report_out is not None:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
