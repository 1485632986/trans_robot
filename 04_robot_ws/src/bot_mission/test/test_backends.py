"""bot_mission 执行后端（SimRestBackend + Nav2ActionBackend）离线单元测试。"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot_mission.backends import Nav2ActionBackend, SimRestBackend, is_valid_jpeg
from bot_mission.mission_fsm import MissionFSM, MissionState

FAKE_VALID_JPEG = b"\xff\xd8\xff\xe0" + (b"\x00" * 1200) + b"\xff\xd9"
FAKE_BAD_JPEG = b"<html>not a jpeg</html>"


class _MockSimState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.tasks = {}
        self.next_id = 1
        self.jpeg_bytes = FAKE_VALID_JPEG
        self.force_status = "done"
        self.reject_create = False
        self.cancelled_ids = []
        self.snapshot_paths = []


def _make_handler(state: _MockSimState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, code: int, obj) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/api/v1/health":
                with state.lock:
                    n = len(state.tasks)
                self._send_json(200, {"status": "ok", "mqtt": True, "tasks": n})
            elif self.path == "/api/v1/tasks":
                with state.lock:
                    items = list(state.tasks.values())
                self._send_json(200, items)
            elif self.path.startswith("/api/v1/tasks/"):
                tid = self.path.rsplit("/", 1)[-1]
                with state.lock:
                    t = state.tasks.get(tid)
                if t is None:
                    self._send_json(404, {"detail": "not found"})
                    return
                if state.force_status == "done":
                    t = dict(t, status="done", progress=100.0)
                elif state.force_status == "running":
                    t = dict(t, status="running", progress=50.0)
                self._send_json(200, t)
            elif self.path.startswith("/api/v1/snapshot"):
                with state.lock:
                    state.snapshot_paths.append(self.path)
                raw = state.jpeg_bytes
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self._send_json(404, {"detail": "unknown"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            if self.path == "/api/v1/tasks":
                if state.reject_create:
                    self._send_json(400, {"detail": "invalid points"})
                    return
                with state.lock:
                    tid = f"mock-{state.next_id}"
                    state.next_id += 1
                    task = {"task_id": tid, "points": body.get("points", []), "status": "running"}
                    state.tasks[tid] = task
                self._send_json(202, task)
            elif self.path == "/api/v1/debug":
                self._send_json(200, {"ok": True, "action": body.get("action")})
            else:
                self._send_json(404, {"detail": "unknown"})

        def do_DELETE(self):
            if self.path.startswith("/api/v1/tasks/"):
                tid = self.path.rsplit("/", 1)[-1]
                with state.lock:
                    state.tasks.pop(tid, None)
                    state.cancelled_ids.append(tid)
                self.send_response(204)
                self.end_headers()
            else:
                self._send_json(404, {"detail": "unknown"})

    return Handler


class _MockNav2Client:
    def __init__(self, outcome):
        self.outcome = outcome
        self.goals = []
        self.cancelled = False

    def navigate(self, goal_spec, *, timeout_s=60.0, cancel_check=None):
        self.goals.append(goal_spec)
        if cancel_check is not None and cancel_check():
            self.cancelled = True
            return False, "cancelled"
        return self.outcome

    def cancel_active(self):
        self.cancelled = True
        return True


class TestBackends(unittest.TestCase):
    """验证 SimRestBackend、Nav2ActionBackend 及与 MissionFSM 的集成行为。"""

    def setUp(self) -> None:
        self.state = _MockSimState()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self.state))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.backend = SimRestBackend(base_url=f"http://127.0.0.1:{self.port}", timeout_s=3.0)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2.0)

    def test_sim_rest_two_point_fsm_completion(self):
        self.assertEqual(self.backend.health()["status"], "ok")
        fsm = MissionFSM("r1")
        fsm.start_task("t-e2e-1", ["P01", "P02"])
        with tempfile.TemporaryDirectory() as tmp:
            while fsm.active is not None:
                pt = fsm.active.current_point
                res = self.backend.execute_point(
                    pt,
                    task_id=fsm.active.task_id,
                    run_id=fsm.active.run_id,
                    capture_dir=Path(tmp),
                    poll_interval_s=0.05,
                )
                self.assertTrue(res.arrived)
                self.assertTrue(res.capture_ok)
                self.assertTrue(res.is_simulated)
                self.assertGreaterEqual(res.jpeg_bytes, 1024)
                fsm.on_nav_arrived(pt)
                fsm.on_capture_result(
                    pt,
                    capture_ok=res.capture_ok,
                    media_id=res.media_id,
                    image_uri=res.image_uri,
                    is_simulated=res.is_simulated,
                )
            self.assertEqual(fsm.state, MissionState.COMPLETED)
            self.assertEqual(len(list(Path(tmp).glob("*.jpg"))), 2)
            self.assertEqual(
                self.state.snapshot_paths,
                ["/api/v1/snapshot?cam=visible&point=P01", "/api/v1/snapshot?cam=visible&point=P02"],
            )

    def test_sim_rest_rejects_bad_jpeg_and_http_400(self):
        self.assertFalse(is_valid_jpeg(FAKE_BAD_JPEG))
        self.state.jpeg_bytes = FAKE_BAD_JPEG
        with tempfile.TemporaryDirectory() as tmp:
            res = self.backend.execute_point(
                "P01", task_id="t-bad", run_id="run-1", capture_dir=Path(tmp), poll_interval_s=0.05
            )
            self.assertTrue(res.arrived)
            self.assertFalse(res.capture_ok)
            self.assertIn("capture_failed", res.error)

        self.state.reject_create = True
        with tempfile.TemporaryDirectory() as tmp:
            res2 = self.backend.execute_point(
                "P99", task_id="t-400", run_id="run-2", capture_dir=Path(tmp), poll_interval_s=0.05
            )
            self.assertFalse(res2.arrived)
            self.assertIn("HTTP 400", res2.error)

    def test_sim_rest_mid_flight_cancel_cleans_remote_task(self):
        self.state.force_status = "running"
        with tempfile.TemporaryDirectory() as tmp:
            res = self.backend.execute_point(
                "P03",
                task_id="t-cancel",
                run_id="run-c",
                capture_dir=Path(tmp),
                cancel_check=lambda: True,
                poll_interval_s=0.05,
            )
            self.assertFalse(res.arrived)
            self.assertEqual(res.error, "cancelled")
            self.assertEqual(len(self.state.cancelled_ids), 1)
            self.assertEqual(len(self.state.tasks), 0)

    def test_nav2_action_backend_cases(self):
        wps = {"P01": (1.0, 2.0, 1.57)}
        ok_client = _MockNav2Client((True, "succeeded"))
        nav_ok = Nav2ActionBackend(wps, action_client=ok_client)
        self.assertEqual(nav_ok.navigate_to_point("P01"), (True, "succeeded"))
        self.assertAlmostEqual(ok_client.goals[0]["x"], 1.0)
        self.assertEqual(nav_ok.navigate_to_point("P99"), (False, "unknown_waypoint:P99"))

        rej_client = _MockNav2Client((False, "goal_rejected"))
        nav_rej = Nav2ActionBackend(wps, action_client=rej_client)
        self.assertEqual(nav_rej.navigate_to_point("P01"), (False, "goal_rejected"))

        nav_cancel = Nav2ActionBackend(wps, action_client=ok_client)
        self.assertEqual(nav_cancel.navigate_to_point("P01", cancel_check=lambda: True), (False, "cancelled"))
        self.assertTrue(nav_cancel.cancel_active())


if __name__ == "__main__":
    unittest.main(verbosity=2)
