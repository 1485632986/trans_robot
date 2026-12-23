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

"""Simulation-only debug operations node (L2 in docs/porting-rk3588.md).

Handles the /sim/debug JSON actions that manipulate the SIMULATION world.
Not launched on real hardware; the /sim/debug channel stays wired there for
the controller's own set_params/estop.

Actions:
  {"action": "teleport", "x": 1.0, "y": 0.0, "yaw": 0.0}
      Move the robot via /gazebo/set_entity_state (world frame).
  {"action": "spawn_obstacle", "model": "pillar", "x": 2.0, "y": 0.5}
  {"action": "spawn_obstacle", "model": "pillar", "ahead": 0.8}
      Absolute placement, or ahead=<m> relative to the robot's current
      heading. Spawns via the gz CLI. All models keep their ORIGIN at the
      geometric centre (pillar z=1.0, crate 0.5, barrel 0.45, pallet
      0.075), so spawn z must use MODEL_ORIGIN_Z, never 0.
      Physics safety (2026-12-23, after a fast robot met a freshly spawned
      60 kg pillar and got launched by the interpenetration impulse): the
      placement is decided from a FRESH robot pose+twist
      (/gazebo/get_entity_state — an instantaneous ground-truth snapshot;
      /gazebo/model_states publishes too slowly ~1 Hz to trust with a fast
      car), ahead-mode aims at the robot's PREDICTED
      position when the gz CLI spawn actually materializes
      (SPAWN_LATENCY_S), and any placement closer than MODEL_HALF +
      ROBOT_CLEAR + 1.2*speed is auto-pushed out (ahead mode) or rejected
      (absolute mode). cmd 'force': true overrides. New placements are also
      checked against EXISTING debug obstacles (model_states cache): overlap
      would stack bodies and explode just the same.
  {"action": "remove_obstacle", "name": "dbg_pillar_1"}
  {"action": "clear_obstacles"}
      Remove one / all models spawned by this node.
  {"action": "rescue"}
      One-click recovery: clear debug obstacles + teleport home with zero
      momentum. Safe mid-task (B11: controller pose = world truth).

Feedback goes to /sim/event (type='debug') so the console and the platform
see every debug operation in the normal event stream.

GUI management (on-demand gzclient, 2026-12-22): gzclient renders ~19 CPU
cores while nobody is watching, so it is NOT started at boot. The autopilot
poll (10 s) starts it when a VNC viewer connects (websockify -> :5900
ESTABLISHED, counted via /proc/net/tcp — no external tools) and stops it
after GUI_IDLE_STOP_S without any viewer. console buttons map to gui_start /
gui_stop. Orphaned gzclient processes (sim-core restart while watching) are
found by a live /proc scan, so stop/adoption never depends on remembered
PIDs.
"""

import math
import os
import re
import signal
import subprocess
import time

import rclpy
from gazebo_msgs.msg import ModelStates
from gazebo_msgs.srv import GetEntityState, SetEntityState
from geometry_msgs.msg import Point, Pose, Quaternion, Twist
from rclpy.node import Node
from std_msgs.msg import String

from .common import clamp, decode_msg, load_scene, now_ms, ros_topic

MODELS = ('pillar', 'crate_box', 'barrel', 'pallet_low')
MODEL_DIR = '/ros_ws/sim/models'
NAME_RE = re.compile(r'^[A-Za-z0-9_]{1,32}$')
ROOM_CLAMP = 5.6, 3.6     # keep debug placements inside the room
MODEL_ORIGIN_Z = {'pillar': 1.0, 'crate_box': 0.5,
                  'barrel': 0.45, 'pallet_low': 0.075}  # centre-origin SDFs
MODEL_HALF_XY = {'pillar': 0.283, 'crate_box': 0.707,
                 'barrel': 0.300, 'pallet_low': 0.721}  # xy half-extent
