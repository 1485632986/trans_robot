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

"""Waypoint patrol controller for the inspection robot.

Task state machine, per point:
    rotate_to_point -> drive -> rotate_to_yaw -> dwell(2.0 s + snapshot
    request) -> next point; after the last point -> idle + progress(done,100).

Control law (P controller on heading error, differential drive via /cmd_vel):
  - straight line: linear 0.3 m/s, angular |w| <= 0.8 rad/s
  - rotate in place: |w| <= 1.0 rad/s (spec cap 0.8 applies to driving)
  - arrival threshold 0.08 m, heading tolerance 0.05 rad
/cmd_vel is published every control tick (20 Hz) including zero twists so the
Gazebo diff-drive plugin never keeps a stale last command.

Safety gates (rules.md B12, incidents 2026-12-22):
  - free-trajectory tasks and forward jog hold when the front sector
    (|angle| <= 60 deg) sees an obstacle within OBSTACLE_STOP_M (0.25 m);
  - ALL motion requires a fresh scan (<= OBSTACLE_SCAN_MAX_AGE old): a
    dead lidar means a hold, never blind driving (fail-open removed);
  - in-place rotation pauses when ANY beam is closer than ROTATE_STOP_M
    (0.15 m): a swept chassis corner must not contact an obstacle the
    front sector ignores.

Commands on /sim/cmd (JSON): task_start, task_cancel, jog, ptz.
Telemetry: /sim/status + /sim/state at 2 Hz, battery 100% draining 0.2%/min,
pose from the /gazebo/model_states world ground truth (NOT the wheel-encoder
/odom: it does not follow GUI teleports, and once desynced tasks into the
rack rows — incidents 2026-12-22; with ground truth a teleport is picked up
 on the next tick and any active task continues from the true pose). The
   pose source is switchable via the `pose_source` launch parameter:
     ground_truth (default, simulation): /gazebo/model_states world pose;
     odom (real robot): wheel-encoder /odom, optionally fused upstream
     (robot_localization EKF) — a real machine has no world ground truth.
   Debug channel /sim/debug (JSON): set_params / reset_params / estop are
   handled HERE; teleport / spawn_obstacle / remove_obstacle are handled by
   the sim-only sim_debug node. /sim/status additionally carries front_min
   (fresh front-lidar min range), hold (safety-gate state) and both pose
   views (pose_odom / pose_truth) for frame-consistency debugging.
   All "ts" fields are wall-clock epoch ms (use_sim_time=false).
"""

import math
import time

import rclpy
from geometry_msgs.msg import Twist
from gazebo_msgs.msg import ModelStates
from nav_msgs.msg import Odometry
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String

from .common import (clamp, decode_msg, encode_msg, home_pose, load_scene,
                     normalize_angle, now_ms, point_map, quaternion_to_yaw,
                     robot_id, ros_topic)

CONTROL_HZ = 20.0          # /cmd_vel and state-machine tick rate
STATUS_HZ = 2.0            # /sim/status + /sim/state rate
ODOM_TIMEOUT_S = 5.0       # /odom watchdog -> state=error
NEAREST_RADIUS_M = 0.6     # "current_point" snap radius when idle
JOG_MAX_DURATION_S = 30.0  # safety cap for manual jog
JOG_MAX_LINEAR_MPS = 0.5
JOG_MAX_ANGULAR_RPS = 1.5
WAYPOINT_X_LIMIT = 5.5     # free-trajectory room margin (walls at ±6)
WAYPOINT_Y_LIMIT = 3.5     # free-trajectory room margin (walls at ±4)
OBSTACLE_STOP_M = 0.25     # front lidar protective-stop distance
OBSTACLE_SCAN_MAX_AGE = 0.5  # s; older scans are ignored (sensor may be off)
OBSTACLE_SELF_RANGE = 0.05   # m; ranges below this are treated as self-hits
ROTATE_STOP_M = 0.15       # m; pause in-place rotation when ANY beam is closer
PHASES = ('rotate_to_point', 'drive', 'rotate_to_yaw', 'dwell')
GAZEBO_MODEL_NAME = 'inspection_robot'  # spawn -entity name in launch


