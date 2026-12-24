"""机器人侧巡检任务执行 ROS 2 节点（对接 MissionFSM + ProtocolAdapter）。

支持参数：
- robot_id: 机器人标识（默认 r1）
- backend_mode: dry_run（默认，安全空跑）/ sim_rest / nav2
- 订阅 /mission/command（标准 JSON 命令）、/mcu/status（监听急停/故障）、/mission/event（到站/采集回调）
- 发布 /mission/state（状态与追溯记录 JSON）、/mission/ack（标准 ACK JSON）、/mcu/stop（中止时停机）
"""

import json
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String

from .mission_fsm import MissionFSM
from .protocol_adapter import ProtocolAdapter


class MissionNode(Node):
    """机器人侧巡检任务编排节点。"""

    def __init__(self) -> None:
        super().__init__("mission_node")
        self.robot_id = str(self.declare_parameter("robot_id", "r1").value)
        self.backend_mode = str(self.declare_parameter("backend_mode", "dry_run").value)
        self.default_route = list(self.declare_parameter("default_route", ["P01", "P02", "P03"]).value)

        self.fsm = MissionFSM(robot_id=self.robot_id)
        self.adapter = ProtocolAdapter(robot_id=self.robot_id)

        self.pub_state = self.create_publisher(String, "/mission/state", 10)
        self.pub_ack = self.create_publisher(String, "/mission/ack", 10)
        self.pub_stop = self.create_publisher(String, "/mcu/stop", 10)

        self.create_subscription(String, "/mission/command", self._on_command, 10)
        self.create_subscription(String, "/mission/event", self._on_event, 10)
        self.create_subscription(String, "/mcu/status", self._on_mcu_status, 20)

        self.create_timer(1.0, self._publish_state)
        self.get_logger().info(
            f"mission_node started: robot_id={self.robot_id} backend={self.backend_mode} state={self.fsm.state.value}"
        )

    def _emit_ack(self, command_id: str, result: str, reason: str) -> None:
        _, env = self.adapter.build_ack(command_id=command_id or "unknown", result=result, reason=reason)
        msg = String()
        msg.data = json.dumps(env, separators=(",", ":"), ensure_ascii=False)
        self.pub_ack.publish(msg)

    def _emit_stop(self, reason: str) -> None:
        msg = String()
        msg.data = f"mission_node:{reason}"
        self.pub_stop.publish(msg)

    def _on_command(self, msg: String) -> None:
        try:
            env = json.loads(msg.data)
        except ValueError:
            self._emit_ack("invalid", "rejected", "invalid_json")
            return

        ok, reason, parsed = self.adapter.parse_standard_command(env)
        if not ok or parsed is None:
            self._emit_ack(str(env.get("message_id", "unknown")) if isinstance(env, dict) else "unknown", "rejected", reason)
            return

        action = parsed["action"]
        tid = parsed["task_id"]
        cid = parsed["command_id"]
        if action == "start_task":
            res = self.fsm.start_task(tid, self.default_route)
            self._emit_ack(cid, "accepted" if res.accepted else "rejected", res.reason)
        elif action == "cancel_task":
            res = self.fsm.cancel_task(tid)
            if res.trigger_stop:
                self._emit_stop(res.reason)
            self._emit_ack(cid, "accepted" if res.accepted else "rejected", res.reason)
        self._publish_state()

    def _on_event(self, msg: String) -> None:
        try:
            ev = json.loads(msg.data)
        except ValueError:
            return
        kind = ev.get("event")
        if kind == "nav_arrived":
            self.fsm.on_nav_arrived(str(ev.get("point_id", "")))
        elif kind == "nav_failed":
            res = self.fsm.on_nav_failed(str(ev.get("point_id", "")), str(ev.get("reason", "nav_failed")))
            if res.trigger_stop:
                self._emit_stop(res.reason)
        elif kind == "capture_result":
            self.fsm.on_capture_result(
                str(ev.get("point_id", "")),
                capture_ok=bool(ev.get("capture_ok", False)),
                media_id=ev.get("media_id"),
                image_uri=ev.get("image_uri"),
                is_simulated=bool(ev.get("is_simulated", self.backend_mode != "nav2")),
                error=str(ev.get("error", "")),
            )
        elif kind == "clear_estop":
            self.fsm.clear_estop_to_idle()
        self._publish_state()

    def _on_mcu_status(self, msg: String) -> None:
        try:
            payload = json.loads(msg.data)
        except ValueError:
            return
        st = str(payload.get("state", ""))
        fc = str(payload.get("fault_code", "none"))
        if st in ("estop", "fault") or fc not in ("none", "", "software_stop"):
            if self.fsm.state.value != "estopped":
                self.fsm.on_estop_or_fault(f"mcu:{st}/{fc}")
                self._publish_state()

    def _publish_state(self) -> None:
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
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
