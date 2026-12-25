"""独立运行的边缘 MQTT 网关桥接服务（封装 MqttGatewayCore + paho-mqtt）。

特性：
- 严格遵循 02_interfaces/cloud_mqtt_schema.json v0.1；
- 订阅 {topic_prefix}/command，校验 Schema、expires_at 过期拦截、message_id 幂等去重；
- 将合法命令派发给 on_command 回调，并把 ack 经弱网 spool 发布至 {topic_prefix}/ack；
- 断网期间 telemetry/alarm/ack 自动写入本地 JSONL spool，重连后按 FIFO 自动补传；
- 无任何硬编码凭据，全部连接参数经构造参数或环境变量传入。
"""

import argparse
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple
import uuid

import paho.mqtt.client as mqtt

from .gateway_core import MqttGatewayCore, format_iso_utc

DEFAULT_SCHEMA = Path(__file__).resolve().parents[2] / "02_interfaces" / "cloud_mqtt_schema.json"


def _create_mqtt_client(client_id: str) -> mqtt.Client:
    try:
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
    except AttributeError:
        return mqtt.Client(client_id=client_id)


class MqttGatewayService:
    """边缘 MQTT 双向网关服务。"""

    def __init__(
        self,
        *,
        broker_host: str,
        broker_port: int = 1883,
        robot_id: str = "r1",
        topic_prefix: Optional[str] = None,
        schema_path: Path = DEFAULT_SCHEMA,
        spool_path: Optional[Path] = None,
        on_command: Optional[Callable[[Dict[str, Any]], Tuple[str, str]]] = None,
        username: Optional[str] = None,
        auth_secret: Optional[str] = None,
    ) -> None:
        self.broker_host = str(broker_host)
        self.broker_port = int(broker_port)
        self.robot_id = str(robot_id)
        self.topic_prefix = (topic_prefix or f"robots/{self.robot_id}").rstrip("/")
        self.core = MqttGatewayCore(schema_path, robot_id=self.robot_id, spool_path=spool_path)
        self.on_command = on_command
        self._lock = threading.Lock()
        self._connected = threading.Event()
        self.client = _create_mqtt_client(f"gw-{self.robot_id}-{uuid.uuid4().hex[:6]}")
        if username is not None:
            self.client.username_pw_set(username, auth_secret)

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.last_flushed_count = 0

    @property
    def is_connected(self) -> bool:
        return self._connected.is_set()

    def start(self, wait_timeout_s: float = 5.0) -> bool:
        self.client.connect(self.broker_host, self.broker_port, keepalive=30)
        self.client.loop_start()
        return self._connected.wait(wait_timeout_s)

    def stop(self) -> None:
        try:
            self.client.loop_stop()
        finally:
            try:
                self.client.disconnect()
            except Exception:
                pass
            self._connected.clear()

    def _raw_publish(self, topic: str, raw: str) -> bool:
        if not self._connected.is_set():
            return False
        info = self.client.publish(topic, raw, qos=1, retain=False)
        info.wait_for_publish(timeout=5.0)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if str(reason_code) in ("0", "Success"):
            self._connected.set()
            client.subscribe(f"{self.topic_prefix}/command", qos=1)
            with self._lock:
                if self.core.spool_size > 0:
                    self.last_flushed_count += self.core.flush_spool(self._raw_publish)

    def _on_disconnect(self, client, userdata, *args) -> None:
        self._connected.clear()

    def _on_message(self, client, userdata, msg) -> None:
        raw = msg.payload.decode("utf-8", errors="replace")
        with self._lock:
            _, ack, _ = self.core.handle_incoming(raw, on_command=self.on_command)
            if ack is not None:
                self.core.publish_or_spool(
                    f"{self.topic_prefix}/ack",
                    ack,
                    is_connected=self.is_connected,
                    publisher_fn=self._raw_publish,
                )

    def publish_telemetry(self, payload: Dict[str, Any], *, force_offline: bool = False) -> str:
        env = {
            "schema_version": "0.1",
            "robot_id": self.robot_id,
            "message_id": f"tel-{uuid.uuid4().hex[:12]}",
            "timestamp": format_iso_utc(),
            "kind": "telemetry",
            "payload": dict(payload),
        }
        with self._lock:
            return self.core.publish_or_spool(
                f"{self.topic_prefix}/telemetry",
                env,
                is_connected=(self.is_connected and not force_offline),
                publisher_fn=self._raw_publish,
            )

    def publish_alarm(self, payload: Dict[str, Any], *, force_offline: bool = False) -> str:
        env = {
            "schema_version": "0.1",
            "robot_id": self.robot_id,
            "message_id": f"alm-{uuid.uuid4().hex[:12]}",
            "timestamp": format_iso_utc(),
            "kind": "alarm",
            "payload": dict(payload),
        }
        with self._lock:
            return self.core.publish_or_spool(
                f"{self.topic_prefix}/alarm",
                env,
                is_connected=(self.is_connected and not force_offline),
                publisher_fn=self._raw_publish,
            )

    def flush_pending(self) -> int:
        with self._lock:
            flushed = self.core.flush_spool(self._raw_publish)
            self.last_flushed_count += flushed
            return flushed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Edge MQTT Gateway Service")
    parser.add_argument("--broker-host", default=os.environ.get("MQTT_HOST", "127.0.0.1"))
    parser.add_argument("--broker-port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
    parser.add_argument("--robot-id", default=os.environ.get("ROBOT_ID", "inspection-001"))
    parser.add_argument("--topic-prefix", default=None)
    parser.add_argument("--spool-path", default="/tmp/mqtt_gateway_spool.jsonl")
    args = parser.parse_args(argv)

    svc = MqttGatewayService(
        broker_host=args.broker_host,
        broker_port=args.broker_port,
        robot_id=args.robot_id,
        topic_prefix=args.topic_prefix,
        spool_path=Path(args.spool_path),
        username=os.environ.get("MQTT_USERNAME"),
        auth_secret=os.environ.get("MQTT_AUTH_SECRET"),
    )
    if not svc.start():
        raise SystemExit(f"无法连接 MQTT Broker {args.broker_host}:{args.broker_port}")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        svc.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