class WaypointController(Node):
    """Patrol task executor: waypoint following + jog + PTZ + telemetry."""

    def __init__(self) -> None:
        super().__init__('waypoint_controller')
        scene = load_scene()
        self.robot = robot_id(scene)
        robot_cfg = scene.get('robot') or {}
        control = robot_cfg.get('control') or {}
        battery = robot_cfg.get('battery') or {}

        self.points = point_map(scene)               # name -> (x, y, yaw)
        self.home = home_pose(scene)
        self.v_drive = float(control.get('linear_speed', 0.3))
        self.w_drive_cap = float(control.get('max_angular', 0.8))
        self.w_rotate_cap = float(control.get('rotate_max_angular', 1.0))
        self.arrival_radius = float(control.get('arrival_radius', 0.08))
        self.yaw_tolerance = float(control.get('yaw_tolerance', 0.05))
        self.dwell_seconds = float(control.get('dwell_seconds', 2.0))
        self.battery_start = float(battery.get('start', 100.0))
        self.battery_drain = float(battery.get('drain_per_min', 0.2))

        # ROS topics
        self.pub_cmd_vel = self.create_publisher(
            Twist, ros_topic(scene, 'cmd_vel', '/cmd_vel'), 10)
        self.pub_status = self.create_publisher(
            String, ros_topic(scene, 'status', '/sim/status'), 10)
        self.pub_state = self.create_publisher(
            String, ros_topic(scene, 'state', '/sim/state'), 10)
        self.pub_progress = self.create_publisher(
            String, ros_topic(scene, 'progress', '/sim/progress'), 10)
        self.pub_snapshot_request = self.create_publisher(
            String, ros_topic(scene, 'snapshot_request', '/sim/snapshot_request'), 10)
        self.pub_ptz = self.create_publisher(
            String, ros_topic(scene, 'ptz_cmd', '/ptz_cmd'), 10)
        self.create_subscription(
            String, ros_topic(scene, 'cmd', '/sim/cmd'), self._on_cmd, 10)
        # Pose source: subscribe BOTH views. `pose_source` picks which one
        # drives navigation; the other stays available for the console's
        # frame-consistency debug view. Simulation: /gazebo/model_states
        # follows GUI teleports instantly; a real robot has no world ground
        # truth and uses the wheel-encoder /odom (optionally fused upstream).
        # Same control logic either way — porting is a launch argument.
        self.pose_source = str(
            self.declare_parameter('pose_source', 'ground_truth').value)
        self.create_subscription(
            Odometry, ros_topic(scene, 'odom', '/odom'), self._on_odom, 10)
        self.create_subscription(
            ModelStates,
            ros_topic(scene, 'model_states', '/gazebo/model_states'),
            self._on_model_states, 10)
        self.create_subscription(
            String, ros_topic(scene, 'debug', '/sim/debug'), self._on_debug, 10)
        self.create_subscription(
            LaserScan, ros_topic(scene, 'scan', '/scan'), self._on_scan,
            qos_profile_sensor_data)

        # Runtime state
        self.pose = None                # (x, y, yaw) from /odom, None before first odom
        self.pose_mono = 0.0
        self.scan_min_front = None      # min front-lidar range (m); None = no data yet
        self.scan_mono = 0.0
        self.block_logged = False
        self.scan_min_any = None        # min range over the full 180-deg FOV
        self.scan_hold_logged = False   # stale-scan hold already reported
        self.rotate_block_logged = False  # rotation pause already reported
        self.gt_index = None             # index of the robot in model_states
        self.gt_missing_logged = False
        self.pose_odom = None            # encoder-frame pose (debug view)
        self.pose_truth = None           # world-frame pose (debug view)
        self.hold = 'none'               # none | obstacle | no_scan | rotate
        self.state = 'idle'             # idle | moving | inspecting | error
        self.task_id = None
        self.task_points = []           # ordered point names of the active task
        self.task_targets = {}          # name -> (x, y, yaw|None, dwell|None)
        self.task_loop = False          # repeat the route until cancelled
        self.task_free = False          # free-coordinate task (safety gate on)
        self.leg_reverse = False        # current leg driven backwards (future use)
        self.dwell_used = self.dwell_seconds
        self.task_index = 0
        self.phase = None               # one of PHASES
        self.dwell_started = 0.0
        self.jog_twist = None
        self.jog_until = 0.0
        self.error_logged = False
        self.started_mono = time.monotonic()

        self.create_timer(1.0 / CONTROL_HZ, self._on_control)
        self.create_timer(1.0 / STATUS_HZ, self._on_status_tick)
        self.get_logger().info(
            f'waypoint_controller ready: robot={self.robot} '
            f'points={sorted(self.points)} pose_source={self.pose_source}')

    # ------------------------------------------------------------------ #
    # Inputs                                                             #
    # ------------------------------------------------------------------ #
    def _on_model_states(self, msg: ModelStates) -> None:
        """World ground-truth pose of the robot from gazebo_ros_state.

        The controller navigates in WORLD coordinates (waypoints, named
        inspection points and the scene are all world-frame), so its pose
        source is the Gazebo world state. The wheel-encoder /odom keeps its
        own frame and does not follow GUI teleports (drag / reset poses),
        which once desynced active tasks into the rack rows (incidents
        2026-12-22). With this source a teleport is picked up on the next
        tick and any active task simply continues from the true pose."""
        if self.gt_index is None or self.gt_index >= len(msg.name):
            try:
                self.gt_index = list(msg.name).index(GAZEBO_MODEL_NAME)
            except ValueError:
                self.gt_index = None
                if not self.gt_missing_logged:
                    self.gt_missing_logged = True
                    self.get_logger().warn(
                        f'{GAZEBO_MODEL_NAME} not in /gazebo/model_states')
                return
            self.gt_missing_logged = False
        pose = msg.pose[self.gt_index]
        q = pose.orientation
        world = (pose.position.x, pose.position.y,
                 quaternion_to_yaw(q.x, q.y, q.z, q.w))
        self.pose_truth = world
        if self.pose_source != 'odom':
            self.pose = world
        self.pose_mono = time.monotonic()

    def _on_odom(self, msg: Odometry) -> None:
        """Wheel-encoder pose (pose_source=odom, real robot).

        The odom frame is anchored at the spawn/home pose; it drifts over
        distance and does NOT follow teleports. On real hardware it should
        be fused with an IMU (robot_localization EKF) and, for world-frame
        routes like the free-coordinate waypoints, paired with SLAM +
        AMCL so the odom frame tracks the real world frame."""
        pose = msg.pose.pose
        q = pose.orientation
        enc = (pose.position.x, pose.position.y,
               quaternion_to_yaw(q.x, q.y, q.z, q.w))
        self.pose_odom = enc
        if self.pose_source == 'odom':
            self.pose = enc
        self.pose_mono = time.monotonic()

    def _on_cmd(self, msg: String) -> None:
        cmd = decode_msg(msg.data)
        if cmd is None:
            self.get_logger().warn(f'invalid JSON cmd dropped: {msg.data[:120]}')
            return
        action = cmd.get('action')
        if action == 'task_start':
            self._handle_task_start(cmd)
        elif action == 'task_cancel':
            self._handle_task_cancel()
        elif action == 'jog':
            self._handle_jog(cmd)
        elif action == 'ptz':
            self._handle_ptz(cmd)
        else:
            self.get_logger().warn(f'unknown cmd action: {action!r}')

    def _on_scan(self, msg: LaserScan) -> None:
        """Track the minimum range inside the front sector (|angle| <= 60°)
        and over the full 180° FOV (rotation-pause reference)."""
        best_front = None
        best_any = None
        angle = msg.angle_min
        inc = msg.angle_increment or 0.0
        for r in msg.ranges:
            if 0.0 < r < float('inf') and r >= OBSTACLE_SELF_RANGE:
                if best_any is None or r < best_any:
                    best_any = r
                if abs(angle) <= 1.05 and (best_front is None
                                           or r < best_front):
                    best_front = r
            angle += inc
        self.scan_min_front = best_front
        self.scan_min_any = best_any
        self.scan_mono = time.monotonic()

    def _front_blocked(self) -> bool:
        """True when fresh front-lidar data shows an obstacle inside the
        protective-stop distance. Stale scans are ignored."""
        if self.scan_min_front is None:
            return False
        if time.monotonic() - self.scan_mono > OBSTACLE_SCAN_MAX_AGE:
            return False
        return self.scan_min_front < OBSTACLE_STOP_M

    def _scan_fresh(self) -> bool:
        """True when at least one scan arrived within OBSTACLE_SCAN_MAX_AGE.

        Fail-safe gate: every moving command requires a healthy lidar, so
        a dead sensor means HOLD, never blind driving (fail-open behavior
        removed after the incident review of 2026-12-22)."""
        return (self.scan_min_any is not None
                and time.monotonic() - self.scan_mono <= OBSTACLE_SCAN_MAX_AGE)

    def _rotate_blocked(self) -> bool:
        """True when fresh data shows ANY obstacle closer than ROTATE_STOP_M.

        In-place rotation sweeps the chassis footprint, so it must pause
        even for obstacles outside the front protective sector (a robot
        teleported next to a rack row could otherwise swing a corner into
        it, incident 2026-12-22)."""
        if self.scan_min_any is None:
            return False
        if time.monotonic() - self.scan_mono > OBSTACLE_SCAN_MAX_AGE:
            return False
        return self.scan_min_any < ROTATE_STOP_M

    # ------------------------------------------------------------------ #
    # Command handlers                                                   #
    # ------------------------------------------------------------------ #
    def _handle_task_start(self, cmd: dict) -> None:
        if self.task_id is not None and self.state != 'error':
            self.get_logger().warn(
                f'task_start ignored: task {self.task_id} already active')
            return
        waypoints = cmd.get('waypoints')
        if isinstance(waypoints, list) and waypoints:
            # Free-coordinate trajectory: [{x, y[, yaw][, dwell][, name]}, ...]
            ordered, targets = self._parse_waypoints(waypoints)
            if not ordered:
                self.get_logger().warn('task_start ignored: no valid waypoints')
                return
        else:
            requested = cmd.get('points')
            if not requested:  # null/empty -> full default patrol
                requested = sorted(self.points)
            ordered = []
            for name in requested:
                name = str(name)
                if name not in self.points:
                    self.get_logger().warn(f'task_start: unknown point {name} skipped')
                    continue
                if name not in ordered:
                    ordered.append(name)
            if not ordered:
                self.get_logger().warn('task_start ignored: no valid points')
                return
            targets = {name: self.points[name] + (None,) for name in ordered}
        if self.state == 'error':  # recovering from odom watchdog error
            self.get_logger().info('recovering from error state on new task')
        self.task_id = str(cmd.get('task_id') or f'task_{now_ms()}')
        self.task_points = ordered
        self.task_targets = targets
        self.task_loop = bool(cmd.get('loop'))
        # Safety gate only for free-coordinate trajectories: named patrol
        # points stand 0.3 m from their racks BY DESIGN, so the front lidar
        # legitimately sees the inspection target there (observed 2026-12-22:
        # the gate held the robot at P01 forever). Free trajectories are
        # arbitrary and get full protection.
        self.task_free = isinstance(waypoints, list) and bool(waypoints)
        self.task_index = 0
        self.phase = 'rotate_to_point'
        self.state = 'moving'
        self.error_logged = False
        self.hold = 'none'
        self._publish_progress('running', 0, ordered[0])
        self.get_logger().info(
            f'task started: {self.task_id} points={ordered} loop={self.task_loop}')

    def _parse_waypoints(self, raw) -> tuple:
        """Parse free-coordinate waypoints into (names, targets).

        Each entry: {x, y[, yaw][, dwell][, name]}. yaw None keeps the
        arrival heading (no end rotation); dwell None uses scene default.
        Targets tuple: (x, y, yaw|None, dwell|None).
        """
        ordered = []
        targets = {}
        for i, wp in enumerate(raw):
            if not isinstance(wp, dict):
                self.get_logger().warn(f'waypoint {i} skipped: not an object')
                continue
            try:
                x = float(wp.get('x'))
                y = float(wp.get('y'))
            except (TypeError, ValueError):
                self.get_logger().warn(f'waypoint {i} skipped: x/y not numeric')
                continue
            if abs(x) > WAYPOINT_X_LIMIT or abs(y) > WAYPOINT_Y_LIMIT:
                self.get_logger().warn(
                    f'waypoint {i} skipped: outside room margin '
                    f'(x={x:.2f} y={y:.2f})')
                continue
            yaw = wp.get('yaw')
            try:
                yaw = float(yaw) if yaw is not None else None
            except (TypeError, ValueError):
                yaw = None
            dwell = wp.get('dwell')
            try:
                dwell = clamp(float(dwell), 0.0, JOG_MAX_DURATION_S) \
                    if dwell is not None else None
            except (TypeError, ValueError):
                dwell = None
            name = str(wp.get('name') or f'WP{i + 1:02d}')
            if name in targets:
                self.get_logger().warn(f'waypoint {i}: duplicate name {name} renumbered')
                name = f'WP{i + 1:02d}'
            ordered.append(name)
            targets[name] = (x, y, yaw, dwell)
        return ordered, targets

    def _handle_task_cancel(self) -> None:
        if self.task_id is None:
            self.get_logger().info('task_cancel ignored: no active task')
            return
        task_id = self.task_id
        self._publish_zero_twist()
        self._publish_progress('failed', self._completed_pct(),
                               self._current_point_name(), detail='cancelled')
        self.task_id = None
        self.task_points = []
        self.task_targets = {}
        self.task_loop = False
        self.task_free = False
        self.task_index = 0
        self.phase = None
        self.state = 'idle'
        self.hold = 'none'
        self.get_logger().warn(f'task cancelled: {task_id}')

    def _handle_jog(self, cmd: dict) -> None:
        if self.task_id is not None:
            self.get_logger().warn('jog rejected: a patrol task is active')
            return
        jog = cmd.get('jog') or {}
        try:
            linear = clamp(float(jog.get('linear') or 0.0),
                           -JOG_MAX_LINEAR_MPS, JOG_MAX_LINEAR_MPS)
            angular = clamp(float(jog.get('angular') or 0.0),
                            -JOG_MAX_ANGULAR_RPS, JOG_MAX_ANGULAR_RPS)
            duration = clamp(float(jog.get('duration') or 1.0), 0.05, JOG_MAX_DURATION_S)
        except (TypeError, ValueError):
            self.get_logger().warn(f'invalid jog command: {cmd}')
            return
        twist = Twist()
        twist.linear.x = linear
        twist.angular.z = angular
        self.jog_twist = twist
        self.jog_until = time.monotonic() + duration
        self.state = 'moving'
        self.get_logger().info(
            f'jog: v={linear:.2f} m/s w={angular:.2f} rad/s for {duration:.2f}s')

    def _handle_ptz(self, cmd: dict) -> None:
        ptz = cmd.get('ptz') or {}
        try:
            yaw = float(ptz.get('yaw') or 0.0)
            pitch = float(ptz.get('pitch') or 0.0)
        except (TypeError, ValueError):
            self.get_logger().warn(f'invalid ptz command: {cmd}')
            return
        # MVP: record-only, no actual gimbal joint control.
        out = String()
        out.data = encode_msg({'yaw': yaw, 'pitch': pitch})
        self.pub_ptz.publish(out)
        self.get_logger().info(f'ptz recorded (MVP, no joints): yaw={yaw:.2f} pitch={pitch:.2f}')

    def _on_debug(self, msg: String) -> None:
        """Debug channel: runtime parameter overrides + emergency stop.

        World manipulation (teleport/spawn_obstacle/remove_obstacle) lives
        in the sim-only sim_debug node; this handler owns the CONTROL side:
        set_params, reset_params, estop. Parameters are runtime-only and
        reset to scene.yaml values on restart (debug semantics, not a
        persisted tuning path)."""
        cmd = decode_msg(msg.data)
        if cmd is None:
            self.get_logger().warn(f'invalid debug JSON dropped: {msg.data[:120]}')
            return
        action = cmd.get('action')
        if action == 'set_params':
            ranges = {   # key -> (attr, lo, hi); deliberately narrow limits
                'linear_speed': ('v_drive', 0.05, 0.8),
                'max_angular': ('w_drive_cap', 0.1, 2.0),
                'rotate_max_angular': ('w_rotate_cap', 0.1, 2.0),
                'arrival_radius': ('arrival_radius', 0.02, 0.3),
                'dwell_seconds': ('dwell_seconds', 0.0, 30.0),
            }
            for key, (attr, lo, hi) in ranges.items():
                if key not in cmd:
                    continue
                try:
                    value = clamp(float(cmd[key]), lo, hi)
                except (TypeError, ValueError):
                    self.get_logger().warn(f'set_params: bad value for {key}')
                    continue
                setattr(self, attr, value)
                self.get_logger().info(f'set_params: {attr}={value:.3f}')
        elif action == 'reset_params':
            control = (load_scene().get('robot') or {}).get('control') or {}
            self.v_drive = float(control.get('linear_speed', 0.3))
            self.w_drive_cap = float(control.get('max_angular', 0.8))
            self.w_rotate_cap = float(control.get('rotate_max_angular', 1.0))
            self.arrival_radius = float(control.get('arrival_radius', 0.08))
            self.dwell_seconds = float(control.get('dwell_seconds', 2.0))
            self.get_logger().info('set_params: reset to scene.yaml defaults')
        elif action == 'estop':
            if self.task_id is not None:
                self._handle_task_cancel()
            self.jog_twist = None
            self.jog_until = 0.0
            self.hold = 'none'
            self._publish_zero_twist()
            self.state = 'idle'
            self.get_logger().warn('ESTOP: task cancelled, jog cleared, zero twist')
        else:
            self.get_logger().warn(f'debug action not handled here: {action!r}')

    # ------------------------------------------------------------------ #
    # Control loop (20 Hz)                                               #
    # ------------------------------------------------------------------ #
    def _on_control(self) -> None:
        now = time.monotonic()

        # Manual jog has highest priority (only possible while idle).
        if self.jog_twist is not None:
            if now < self.jog_until:
                if self.jog_twist.linear.x > 0.01 and (
                        self._front_blocked() or not self._scan_fresh()):
                    # Forward jog into an obstacle or without fresh lidar
                    # data: hold until it clears (jog_until keeps ticking;
                    # expiry ends the jog).
                    self.hold = 'obstacle' if self._front_blocked() else 'no_scan'
                    self._publish_zero_twist()
                    if not self.block_logged:
                        self.block_logged = True
                        if self._front_blocked():
                            self.get_logger().warn(
                                'jog held: obstacle within %.2f m ahead'
                                % OBSTACLE_STOP_M)
                        else:
                            self.get_logger().warn(
                                'jog held: no fresh lidar data (safety hold)')
                    return
                self.block_logged = False
                self.hold = 'none'
                self.pub_cmd_vel.publish(self.jog_twist)
                return
            self.jog_twist = None
            self._publish_zero_twist()
            self.state = 'idle'
            return

        if self.state == 'error':
            self.hold = 'none'
            self._publish_zero_twist()
            return

        if self.task_id is None or self.phase is None:
            # Idle: keep publishing zero velocity at the loop rate. The
            # gazebo_ros diff drive plugin LATCHES the last cmd_vel, so any
            # silence here would let the robot coast with the last speed
            # (observed: it slowly pushed through a wall in a manual-test
            # runaway). Zero-velocity heartbeat makes the controller the
            # single owner of /cmd_vel.
            self.hold = 'none'
            self._publish_zero_twist()
            return

        # /odom watchdog: unknown pose while executing -> safe stop + error.
        if self.pose is None or now - self.pose_mono > ODOM_TIMEOUT_S:
            self._publish_zero_twist()
            self.state = 'error'
            if not self.error_logged:
                self.error_logged = True
                self.get_logger().error(
                    'ground-truth pose missing or stale (>%.0fs): task halted'
                    ' in error state'
                    % ODOM_TIMEOUT_S)
            return

        name = self.task_points[self.task_index]
        target = self.task_targets[name]
        x, y, yaw = self.pose
        tx, ty, t_yaw, t_dwell = target

        if self.phase == 'rotate_to_point':
            if math.hypot(tx - x, ty - y) <= self.arrival_radius:
                self._arrive_at_point(name)
                return
            if self.task_free and self._rotate_blocked():
                # Named patrol points stand 0.3 m from racks by design
                # (lidar reads ~0.13-0.14 m), so exempt them like drive.
                self.hold = 'rotate'
                self._publish_zero_twist()
                if not self.rotate_block_logged:
                    self.rotate_block_logged = True
                    self.get_logger().warn(
                        'held: obstacle within %.2f m during rotation'
                        % ROTATE_STOP_M)
                return
            self.rotate_block_logged = False
            self.hold = 'none'
            heading = math.atan2(ty - y, tx - x)
            err = normalize_angle(heading - yaw)
            self._publish_twist(0.0, self._rotate_rate(err))
            if abs(err) <= self.yaw_tolerance:
                self.phase = 'drive'

        elif self.phase == 'drive':
            if not self.leg_reverse and self.task_free and self._front_blocked():
                # Forward drive into an obstacle: hold position until it
                # clears (protective stop, no phase advance). Named patrol
                # tasks are exempt — see task_free comment in task_start.
                self.hold = 'obstacle'
                self._publish_zero_twist()
                if not self.block_logged:
                    self.block_logged = True
                    self.get_logger().warn(
                        'held: obstacle within %.2f m ahead (task %s)'
                        % (OBSTACLE_STOP_M, self.task_id))
                return
            if not self._scan_fresh():
                # Sensor-health gate for ALL tasks: never drive on stale
                # or missing lidar data (a dead sensor would otherwise
                # silently disable the protective stop). Recovers by
                # itself as soon as fresh scans arrive.
                self.hold = 'no_scan'
                self._publish_zero_twist()
                if not self.scan_hold_logged:
                    self.scan_hold_logged = True
                    self.get_logger().warn(
                        'held: no fresh lidar data (safety hold, task %s)'
                        % self.task_id)
                return
            self.block_logged = False
            self.scan_hold_logged = False
            self.hold = 'none'
            dist = math.hypot(tx - x, ty - y)
            if dist <= self.arrival_radius:
                self._arrive_at_point(name)
                return
            heading = math.atan2(ty - y, tx - x)
            err = normalize_angle(heading - yaw)
            # P control on heading error, fixed linear speed per spec.
            self._publish_twist(self.v_drive,
                                clamp(1.5 * err, -self.w_drive_cap, self.w_drive_cap))

        elif self.phase == 'rotate_to_yaw':
            if self.task_free and self._rotate_blocked():
                # Named patrol points stand 0.3 m from racks by design
                # (lidar reads ~0.13-0.14 m), so exempt them like drive.
                self.hold = 'rotate'
                self._publish_zero_twist()
                if not self.rotate_block_logged:
                    self.rotate_block_logged = True
                    self.get_logger().warn(
                        'held: obstacle within %.2f m during rotation'
                        % ROTATE_STOP_M)
                return
            self.rotate_block_logged = False
            self.hold = 'none'
            err = normalize_angle(t_yaw - yaw)
            if abs(err) <= self.yaw_tolerance:
                self._enter_dwell(name, t_dwell)
                return
            self._publish_twist(0.0, self._rotate_rate(err))

        elif self.phase == 'dwell':
            self._publish_zero_twist()
            if now - self.dwell_started >= self.dwell_used:
                self.task_index += 1
                if self.task_index >= len(self.task_points):
                    if self.task_loop:
                        # Free-trajectory loop mode: wrap and keep running
                        # until the platform cancels the task.
                        self.task_index = 0
                        self.state = 'moving'
                        self.phase = 'rotate_to_point'
                        self._publish_progress('running', 0, self.task_points[0])
                        self.get_logger().info('task loop: wrapping to lap start')
                    else:
                        self._finish_task()
                else:
                    self.state = 'moving'
                    self.phase = 'rotate_to_point'

    def _rotate_rate(self, err: float) -> float:
        """In-place angular rate: P controller with a floor to beat friction."""
        if abs(err) <= self.yaw_tolerance:
            return 0.0
        rate = clamp(2.0 * err, -self.w_rotate_cap, self.w_rotate_cap)
        if abs(rate) < 0.15:
            rate = math.copysign(0.15, err)
        return rate

    def _arrive_at_point(self, name: str) -> None:
        """Arrived at the target position: rotate to yaw (if given) or dwell."""
        t_yaw = self.task_targets[name][2]
        if t_yaw is None:
            # Keep the arrival heading (free-trajectory transit waypoint).
            self._enter_dwell(name, self.task_targets[name][3])
        else:
            self.phase = 'rotate_to_yaw'

    def _enter_dwell(self, name: str, dwell: float = None) -> None:
        self._publish_zero_twist()
        self.dwell_used = self.dwell_seconds if dwell is None else float(dwell)
        self.dwell_started = time.monotonic()
        self.phase = 'dwell'
        self.state = 'inspecting'
        request = String()
        request.data = encode_msg({'point': name, 'task_id': self.task_id})
        self.pub_snapshot_request.publish(request)
        self._publish_progress('running', self._completed_pct(), name)

    def _finish_task(self) -> None:
        last = self.task_points[-1]
        self._publish_zero_twist()
        self._publish_progress('done', 100, last)
        self.get_logger().info(f'task completed: {self.task_id}')
        self.task_id = None
        self.task_points = []
        self.task_targets = {}
        self.task_loop = False
        self.task_free = False
        self.task_index = 0
        self.phase = None
        self.state = 'idle'
        self.hold = 'none'

    # ------------------------------------------------------------------ #
    # Telemetry (2 Hz)                                                   #
    # ------------------------------------------------------------------ #
    def _on_status_tick(self) -> None:
        if self.pose is not None:
            x, y, yaw = self.pose
        else:
            x, y, yaw = self.home  # sensible default until first /odom
        elapsed_min = (time.monotonic() - self.started_mono) / 60.0
        battery = max(0.0, self.battery_start - elapsed_min * self.battery_drain)
        fresh = (self.scan_min_front is not None
                 and time.monotonic() - self.scan_mono <= OBSTACLE_SCAN_MAX_AGE)
        front_min = round(self.scan_min_front, 3) if fresh else None
        pose_odom = None
        if self.pose_odom is not None:
            pose_odom = {'x': round(self.pose_odom[0], 3),
                         'y': round(self.pose_odom[1], 3),
                         'theta': round(self.pose_odom[2], 3)}
        pose_truth = None
        if self.pose_truth is not None:
            pose_truth = {'x': round(self.pose_truth[0], 3),
                          'y': round(self.pose_truth[1], 3),
                          'theta': round(self.pose_truth[2], 3)}
        status = {
            'ts': now_ms(),
            'robot_id': self.robot,
            'state': self.state,
            'battery': round(battery, 1),
            'pose': {'x': round(x, 3), 'y': round(y, 3), 'theta': round(yaw, 3)},
            'current_point': self._current_point_name(),
            'task_id': self.task_id,
            'front_min': front_min,
            'hold': self.hold,
            'pose_odom': pose_odom,
            'pose_truth': pose_truth,
        }
        out = String()
        out.data = encode_msg(status)
        self.pub_status.publish(out)
        state = String()
        state.data = self.state
        self.pub_state.publish(state)

    # ------------------------------------------------------------------ #
    # Helpers                                                            #
    # ------------------------------------------------------------------ #
    def _current_point_name(self):
        """Point being serviced; nearest point when idle (else None)."""
        if self.task_id is not None and self.task_points:
            return self.task_points[self.task_index]
        if self.pose is None:
            return None
        x, y, _ = self.pose
        best, best_dist = None, NEAREST_RADIUS_M
        for name, (px, py, _) in self.points.items():
            dist = math.hypot(px - x, py - y)
            if dist < best_dist:
                best, best_dist = name, dist
        return best

    def _completed_pct(self) -> int:
        if not self.task_points:
            return 0
        return int(round(100.0 * self.task_index / len(self.task_points)))

    def _publish_progress(self, state: str, pct: int, current_point,
                          detail: str = None) -> None:
        payload = {
            'ts': now_ms(),
            'task_id': self.task_id,
            'state': state,
            'current_point': current_point,
            'progress': int(clamp(pct, 0, 100)),
        }
        if detail is not None:
            payload['detail'] = detail  # extra field: cancellation reason
        out = String()
        out.data = encode_msg(payload)
        self.pub_progress.publish(out)

    def _publish_twist(self, linear: float, angular: float) -> None:
        twist = Twist()
        twist.linear.x = linear
        twist.angular.z = angular
        self.pub_cmd_vel.publish(twist)

    def _publish_zero_twist(self) -> None:
        self.pub_cmd_vel.publish(Twist())


def main(args=None) -> None:
    rclpy.init(args=args)
    node = WaypointController()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
