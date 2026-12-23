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

"""Environment simulation + fault injection + synthetic thermal overview map.

- 10-point baseline: temperature random walk in [22, 28] C, humidity in
  [40, 60] %RH, smoke/water false; every 2 s one /sim/env message per point
  (wall-clock "ts", use_sim_time=false).
- /sim/inject handling:
    thermal   -> point temp rises to 75-95 C (params.temp override; null point
                 = all points), falls back to baseline after `duration` s and
                 publishes a recovery info event (a warn/critical event is
                 also raised at injection time so the platform can alert)
    smoke     -> point smoke=true + warn event, reset after `duration` s
    meter     -> warn event "meter reading abnormal: ..." (params.detail wins)
    intrusion -> critical event (point or "corridor")
    comm_loss -> publishes /sim/comm_hold {"duration": s}; the MQTT bridge
                 then pauses all MQTT publishing
- Thermal overview PNG <snapshots_dir>/latest_thermal.png re-rendered at 1 Hz:
  the ten rack rectangles (1.2x0.8, north row y=+2, south row y=-2) are
  colored by temperature and labeled with point id + temperature (ASCII
  labels; PIL default font has no CJK glyphs).
"""

import random
import time
from pathlib import Path

from PIL import Image, ImageDraw

import rclpy
from rclpy.node import Node
from std_msgs.msg import String

from .common import (clamp, decode_msg, encode_msg, load_scene, now_ms,
                     ros_topic, scene_points)

ENV_PERIOD_S = 2.0    # baseline publish cycle
MAP_PERIOD_S = 1.0    # thermal overview render throttle