SPAWN_LATENCY_S = 2.0     # gz CLI spawn -> materializes after ~1-3 s
ROBOT_CLEAR_M = 0.35      # robot half-footprint + contact margin
SPAWN_Z_CLEAR = 0.005     # tiny drop-in clearance above rest height
GAZEBO_MODEL = 'inspection_robot'
GUI_IDLE_STOP_S = 300.0   # stop gzclient after this long with no VNC viewer
GUI_POLL_S = 10.0         # autopilot cycle
GUI_COOLDOWN_S = 30.0     # no restart flapping within this window
VNC_PORT_HEX = '170C'     # 5900 in /proc/net/tcp hex form


class SimDebug(Node):
    """World-manipulation debug ops: teleport, spawn/remove obstacles."""

    def __init__(self) -> None:
        super().__init__('sim_debug')
        scene = load_scene()
        self.pub_event = self.create_publisher(
            String, ros_topic(scene, 'event', '/sim/event'), 10)
        self.create_subscription(
            String, ros_topic(scene, 'debug', '/sim/debug'),
            self._on_debug, 10)
        self.create_subscription(
            String, ros_topic(scene, 'status', '/sim/status'),
            self._on_status, 10)
        self.create_subscription(
            ModelStates,
            ros_topic(scene, 'model_states', '/gazebo/model_states'),
            self._on_model_states, 10)
        self.cli = self.create_client(SetEntityState, '/gazebo/set_entity_state')
        self.gcli = self.create_client(GetEntityState, '/gazebo/get_entity_state')
        self.robot_pose = None        # (x, y, yaw) from /sim/status (2 Hz)
        self.robot_fresh = None       # (mono_ts, x, y, yaw, speed) model_states
        self.fresh_poses = None       # (mono_ts, {name: (x, y)}) model_states
        self.spawned = []             # obstacle names spawned by this node
        self.spawned_model = {}       # obstacle name -> model kind
        self.counter = 0
        self.gui_idle_since = None    # monotonic ts since 0 viewers + GUI up
        self.gui_cooldown_until = 0.0
        self.gz_proc = None           # Popen handle (poll() reaps zombies)
        existing = self._gzclient_pids()
        if existing:
            self.get_logger().info(
                f'adopted running gzclient pid(s) {existing} (orphaned by restart)')
        self.create_timer(GUI_POLL_S, self._gui_autopilot)
        self.get_logger().info('sim_debug ready (simulation-only world ops)')

    # ------------------------------------------------------------------ #
    # Inputs                                                             #
    # ------------------------------------------------------------------ #
    def _on_status(self, msg: String) -> None:
        data = decode_msg(msg.data)
        pose = data.get('pose') if data else None
        if isinstance(pose, dict):
            self.robot_pose = (float(pose.get('x', 0.0)),
                               float(pose.get('y', 0.0)),
                               float(pose.get('theta', 0.0)))

    def _on_model_states(self, msg: ModelStates) -> None:
        """Fresh world pose+twist straight from the gazebo_ros_state world
        plugin — the same source the controller steers by (B11): no service
        round-trip, nothing to be ready early, updates every world tick."""
        try:
            i = list(msg.name).index(GAZEBO_MODEL)
        except ValueError:
            return
        pose, tw = msg.pose[i], msg.twist[i]
        q = pose.orientation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y),
                         1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        self.robot_fresh = (time.monotonic(), pose.position.x, pose.position.y,
                            yaw, math.hypot(tw.linear.x, tw.linear.y))
        self.fresh_poses = (self.robot_fresh[0],
                            {n: (p.position.x, p.position.y)
                             for n, p in zip(msg.name, msg.pose)})

    def _on_debug(self, msg: String) -> None:
        cmd = decode_msg(msg.data)
        if cmd is None:
            self.get_logger().warn(f'invalid debug JSON dropped: {msg.data[:120]}')
            return
        action = cmd.get('action')
        try:
            if action == 'teleport':
                self._teleport(cmd)
            elif action == 'spawn_obstacle':
                self._spawn(cmd)
            elif action == 'rescue':
                self._rescue()
            elif action == 'remove_obstacle':
                self._remove(str(cmd.get('name') or ''))
            elif action == 'clear_obstacles':
                for name in list(self.spawned):
                    self._remove(name)
                self._event('调试障碍已全部清除')
            elif action == 'gui_start':
                self._gui_start(auto=False)
            elif action == 'gui_stop':
                self._gui_stop(auto=False)
            elif action in ('set_params', 'reset_params', 'estop'):
                # Control-side actions: owned by waypoint_controller, which
                # subscribes the same /sim/debug topic. Silent here.
                pass
            else:
                self.get_logger().warn(f'unknown debug action: {action!r}')
        except Exception as exc:  # noqa: BLE001 - debug ops must never crash the node
            self.get_logger().error(f'debug {action} failed: {exc}')

    # ------------------------------------------------------------------ #
    # Actions                                                            #
    # ------------------------------------------------------------------ #
    def _teleport(self, cmd: dict, quiet: bool = False) -> None:
        x = clamp(float(cmd.get('x', 0.0)), -ROOM_CLAMP[0], ROOM_CLAMP[0])
        y = clamp(float(cmd.get('y', 0.0)), -ROOM_CLAMP[1], ROOM_CLAMP[1])
        yaw = float(cmd.get('yaw') or 0.0)
        req = SetEntityState.Request()
        req.state.name = GAZEBO_MODEL
        req.state.pose = Pose(
            position=Point(x=x, y=y, z=0.05),
            orientation=Quaternion(z=math.sin(yaw / 2.0), w=math.cos(yaw / 2.0)))
        req.state.twist = Twist()   # kill any momentum at the new pose
        req.state.reference_frame = 'world'
        future = self.cli.call_async(req)
        future.add_done_callback(
            lambda f: self._teleport_done(x, y, yaw, f, quiet))

    def _teleport_done(self, x: float, y: float, yaw: float, future,
                       quiet: bool = False) -> None:
        try:
            ok = bool(future.result().success)
        except Exception as exc:  # noqa: BLE001
            ok = False
            self.get_logger().error(f'teleport service call failed: {exc}')
        if ok:
            self.get_logger().info(f'teleport -> ({x:.2f}, {y:.2f}) yaw={yaw:.2f}')
            if not quiet:
                self._event(
                    f'机器人瞬移到 ({x:.2f}, {y:.2f})，朝向 {math.degrees(yaw):.0f}°')
        else:
            self.get_logger().warn(f'teleport to ({x:.2f}, {y:.2f}) FAILED')

    def _spawn(self, cmd: dict) -> None:
        model = str(cmd.get('model') or '')
        if model not in MODELS:
            raise ValueError(f'unknown model {model!r} (allowed: {MODELS})')
        self.counter += 1
        name = str(cmd.get('name') or f'dbg_{model}_{self.counter}')
        if not NAME_RE.match(name):
            raise ValueError(f'bad obstacle name {name!r}')
        ahead = (clamp(float(cmd['ahead']), 0.2, 5.0)
                 if cmd.get('ahead') is not None else None)
        force = bool(cmd.get('force'))
        # Get the robot's true pose at the instant of the call via the
        # /gazebo/get_entity_state service (subject to a 2s timeout;
        # timeout/service failure -> degrade to the model_states ~1Hz cache,
        # and if that also fails -> to the 2Hz /sim/status cached pose).
        if self.gcli.service_is_ready():
            req = GetEntityState.Request()
            req.name = GAZEBO_MODEL
            req.reference_frame = 'world'
            fut = self.gcli.call_async(req)
            state = {'done': False, 'timer': None}

            def place(fut_) -> None:
                if state['done']:
                    return
                state['done'] = True
                if state['timer'] is not None:
                    state['timer'].cancel()
                try:
                    self._spawn_place(fut_, cmd, model, name, ahead, force)
                except Exception as exc:  # noqa: BLE001
                    self.get_logger().error(f'spawn {name} failed: {exc}')
                    self._event(f'放障失败：{exc}', 'warn')

            fut.add_done_callback(place)
            state['timer'] = self.create_timer(2.0, lambda: place(None))
        else:
            self._spawn_place(None, cmd, model, name, ahead, force)

    def _spawn_place(self, future, cmd: dict, model: str, name: str,
                     ahead, force: bool) -> None:
        """Place the obstacle once the robot's freshest state is known."""
        try:
            px, py, pth, speed = self._robot_state(future)
            safe_gap = MODEL_HALF_XY[model] + ROBOT_CLEAR_M + speed * 1.2
            if ahead is not None:
                # Aim at where the robot will be when the obstacle actually
                # materializes, so the requested gap exists at that moment
                # (at decision time the car keeps moving for 1-3 s).
                mx = px + speed * SPAWN_LATENCY_S * math.cos(pth)
                my = py + speed * SPAWN_LATENCY_S * math.sin(pth)
                gap = ahead
                x = mx + gap * math.cos(pth)
                y = my + gap * math.sin(pth)
                if gap < safe_gap and not force:
                    x = mx + safe_gap * math.cos(pth)
                    y = my + safe_gap * math.sin(pth)
                    self._event(
                        f'安全外推：车速 {speed:.2f} m/s，放障点距车仅 {gap:.2f} m'
                        f'（需≥{safe_gap:.2f}），已自动外推到 ({x:.2f}, {y:.2f})；'
                        'force:true 可关闭', 'warn')
                elif gap < safe_gap:
                    self._event(
                        f'force 放障：距车 {gap:.2f} m（安全需≥{safe_gap:.2f}），'
                        '可能与车体穿插，请留意', 'warn')
            else:
                x = float(cmd.get('x', 0.0))
                y = float(cmd.get('y', 0.0))
                mat = math.hypot(
                    x - (px + speed * SPAWN_LATENCY_S * math.cos(pth)),
                    y - (py + speed * SPAWN_LATENCY_S * math.sin(pth)))
                if mat < safe_gap and not force:
                    self._event(
                        f'拒绝放障：落点 ({x:.2f}, {y:.2f}) 距车速投影位置仅 '
                        f'{mat:.2f} m（车速 {speed:.2f} m/s，需≥{safe_gap:.2f}）。'
                        '请先急停/降速、改用「车前方」相对放置，或加 force:true',
                        'warn')
                    self.get_logger().warn(
                        f'spawn {name} rejected: gap {mat:.2f} < {safe_gap:.2f}')
                    return
            if not force:
                bad = self._overlap_with_spawned(x, y, model)
                if bad:
                    self._event(
                        f'拒绝放障：落点 ({x:.2f}, {y:.2f}) 与已有障碍 {bad} '
                        '重叠（叠罗汉同样会物理爆炸）；请先删除它或换个位置，'
                        '或 force:true', 'warn')
                    self.get_logger().warn(
                        f'spawn {name} rejected: overlaps {bad}')
                    return
            x = clamp(x, -ROOM_CLAMP[0], ROOM_CLAMP[0])
            y = clamp(y, -ROOM_CLAMP[1], ROOM_CLAMP[1])
            z = MODEL_ORIGIN_Z[model] + SPAWN_Z_CLEAR
            sdf = f'{MODEL_DIR}/{model}/model.sdf'
            proc = subprocess.run(
                ['gz', 'model', '-f', sdf, '-m', name,
                 '-x', f'{x:.3f}', '-y', f'{y:.3f}', '-z', f'{z:.3f}'],
                capture_output=True, text=True, timeout=15)
            if not self._model_exists(name):
                raise RuntimeError(
                    f'gz spawn failed: rc={proc.returncode} {proc.stderr[-160:]}')
            self.spawned.append(name)
            self.spawned_model[name] = model
            self.get_logger().info(
                f'spawn {model} as {name} at ({x:.2f}, {y:.2f}) z={z:.2f}')
            self._event(f'已放置障碍 {name}（{model}）@ ({x:.2f}, {y:.2f})')
        except Exception as exc:  # noqa: BLE001 - debug ops must never crash the node
            self.get_logger().error(f'spawn {name} failed: {exc}')
            self._event(f'放障失败：{exc}', 'warn')

    def _overlap_with_spawned(self, x: float, y: float, model: str):
        """First already-spawned obstacle whose xy footprint would overlap
        the new placement. Uses the model_states cache (<2s old); returns
        None when clear or when no fresh cache is available (best effort)."""
        if self.fresh_poses is None or \
                time.monotonic() - self.fresh_poses[0] > 2.0:
            return None
        half = MODEL_HALF_XY[model]
        for name in self.spawned:
            pos = self.fresh_poses[1].get(name)
            if pos is None:
                continue
            other = MODEL_HALF_XY.get(
                self.spawned_model.get(name, ''), 0.35)
            if math.hypot(x - pos[0], y - pos[1]) < half + other + 0.10:
                return name
        return None

    def _robot_state(self, future=None):
        """(x, y, yaw, speed): the /gazebo/get_entity_state answer first —
        an instantaneous snapshot, no publish-rate lag. Falls back to the
        /gazebo/model_states cache (~1 Hz, then the 2 Hz /sim/status pose
        with speed 0). The guard still applies in every degraded mode."""
        if future is not None:
            try:
                resp = future.result()
                if resp.success:
                    pos = resp.state.pose.position
                    ori = resp.state.pose.orientation
                    tw = resp.state.twist.linear
                    yaw = math.atan2(2.0 * (ori.w * ori.z + ori.x * ori.y),
                                     1.0 - 2.0 * (ori.y * ori.y + ori.z * ori.z))
                    return pos.x, pos.y, yaw, math.hypot(tw.x, tw.y)
                self.get_logger().warn(
                    f'get_entity_state: {resp.status_message or "not found"}')
            except Exception as exc:  # noqa: BLE001
                self.get_logger().warn(f'get_entity_state failed: {exc}')
        if self.robot_fresh is not None and \
                time.monotonic() - self.robot_fresh[0] < 2.0:
            self.get_logger().warn('spawn pose: model_states cache (~1s lag)')
            return self.robot_fresh[1:]
        if self.robot_pose is None:
            raise RuntimeError('no robot pose yet (wait for /sim/status)')
        self.get_logger().warn('spawn pose: 2Hz status cache, speed unknown')
        return self.robot_pose[0], self.robot_pose[1], self.robot_pose[2], 0.0

    def _rescue(self) -> None:
        """One-click recovery: obstacles gone, robot home, momentum zero."""
        for name in list(self.spawned):
            self._remove(name)
        self._teleport({'x': 0.0, 'y': 0.0, 'yaw': 0.0}, quiet=True)
        self._event('一键救援：调试障碍已清除，机器人复位回原点、动量清零'
                    '（任务中安全：控制器按世界真值继续）')

    def _remove(self, name: str) -> None:
        if not NAME_RE.match(name):
            raise ValueError(f'bad obstacle name {name!r}')
        subprocess.run(['gz', 'model', '-d', '-m', name],
                       capture_output=True, text=True, timeout=15)
        gone = not self._model_exists(name)
        if name in self.spawned:
            self.spawned.remove(name)
        self.spawned_model.pop(name, None)
        if gone:
            self.get_logger().info(f'removed obstacle {name}')
            self._event(f'已移除障碍 {name}')
        else:
            self.get_logger().warn(f'remove {name}: model still present?')

    # ------------------------------------------------------------------ #
    # Helpers                                                            #
    # ------------------------------------------------------------------ #
    def _gzclient_pids(self) -> list:
        """LIVE gzclient PIDs via a /proc scan (restart-safe: no remembered
        PIDs; orphans from a previous sim_debug instance are found too).
        Zombies (state Z) are excluded: they are dead processes that only
        wait to be reaped and must not block a fresh gui_start."""
        pids = []
        for entry in os.listdir('/proc'):
            if not entry.isdigit():
                continue
            try:
                with open(f'/proc/{entry}/status', 'r') as fh:
                    for line in fh:
                        if line.startswith('State:'):
                            if not line.split()[1].startswith('Z'):
                                with open(f'/proc/{entry}/comm', 'r') as cf:
                                    if cf.read().strip() == 'gzclient':
                                        pids.append(int(entry))
                            break
            except OSError:
                continue
        return pids

    def _vnc_client_count(self) -> int:
        """Number of ESTABLISHED VNC server connections on :5900 — exactly
        one per active noVNC browser session (websockify bridges 1:1), also
        counts direct VNC clients. Parsed from /proc/net/tcp."""
        count = 0
        try:
            with open('/proc/net/tcp', 'r') as fh:
                for line in fh.readlines()[1:]:
                    parts = line.split()
                    if len(parts) < 4:
                        continue
                    if parts[3] == '01' and \
                            parts[1].rsplit(':', 1)[1].upper() == VNC_PORT_HEX:
                        count += 1
        except OSError as exc:
            self.get_logger().warn(f'vnc client count failed: {exc}')
        return count

    def _gui_start(self, auto: bool) -> None:
        if self._gzclient_pids():
            self.get_logger().info('gui_start: gzclient already running')
            return
        env = dict(os.environ)
        env['DISPLAY'] = ':99'
        try:
            self.gz_proc = subprocess.Popen(
                ['gzclient', '--verbose'], env=env, start_new_session=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            self.get_logger().error(f'gui_start failed: {exc}')
            return
        self.get_logger().info(
            f'gzclient started ({"auto: viewer detected" if auto else "manual"})')
        self._event('Gazebo GUI 已启动，画面约 10-15s 后出现'
                    + ('（检测到观看者，自动拉起）' if auto else ''))

    def _gui_stop(self, auto: bool) -> None:
        pids = self._gzclient_pids()
        for pid in pids:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        time.sleep(1.5)   # brief, inside a 10 s debug poll cycle
        for pid in self._gzclient_pids():
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        if pids:
            self.get_logger().info(
                f'gzclient stopped ({len(pids)} proc, '
                f'{"auto: idle " + str(GUI_IDLE_STOP_S) + "s" if auto else "manual"})')
            self._event('Gazebo GUI 已关闭（节省 CPU）'
                        + ('（无人观看超时自动关闭）' if auto else ''))
        self.gui_cooldown_until = time.monotonic() + GUI_COOLDOWN_S
        self.gui_idle_since = None

    def _gui_autopilot(self) -> None:
        """Start on viewer connect, stop after the idle window without one."""
        if self.gz_proc is not None:
            self.gz_proc.poll()   # reap a dead child so it leaves /proc
        clients = self._vnc_client_count()
        running = self._gzclient_pids()
        now = time.monotonic()
        if clients > 0 and not running and now >= self.gui_cooldown_until:
            self.get_logger().info(
                f'{clients} VNC viewer(s) detected: auto-starting gzclient')
            self._gui_start(auto=True)
        if running:
            if clients == 0:
                if self.gui_idle_since is None:
                    self.gui_idle_since = now
                elif now - self.gui_idle_since > GUI_IDLE_STOP_S:
                    self.get_logger().info(
                        f'no VNC viewers for {GUI_IDLE_STOP_S:.0f}s: '
                        'auto-stopping gzclient')
                    self._gui_stop(auto=True)
            else:
                self.gui_idle_since = None

    def _model_exists(self, name: str) -> bool:
        proc = subprocess.run(['gz', 'model', '-i', '-m', name],
                              capture_output=True, text=True, timeout=15)
        return f'name: "{name}"' in proc.stdout

    def _event(self, detail: str, level: str = 'info') -> None:
        out = String()
        out.data = ('{"ts":%d,"type":"debug","level":"%s",'
                    '"point":null,"detail":"%s","snapshot":null}'
                    % (now_ms(), level, detail.replace('"', "'")))
        self.pub_event.publish(out)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = SimDebug()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
