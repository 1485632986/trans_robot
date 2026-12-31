#!/usr/bin/env python3
"""Offline end-to-end tests for RK3588 57-motor bench Web debugger (mock backends only)."""

from __future__ import annotations

import json
import threading
import time
import unittest
from urllib import error, request

from server import compute_kinematics, create_server


class MotorBenchWebTest(unittest.TestCase):
    def setUp(self) -> None:
        self.httpd, self.ctrl = create_server("127.0.0.1", 0, frontend_watchdog_s=0.35)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.opener = request.build_opener(request.ProxyHandler({}))
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.ctrl.close()
        self.httpd.shutdown()
        self.httpd.server_close()

    def _req(self, path: str, method: str = "GET", payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        except error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_01_index_status_and_kinematics(self) -> None:
        code, body = self._req("/")
        self.assertEqual(code, 200)
        self.assertIn("57 闭环步进电机台架调试台", body)

        code, body = self._req("/api/status")
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertFalse(st["connected"])
        self.assertEqual(st["backend"], "disconnected")

        # 7200 pulses/rev, 3:1 belt => 21600 pulses/wheel-rev => 3600 Hz = 10 wheel RPM
        kin = compute_kinematics(3600, 7200, 3.0, 0.0625)
        self.assertAlmostEqual(kin["motor_rpm"], 30.0, places=2)
        self.assertAlmostEqual(kin["wheel_rpm"], 10.0, places=2)

    def test_02_connect_requires_safety_confirmation(self) -> None:
        code, body = self._req("/api/connect", "POST", {"backend": "mock_j57", "power_off_confirmed": False})
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body)["ok"])

    def test_03_mock_j57_interlock_and_jog(self) -> None:
        code, body = self._req("/api/connect", "POST", {"backend": "mock_j57", "power_off_confirmed": True})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["status"]["backend"], "mock_j57")

        # a400 must be blocked before a40 & b40
        code, _ = self._req("/api/j57/jog", "POST", {"cmd": "a400", "wait": True})
        self.assertEqual(code, 400)

        code, _ = self._req("/api/j57/jog", "POST", {"cmd": "a40", "wait": True})
        self.assertEqual(code, 200)
        code, body = self._req("/api/j57/jog", "POST", {"cmd": "b40", "wait": True})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["status"]["j57_400_unlocked"])

        code, _ = self._req("/api/j57/jog", "POST", {"cmd": "a400", "wait": True})
        self.assertEqual(code, 200)

    def test_04_mock_s57_speed_estop_clear_and_watchdog(self) -> None:
        code, _ = self._req("/api/connect", "POST", {"backend": "mock_s57", "power_off_confirmed": True})
        self.assertEqual(code, 200)

        # Out-of-range max_hz rejected
        code, _ = self._req("/api/s57/speed", "POST", {"signed_hz": 1800, "max_hz": 99999})
        self.assertEqual(code, 400)

        # Valid speed command
        code, body = self._req("/api/s57/speed", "POST", {"signed_hz": 3600, "accel_hz_s": 4000, "max_hz": 12000})
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertEqual(st["current_hz"], 3600)
        self.assertEqual(st["state"], "RUN")

        # Software E-stop latches and blocks subsequent speed commands
        code, body = self._req("/api/stop", "POST", {"reason": "test_estop"})
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertEqual(st["state"], "LATCHED")
        self.assertEqual(st["fault"], "STOP")
        self.assertEqual(st["current_hz"], 0)

        code, _ = self._req("/api/s57/speed", "POST", {"signed_hz": 1800})
        self.assertEqual(code, 409)

        # Clear latch -> stays at 0 Hz IDLE
        code, body = self._req("/api/clear", "POST", {})
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertEqual(st["state"], "IDLE")
        self.assertEqual(st["current_hz"], 0)

        # Watchdog auto-latches when frontend stops sending heartbeat
        code, _ = self._req("/api/s57/speed", "POST", {"signed_hz": -1800})
        self.assertEqual(code, 200)
        time.sleep(0.55)
        code, body = self._req("/api/status")
        self.assertEqual(code, 200)
        st = json.loads(body)["status"]
        self.assertEqual(st["state"], "LATCHED")
        self.assertEqual(st["fault"], "WDG")
        self.assertEqual(st["current_hz"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
