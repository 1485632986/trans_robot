#!/usr/bin/env python3
"""RK3588 unified Web console (port 8091):
Tab 1: ROS 2 /cmd_vel dual-wheel teleop + 2D lidar obstacle safety (mock/ros).
Tab 2: 57-motor single-axis bench debugger (J57/S57, integrated from motor_bench_web).
Zero third-party web dependencies; serial port stays disconnected by default.
"""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import math
from pathlib import Path
import threading
import time
from typing import Any, Dict, Optional

ROOT_DIR = Path(__file__).resolve().parent
INDEX_HTML = ROOT_DIR / "index.html"
MOTOR_BENCH_SERVER = ROOT_DIR.parent / "motor_bench_web" / "server.py"

MAX_LINEAR_MPS = 0.50
MAX_ANGULAR_RPS = 1.00
OBSTACLE_STOP_M = 0.35
R02_RADIUS_M = 0.0625
R02_TRACK_M = 0.409
R02_PULSES_PER_WHEEL_REV = 21600.0
R02_MAX_HZ = 12000


def _load_motor_bench_module():
    spec = importlib.util.spec_from_file_location("motor_bench_web_server", MOTOR_BENCH_SERVER)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 motor_bench_web/server.py: {MOTOR_BENCH_SERVER}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_MOTOR_MOD = _load_motor_bench_module()
MotorBenchController = _MOTOR_MOD.MotorBenchController
list_serial_ports_readonly = _MOTOR_MOD.list_serial_ports_readonly


def compute_r02_wheel_preview(linear_mps: float, angular_rps: float) -> Dict[str, Any]:
    """Compute nominal R02 dual-wheel RPM & pulse Hz (7200*3=21,600 pulses/wheel-rev)."""
    v_l = linear_mps - angular_rps * (R02_TRACK_M * 0.5)
    v_r = linear_mps + angular_rps * (R02_TRACK_M * 0.5)
    mps_to_rpm = 60.0 / (2.0 * math.pi * R02_RADIUS_M)
    l_rpm = v_l * mps_to_rpm
    r_rpm = v_r * mps_to_rpm
    l_hz = int(round((l_rpm / 60.0) * R02_PULSES_PER_WHEEL_REV))
    r_hz = int(round((r_rpm / 60.0) * R02_PULSES_PER_WHEEL_REV))
    l_hz = max(-R02_MAX_HZ, min(R02_MAX_HZ, l_hz))
    r_hz = max(-R02_MAX_HZ, min(R02_MAX_HZ, r_hz))
    return {
        "left_rpm": round(l_rpm, 2),
        "right_rpm": round(r_rpm, 2),
        "left_hz": l_hz,
        "right_hz": r_hz,
    }


