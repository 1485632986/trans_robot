"""机器人侧巡检任务执行 ROS 2 节点（对接 MissionFSM + ProtocolAdapter + 执行后端）。

支持参数：
- robot_id: 机器人标识（默认 r1）
- backend_mode: dry_run（默认，安全空跑）/ sim_rest（驱动仿真机 HTTP API）/ nav2（NavigateToPose）
- sim_base_url: 仿真网关地址（默认 http://192.168.3.189:8000）
- capture_dir: 抓拍落盘目录（默认 /tmp/inspection_captures）
- default_route: 默认点位列表
- waypoints_json: nav2 模式可选点位坐标表（JSON: {"P01":[x,y,yaw],...}）
"""

import json
from pathlib import Path
import threading
import time
from typing import Dict, Optional, Tuple

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

from .backends import Nav2ActionBackend, SimRestBackend
from .mission_fsm import MissionFSM
from .protocol_adapter import ProtocolAdapter


class MissionNode(Node):
    """机器人侧巡检任务编排节点。"""

    def __init__(self) -> None:
        super().__init__("mission_node")
        self.robot_id = str(self.declare_parameter("robot_id", "r1").value)
        self.backend_mode = str(self.declare_parameter("backend_mode", "dry_run").value)
        self.sim_base_url = str(self.declare_parameter("sim_base_url", "http://192.168.3.189:8000").value)
        self.capture_dir = Path(str(self.declare_parameter("capture_dir", "/tmp/inspection_captures").value))
        self.default_route = list(self.declare_parameter("default_route", ["P01", "P02", "P03"]).value)
        waypoints_json = str(self.declare_parameter("waypoints_json", "{}").value)

        self.fsm = MissionFSM(robot_id=self.robot_id)
        self.adapter = ProtocolAdapter(robot_id=self.robot_id)
        self._lock = threading.Lock()
        self._cancel_ev = threading.Event()
        self._worker: Optional[threading.Thread] = None

        self.sim_backend: Optional[SimRestBackend] = None
        self.nav2_backend: Optional[Nav2ActionBackend] = None
        if self.backend_mode == "sim_rest":
            self.sim_backend = SimRestBackend(base_url=self.sim_base_url)
        elif self.backend_mode == "nav2":
            waypoints = self._parse_waypoints(waypoints_json)
            action_client = None
            try:
                from nav2_msgs.action import NavigateToPose
                from rclpy.action import ActionClient

                action_client = ActionClient(self, NavigateToPose, "navigate_to_pose")
            except ImportError:
                self.get_logger().warning("nav2_msgs 未安装，nav2 模式将降级等待 /mission/event 回调")
            self.nav2_backend = Nav2ActionBackend(waypoints, action_client=action_client)

        self.pub_state = self.create_publisher(String, "/mission/state", 10)
        self.pub_ack = self.create_publisher(String, "/mission/ack", 10)
        self.pub_stop = self.create_publisher(String, "/mcu/stop", 10)
        self.pub_capture_req = self.create_publisher(String, "/vision/capture_request", 10)

        self.create_subscription(String, "/mission/command", self._on_command, 10)
        self.create_subscription(String, "/mission/event", self._on_event, 10)
        self.create_subscription(String, "/vision/capture_result", self._on_capture_result, 10)
        self.create_subscription(String, "/mcu/status", self._on_mcu_status, 20)

        self.create_timer(1.0, self._publish_state)
        self.get_logger().info(
            f"mission_node started: robot_id={self.robot_id} backend={self.backend_mode} state={self.fsm.state.value}"
        )

    @staticmethod
    def _parse_waypoints(raw: str) -> Dict[str, Tuple[float, float, float]]:
        try:
            obj = json.loads(raw) if raw else {}
        except ValueError:
            return {}
        out: Dict[str, Tuple[float, float, float]] = {}
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, (list, tuple)) and len(v) == 3:
                    out[str(k)] = (float(v[0]), float(v[1]), float(v[2]))
        return out

    def _emit_ack(self, command_id: str, result: str, reason: str) -> None:
        _, env = self.adapter.build_ack(command_id=command_id or "unknown", result=result, reason=reason)
        msg = String()
        msg.data = json.dumps(env, separators=(",", ":"), ensure_ascii=False)
        self.pub_ack.publish(msg)

    def _emit_stop(self, reason: str) -> None:
        msg = String()
        msg.data = f"mission_node:{reason}"
        self.pub_stop.publish(msg)

    def _emit_capture_request(self, task_id: str, run_id: str, point_id: str) -> None:
        msg = String()
        msg.data = json.dumps(
            {"task_id": task_id, "run_id": run_id, "point_id": point_id},
            separators=(",", ":"),
            ensure_ascii=False,
        )
        self.pub_capture_req.publish(msg)

    def _abort_worker(self) -> None:
        self._cancel_ev.set()
        if self.nav2_backend is not None:
            self.nav2_backend.cancel_active()

    def _start_backend_worker(self, task_id: str, run_id: str, points: list) -> None:
        self._cancel_ev.clear()
        if self.backend_mode == "sim_rest" and self.sim_backend is not None:
            self._worker = threading.Thread(
                target=self._run_sim_rest_task,
                args=(task_id, run_id, list(points)),
                daemon=True,
            )
            self._worker.start()
        elif self.backend_mode == "nav2" and self.nav2_backend is not None and self.nav2_backend.action_client is not None:
            self._worker = threading.Thread(
                target=self._run_nav2_first_leg,
                args=(task_id, run_id, points[0]),
                daemon=True,
            )
            self._worker.start()

    def _run_sim_rest_task(self, task_id: str, run_id: str, points: list) -> None:
        assert self.sim_backend is not None
        for pt in points:
            if self._cancel_ev.is_set():
                return
            res = self.sim_backend.execute_point(
                pt,
                task_id=task_id,
                run_id=run_id,
                capture_dir=self.capture_dir,
                cancel_check=self._cancel_ev.is_set,
            )
            if self._cancel_ev.is_set():
                return
            with self._lock:
                if not res.arrived:
                    tr = self.fsm.on_nav_failed(pt, res.error or "sim_nav_failed")
                    if tr.trigger_stop:
                        self._emit_stop(tr.reason)
                    self._publish_state_locked()
                    return
                self.fsm.on_nav_arrived(pt)
                self.fsm.on_capture_result(
                    pt,
                    capture_ok=res.capture_ok,
                    media_id=res.media_id,
                    image_uri=res.image_uri,
                    is_simulated=res.is_simulated,
                    error=res.error,
                )
                self._publish_state_locked()
                if not res.capture_ok:
                    return

    def _run_nav2_first_leg(self, task_id: str, run_id: str, point_id: str) -> None:
        assert self.nav2_backend is not None
        ok, reason = self.nav2_backend.navigate_to_point(point_id, cancel_check=self._cancel_ev.is_set)
        if self._cancel_ev.is_set():
            return
        with self._lock:
            if not ok:
                tr = self.fsm.on_nav_failed(point_id, reason)
                if tr.trigger_stop:
                    self._emit_stop(tr.reason)
                self._publish_state_locked()
                return
            tr = self.fsm.on_nav_arrived(point_id)
            if tr.accepted:
                self._emit_capture_request(task_id, run_id, point_id)
            self._publish_state_locked()

    def _on_command(self, msg: String) -> None:
        try:
            env = json.loads(msg.data)
        except ValueError:
            self._emit_ack("invalid", "rejected", "invalid_json")
            return

        ok, reason, parsed = self.adapter.parse_standard_command(env)
        if not ok or parsed is None:
            cid = str(env.get("message_id", "unknown")) if isinstance(env, dict) else "unknown"
            self._emit_ack(cid, "rejected", reason)
            return

        action = parsed["action"]
        tid = parsed["task_id"]
        cid = parsed["command_id"]
        start_args = None
        with self._lock:
            if action == "start_task":
                res = self.fsm.start_task(tid, self.default_route)
                self._emit_ack(cid, "accepted" if res.accepted else "rejected", res.reason)
                if res.accepted and self.fsm.active is not None:
                    start_args = (self.fsm.active.task_id, self.fsm.active.run_id, list(self.fsm.active.points))
            elif action == "cancel_task":
                res = self.fsm.cancel_task(tid)
                if res.trigger_stop:
                    self._emit_stop(res.reason)
                self._emit_ack(cid, "accepted" if res.accepted else "rejected", res.reason)
                if res.cancel_nav:
                    self._abort_worker()
            self._publish_state_locked()
        if start_args is not None:
            self._start_backend_worker(*start_args)

    def _handle_capture_payload(self, ev: dict) -> None:
        next_leg = None
        with self._lock:
            tr = self.fsm.on_capture_result(
                str(ev.get("point_id", "")),
                capture_ok=bool(ev.get("capture_ok", False)),
                media_id=ev.get("media_id"),
                image_uri=ev.get("image_uri"),
                is_simulated=bool(ev.get("is_simulated", self.backend_mode != "nav2")),
                error=str(ev.get("error", "")),
            )
            if (
                tr.accepted
                and tr.next_nav_point
                and self.backend_mode == "nav2"
                and self.nav2_backend is not None
                and self.nav2_backend.action_client is not None
                and self.fsm.active is not None
            ):
                next_leg = (self.fsm.active.task_id, self.fsm.active.run_id, tr.next_nav_point)
            self._publish_state_locked()
        if next_leg is not None:
            self._worker = threading.Thread(target=self._run_nav2_first_leg, args=next_leg, daemon=True)
            self._worker.start()

    def _on_capture_result(self, msg: String) -> None:
        try:
            ev = json.loads(msg.data)
        except ValueError:
            return
        if isinstance(ev, dict):
            self._handle_capture_payload(ev)

    def _on_event(self, msg: String) -> None:
        try:
            ev = json.loads(msg.data)
        except ValueError:
            return
        if not isinstance(ev, dict):
            return
        kind = ev.get("event")
        if kind == "capture_result":
            self._handle_capture_payload(ev)
            return
        with self._lock:
            if kind == "nav_arrived":
                self.fsm.on_nav_arrived(str(ev.get("point_id", "")))
            elif kind == "nav_failed":
                res = self.fsm.on_nav_failed(str(ev.get("point_id", "")), str(ev.get("reason", "nav_failed")))
                if res.trigger_stop:
                    self._emit_stop(res.reason)
            elif kind == "clear_estop":
                self.fsm.clear_estop_to_idle()
            self._publish_state_locked()

    def _on_mcu_status(self, msg: String) -> None:
        try:
            payload = json.loads(msg.data)
        except ValueError:
            return
        st = str(payload.get("state", ""))
        fc = str(payload.get("fault_code", "none"))
        if st in ("estop", "fault") or fc not in ("none", "", "software_stop"):
            with self._lock:
                if self.fsm.state.value != "estopped":
                    self._abort_worker()
                    self.fsm.on_estop_or_fault(f"mcu:{st}/{fc}")
                    self._publish_state_locked()

    def _publish_state(self) -> None:
        with self._lock:
            self._publish_state_locked()

    def _publish_state_locked(self) -> None:
        active = self.fsm.active
        _, tel = self.adapter.build_telemetry(
            state=self.fsm.telemetry_state_name(),
            task_id=active.task_id if active else None,
        )
        snapshot = {
            "mission_state": self.fsm.state.value,
            "backend_mode": self.backend_mode,
            "active_task_id": active.task_id if active else None,
            "active_run_id": active.run_id if active else None,
            "current_point": active.current_point if active else None,
            "progress_pct": active.progress_pct if active else 0.0,
            "history_count": len(self.fsm.history),
            "telemetry_envelope": tel,
            "mono_s": round(time.monotonic(), 2),
        }
        out = String()
        out.data = json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False)
        self.pub_state.publish(out)


def main(args=None) -> int:
    rclpy.init(args=args)
    node = MissionNode()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        node._abort_worker()
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
