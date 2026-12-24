"""多源速度仲裁 ROS 2 节点（/cmd_vel_teleop + /cmd_vel_nav -> /cmd_vel_muxed）。"""

import time

from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import Bool, String

from .cmd_vel_mux import CmdVelMux, SourceConfig


class CmdVelMuxNode(Node):
    """仲裁人工点动、Nav2 导航与急停锁存的 ROS 2 节点。"""

    def __init__(self) -> None:
        super().__init__("cmd_vel_mux_node")
        rate_hz = float(self.declare_parameter("publish_hz", 20.0).value)
        teleop_timeout = float(self.declare_parameter("teleop_timeout_s", 0.40).value)
        nav_timeout = float(self.declare_parameter("nav_timeout_s", 0.50).value)
        max_v = float(self.declare_parameter("max_linear_mps", 0.50).value)
        max_w = float(self.declare_parameter("max_angular_rps", 1.00).value)
        max_acc_x = float(self.declare_parameter("max_acc_x", 0.50).value)
        max_dec_x = float(self.declare_parameter("max_dec_x", 0.80).value)
        max_acc_w = float(self.declare_parameter("max_acc_w", 1.20).value)
        max_dec_w = float(self.declare_parameter("max_dec_w", 1.80).value)

        self.mux = CmdVelMux(
            sources=(
                SourceConfig("teleop", 50, teleop_timeout),
                SourceConfig("nav", 10, nav_timeout),
            ),
            max_linear_mps=max_v,
            max_angular_rps=max_w,
            max_acc_x=max_acc_x,
            max_dec_x=max_dec_x,
            max_acc_w=max_acc_w,
            max_dec_w=max_dec_w,
        )

        self.pub_cmd = self.create_publisher(Twist, "/cmd_vel_muxed", 10)
        self.pub_source = self.create_publisher(String, "/cmd_vel_mux/active_source", 10)
        self.create_subscription(Twist, "/cmd_vel_teleop", self._on_teleop, 10)
        self.create_subscription(Twist, "/cmd_vel_nav", self._on_nav, 10)
        self.create_subscription(Bool, "/safety/estop_lock", self._on_estop_lock, 10)

        period = 1.0 / max(1.0, rate_hz)
        self.create_timer(period, self._on_timer)
        self.get_logger().info(
            f"cmd_vel_mux_node started: rate={rate_hz:.1f}Hz max_v={max_v} max_w={max_w}"
        )

    def _on_teleop(self, msg: Twist) -> None:
        self.mux.update_source("teleop", msg.linear.x, msg.angular.z, time.monotonic())

    def _on_nav(self, msg: Twist) -> None:
        self.mux.update_source("nav", msg.linear.x, msg.angular.z, time.monotonic())

    def _on_estop_lock(self, msg: Bool) -> None:
        self.mux.set_estop_lock(bool(msg.data))

    def _on_timer(self) -> None:
        out = self.mux.step(time.monotonic())
        tw = Twist()
        tw.linear.x = out.linear_x
        tw.angular.z = out.angular_z
        self.pub_cmd.publish(tw)

        src = String()
        src.data = out.active_source
        self.pub_source.publish(src)


def main(args=None) -> int:
    rclpy.init(args=args)
    node = CmdVelMuxNode()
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
