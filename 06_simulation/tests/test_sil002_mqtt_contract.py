#!/usr/bin/env python3
"""SIL-002 运行时 MQTT 消息契约测试脚本。

依据 02_interfaces/cloud_mqtt_schema.json，通过真实 MQTT Broker 发布/订阅回环，
验证 4 类合法消息（telemetry、alarm、command、ack）全部通过校验，
以及 7 类非法消息全部被 JSON Schema（Draft 2020-12 + FormatChecker）拒绝。
"""

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
import paho.mqtt.client as mqtt

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "02_interfaces" / "cloud_mqtt_schema.json"


def build_cases():
    """构造 4 类合法消息与 7 类非法消息用例。"""
    base = {
        "schema_version": "0.1",
        "robot_id": "inspection-001",
        "timestamp": "2026-12-23T14:30:00Z",
    }

    valid_cases = [
        (
            "valid-telemetry",
            {
                **base,
                "message_id": "sil002-tel-001",
                "kind": "telemetry",
                "payload": {"state": "running", "task_id": "t-001", "battery_pct": 85.5},
            },
        ),
        (
            "valid-alarm",
            {
                **base,
                "message_id": "sil002-alm-001",
                "kind": "alarm",
                "payload": {
                    "alarm_id": "a-001",
                    "severity": "critical",
                    "code": "OVERHEAT",
                    "description": "Rack P05 temperature 88.0C exceeds threshold",
                    "point_id": "P05",
                    "image_uri": "https://example.local/snapshots/P05.jpg",
                },
            },
        ),
        (
            "valid-command",
            {
                **base,
                "message_id": "sil002-cmd-001",
                "kind": "command",
                "payload": {
                    "action": "start_task",
                    "task_id": "t-001",
                    "expires_at": "2026-12-23T15:00:00Z",
                },
            },
        ),
        (
            "valid-ack",
            {
                **base,
                "message_id": "sil002-ack-001",
                "kind": "ack",
                "payload": {
                    "command_id": "sil002-cmd-001",
                    "result": "accepted",
                    "reason": "queued",
                },
            },
        ),
    ]

    invalid_cases = [
        (
            "invalid-missing-required",
            {
                "schema_version": "0.1",
                "robot_id": "inspection-001",
                "timestamp": "2026-12-23T14:30:00Z",
                "kind": "telemetry",
                "payload": {"state": "idle"},
            },
        ),
        (
            "invalid-unknown-kind",
            {
                **base,
                "message_id": "sil002-bad-002",
                "kind": "heartbeat",
                "payload": {"state": "idle"},
            },
        ),
        (
            "invalid-timestamp-format",
            {
                **base,
                "message_id": "sil002-bad-003",
                "timestamp": "2026-12-23 14:30:00",
                "kind": "telemetry",
                "payload": {"state": "idle"},
            },
        ),
        (
            "invalid-battery-range",
            {
                **base,
                "message_id": "sil002-bad-004",
                "kind": "telemetry",
                "payload": {"state": "idle", "battery_pct": 120},
            },
        ),
        (
            "invalid-alarm-severity",
            {
                **base,
                "message_id": "sil002-bad-005",
                "kind": "alarm",
                "payload": {
                    "alarm_id": "a-002",
                    "severity": "fatal",
                    "code": "ERR",
                    "description": "invalid severity",
                },
            },
        ),
        (
            "invalid-command-expires-format",
            {
                **base,
                "message_id": "sil002-bad-006",
                "kind": "command",
                "payload": {
                    "action": "start_task",
                    "task_id": "t-002",
                    "expires_at": "not-a-datetime",
                },
            },
        ),
        (
            "invalid-extra-property",
            {
                **base,
                "message_id": "sil002-bad-007",
                "kind": "ack",
                "payload": {
                    "command_id": "sil002-cmd-001",
                    "result": "accepted",
                    "unexpected": True,
                },
            },
        ),
    ]
    return valid_cases, invalid_cases


def connect_broker():
    """按环境变量或默认候选顺序连接可用 MQTT Broker。"""
    candidates = []
    if os.environ.get("MQTT_HOST"):
        candidates.append((os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883"))))
    else:
        candidates.extend([("192.168.3.189", 1883), ("127.0.0.1", 1883)])

    last_err = None
    for host, port in candidates:
        connected = threading.Event()
        rc_box = {}
        try:
            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"sil002-{uuid.uuid4().hex[:8]}",
            )
        except AttributeError:
            client = mqtt.Client(client_id=f"sil002-{uuid.uuid4().hex[:8]}")

        def on_connect(c, userdata, flags, reason_code, properties=None):
            rc_box["rc"] = reason_code
            connected.set()

        client.on_connect = on_connect
        try:
            client.connect(host, port, keepalive=15)
            client.loop_start()
            if connected.wait(timeout=3.0) and str(rc_box.get("rc")) in ("0", "Success"):
                return client, host, port
            client.loop_stop()
            client.disconnect()
            last_err = f"{host}:{port} rc={rc_box.get('rc')}"
        except Exception as exc:
            last_err = f"{host}:{port} {exc}"
    raise RuntimeError(f"无法连接 MQTT Broker: {last_err}")


def main() -> int:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    valid_cases, invalid_cases = build_cases()
    total_cases = len(valid_cases) + len(invalid_cases)

    client, host, port = connect_broker()
    run_id = uuid.uuid4().hex[:8]
    topic_prefix = f"diy_inspection_sil002/{run_id}"
    received = {}
    all_done = threading.Event()
    lock = threading.Lock()

    def on_message(c, userdata, msg):
        case_name = msg.topic.rsplit("/", 1)[-1]
        data = json.loads(msg.payload.decode("utf-8"))
        with lock:
            received[case_name] = data
            if len(received) >= total_cases:
                all_done.set()

    client.on_message = on_message
    sub_res = client.subscribe(f"{topic_prefix}/#", qos=1)
    if sub_res[0] != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError(f"订阅失败: {sub_res}")
    time.sleep(0.3)

    try:
        for name, payload in valid_cases + invalid_cases:
            info = client.publish(
                f"{topic_prefix}/{name}",
                json.dumps(payload, ensure_ascii=False),
                qos=1,
                retain=False,
            )
            info.wait_for_publish(timeout=5.0)

        if not all_done.wait(timeout=10.0):
            raise RuntimeError(f"回环接收超时: {len(received)}/{total_cases}")
    finally:
        client.loop_stop()
        client.disconnect()

    print(f"Broker: {host}:{port}, topic_prefix={topic_prefix}, loopback={len(received)}/{total_cases}")

    failed = 0
    for name, _ in valid_cases:
        errs = list(validator.iter_errors(received[name]))
        if errs:
            print(f"[FAIL] {name}: expected valid, got {errs[0].message}")
            failed += 1
        else:
            print(f"[PASS] {name}: accepted")

    for name, _ in invalid_cases:
        errs = list(validator.iter_errors(received[name]))
        if not errs:
            print(f"[FAIL] {name}: expected rejected, but passed validation")
            failed += 1
        else:
            print(f"[PASS] {name}: rejected ({errs[0].message})")

    if failed:
        print(f"SIL-002 FAILED ({failed} errors)")
        return 1
    print(f"SIL-002 PASSED ({len(valid_cases)} valid accepted, {len(invalid_cases)} invalid rejected)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