class TeleopBackend:
    """Controller for Tab 1 (/cmd_vel dual-wheel teleop & obstacle guard)."""

    def __init__(self, mode: str = "mock", cmd_topic: str = "/cmd_vel_teleop", watchdog_s: float = 0.6) -> None:
        self._lock = threading.RLock()
        self.mode = mode
        self.cmd_topic = cmd_topic
        self.watchdog_s = max(0.15, float(watchdog_s))

        self.linear_mps = 0.0
        self.angular_rps = 0.0
        self.estop_latched = False
        self.obstacle_blocked = False
        self.mcu_connected = mode == "mock"
        self.mcu_mode = "mock_chassis" if mode == "mock" else "unknown"
        self.mcu_state = "idle"
        self.front_obstacle_m: Optional[float] = 1.25 if mode == "mock" else None
        self.last_cmd_mono = 0.0
        self.cmd_count = 0
        self.stop_count = 0
        self.resume_count = 0

        self._shutdown = threading.Event()
        self._ros_node: Any = None
        self._ros_pub_cmd: Any = None
        self._ros_pub_stop: Any = None
        self._ros_pub_resume: Any = None
        self._ros_thread: Optional[threading.Thread] = None

        if self.mode == "ros":
            self._init_ros()

        self._wdg_thread = threading.Thread(target=self._watchdog_loop, name="teleop-watchdog", daemon=True)
        self._wdg_thread.start()

    def _init_ros(self) -> None:
        import rclpy  # type: ignore
        from geometry_msgs.msg import Twist  # type: ignore
        from rclpy.qos import QoSProfile, ReliabilityPolicy  # type: ignore
        from sensor_msgs.msg import LaserScan  # type: ignore
        from std_msgs.msg import Bool, String  # type: ignore

        if not rclpy.ok():
            rclpy.init()
        node = rclpy.create_node("teleop_web_panel")
        self._ros_node = node
        self._ros_pub_cmd = node.create_publisher(Twist, self.cmd_topic, 10)
        self._ros_pub_stop = node.create_publisher(String, "/mcu/stop", 10)
        self._ros_pub_resume = node.create_publisher(String, "/mcu/resume", 10)

        scan_qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
        node.create_subscription(LaserScan, "/scan", self._on_scan, scan_qos)
        node.create_subscription(Bool, "/mcu/connected", self._on_connected, 10)
        node.create_subscription(String, "/mcu/status", self._on_mcu_status, 10)

        def _spin() -> None:
            while not self._shutdown.is_set() and rclpy.ok():
                rclpy.spin_once(node, timeout_sec=0.05)

        self._ros_thread = threading.Thread(target=_spin, name="teleop-ros-spin", daemon=True)
        self._ros_thread.start()

    def _on_scan(self, msg: Any) -> None:
        min_d = None
        ang = float(msg.angle_min)
        inc = float(msg.angle_increment)
        rmin = float(msg.range_min)
        rmax = float(msg.range_max)
        for r in msg.ranges:
            if abs(ang) <= math.radians(30.0) and math.isfinite(r) and rmin <= r <= rmax:
                if min_d is None or r < min_d:
                    min_d = float(r)
            ang += inc
        with self._lock:
            self.front_obstacle_m = round(min_d, 3) if min_d is not None else None

    def _on_connected(self, msg: Any) -> None:
        with self._lock:
            self.mcu_connected = bool(msg.data)

    def _on_mcu_status(self, msg: Any) -> None:
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        with self._lock:
            self.mcu_mode = str(data.get("mode", self.mcu_mode))
            self.mcu_state = str(data.get("state", self.mcu_state))

    def _publish_twist(self, linear_mps: float, angular_rps: float) -> None:
        if self.mode == "ros" and self._ros_pub_cmd is not None:
            from geometry_msgs.msg import Twist  # type: ignore

            msg = Twist()
            msg.linear.x = float(linear_mps)
            msg.angular.z = float(angular_rps)
            self._ros_pub_cmd.publish(msg)

    def set_mock_obstacle(self, distance_m: float) -> Dict[str, Any]:
        if not math.isfinite(distance_m) or not (0.05 <= distance_m <= 8.0):
            raise ValueError("模拟障碍距离需在 0.05 ~ 8.0 m 之间")
        with self._lock:
            if self.mode != "mock":
                raise RuntimeError("仅 mock 模拟模式允许手动注入虚拟障碍距离")
            self.front_obstacle_m = round(float(distance_m), 3)
            if self.front_obstacle_m < OBSTACLE_STOP_M and self.linear_mps > 0.0:
                self.linear_mps = 0.0
                self.obstacle_blocked = True
                if abs(self.angular_rps) <= 1e-6:
                    self.mcu_state = "obstacle_hold"
            elif self.front_obstacle_m >= OBSTACLE_STOP_M:
                self.obstacle_blocked = False
                if self.mcu_state == "obstacle_hold":
                    self.mcu_state = "idle"
            return self.get_status()

    def set_cmd_vel(self, linear_mps: float, angular_rps: float) -> Dict[str, Any]:
        if not (math.isfinite(linear_mps) and math.isfinite(angular_rps)):
            raise ValueError("速度参数必须为有限数值")
        v = max(-MAX_LINEAR_MPS, min(MAX_LINEAR_MPS, float(linear_mps)))
        w = max(-MAX_ANGULAR_RPS, min(MAX_ANGULAR_RPS, float(angular_rps)))
        with self._lock:
            if self.estop_latched and (abs(v) > 1e-6 or abs(w) > 1e-6):
                raise RuntimeError("急停已锁存，请先点击恢复（/mcu/resume）")

            blocked = False
            if self.mode == "mock" and self.front_obstacle_m is not None and self.front_obstacle_m < OBSTACLE_STOP_M:
                if v > 0.0:
                    v = 0.0
                    blocked = True

            self.obstacle_blocked = blocked
            self.linear_mps = round(v, 4)
            self.angular_rps = round(w, 4)
            self.last_cmd_mono = time.monotonic()
            self.cmd_count += 1
            if self.mode == "mock":
                if blocked and abs(w) <= 1e-6:
                    self.mcu_state = "obstacle_hold"
                elif abs(v) > 1e-6 or abs(w) > 1e-6:
                    self.mcu_state = "active"
                else:
                    self.mcu_state = "idle"
            self._publish_twist(self.linear_mps, self.angular_rps)
            return self.get_status()

    def trigger_stop(self, reason: str = "web_teleop_stop") -> Dict[str, Any]:
        with self._lock:
            self.estop_latched = True
            self.obstacle_blocked = False
            self.linear_mps = 0.0
            self.angular_rps = 0.0
            self.stop_count += 1
            if self.mode == "mock":
                self.mcu_state = "stopped"
            self._publish_twist(0.0, 0.0)
            if self.mode == "ros" and self._ros_pub_stop is not None:
                from std_msgs.msg import String  # type: ignore

                m = String()
                m.data = reason
                self._ros_pub_stop.publish(m)
            return self.get_status()

    def trigger_resume(self, reason: str = "web_teleop_resume") -> Dict[str, Any]:
        with self._lock:
            self.estop_latched = False
            self.obstacle_blocked = False
            self.linear_mps = 0.0
            self.angular_rps = 0.0
            self.resume_count += 1
            if self.mode == "mock":
                self.mcu_state = "idle"
            self._publish_twist(0.0, 0.0)
            if self.mode == "ros" and self._ros_pub_resume is not None:
                from std_msgs.msg import String  # type: ignore

                m = String()
                m.data = reason
                self._ros_pub_resume.publish(m)
            return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            r02 = compute_r02_wheel_preview(self.linear_mps, self.angular_rps)
            return {
                "mode": self.mode,
                "cmd_topic": self.cmd_topic,
                "linear_mps": self.linear_mps,
                "angular_rps": self.angular_rps,
                "estop_latched": self.estop_latched,
                "obstacle_blocked": self.obstacle_blocked,
                "mcu_connected": self.mcu_connected,
                "mcu_mode": self.mcu_mode,
                "mcu_state": self.mcu_state,
                "front_obstacle_m": self.front_obstacle_m,
                "obstacle_stop_m": OBSTACLE_STOP_M,
                "r02_preview": r02,
                "max_linear_mps": MAX_LINEAR_MPS,
                "max_angular_rps": MAX_ANGULAR_RPS,
                "cmd_count": self.cmd_count,
                "stop_count": self.stop_count,
                "resume_count": self.resume_count,
            }

    def _watchdog_loop(self) -> None:
        while not self._shutdown.is_set():
            time.sleep(0.08)
            with self._lock:
                moving = abs(self.linear_mps) > 1e-6 or abs(self.angular_rps) > 1e-6
                if moving and (time.monotonic() - self.last_cmd_mono) > self.watchdog_s:
                    self.linear_mps = 0.0
                    self.angular_rps = 0.0
                    if self.mode == "mock" and not self.estop_latched:
                        self.mcu_state = "idle"
                    self._publish_twist(0.0, 0.0)

    def close(self) -> None:
        self._shutdown.set()
        try:
            self._publish_twist(0.0, 0.0)
        except Exception:
            pass
        if self._ros_node is not None:
            try:
                self._ros_node.destroy_node()
            except Exception:
                pass


