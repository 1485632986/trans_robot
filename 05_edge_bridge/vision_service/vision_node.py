"""边缘视觉抓拍 ROS 2 节点入口（订阅 /vision/capture_request，发布结果与 /mission/event）。"""

import json
from pathlib import Path

from .capture_service import VisionCaptureService


def main(args=None) -> int:
    import rclpy
    from rclpy.executors import ExternalShutdownException
    from rclpy.node import Node
    from std_msgs.msg import String

    class VisionCaptureNode(Node):
        def __init__(self) -> None:
            super().__init__("vision_capture_node")
            out_dir = Path(str(self.declare_parameter("output_dir", "/tmp/inspection_captures").value))
            mode = str(self.declare_parameter("mode", "v4l2").value)
            device = str(self.declare_parameter("device", "/dev/video0").value)
            self.service = VisionCaptureService(out_dir, mode=mode, device=device)

            self.pub_result = self.create_publisher(String, "/vision/capture_result", 10)
            self.pub_event = self.create_publisher(String, "/mission/event", 10)
            self.create_subscription(String, "/vision/capture_request", self._on_request, 10)
            self.get_logger().info(f"vision_capture_node started: mode={mode} device={device} out={out_dir}")

        def _on_request(self, msg: String) -> None:
            try:
                req = json.loads(msg.data)
            except ValueError:
                return
            if not isinstance(req, dict):
                return
            res = self.service.capture_for_point(
                str(req.get("task_id", "")),
                str(req.get("run_id", "")),
                str(req.get("point_id", "")),
            )
            out = String()
            out.data = json.dumps(res.to_mission_event(), separators=(",", ":"), ensure_ascii=False)
            self.pub_result.publish(out)
            self.pub_event.publish(out)

    rclpy.init(args=args)
    node = VisionCaptureNode()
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
