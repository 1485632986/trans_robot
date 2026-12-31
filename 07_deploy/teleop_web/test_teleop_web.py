#!/usr/bin/env python3
"""Offline E2E tests for RK3588 unified Web console (Tab 1 /cmd_vel + Tab 2 J57/S57)."""

from __future__ import annotations

import json
import threading
import time
import unittest
from urllib import error, request

from server import MAX_ANGULAR_RPS, MAX_LINEAR_MPS, create_server


class UnifiedTeleopWebTest(unittest.TestCase):
    def setUp(self) -> None:
        self.httpd, self.ctx = create_server(
            "127.0.0.1", 0, mode="mock", watchdog_s=0.30, motor_watchdog_s=0.35
        )
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.opener = request.build_opener(request.ProxyHandler({}))
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.ctx.close()
        self.httpd.shutdown()
        self.httpd.server_close()

    def _req(self, path: str, method: str = "GET", payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        except error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_01_unified_index_and_r02_preview(self) -> None:
        code, body = self._req("/")
        self.assertEqual(code, 200)
        self.assertIn("巡检机器人一体化调试控制台", body)
        self.assertIn("57 电机单轴台架调试", body)

        # Forward 0.06545 m/s => R02 wheel ~10 RPM => ~3600 Hz symmetric
        code, body = self._req("/api/cmd_vel", "POST", {"linear_mps": 0.06545, "angular_rps": 0.0})
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertAlmostEqual(st["r02_preview"]["left_rpm"], 10.0, delta=0.1)
        self.assertTrue(3580 <= st["r02_preview"]["left_hz"] <= 3620)
        self.assertEqual(st["r02_preview"]["left_hz"], st["r02_preview"]["right_hz"])

    def test_02_teleop_obstacle_block_reverse_escape_and_watchdog(self) -> None:
        # Clamp check
        code, body = self._req("/api/cmd_vel", "POST", {"linear_mps": 9.9, "angular_rps": -5.0})
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertAlmostEqual(st["linear_mps"], MAX_LINEAR_MPS, places=3)
        self.assertAlmostEqual(st["angular_rps"], -MAX_ANGULAR_RPS, places=3)

        # Inject front obstacle at 0.25 m (<0.35 m): blocks forward, allows reverse escape
        code, body = self._req("/api/sim/obstacle", "POST", {"distance_m": 0.25})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["status"]["linear_mps"], 0.0)

        code, body = self._req("/api/cmd_vel", "POST", {"linear_mps": 0.20, "angular_rps": 0.0})
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertTrue(st["obstacle_blocked"])
        self.assertEqual(st["linear_mps"], 0.0)

        code, body = self._req("/api/cmd_vel", "POST", {"linear_mps": -0.15, "angular_rps": 0.0})
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertFalse(st["obstacle_blocked"])
        self.assertAlmostEqual(st["linear_mps"], -0.15, places=3)

        # Watchdog auto-zeros after > 0.30s
        time.sleep(0.42)
        code, body = self._req("/api/status")
        self.assertEqual(json.loads(body)["status"]["linear_mps"], 0.0)

    def test_03_teleop_estop_and_resume(self) -> None:
        code, body = self._req("/api/stop", "POST", {"reason": "test_stop"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["status"]["estop_latched"])

        code, _ = self._req("/api/cmd_vel", "POST", {"linear_mps": 0.2, "angular_rps": 0.0})
        self.assertEqual(code, 409)

        code, _ = self._req("/api/resume", "POST", {"reason": "test_resume"})
        self.assertEqual(code, 200)
        code, body = self._req("/api/cmd_vel", "POST", {"linear_mps": 0.15, "angular_rps": 0.0})
        self.assertEqual(code, 200)
        self.assertAlmostEqual(json.loads(body)["status"]["linear_mps"], 0.15, places=3)

    def test_04_integrated_motor_bench_mock_j57_and_s57(self) -> None:
        # Must reject connect without safety confirmation
        code, _ = self._req("/api/motor/connect", "POST", {"backend": "mock_j57", "power_off_confirmed": False})
        self.assertEqual(code, 400)

        # J57 sequential interlock
        code, _ = self._req("/api/motor/connect", "POST", {"backend": "mock_j57", "power_off_confirmed": True})
        self.assertEqual(code, 200)
        code, _ = self._req("/api/motor/j57/jog", "POST", {"cmd": "a400", "wait": True})
        self.assertEqual(code, 400)
        code, _ = self._req("/api/motor/j57/jog", "POST", {"cmd": "a40", "wait": True})
        self.assertEqual(code, 200)
        code, _ = self._req("/api/motor/j57/jog", "POST", {"cmd": "b40", "wait": True})
        self.assertEqual(code, 200)
        code, _ = self._req("/api/motor/j57/jog", "POST", {"cmd": "a400", "wait": True})
        self.assertEqual(code, 200)

        # S57 speed + global stop + clear
        code, _ = self._req("/api/motor/connect", "POST", {"backend": "mock_s57", "power_off_confirmed": True})
        self.assertEqual(code, 200)
        code, body = self._req("/api/motor/s57/speed", "POST", {"signed_hz": 3600, "accel_hz_s": 4000, "max_hz": 12000})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["status"]["current_hz"], 3600)

        # Global /api/stop also stops & latches motor bench
        code, _ = self._req("/api/stop", "POST", {"reason": "global_test"})
        self.assertEqual(code, 200)
        code, body = self._req("/api/motor/status")
        st = json.loads(body)["status"]
        self.assertEqual(st["state"], "LATCHED")
        self.assertEqual(st["current_hz"], 0)

        code, body = self._req("/api/motor/clear", "POST", {})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["status"]["state"], "IDLE")


if __name__ == "__main__":
    unittest.main(verbosity=2)
