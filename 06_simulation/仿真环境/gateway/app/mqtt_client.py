"""MQTT bridge between the broker and the FastAPI application.

Responsibilities:
- keep a persistent paho-mqtt connection (own network thread, auto-reconnect);
- subscribe pt/robot/{robot_id}/# and parse every message as JSON;
- update the in-memory task table from task/{task_id}/progress messages;
- keep a bounded ring buffer (500) of recent envelopes;
- fan out every message to registered WebSocket client queues;
- publish platform commands (task/jog/ptz) and injector commands (QoS 1).

Compatible with paho-mqtt 1.x and 2.x (requests the legacy VERSION1 callback
API when running on 2.x).
"""

import asyncio
import json
import logging
import threading
import uuid
from collections import deque
from typing import Any, Dict, List, Optional, Set

import paho.mqtt.client as mqtt

from . import config
from .store import TaskStore

logger = logging.getLogger("gateway.mqtt")


class MqttGateway:
    """Owns the MQTT client, the telemetry ring buffer and the WS fan-out."""

    def __init__(self, store: TaskStore, robot_id: Optional[str] = None):
        self.store = store
        self.robot_id = robot_id or config.ROBOT_ID
        self.connected = False

        self._ring: deque = deque(maxlen=config.RING_BUFFER_SIZE)
        self._ring_lock = threading.Lock()
        self._seq = 0

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._ws_queues: Set[asyncio.Queue] = set()
        self._ws_lock = threading.Lock()

        self._client = self._build_client()

    # -- lifecycle ----------------------------------------------------------------

    def _build_client(self) -> mqtt.Client:
        """Create the paho client, preferring the VERSION1 callback API."""
        client_id = f"gateway-{uuid.uuid4().hex[:8]}"
        try:  # paho-mqtt >= 2.0: pick legacy callback signatures explicitly
            client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION1,
                client_id=client_id,
                clean_session=True,
            )
        except (AttributeError, TypeError, ValueError):  # paho-mqtt 1.x
            client = mqtt.Client(client_id=client_id, clean_session=True)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        # Exponential backoff for the automatic reconnect in loop_start().
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        return client

    def start(self, loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
        """Start the network thread; connection attempts retry automatically."""
        self._loop = loop or asyncio.get_event_loop()
        logger.info(
            "MQTT connecting to %s:%s (subscribing %s)",
            config.MQTT_HOST,
            config.MQTT_PORT,
            config.TOPIC_SUBSCRIBE,
        )
        self._client.connect_async(config.MQTT_HOST, config.MQTT_PORT, keepalive=30)
        self._client.loop_start()

    def stop(self) -> None:
        """Disconnect and stop the network thread (best effort)."""
        try:
            self._client.disconnect()
        finally:
            self._client.loop_stop()
            self.connected = False

    # -- paho callbacks (network thread) -------------------------------------------

    def _on_connect(self, client, userdata, flags, rc):
        if getattr(rc, "getCode", None) is not None:  # paho 2.x ReasonCode
            rc = rc.getCode()
        if rc == 0:
            self.connected = True
            client.subscribe(config.TOPIC_SUBSCRIBE, qos=1)
            logger.info("MQTT connected; subscribed %s", config.TOPIC_SUBSCRIBE)
        else:
            logger.warning("MQTT connect failed rc=%s (will retry)", rc)

    def _on_disconnect(self, client, userdata, rc):
        if getattr(rc, "getCode", None) is not None:
            rc = rc.getCode()
        self.connected = False
        logger.warning("MQTT disconnected rc=%s (auto-reconnecting)", rc)

    def _on_message(self, client, userdata, msg) -> None:
        """Parse one telemetry message: task table update + ring + fan-out."""
        topic = msg.topic
        try:
            raw = msg.payload.decode("utf-8")
        except UnicodeDecodeError:
            raw = msg.payload.decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw  # forward non-JSON payloads as plain text

        prefix = f"{config.TOPIC_TELEMETRY_PREFIX}/"
        relative = topic[len(prefix):] if topic.startswith(prefix) else topic
        parts = relative.split("/") if relative else []
        kind = parts[0] if parts and parts[0] else "unknown"

        if kind == "task" and len(parts) >= 3 and parts[2] == "progress":
            self._apply_progress(payload, parts[1])

        envelope = self._make_envelope(topic, kind, payload)
        with self._ring_lock:
            self._ring.append(envelope)
        self._broadcast(envelope)

    def _apply_progress(self, payload: Any, task_id_from_topic: str) -> None:
        if not isinstance(payload, dict):
            logger.warning("progress payload is not a JSON object: %r", payload)
            return
        task_id = payload.get("task_id") or task_id_from_topic
        updated = self.store.apply_progress(
            task_id=task_id,
            state=payload.get("state"),
            current_point=payload.get("current_point"),
            progress=payload.get("progress"),
        )
        if updated is None:
            logger.warning("ignored invalid progress for task %r", task_id)

    # -- envelope / ring buffer -------------------------------------------------------

    def _make_envelope(self, topic: str, kind: str, payload: Any) -> Dict[str, Any]:
        with self._ring_lock:
            self._seq += 1
            seq = self._seq
        return {"seq": seq, "topic": topic, "kind": kind, "payload": payload}

    def recent(self, limit: int) -> List[Dict[str, Any]]:
        """Snapshot of the last `limit` envelopes (oldest first)."""
        with self._ring_lock:
            items = list(self._ring)
        return items[-max(0, limit):]

    # -- WebSocket fan-out ------------------------------------------------------------

    def register_ws(self) -> asyncio.Queue:
        """Register a live queue for one WS client (call from the event loop)."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=config.WS_QUEUE_SIZE)
        with self._ws_lock:
            self._ws_queues.add(queue)
        return queue

    def unregister_ws(self, queue: asyncio.Queue) -> None:
        with self._ws_lock:
            self._ws_queues.discard(queue)

    def ws_queue_count(self) -> int:
        """Number of currently connected WS clients (for logs/health)."""
        with self._ws_lock:
            return len(self._ws_queues)

    def _broadcast(self, envelope: Dict[str, Any]) -> None:
        """Push one envelope to every live client queue (drops on overflow)."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        with self._ws_lock:
            queues = tuple(self._ws_queues)
        if not queues:
            return
        for queue in queues:
            def _put(q=queue, e=envelope) -> None:
                try:
                    q.put_nowait(e)
                except asyncio.QueueFull:
                    pass  # slow client: drop the newest message (MVP policy)

            try:
                loop.call_soon_threadsafe(_put)
            except RuntimeError:
                return  # event loop is shutting down

    # -- publishing ---------------------------------------------------------------------

    def publish(self, topic: str, payload: Dict[str, Any]) -> bool:
        """Serialize and publish a dict as JSON with QoS 1.

        Returns True when paho accepted the message (while disconnected with
        QoS 1 the message is queued and delivered after reconnect).
        """
        data = json.dumps(payload, ensure_ascii=False)
        info = self._client.publish(topic, data, qos=1)
        return info.rc == mqtt.MQTT_ERR_SUCCESS
