"""Gateway application package for the inspection robot simulation environment.

Modules:
- config:       environment-driven settings (MQTT host/port, snapshot dir, scene file, robot id)
- store:        thread-safe in-memory task table
- mqtt_client:  paho-mqtt bridge (telemetry ring buffer + WS fan-out + command publishing)
- main:         FastAPI app exposing REST + WebSocket on a single port (8000)
"""

__version__ = "0.1.0"
