"""差速轮式里程计 ROS 2 节点（发布 /odom 与 odom -> base_link 动态 TF）。

安全与架构约束：
- 仅依据底盘编码器/轮速反馈积分动态 odom -> base_link，绝不用固定静态 TF 代替运动；
- 与雷达驱动共享同一节点时钟，确保每帧扫描（含负 time_increment）可查连续 TF。
"""

import json
import time

from geometry_msgs.msg import TransformStamped
from nav_msgs.msg import Odometry
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_msgs.msg import String
from tf2_ros import TransformBroadcaster

from .odometry import DiffDriveOdometry


class OdomNode(Node):
    """订阅底盘轮速 JSON（/mcu/status），发布 /odom 与动态 odom -> base_link。"""

    def __init__(self) -> None:
        super().__init__("odom_node")
        wheel_radius = float(self.declare_parameter("wheel_radius", 0.065).value)
        wheel_sep = float(self.declare_parameter("wheel_separation", 0.35).value)
        self.odom_frame = str(self.declare_parameter("odom_frame", "odom").value)
        self.base_frame = str(self.declare_parameter("base_frame", "base_link").value)
        self.status_topic = str(self.declare_parameter("status_topic", "/mcu/status").value)

        self.integrator = DiffDriveOdometry(wheel_radius=wheel_radius, wheel_separation=wheel_sep)
        self.pub_odom = self.create_publisher(Odometry, "odom", 20)
        self.tf_broadcaster = TransformBroadcaster(self)
        self.create_subscription(String, self.status_topic, self._on_mcu_status, 20)
        self.last_rx_mono = time.monotonic()
        self._unvalid_feedback_warned = False
        self.get_logger().info(
            f"odom_node ready: {self.status_topic} -> /odom ({self.odom_frame}->{self.base_frame})"
        )

    def _on_mcu_status(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
        except (ValueError, TypeError) as exc:
            self.get_logger().warning(f"丢弃非法轮速状态帧: {exc}")
            return

        # 铁律：feedback_valid != True 或缺少真实轮速字段时，绝不用目标 RPM 伪造里程计
        if data.get("feedback_valid") is not True or "left_rpm" not in data or "right_rpm" not in data:
            if not self._unvalid_feedback_warned:
                self._unvalid_feedback_warned = True
                self.get_logger().warning(
                    "MCU 状态 feedback_valid!=true 或缺少实测 left_rpm/right_rpm，拒绝发布伪造里程计"
                )
            return

        try:
            left_rpm = float(data["left_rpm"])
            right_rpm = float(data["right_rpm"])
        except (ValueError, TypeError) as exc:
            self.get_logger().warning(f"丢弃非法轮速数值: {exc}")
            return

        now_msg = self.get_clock().now().to_msg()
        stamp_ns = now_msg.sec * 10**9 + now_msg.nanosec
        try:
            sample = self.integrator.update_rpm(left_rpm, right_rpm, stamp_ns)
        except ValueError as exc:
            self.get_logger().warning(f"里程计积分跳过异常帧: {exc}")
            return

        qx, qy, qz, qw = sample.quaternion
        odom = Odometry()
        odom.header.stamp = now_msg
        odom.header.frame_id = self.odom_frame
        odom.child_frame_id = self.base_frame
        odom.pose.pose.position.x = sample.x
        odom.pose.pose.position.y = sample.y
        odom.pose.pose.orientation.x = qx
        odom.pose.pose.orientation.y = qy
        odom.pose.pose.orientation.z = qz
        odom.pose.pose.orientation.w = qw
        odom.twist.twist.linear.x = sample.vx
        odom.twist.twist.angular.z = sample.vyaw
        self.pub_odom.publish(odom)

        tf_msg = TransformStamped()
        tf_msg.header.stamp = now_msg
        tf_msg.header.frame_id = self.odom_frame
        tf_msg.child_frame_id = self.base_frame
        tf_msg.transform.translation.x = sample.x
        tf_msg.transform.translation.y = sample.y
        tf_msg.transform.rotation.x = qx
        tf_msg.transform.rotation.y = qy
        tf_msg.transform.rotation.z = qz
        tf_msg.transform.rotation.w = qw
        self.tf_broadcaster.sendTransform(tf_msg)
        self.last_rx_mono = time.monotonic()


def main(args=None) -> int:
    rclpy.init(args=args)
    node = OdomNode()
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