class EnvInjector(Node):
    """Simulated environment values, fault injections and thermal map."""

    def __init__(self) -> None:
        super().__init__('env_injector')
        scene = load_scene()
        baseline = scene.get('env_baseline') or {}
        injection = scene.get('injection_defaults') or {}
        self.temp_range = tuple(float(v) for v in
                                baseline.get('temp_range', (22.0, 28.0)))
        self.hum_range = tuple(float(v) for v in
                               baseline.get('humidity_range', (40.0, 60.0)))
        self.temp_step = float(baseline.get('temp_step', 0.3))
        self.hum_step = float(baseline.get('humidity_step', 1.5))
        self.thermal_range = tuple(float(v) for v in
                                   injection.get('thermal_temp_range', (75.0, 95.0)))
        self.thermal_default_s = float(injection.get('thermal_duration_s', 60.0))
        self.smoke_default_s = float(injection.get('smoke_duration_s', 60.0))
        self.comm_default_s = float(injection.get('comm_loss_default_s', 10.0))

        points = scene_points(scene)
        self.names = [name for name, _, _, _ in points]
        self.temp = {name: random.uniform(*self.temp_range) for name in self.names}
        self.humidity = {name: random.uniform(*self.hum_range) for name in self.names}
        self.smoke = {name: False for name in self.names}
        # active injections: name -> {'kind': 'thermal'|'smoke', 'until': mono,
        #                              'target': temp}
        self.active = {}

        # Rack geometry for the thermal map (aligned with the point x grid).
        racks = scene.get('racks') or {}
        self.rack_size = racks.get('size') or {'x': 1.2, 'y': 0.8}
        self.north_y = float(racks.get('north_y', 2.0))
        self.south_y = float(racks.get('south_y', -2.0))
        self.rack_xs = [float(v) for v in
                        (racks.get('xs') or (-4.0, -2.0, 0.0, 2.0, 4.0))]
        self.home = (scene.get('robot') or {}).get('home') or {'x': 5.0, 'y': 0.0}

        self.pub_env = self.create_publisher(
            String, ros_topic(scene, 'env', '/sim/env'), 10)
        self.pub_event = self.create_publisher(
            String, ros_topic(scene, 'event', '/sim/event'), 10)
        self.pub_comm_hold = self.create_publisher(
            String, ros_topic(scene, 'comm_hold', '/sim/comm_hold'), 10)
        self.create_subscription(
            String, ros_topic(scene, 'inject', '/sim/inject'),
            self._on_inject, 10)

        self.snapshots_dir = Path(str(scene.get('snapshots_dir', '/ros_ws/snapshots')))
        self.map_error_warned = False

        self.create_timer(ENV_PERIOD_S, self._tick_env)
        self.create_timer(MAP_PERIOD_S, self._render_thermal_map)
        self._tick_env()             # publish immediately at startup
        self._render_thermal_map()   # and have a map from the first second
        self.get_logger().info(
            f'env_injector ready: points={self.names}')

    # ------------------------------------------------------------------ #
    # Baseline environment tick                                          #
    # ------------------------------------------------------------------ #
    def _tick_env(self) -> None:
        now = time.monotonic()
        # Expire finished injections and fall back to the baseline.
        for name, record in list(self.active.items()):
            if now < record['until']:
                continue
            del self.active[name]
            if record['kind'] == 'thermal':
                self.temp[name] = random.uniform(*self.temp_range)
                self._publish_event('thermal', 'info', name,
                                    f'红外温度已恢复: {name} {self.temp[name]:.1f}°C')
            elif record['kind'] == 'smoke':
                self.smoke[name] = False
                self._publish_event('smoke', 'info', name, f'烟感已恢复: {name}')

        for name in self.names:
            record = self.active.get(name)
            if record is not None and record['kind'] == 'thermal':
                self.temp[name] = record['target']
            else:
                self.temp[name] = clamp(
                    self.temp[name] + random.uniform(-self.temp_step, self.temp_step),
                    *self.temp_range)
            self.humidity[name] = clamp(
                self.humidity[name] + random.uniform(-self.hum_step, self.hum_step),
                *self.hum_range)

        # One /sim/env message per point per 2 s cycle.
        for name in self.names:
            payload = {
                'ts': now_ms(),
                'point': name,
                'temp': round(self.temp[name], 1),
                'humidity': round(self.humidity[name], 1),
                'smoke': bool(self.smoke[name]),
                'water': False,
            }
            out = String()
            out.data = encode_msg(payload)
            self.pub_env.publish(out)

    # ------------------------------------------------------------------ #
    # Fault injection                                                    #
    # ------------------------------------------------------------------ #
    def _on_inject(self, msg: String) -> None:
        inject = decode_msg(msg.data)
        if inject is None:
            self.get_logger().warn(f'invalid JSON inject dropped: {msg.data[:120]}')
            return
        kind = str(inject.get('type') or '')
        params = inject.get('params') or {}
        point = inject.get('point')
        duration = inject.get('duration')
        try:
            duration = float(duration) if duration is not None else None
        except (TypeError, ValueError):
            duration = None
        if kind == 'thermal':
            self._inject_thermal(point, params, duration)
        elif kind == 'smoke':
            self._inject_smoke(point, params, duration)
        elif kind == 'meter':
            self._inject_meter(point, params)
        elif kind == 'intrusion':
            self._inject_intrusion(point, params)
        elif kind == 'comm_loss':
            self._inject_comm_loss(params, duration)
        else:
            self.get_logger().warn(f'unknown inject type: {kind!r}')

    def _resolve_points(self, point):
        """Null point = all points; otherwise validate the given name."""
        if point is None:
            return list(self.names)
        name = str(point)
        if name not in self.temp:
            self.get_logger().warn(f'inject for unknown point {name}: ignored')
            return []
        return [name]

    def _inject_thermal(self, point, params, duration) -> None:
        targets = self._resolve_points(point)
        if not targets:
            return
        duration = duration if duration else self.thermal_default_s
        try:
            base = float(params.get('temp') or random.uniform(*self.thermal_range))
        except (TypeError, ValueError):
            base = random.uniform(*self.thermal_range)
        now = time.monotonic()
        for name in targets:
            # Slight per-rack spread when heating the whole row at once.
            spread = random.uniform(-1.5, 1.5) if len(targets) > 1 else 0.0
            target = round(clamp(base + spread, 60.0, 120.0), 1)
            self.temp[name] = target
            self.active[name] = {'kind': 'thermal', 'until': now + duration,
                                 'target': target}
            level = 'critical' if target >= 85.0 else 'warn'
            self._publish_event(
                'thermal', level, name,
                f'红外测温异常: {name} 温度 {target:.1f}°C (持续 {duration:.0f}s)')
        self.get_logger().warn(
            f'thermal inject: points={targets} target={base:.1f}C for {duration:.0f}s')

    def _inject_smoke(self, point, params, duration) -> None:
        targets = self._resolve_points(point)
        if not targets:
            return
        duration = duration if duration else self.smoke_default_s
        now = time.monotonic()
        for name in targets:
            self.smoke[name] = True
            self.active[name] = {'kind': 'smoke', 'until': now + duration}
            detail = str(params.get('detail') or f'烟感触发: {name}')
            self._publish_event('smoke', 'warn', name, detail)
        self.get_logger().warn(f'smoke inject: points={targets} for {duration:.0f}s')

    def _inject_meter(self, point, params) -> None:
        if point is not None and str(point) in self.temp:
            name = str(point)
        else:
            name = random.choice(self.names)
        detail = str(params.get('detail') or self._random_meter_detail())
        self._publish_event('meter', 'warn', name, detail)
        self.get_logger().warn(f'meter inject: point={name} detail={detail}')

    @staticmethod
    def _random_meter_detail() -> str:
        kind = random.choice(('current', 'voltage', 'power_factor'))
        if kind == 'current':
            return f'表计读数异常: 电流 {random.uniform(36.0, 55.0):.1f}A 超出上限 32.0A'
        if kind == 'voltage':
            return f'表计读数异常: 电压 {random.uniform(180.0, 198.0):.1f}V 低于下限 200.0V'
        return f'表计读数异常: 功率因数 {random.uniform(0.50, 0.75):.2f} 低于阈值 0.85'

    def _inject_intrusion(self, point, params) -> None:
        if point is not None and str(point) in self.temp:
            name = str(point)
        else:
            name = 'corridor'  # schema allows free text; corridor is the realistic spot
        detail = str(params.get('detail') or f'检测到人员闯入: {name} 区域')
        self._publish_event('intrusion', 'critical', name, detail)
        self.get_logger().error(f'intrusion inject: point={name}')

    def _inject_comm_loss(self, params, duration) -> None:
        seconds = duration
        if seconds is None:
            try:
                seconds = float(params.get('duration'))
            except (TypeError, ValueError):
                seconds = None
        seconds = self.comm_default_s if seconds is None else clamp(seconds, 0.0, 600.0)
        out = String()
        out.data = encode_msg({'duration': seconds})
        self.pub_comm_hold.publish(out)
        self.get_logger().warn(f'comm_loss inject: hold {seconds:.1f}s')

    def _publish_event(self, kind: str, level: str, point: str, detail: str) -> None:
        payload = {
            'ts': now_ms(),
            'type': kind,
            'level': level,
            'point': point,
            'detail': detail,
            'snapshot': None,
        }
        out = String()
        out.data = encode_msg(payload)
        self.pub_event.publish(out)

    # ------------------------------------------------------------------ #
    # Thermal overview map (PIL)                                         #
    # ------------------------------------------------------------------ #
    def _render_thermal_map(self) -> None:
        try:
            image = self._draw_thermal_map()
            self.snapshots_dir.mkdir(parents=True, exist_ok=True)
            image.save(self.snapshots_dir / 'latest_thermal.png', 'PNG')
            self.map_error_warned = False
        except OSError as exc:
            if not self.map_error_warned:
                self.map_error_warned = True
                self.get_logger().warn(f'cannot write thermal map: {exc}')

    def _draw_thermal_map(self) -> Image.Image:
        width, height = 960, 640
        origin_x, origin_y = 40, 40
        scale = 80.0                    # px per meter
        x_min, x_max, y_max = -5.5, 5.5, 3.5

        def to_px_x(x: float) -> float:
            return origin_x + (x - x_min) * scale

        def to_px_y(y: float) -> float:  # +y (north) is up in the image
            return origin_y + (y_max - y) * scale

        image = Image.new('RGB', (width, height), (16, 17, 22))
        draw = ImageDraw.Draw(image)
        smoke_count = sum(1 for value in self.smoke.values() if value)
        draw.text((origin_x, 10),
                  f'Rack thermal overview  ts={now_ms()}  SMOKE={smoke_count}/10',
                  fill=(215, 215, 215))

        # Room outline + central aisle marker.
        draw.rectangle([to_px_x(-5.0), to_px_y(3.0), to_px_x(5.0), to_px_y(-3.0)],
                       outline=(60, 60, 72))
        draw.text((to_px_x(-0.8), to_px_y(0.0) - 6), 'AISLE', fill=(120, 120, 132))

        rack_x = self.rack_size.get('x', 1.2) / 2.0
        rack_y = self.rack_size.get('y', 0.8) / 2.0
        for index, name in enumerate(self.names):
            center_x = self.rack_xs[index % len(self.rack_xs)]
            center_y = self.north_y if index < len(self.rack_xs) else self.south_y
            left, right = to_px_x(center_x - rack_x), to_px_x(center_x + rack_x)
            top, bottom = to_px_y(center_y + rack_y), to_px_y(center_y - rack_y)
            temperature = self.temp.get(name, 25.0)
            outline = (255, 196, 0) if self.smoke.get(name) else (88, 88, 96)
            draw.rectangle([left, top, right, bottom],
                           fill=self._temp_color(temperature), outline=outline)
            cx = (left + right) / 2.0
            for offset, text in ((8, name), (22, f'{temperature:.1f}C')):
                draw.text((cx - 14, top + offset), text, fill=(0, 0, 0))
                draw.text((cx - 15, top + offset - 1), text, fill=(255, 255, 255))
            if self.smoke.get(name):
                draw.text((cx - 15, top + 36), 'SMOKE', fill=(255, 196, 0))

        # Robot home marker.
        hx, hy = to_px_x(self.home.get('x', 5.0)), to_px_y(self.home.get('y', 0.0))
        draw.ellipse([hx - 5, hy - 5, hx + 5, hy + 5], fill=(160, 160, 170))
        draw.text((hx + 8, hy - 6), 'R1 home', fill=(160, 160, 170))
        return image

    @staticmethod
    def _temp_color(temperature: float):
        """Thermal gradient: deep blue (20 C) -> cyan -> yellow -> red (95 C)."""
        stops = ((0.0, (28, 52, 178)), (0.25, (0, 178, 255)), (0.5, (255, 214, 0)),
                 (0.75, (255, 110, 0)), (1.0, (255, 26, 26)))
        frac = clamp((temperature - 20.0) / 75.0, 0.0, 1.0)
        for (f0, c0), (f1, c1) in zip(stops, stops[1:]):
            if frac <= f1:
                ratio = (frac - f0) / (f1 - f0)
                return tuple(int(round(c0[i] + (c1[i] - c0[i]) * ratio))
                             for i in range(3))
        return stops[-1][1]


def main(args=None) -> None:
    rclpy.init(args=args)
    node = EnvInjector()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