class UnifiedConsoleContext:
    """Holds both Tab 1 (TeleopBackend) and Tab 2 (MotorBenchController)."""

    def __init__(self, teleop: TeleopBackend, motor: Any) -> None:
        self.teleop = teleop
        self.motor = motor

    def close(self) -> None:
        self.teleop.close()
        self.motor.close()


def make_handler(ctx: UnifiedConsoleContext):
    teleop = ctx.teleop
    motor = ctx.motor

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(min(length, 65536)).decode("utf-8"))

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                html = INDEX_HTML.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return
            if self.path == "/api/status":
                self._send_json(HTTPStatus.OK, {"ok": True, "status": teleop.get_status()})
                return
            if self.path == "/api/motor/status":
                self._send_json(HTTPStatus.OK, {"ok": True, "status": motor.get_status()})
                return
            if self.path == "/api/motor/ports":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "ports": list_serial_ports_readonly(),
                        "pyserial_available": _MOTOR_MOD.serial is not None,
                    },
                )
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            try:
                data = self._read_json()
                # --- Tab 1: ROS 2 /cmd_vel Teleop ---
                if self.path == "/api/cmd_vel":
                    st = teleop.set_cmd_vel(
                        float(data.get("linear_mps", 0.0)),
                        float(data.get("angular_rps", 0.0)),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/sim/obstacle":
                    st = teleop.set_mock_obstacle(float(data.get("distance_m", 1.25)))
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/stop":
                    reason = str(data.get("reason", "web_global_stop"))
                    st = teleop.trigger_stop(reason)
                    if motor.get_status()["connected"]:
                        motor.estop(reason)
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/resume":
                    st = teleop.trigger_resume(str(data.get("reason", "web_teleop_resume")))
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                # --- Tab 2: 57 Motor Single-Axis Bench (integrated from 8090) ---
                elif self.path == "/api/motor/connect":
                    st = motor.connect(
                        backend=str(data.get("backend", "auto")),
                        port=str(data.get("port", "")),
                        power_off_confirmed=bool(data.get("power_off_confirmed", False)),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/motor/disconnect":
                    st = motor.disconnect()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/motor/config":
                    cfg = motor.update_config(data)
                    self._send_json(HTTPStatus.OK, {"ok": True, "config": cfg, "status": motor.get_status()})
                elif self.path == "/api/motor/j57/jog":
                    st = motor.j57_jog(
                        cmd=str(data.get("cmd", "")),
                        wait=bool(data.get("wait", False)),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/motor/s57/speed":
                    st = motor.s57_set_speed(
                        signed_hz=int(data.get("signed_hz", 0)),
                        accel_hz_s=data.get("accel_hz_s"),
                        max_hz=data.get("max_hz"),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/motor/s57/heartbeat":
                    st = motor.s57_heartbeat()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/motor/stop":
                    st = motor.estop(str(data.get("reason", "网页触发电机台架急停")))
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/motor/clear":
                    st = motor.clear_fault()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/motor/logs/clear":
                    motor.clear_logs()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": motor.get_status()})
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown API"})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": str(exc)})

    return Handler


def resolve_mode(requested: str) -> str:
    if requested in ("ros", "mock"):
        return requested
    try:
        import rclpy  # type: ignore  # noqa: F401
        return "ros"
    except ImportError:
        return "mock"


def create_server(
    host: str = "0.0.0.0",
    port: int = 8091,
    mode: str = "auto",
    cmd_topic: str = "/cmd_vel_teleop",
    watchdog_s: float = 0.6,
    motor_watchdog_s: float = 0.8,
) -> tuple[ThreadingHTTPServer, UnifiedConsoleContext]:
    eff_mode = resolve_mode(mode)
    teleop = TeleopBackend(mode=eff_mode, cmd_topic=cmd_topic, watchdog_s=watchdog_s)
    motor = MotorBenchController(frontend_watchdog_s=motor_watchdog_s)
    ctx = UnifiedConsoleContext(teleop, motor)
    httpd = ThreadingHTTPServer((host, port), make_handler(ctx))
    return httpd, ctx


def main() -> None:
    parser = argparse.ArgumentParser(description="RK3588 一体化 Web 控制台（ROS 2 /cmd_vel 遥控 + 57 电机台架调试）")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--mode", choices=["auto", "ros", "mock"], default="auto")
    parser.add_argument("--cmd-topic", default="/cmd_vel_teleop")
    parser.add_argument("--watchdog-s", type=float, default=0.6)
    args = parser.parse_args()

    httpd, ctx = create_server(args.host, args.port, args.mode, args.cmd_topic, args.watchdog_s)
    print(
        f"[teleop_web] Unified console listening on http://{args.host}:{args.port} "
        f"(teleop={ctx.teleop.mode}, motor_serial=disconnected)"
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ctx.close()
        httpd.server_close()


if __name__ == "__main__":
    main()
