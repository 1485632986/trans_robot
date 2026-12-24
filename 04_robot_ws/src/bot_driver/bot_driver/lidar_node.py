"""Hardware-only ROS 2 node. Opening the serial port is always explicit."""

import os
import time

import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
import serial

from .lidar import Lidar, START


def make_message(scan, lidar, frame_id, received_ns):
    msg = LaserScan()
    msg.header.frame_id = frame_id
    msg.header.stamp = Time(
        nanoseconds=max(0, received_ns - round(scan.age * 1e9))
    ).to_msg()
    msg.angle_min = lidar.angle_min
    msg.angle_increment = lidar.increment
    msg.angle_max = lidar.angle_min + (lidar.bins - 1) * lidar.increment
    msg.scan_time = scan.period
    # Positive angles go left. For a clockwise scanner the array is reversed
    # w.r.t. acquisition, so times decrease from ranges[0] to ranges[-1].
    msg.time_increment = scan.period / lidar.bins * (-1 if lidar.clockwise else 1)
    msg.range_min = lidar.range_min
    msg.range_max = lidar.range_max
    msg.ranges = scan.ranges
    msg.intensities = scan.intensities
    return msg


class LidarNode(Node):
    def __init__(self):
        super().__init__("lidar_node")
        self.port = None

    def start(self):
        def param(name, default):
            return self.declare_parameter(name, default).value

        device = param("port", "")
        baudrate = param("baudrate", 230400)
        send_start = param("send_start", True)
        self.frame_id = param("frame_id", "laser_link")
        if not device or not self.frame_id or self.frame_id.startswith("/"):
            raise ValueError("Set port explicitly and specify a relative, nonempty frame_id")
        if self.get_parameter("use_sim_time").value:
            raise ValueError("Hardware lidar requires use_sim_time=false")
        self.lidar = Lidar(
            param("bins", 600), param("range_min", 0.05),
            param("range_max", 8.0), param("clockwise", True),
        )
        self.publisher = self.create_publisher(LaserScan, "scan", qos_profile_sensor_data)
        self.port = serial.Serial(
            port=None, baudrate=baudrate, timeout=0, write_timeout=0.5,
            exclusive=True if os.name == "posix" else None,
        )
        self.port.dtr = self.port.rts = False
        self.port.port = device
        self.port.open()
        self.port.reset_input_buffer()
        if send_start:
            self.port.write(START)
        self.get_logger().info(f"{device} @ {baudrate} -> {self.publisher.topic_name}")
        self.last_poll = self.last_scan = time.monotonic()
        self.scans = 0
        self.create_timer(0.005, self.poll)

    def poll(self):
        now = time.monotonic()
        if now - self.last_poll > 0.5:
            self.port.reset_input_buffer()
            self.lidar.reset()
            self.get_logger().warning("Discarded stale serial backlog")
        self.last_poll = now
        data = self.port.read(min(self.port.in_waiting, 8192))
        if data:
            received = self.get_clock().now().nanoseconds
            for scan in self.lidar.feed(data):
                self.publisher.publish(make_message(scan, self.lidar, self.frame_id, received))
                self.scans += 1
                self.last_scan = now
                if self.scans == 1 or self.scans % 100 == 0:
                    self.get_logger().info(
                        f"scans={self.scans} packets={self.lidar.packets} "
                        f"crc_errors={self.lidar.crc_errors} dropped={self.lidar.dropped} "
                        f"overlaps={self.lidar.boundary_overlaps}"
                    )
        if now - self.last_scan > 3.0:
            raise TimeoutError("No valid complete scan for 3 s; check power, port and baudrate")

    def destroy_node(self):
        if hasattr(self, "lidar"):
            self.get_logger().info(
                f"final scans={getattr(self, 'scans', 0)} packets={self.lidar.packets} "
                f"crc_errors={self.lidar.crc_errors} dropped={self.lidar.dropped} "
                f"overlaps={self.lidar.boundary_overlaps}"
            )
        if self.port is not None:
            self.port.close()
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = LidarNode()
    try:
        node.start()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except (OSError, ValueError, serial.SerialException) as exc:
        node.get_logger().error(str(exc))
        return 1
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    return 0
