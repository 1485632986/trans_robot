#!/usr/bin/env python3
"""MqttGatewayService + MissionFSM 对真实 MQTT Broker 的端到端集成测试。

使用隔离主题前缀 diy_inspection_gw_svc/<run_id> 验证：
1. 合法 start_task -> accepted ACK 且 MissionFSM 进入 NAVIGATING；
2. 重复 message_id -> 幂等返回同一 ACK，不重复派单；
3. 过期命令 -> rejected ACK，不触发执行；
4. 断网缓存 telemetry/alarm -> 调用 flush_pending 补传经 Broker 回环通过 Schema 校验；
5. cancel_task -> accepted ACK 且 MissionFSM 进入 CANCELLED。
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from typing import Tuple
import unittest
import uuid

import paho.mqtt.client as mqtt

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "02_interfaces" / "cloud_mqtt_schema.json"
sys.path.insert(0, str(REPO_ROOT / "05_edge_bridge"))
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_mission"))

from bot_mission.mission_fsm import MissionFSM, MissionState
from mqtt_gateway.gateway_core import format_iso_utc
from mqtt_gateway.gateway_service import MqttGatewayService, _create_mqtt_client


def _resolve_broker() -> Tuple[str, int]:
    if os.environ.get("MQTT_HOST"):
        return os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883"))
    return "192.168.3.189", 1883


class TestMqttGatewayService(unittest.TestCase):
    """验证独立网关服务与 MissionFSM 在真实 Broker 上的双向闭环。"""

    def test_gateway_service_full_lifecycle(self):
        host, port = _resolve_broker()
        run_id = uuid.uuid4().hex[:8]
        prefix = f"diy_inspection_gw_svc/{run_id}"
        fsm = MissionFSM(robot_id="r1")
        started_calls = []

        def on_command(env):
            payload = env["payload"]
            action = payload["action"]
            tid = payload["task_id"]
            if action == "start_task":
                res = fsm.start_task(tid, ["P01", "P02"])
                if res.accepted:
                    started_calls.append(tid)
                return ("accepted" if res.accepted else "rejected", res.reason)
            res = fsm.cancel_task(tid, "gw_cancel")
            return ("accepted" if res.accepted else "rejected", res.reason)

        obs_ev = threading.Event()
        obs_connected = threading.Event()
        lock = threading.Lock()
        rx_acks = []
        rx_tel = []
        rx_alm = []

        observer = _create_mqtt_client(f"gw-obs-{run_id}")

        def obs_on_connect(c, u, flags, reason_code, properties=None):
            if str(reason_code) in ("0", "Success"):
                c.subscribe(f"{prefix}/#", qos=1)
                obs_connected.set()

        def obs_on_message(c, u, msg):
            data = json.loads(msg.payload.decode("utf-8"))
            with lock:
                if msg.topic == f"{prefix}/ack":
                    rx_acks.append(data)
                elif msg.topic == f"{prefix}/telemetry":
                    rx_tel.append(data)
                elif msg.topic == f"{prefix}/alarm":
                    rx_alm.append(data)
                if len(rx_acks) >= 4 and len(rx_tel) >= 1 and len(rx_alm) >= 1:
                    obs_ev.set()

        observer.on_connect = obs_on_connect
        observer.on_message = obs_on_message
        observer.connect(host, port, keepalive=15)
        observer.loop_start()
        self.assertTrue(obs_connected.wait(4.0), f"Observer 无法连接 {host}:{port}")

        with tempfile.TemporaryDirectory() as tmp:
            svc = MqttGatewayService(
                broker_host=host,
                broker_port=port,
                robot_id="r1",
                topic_prefix=prefix,
                schema_path=SCHEMA_PATH,
                spool_path=Path(tmp) / "gw_spool.jsonl",
                on_command=on_command,
            )
            self.assertTrue(svc.start(wait_timeout_s=5.0), f"GatewayService 无法连接 {host}:{port}")
            time.sleep(0.35)
            try:
                now = datetime.now(timezone.utc)
                start_cmd = {
                    "schema_version": "0.1",
                    "robot_id": "r1",
                    "message_id": f"cmd-start-{run_id}",
                    "timestamp": format_iso_utc(now),
                    "kind": "command",
                    "payload": {
                        "action": "start_task",
                        "task_id": f"t-{run_id}",
                        "expires_at": format_iso_utc(now + timedelta(minutes=2)),
                    },
                }
                expired_cmd = {
                    "schema_version": "0.1",
                    "robot_id": "r1",
                    "message_id": f"cmd-exp-{run_id}",
                    "timestamp": format_iso_utc(now - timedelta(minutes=5)),
                    "kind": "command",
                    "payload": {
                        "action": "start_task",
                        "task_id": f"t-exp-{run_id}",
                        "expires_at": format_iso_utc(now - timedelta(seconds=10)),
                    },
                }
                cancel_cmd = {
                    "schema_version": "0.1",
                    "robot_id": "r1",
                    "message_id": f"cmd-cancel-{run_id}",
                    "timestamp": format_iso_utc(now),
                    "kind": "command",
                    "payload": {
                        "action": "cancel_task",
                        "task_id": f"t-{run_id}",
                        "expires_at": format_iso_utc(now + timedelta(minutes=2)),
                    },
                }

                # 1) 合法 start_task + 重复 message_id
                observer.publish(f"{prefix}/command", json.dumps(start_cmd), qos=1).wait_for_publish(3.0)
                time.sleep(0.25)
                observer.publish(f"{prefix}/command", json.dumps(start_cmd), qos=1).wait_for_publish(3.0)
                time.sleep(0.25)
                self.assertEqual(fsm.state, MissionState.NAVIGATING)
                self.assertEqual(started_calls, [f"t-{run_id}"])

                # 2) 过期命令
                observer.publish(f"{prefix}/command", json.dumps(expired_cmd), qos=1).wait_for_publish(3.0)
                time.sleep(0.25)

                # 3) 模拟断网缓存 telemetry & alarm -> 重连补传
                self.assertEqual(svc.publish_telemetry({"state": "running", "task_id": f"t-{run_id}"}, force_offline=True), "spooled")
                self.assertEqual(
                    svc.publish_alarm(
                        {
                            "alarm_id": f"alm-{run_id}",
                            "severity": "warning",
                            "code": "NET_DROP",
                            "description": "buffered during simulated disconnect",
                        },
                        force_offline=True,
                    ),
                    "spooled",
                )
                self.assertEqual(svc.core.spool_size, 2)
                self.assertEqual(svc.flush_pending(), 2)
                self.assertEqual(svc.core.spool_size, 0)

                # 4) 取消任务
                observer.publish(f"{prefix}/command", json.dumps(cancel_cmd), qos=1).wait_for_publish(3.0)
                self.assertTrue(obs_ev.wait(8.0), f"回环超时 ack={len(rx_acks)} tel={len(rx_tel)} alm={len(rx_alm)}")
                time.sleep(0.2)
                self.assertEqual(fsm.state, MissionState.CANCELLED)

                by_cmd = {}
                for ack in rx_acks:
                    by_cmd.setdefault(ack["payload"]["command_id"], []).append(ack["payload"]["result"])
                self.assertEqual(by_cmd[start_cmd["message_id"]], ["accepted", "accepted"])
                self.assertEqual(by_cmd[expired_cmd["message_id"]], ["rejected"])
                self.assertEqual(by_cmd[cancel_cmd["message_id"]], ["accepted"])
                for env in rx_acks + rx_tel + rx_alm:
                    self.assertIsNone(svc.core.validate_envelope(env))
                print(
                    f"[PASS] MqttGatewayService broker={host}:{port} "
                    f"acks={len(rx_acks)} flushed_tel={len(rx_tel)} flushed_alm={len(rx_alm)}"
                )
            finally:
                svc.stop()
                observer.loop_stop()
                observer.disconnect()


if __name__ == "__main__":
    unittest.main(verbosity=2)
