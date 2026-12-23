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

"""Shared helpers for all sim_core business nodes.

Pure Python module (no rclpy imports) so it can be py_compile-validated and
unit-tested outside a ROS 2 environment.

Conventions (docs/design.md + team task board):
- Every business message carries "ts" as wall-clock epoch milliseconds.
- Business nodes run with use_sim_time=false so timers, watchdogs and "ts"
  stamps follow the host wall clock even while Gazebo runs on sim time.
- scene.yaml is the single source of truth for geometry, topics and tunables.
"""

from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

SCENE_ENV_VAR = 'SIM_SCENE'
PACKAGE_NAME = 'sim_core'
DEFAULT_SCENE = Path(__file__).resolve().parent.parent / 'config' / 'scene.yaml'


def now_ms() -> int:
    """Wall-clock epoch milliseconds, used in every business message "ts"."""
    return int(time.time() * 1000)


def encode_msg(payload: Dict[str, Any]) -> str:
    """Serialize a business payload to compact UTF-8 JSON."""
    return json.dumps(payload, ensure_ascii=False, separators=(',', ':'))


def decode_msg(raw: Any) -> Optional[Dict[str, Any]]:
    """Parse a JSON object payload; returns None on any malformed input."""
    if raw is None:
        return None
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode('utf-8', 'replace')
    if not isinstance(raw, str):
        return None
    try:
        obj = json.loads(raw)
    except (ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


def clamp(value: float, low: float, high: float) -> float:
    """Clamp value into the closed interval [low, high]."""
    return max(low, min(high, value))


def normalize_angle(angle: float) -> float:
    """Wrap an angle (rad) to the range (-pi, pi]."""
    return math.atan2(math.sin(angle), math.cos(angle))


def quaternion_to_yaw(x: float, y: float, z: float, w: float) -> float:
    """Yaw (rotation about Z, right-handed) extracted from a quaternion."""
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def find_scene_path(explicit: Optional[str] = None) -> Path:
    """Resolve scene.yaml: explicit arg > $SIM_SCENE > installed share > source tree."""
    candidates: List[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    env_path = os.environ.get(SCENE_ENV_VAR)
    if env_path:
        candidates.append(Path(env_path))
    try:  # colcon-installed share dir: <ws>/install/sim_core/share/sim_core/config
        from ament_index_python.packages import get_package_share_directory
        candidates.append(
            Path(get_package_share_directory(PACKAGE_NAME)) / 'config' / 'scene.yaml')
    except Exception:  # noqa: BLE001 - lookup failure simply skips this candidate
        pass
    candidates.append(DEFAULT_SCENE)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        'scene.yaml not found; tried: ' + ', '.join(str(c) for c in candidates))


def load_scene(path: Optional[str] = None) -> Dict[str, Any]:
    """Load scene.yaml (the shared scene/protocol definition) as a dict."""
    scene_path = Path(path) if path else find_scene_path()
    with scene_path.open('r', encoding='utf-8') as handle:
        scene = yaml.safe_load(handle)
    if not isinstance(scene, dict):
        raise ValueError(f'scene.yaml at {scene_path} must be a YAML mapping')
    return scene


def scene_section(scene: Dict[str, Any], key: str, default: Any = None) -> Any:
    """scene[key] with None collapsed to the default."""
    value = scene.get(key)
    return default if value is None else value


def ros_topic(scene: Dict[str, Any], key: str, default: str) -> str:
    """ROS topic name from scene.yaml with fallback to the fixed default."""
    topics = scene.get('topics') or {}
    return str((topics.get('ros') or {}).get(key) or default)


def mqtt_topic(scene: Dict[str, Any], key: str, default: str) -> str:
    """MQTT topic name from scene.yaml with fallback to the fixed default."""
    topics = scene.get('topics') or {}
    return str((topics.get('mqtt') or {}).get(key) or default)


def scene_points(scene: Dict[str, Any]) -> List[Tuple[str, float, float, float]]:
    """Inspection points as (name, x, y, yaw), sorted by point name."""
    result: List[Tuple[str, float, float, float]] = []
    for name, spec in (scene.get('points') or {}).items():
        result.append((str(name), float(spec['x']), float(spec['y']),
                       float(spec.get('yaw', 0.0))))
    return sorted(result, key=lambda item: item[0])


def point_map(scene: Dict[str, Any]) -> Dict[str, Tuple[float, float, float]]:
    """Inspection points as {name: (x, y, yaw)}."""
    return {name: (x, y, yaw) for name, x, y, yaw in scene_points(scene)}


def home_pose(scene: Dict[str, Any]) -> Tuple[float, float, float]:
    """Robot home pose (x, y, yaw) with spec defaults."""
    home = (scene.get('robot') or {}).get('home') or {}
    return (float(home.get('x', 5.0)), float(home.get('y', 0.0)),
            float(home.get('yaw', 3.14159)))


def robot_id(scene: Dict[str, Any]) -> str:
    """Robot identifier from scene.yaml (default r1)."""
    return str((scene.get('robot') or {}).get('id') or 'r1')
