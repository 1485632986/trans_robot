"""ROS 2 + POSIX virtual UART integration. Never open a real device in CI."""

import json
import math
import os
import select
import sys
import time
import unittest

from test_lidar import stream
from bot_driver.lidar import START


@unittest.skipUnless(sys.platform.startswith("linux"), "Requires Linux ROS 2 and a PTY")
class TestLidarRos(unittest.TestCase):
    def test_uart_to_scan_and_timeout(self):
        import rclpy
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan
        from bot_driver.lidar_node import LidarNode
        from bot_driver.scan_stream import encode

        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        topic = f"/test_lidar_{os.getpid()}"
        rclpy.init(args=["--ros-args", "-p", f"port:={os.ttyname(slave)}",
                         "-r", f"scan:={topic}"])
        self.addCleanup(rclpy.try_shutdown)
        node = LidarNode()
        self.addCleanup(node.destroy_node)
        node.start()
        self.assertTrue(select.select([master], [], [], 1)[0])
        self.assertEqual(os.read(master, 64), START)

        received = []
        node.create_subscription(LaserScan, topic, received.append, qos_profile_sensor_data)
        limit = time.monotonic() + 2
        while not node.publisher.get_subscription_count() and time.monotonic() < limit:
            rclpy.spin_once(node, timeout_sec=0.02)
        self.assertGreater(node.publisher.get_subscription_count(), 0)
        os.write(master, stream(61))
        limit = time.monotonic() + 2
        while not received and time.monotonic() < limit:
            rclpy.spin_once(node, timeout_sec=0.02)
        msg, = received
        self.assertEqual(msg.header.frame_id, "laser_link")
        self.assertGreater(msg.header.stamp.sec, 0)
        self.assertEqual(len(msg.ranges), 600)
        self.assertEqual(len(msg.intensities), 600)
        self.assertAlmostEqual(msg.angle_max, msg.angle_min + 599 * msg.angle_increment, places=5)
        self.assertAlmostEqual(msg.angle_increment * 600, math.tau, places=5)
        self.assertAlmostEqual(msg.scan_time, 0.144)
        self.assertAlmostEqual(msg.time_increment, -0.144 / 600)
        self.assertTrue(any(math.isnan(r) for r in msg.ranges))
        self.assertAlmostEqual(min(filter(math.isfinite, msg.ranges)), 0.45)
        frame = json.loads(encode(msg))
        self.assertEqual(frame["frame"], "laser_link")
        self.assertEqual(len(frame["mm"]), 600)
        self.assertIn(None, frame["mm"])
        self.assertEqual(min(filter(None, frame["mm"])), 450)
        node.last_scan -= 4
        with self.assertRaises(TimeoutError):
            node.poll()
        self.assertEqual(node.scans, 1)
