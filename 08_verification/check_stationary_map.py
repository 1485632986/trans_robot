"""Read-only smoke test inside the isolated stationary ROS 2 bench."""

import json
import math
import time
from collections import Counter

import rclpy
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformListener


def main():
    rclpy.init()
    node = rclpy.create_node("check_stationary_map")
    tf = Buffer()
    listener = TransformListener(tf, node)
    scans = []
    maps = []

    def scan(msg):
        if msg.header.frame_id != "laser_link" or not any(map(math.isfinite, msg.ranges)):
            raise ValueError("invalid laser scan")
        scans.append(rclpy.time.Time.from_msg(msg.header.stamp).nanoseconds)

    def grid(msg):
        counts = Counter(msg.data)
        if msg.header.frame_id != "map" or len(msg.data) != msg.info.width * msg.info.height:
            raise ValueError("invalid occupancy grid")
        maps.append(dict(width=msg.info.width, height=msg.info.height, resolution=msg.info.resolution,
                         occupied=counts[100], free=counts[0], unknown=counts[-1]))

    node.create_subscription(LaserScan, "/scan", scan, qos_profile_sensor_data)
    node.create_subscription(OccupancyGrid, "/map", grid,
                             QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    try:
        start = time.monotonic()
        while time.monotonic() - start < 20:
            rclpy.spin_once(node, timeout_sec=0.2)
            if len(scans) >= 70 and len(maps) >= 3:
                break
        now = node.get_clock().now().nanoseconds
        tf_ok = all(tf.can_transform(parent, child, rclpy.time.Time()) for parent, child in (
            ("map", "bench_odom"), ("bench_odom", "laser_link"), ("map", "laser_link")))
        last = maps[-1] if maps else {}
        age = (now - scans[-1]) / 1e9 if scans else None
        print(json.dumps(dict(scans=len(scans), age_s=age, maps=len(maps), tf_ok=tf_ok, grid=last)))
        if (len(scans) < 70 or not 0 <= age < 0.5 or any(b <= a for a, b in zip(scans, scans[1:]))
                or len(maps) < 3 or not tf_ok or not last["occupied"] or not last["free"]):
            raise SystemExit("Stationary scan -> TF -> map check failed")
    finally:
        listener.unregister()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
