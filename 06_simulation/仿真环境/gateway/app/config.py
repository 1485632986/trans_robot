"""Environment-driven configuration for the gateway.

Every value can be overridden through environment variables so the same code
runs inside Docker Compose (service names per deploy/docker-compose.yml) and
on a developer machine.
"""

import os

INJECT_TYPES = ("thermal", "smoke", "meter", "intrusion", "comm_loss")


def _env_str(name: str, default: str) -> str:
    """Read a string env var, treating empty/missing as the default."""
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    """Read an integer env var; fall back to the default on bad input."""
    raw = _env_str(name, str(default))
    try:
        return int(raw)
    except ValueError:
        return default


# --- MQTT broker -----------------------------------------------------------
# Inside the compose network the broker service is named "mqtt".
MQTT_HOST = _env_str("MQTT_HOST", "mqtt")
MQTT_PORT = _env_int("MQTT_PORT", 1883)

# --- Snapshot storage --------------------------------------------------------
# sim-core writes the latest frames here; the gateway serves them as files.
SNAP_DIR = _env_str("SNAP_DIR", "/data/snapshots")

# --- Scene description -------------------------------------------------------
# scene.yaml is bind-mounted read-only at /app/config/scene.yaml; it is never
# copied into the image.
SCENE_FILE = _env_str("SCENE_FILE", "/app/config/scene.yaml")

# --- Robot identity ----------------------------------------------------------
# Drives the MQTT topic prefix pt/robot/{ROBOT_ID}/...
ROBOT_ID = _env_str("ROBOT_ID", "r1")

# --- MQTT topics -------------------------------------------------------------
TOPIC_TELEMETRY_PREFIX = f"pt/robot/{ROBOT_ID}"   # robot -> gateway telemetry prefix
TOPIC_SUBSCRIBE = f"{TOPIC_TELEMETRY_PREFIX}/#"   # wildcard subscription
TOPIC_CMD = f"{TOPIC_TELEMETRY_PREFIX}/cmd"       # gateway -> robot platform commands
TOPIC_SIM_INJECT = "pt/sim/inject"                # gateway -> injector commands
TOPIC_SIM_DEBUG = "pt/sim/debug"                  # gateway -> sim debug channel

# --- Telemetry buffering -----------------------------------------------------
RING_BUFFER_SIZE = 500   # global ring buffer of recent envelopes
WS_REPLAY_SIZE = 50      # envelopes replayed to a client right after WS connect
WS_QUEUE_SIZE = 256      # per-client live queue; overflow drops the newest msg

# --- Snapshot files served by GET /api/v1/snapshot ---------------------------
SNAPSHOT_FILES = {
    "visible": "latest_visible.jpg",
    "thermal": "latest_thermal.png",
}
SNAPSHOT_MEDIA_TYPES = {
    "visible": "image/jpeg",
    "thermal": "image/png",
}

# --- Built-in default inspection points --------------------------------------
# Used only when scene.yaml is not readable (e.g. first bring-up or local dev).
# Layout from the project baseline: P01..P05 on the +y side of the corridor,
# P06..P10 on the -y side, x in [-4, -2, 0, 2, 4], y = +/-1.3.
DEFAULT_SCENE_POINTS = [
    {"id": f"P{i:02d}", "x": x, "y": 1.3, "yaw": 1.5708}
    for i, x in zip(range(1, 6), (-4.0, -2.0, 0.0, 2.0, 4.0))
] + [
    {"id": f"P{i:02d}", "x": x, "y": -1.3, "yaw": -1.5708}
    for i, x in zip(range(6, 11), (-4.0, -2.0, 0.0, 2.0, 4.0))
]
