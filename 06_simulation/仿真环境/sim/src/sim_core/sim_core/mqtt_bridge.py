#!/usr/bin/env python3
# Copyright 2026 sim_core maintainers
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""MQTT <-> ROS 2 bridge for the inspection-robot simulation.

Direction map (docs/design.md section 5):
  MQTT pt/robot/r1/cmd      -> ROS /sim/cmd       (JSON passthrough)
  MQTT pt/sim/debug         -> ROS /sim/debug     (JSON passthrough, sim ops)
  MQTT pt/sim/inject        -> ROS /sim/inject    (JSON passthrough)
  ROS /sim/status           -> MQTT pt/robot/r1/status   (retained)
  ROS /sim/env              -> MQTT pt/robot/r1/env
  ROS /sim/event            -> MQTT pt/robot/r1/event
  ROS /sim/progress         -> MQTT pt/robot/r1/task/{task_id}/progress

/sim/comm_hold (JSON {"duration": seconds}) pauses ALL MQTT publishing for
that duration to emulate a communication loss; incoming commands are still
forwarded to ROS during the hold (per the agreed spec, only publishing stops).

The broker host comes from the MQTT_HOST environment variable (default "mqtt",
the docker-compose service name), port from MQTT_PORT (default 1883).
Everything uses MQTT QoS 1. paho-mqtt's network loop reconnects automatically
and subscriptions are re-established on every (re)connect.
"""

import os
import time

import paho.mqtt.client as mqtt

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from .common import (clamp, decode_msg, load_scene, mqtt_topic, robot_id,
                     ros_topic)


class MqttBridge(Node):
    """Bidirectional MQTT/ROS bridge with comm-loss publish suppression."""

    def __init__(self) -> None:
        super().__init__('mqtt_bridge')
        scene = load_scene()
        self.robot = robot_id(scene)
        mqtt_cfg = scene.get('mqtt') or {}
        self.mqtt_host = os.environ.get('MQTT_HOST',
                                        str(mqtt_cfg.get('default_host', 'mqtt')))
        self.mqtt_port = int(os.environ.get('MQTT_PORT', mqtt_cfg.get('port', 1883)))
        self.mqtt_qos = int(mqtt_cfg.get('qos', 1))

        # MQTT topics
        self.topic_mqtt_cmd = mqtt_topic(scene, 'cmd', f'pt/robot/{self.robot}/cmd')
        self.topic_mqtt_inject = mqtt_topic(scene, 'inject', 'pt/sim/inject')
        self.topic_mqtt_debug = mqtt_topic(scene, 'debug', 'pt/sim/debug')
        self.topic_mqtt_status = mqtt_topic(scene, 'status', f'pt/robot/{self.robot}/status')
        self.topic_mqtt_env = mqtt_topic(scene, 'env', f'pt/robot/{self.robot}/env')
        self.topic_mqtt_event = mqtt_topic(scene, 'event', f'pt/robot/{self.robot}/event')
        self.prefix_mqtt_progress = mqtt_topic(
            scene, 'progress_prefix', f'pt/robot/{self.robot}/task')

        # ROS topics
        self.pub_cmd = self.create_publisher(
            String, ros_topic(scene, 'cmd', '/sim/cmd'), 10)
        self.pub_inject = self.create_publisher(
            String, ros_topic(scene, 'inject', '/sim/inject'), 10)
        self.pub_debug = self.create_publisher(
            String, ros_topic(scene, 'debug', '/sim/debug'), 10)
        self.create_subscription(
            String, ros_topic(scene, 'status', '/sim/status'),
            self._on_ros_status, 10)
        self.create_subscription(
            String, ros_topic(scene, 'env', '/sim/env'), self._on_ros_env, 10)
        self.create_subscription(
            String, ros_topic(scene, 'event', '/sim/event'), self._on_ros_event, 10)
        self.create_subscription(
            String, ros_topic(scene, 'progress', '/sim/progress'),
            self._on_ros_progress, 10)
        self.create_subscription(
            String, ros_topic(scene, 'comm_hold', '/sim/comm_hold'),
            self._on_ros_comm_hold, 10)

        # Comm-loss state: while time.monotonic() < hold_until, all MQTT
        # publishing is suppressed (incoming MQTT -> ROS keeps flowing).
        self.hold_until = 0.0

        # Map inbound MQTT topics to ROS publishers.
        self.ros_map = {
            self.topic_mqtt_cmd: self.pub_cmd,
            self.topic_mqtt_inject: self.pub_inject,
            self.topic_mqtt_debug: self.pub_debug,
        }

        self.client = self._make_client()
        # connect_async + loop_start: retries transparently while the broker
        # container is still booting and after any connection loss.
        self.client.connect_async(self.mqtt_host, self.mqtt_port, keepalive=30)
        self.client.loop_start()
        self.get_logger().info(
            f'MQTT bridge up: robot={self.robot} broker={self.mqtt_host}:'
            f'{self.mqtt_port}')

    # ------------------------------------------------------------------ #
    # paho client                                                        #
    # ------------------------------------------------------------------ #
    def _make_client(self) -> mqtt.Client:
        """Create a paho client compatible with both paho 1.x and 2.x APIs."""
        client_id = f'sim-core-bridge-{self.robot}'
        try:  # paho-mqtt >= 2.0 requires the callback API version argument
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=client_id)
        except AttributeError:  # paho-mqtt 1.x (Ubuntu 22.04 python3-paho-mqtt)
            client = mqtt.Client(client_id=client_id)
        client.on_connect = self._on_mqtt_connect
        client.on_disconnect = self._on_mqtt_disconnect
        client.on_message = self._on_mqtt_message
        client.reconnect_delay_set(min_delay=1, max_delay=10)
        return client

    def _on_mqtt_connect(self, client, userdata, flags, rc, properties=None):
        self.get_logger().info(
            f'MQTT connected to {self.mqtt_host}:{self.mqtt_port} (rc={rc})')
        client.subscribe(
            [(self.topic_mqtt_cmd, self.mqtt_qos),
             (self.topic_mqtt_inject, self.mqtt_qos),
             (self.topic_mqtt_debug, self.mqtt_qos)])

    def _on_mqtt_disconnect(self, client, userdata, rc, properties=None):
        self.get_logger().warn(
            f'MQTT disconnected (rc={rc}); paho auto-reconnect is active')

    def _on_mqtt_message(self, client, userdata, msg):
        publisher = self.ros_map.get(msg.topic)
        if publisher is None:
            self.get_logger().warn(f'MQTT message on unexpected topic: {msg.topic}')
            return
        # Bidirectional comm-loss: block inbound platform cmd during hold
        # while keeping /sim/debug reachable for operator rescue (risk.md R4).
        if time.monotonic() < self.hold_until and msg.topic == self.topic_mqtt_cmd:
            self.get_logger().warn(
                f'comm hold active: dropped inbound MQTT cmd on {msg.topic}')
            return
        out = String()
        out.data = msg.payload.decode('utf-8', 'replace')
        publisher.publish(out)

    # ------------------------------------------------------------------ #
    # ROS -> MQTT (outgoing, suppressed during comm hold)                #
    # ------------------------------------------------------------------ #
    def _publish_mqtt(self, topic: str, payload: str, retain: bool = False) -> None:
        if time.monotonic() < self.hold_until:
            self.get_logger().info(f'comm hold active: dropped MQTT publish on {topic}')
            return
        self.client.publish(topic, payload, qos=self.mqtt_qos, retain=retain)

    def _on_ros_status(self, msg: String) -> None:
        self._publish_mqtt(self.topic_mqtt_status, msg.data, retain=True)

    def _on_ros_env(self, msg: String) -> None:
        self._publish_mqtt(self.topic_mqtt_env, msg.data)

    def _on_ros_event(self, msg: String) -> None:
        self._publish_mqtt(self.topic_mqtt_event, msg.data)

    def _on_ros_progress(self, msg: String) -> None:
        payload = decode_msg(msg.data)
        task_id = payload.get('task_id') if payload else None
        if not task_id:
            self.get_logger().warn(
                f'progress without task_id dropped: {msg.data[:120]}')
            return
        self._publish_mqtt(f'{self.prefix_mqtt_progress}/{task_id}/progress', msg.data)

    def _on_ros_comm_hold(self, msg: String) -> None:
        payload = decode_msg(msg.data) or {}
        duration = clamp(float(payload.get('duration', 10.0)), 0.0, 600.0)
        self.hold_until = time.monotonic() + duration
        self.get_logger().warn(
            f'comm hold requested: MQTT publishing paused for {duration:.1f}s')

    def destroy_node(self) -> bool:
        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception:  # noqa: BLE001 - shutdown must never raise
            pass
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = MqttBridge()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
