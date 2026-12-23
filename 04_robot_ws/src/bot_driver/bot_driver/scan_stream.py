"""Read-only /scan -> newline-delimited JSON for a non-ROS workstation."""

import json
import math
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan


def encode(msg):
    return json.dumps({
        "stamp_ns": msg.header.stamp.sec * 10**9 + msg.header.stamp.nanosec,
        "frame": msg.header.frame_id,
        "start": msg.angle_min,
        "step": msg.angle_increment,
        "mm": [round(r * 1000) if math.isfinite(r) and msg.range_min <= r <= msg.range_max
               else None for r in msg.ranges],
    }, separators=(",", ":"), allow_nan=False)


def main():
    rclpy.init()
    node = rclpy.create_node("scan_stream")
    last = time.monotonic()

    def receive(msg):
        nonlocal last
        print(encode(msg), flush=True)
        last = time.monotonic()

    node.create_subscription(LaserScan, "scan", receive, qos_profile_sensor_data)
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.5)
            if time.monotonic() - last > 6:
                node.get_logger().error("No /scan for 6 seconds")
                return 1
    except (KeyboardInterrupt, ExternalShutdownException, BrokenPipeError):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
