"""运行期激光近障与链路安全监督 ROS 2 节点（/cmd_vel_muxed + /scan + /mcu/* -> /cmd_vel）。"""

import json
import time

from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Bool, String

from .safety_supervisor import SafetySupervisor


class SafetySupervisorNode(Node):
    """把关最终发往底盘的 /cmd_vel，并在传感器/链路异常时触发 /mcu/stop。"""

    def __init__(self) -> None:
        super().__init__("safety_supervisor_node")
        self.supervisor = SafetySupervisor(
            front_half_angle_deg=float(self.declare_parameter("front_half_angle_deg", 35.0).value),
            stop_dist_m=float(self.declare_parameter("stop_dist_m", 0.35).value),
            slowdown_dist_m=float(self.declare_parameter("slowdown_dist_m", 0.70).value),
            min_slowdown_ratio=float(self.declare_parameter("min_slowdown_ratio", 0.30).value),
            scan_timeout_s=float(self.declare_parameter("scan_timeout_s", 0.60).value),
            mcu_timeout_s=float(self.declare_parameter("mcu_timeout_s", 1.00).value),
            allow_rotate_on_stop=bool(self.declare_parameter("allow_rotate_on_stop", True).value),
        )
        self._last_in_v = 0.0
        self._last_in_w = 0.0

        self.pub_cmd = self.create_publisher(Twist, "/cmd_vel", 10)
        self.pub_stop = self.create_publisher(String, "/mcu/stop", 10)
        self.pub_estop_lock = self.create_publisher(Bool, "/safety/estop_lock", 10)
        self.pub_status = self.create_publisher(String, "/safety/status", 10)

        self.create_subscription(Twist, "/cmd_vel_muxed", self._on_cmd_muxed, 10)
        self.create_subscription(LaserScan, "/scan", self._on_scan, qos_profile_sensor_data)
        self.create_subscription(Bool, "/mcu/connected", self._on_mcu_connected, 10)
        self.create_subscription(String, "/mcu/status", self._on_mcu_status, 20)
        self.create_subscription(String, "/safety/reset", self._on_reset, 10)

        self.create_timer(0.05, self._on_timer)
        self.get_logger().info("safety_supervisor_node started")

    def _on_cmd_muxed(self, msg: Twist) -> None:
        self._last_in_v = float(msg.linear.x)
        self._last_in_w = float(msg.angular.z)

    def _on_scan(self, msg: LaserScan) -> None:
        self.supervisor.update_scan(
            msg.ranges,
            msg.angle_min,
            msg.angle_increment,
            msg.range_min,
            msg.range_max,
            time.monotonic(),
        )

    def _on_mcu_connected(self, msg: Bool) -> None:
        self.supervisor.update_mcu_connected(bool(msg.data), time.monotonic())

    def _on_mcu_status(self, msg: String) -> None:
        try:
            payload = json.loads(msg.data)
        except ValueError:
            return
        if isinstance(payload, dict):
            self.supervisor.update_mcu_status(payload, time.monotonic())

    def _on_reset(self, msg: String) -> None:
        self.get_logger().info(f"收到 /safety/reset({msg.data})，解除安全监督锁存")
        self.supervisor.clear_latch()

    def _on_timer(self) -> None:
        dec = self.supervisor.evaluate(self._last_in_v, self._last_in_w, time.monotonic())
        tw = Twist()
        tw.linear.x = dec.linear_x
        tw.angular.z = dec.angular_z
        self.pub_cmd.publish(tw)

        lock_msg = Bool()
        lock_msg.data = dec.latched
        self.pub_estop_lock.publish(lock_msg)

        if dec.trigger_mcu_stop:
            stop_msg = String()
            stop_msg.data = f"safety_supervisor:{dec.reason}"
            self.pub_stop.publish(stop_msg)
            self.get_logger().warning(f"触发安全急停锁存: {dec.reason}")

        st = String()
        st.data = json.dumps(
            {
                "zone": dec.zone,
                "front_min_m": dec.front_min_m,
                "latched": dec.latched,
                "reason": dec.reason,
            },
            separators=(",", ":"),
        )
        self.pub_status.publish(st)


def main(args=None) -> int:
    rclpy.init(args=args)
    node = SafetySupervisorNode()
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
