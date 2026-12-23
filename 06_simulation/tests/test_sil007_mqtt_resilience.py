#!/usr/bin/env python3
"""SIL-007 MQTT 弱网断链补传、过期命令拒绝、重复命令去重与双向断网测试。

连接真实 MQTT Broker（默认 192.168.3.189:1883，隔离主题 diy_inspection_sil007/<run_id>/#）：
1. 断网期间产生 3 条合法出站消息持久化缓存，重连后按 FIFO 顺序全部补传并经 Broker 回环通过校验；
2. 过期命令（expires_at <= now）经 Broker 下发被拒绝执行，回传 rejected ack；
3. 同一 message_id 命令重复发布 3 次，仅执行 1 次任务并返回幂等回执；
4. 验证仿真 mqtt_bridge.py 在 comm_hold 期间阻断入站 cmd 但保留 debug 救援通道（risk.md R4）。
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import types
import unittest
import uuid

import paho.mqtt.client as mqtt

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "02_interfaces" / "cloud_mqtt_schema.json"
sys.path.insert(0, str(REPO_ROOT / "05_edge_bridge"))
sys.path.insert(0, str(REPO_ROOT / "06_simulation" / "仿真环境" / "sim" / "src" / "sim_core"))

from mqtt_gateway.gateway_core import MqttGatewayCore, format_iso_utc


def _connect_broker():
    candidates = []
    if os.environ.get("MQTT_HOST"):
        candidates.append((os.environ["MQTT_HOST"], int(os.environ.get("MQTT_PORT", "1883"))))
    else:
        candidates.extend([("192.168.3.189", 1883), ("127.0.0.1", 1883)])
    last_err = None
    for host, port in candidates:
        ev = threading.Event()
        rc_box = {}
        try:
            client = mqtt.Client(
                callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"sil007-{uuid.uuid4().hex[:8]}",
            )
        except AttributeError:
            client = mqtt.Client(client_id=f"sil007-{uuid.uuid4().hex[:8]}")

        def on_connect(c, u, flags, reason_code, properties=None):
            rc_box["rc"] = reason_code
            ev.set()

        client.on_connect = on_connect
        try:
            client.connect(host, port, keepalive=15)
            client.loop_start()
            if ev.wait(3.0) and str(rc_box.get("rc")) in ("0", "Success"):
                return client, host, port
            client.loop_stop()
            client.disconnect()
            last_err = f"{host}:{port} rc={rc_box.get('rc')}"
        except Exception as exc:
            last_err = f"{host}:{port} {exc}"
    raise RuntimeError(f"无法连接 MQTT Broker: {last_err}")


class TestSIL007MqttResilience(unittest.TestCase):
    """SIL-007 弱网缓存补传、过期指令拒绝与幂等去重测试。"""

    def test_sil007_broker_spool_expiry_and_dedup(self):
        client, host, port = _connect_broker()
        run_id = uuid.uuid4().hex[:8]
        prefix = f"diy_inspection_sil007/{run_id}"
        rx_out = []
        rx_cmd = []
        out_done = threading.Event()
        cmd_done = threading.Event()
        lock = threading.Lock()

        def on_message(c, u, msg):
            body = msg.payload.decode("utf-8")
            with lock:
                if msg.topic.startswith(f"{prefix}/out/"):
                    rx_out.append((msg.topic, json.loads(body)))
                    if len(rx_out) >= 3:
                        out_done.set()
                elif msg.topic == f"{prefix}/in/command":
                    rx_cmd.append(body)
                    if len(rx_cmd) >= 4:
                        cmd_done.set()

        client.on_message = on_message
        client.subscribe(f"{prefix}/#", qos=1)
        time.sleep(0.3)

        def publish_fn(topic: str, raw: str) -> bool:
            info = client.publish(topic, raw, qos=1, retain=False)
            info.wait_for_publish(timeout=5.0)
            return info.rc == mqtt.MQTT_ERR_SUCCESS

        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                spool_file = Path(tmpdir) / "spool.jsonl"
                gw = MqttGatewayCore(SCHEMA_PATH, robot_id="inspection-001", spool_path=spool_file)
                now = datetime(2026, 12, 23, 17, 15, 0, tzinfo=timezone.utc)

                # 1) 模拟断网期间产生 3 条合法出站消息，验证落盘缓存
                msgs = [
                    {
                        "schema_version": "0.1",
                        "robot_id": "inspection-001",
                        "message_id": "offline-001",
                        "timestamp": format_iso_utc(now),
                        "kind": "telemetry",
                        "payload": {"state": "running", "task_id": "t-100", "battery_pct": 72.0},
                    },
                    {
                        "schema_version": "0.1",
                        "robot_id": "inspection-001",
                        "message_id": "offline-002",
                        "timestamp": format_iso_utc(now + timedelta(seconds=5)),
                        "kind": "alarm",
                        "payload": {
                            "alarm_id": "alm-100",
                            "severity": "warning",
                            "code": "TEMP_HIGH",
                            "description": "Offline cached temperature warning",
                        },
                    },
                    gw.build_ack("cmd-prev-1", "completed", "finished offline", now_utc=now + timedelta(seconds=10)),
                ]
                for i, env in enumerate(msgs, start=1):
                    res = gw.publish_or_spool(f"{prefix}/out/{i}", env, is_connected=False, publisher_fn=publish_fn)
                    self.assertEqual(res, "spooled")
                self.assertEqual(gw.spool_size, 3)
                self.assertTrue(spool_file.exists())

                # 模拟进程重启后重新加载 spool，再重连补传
                gw_reloaded = MqttGatewayCore(SCHEMA_PATH, robot_id="inspection-001", spool_path=spool_file)
                self.assertEqual(gw_reloaded.spool_size, 3)
                flushed = gw_reloaded.flush_spool(publish_fn)
                self.assertEqual(flushed, 3)
                self.assertEqual(gw_reloaded.spool_size, 0)
                self.assertTrue(out_done.wait(8.0), f"补传回环超时: {len(rx_out)}/3")
                self.assertEqual([m[1]["message_id"] for m in rx_out], [m["message_id"] for m in msgs])
                for _, env in rx_out:
                    self.assertIsNone(gw_reloaded.validate_envelope(env))

                # 2) 经真实 Broker 下发：1 条过期命令 + 3 条重复 message_id 有效命令
                expired_cmd = {
                    "schema_version": "0.1",
                    "robot_id": "inspection-001",
                    "message_id": "cmd-expired-001",
                    "timestamp": format_iso_utc(now - timedelta(minutes=10)),
                    "kind": "command",
                    "payload": {
                        "action": "start_task",
                        "task_id": "t-expired",
                        "expires_at": format_iso_utc(now - timedelta(seconds=1)),
                    },
                }
                dup_cmd = {
                    "schema_version": "0.1",
                    "robot_id": "inspection-001",
                    "message_id": "cmd-dup-001",
                    "timestamp": format_iso_utc(now),
                    "kind": "command",
                    "payload": {
                        "action": "start_task",
                        "task_id": "t-valid",
                        "expires_at": format_iso_utc(now + timedelta(minutes=5)),
                    },
                }
                for payload in [expired_cmd, dup_cmd, dup_cmd, dup_cmd]:
                    self.assertTrue(publish_fn(f"{prefix}/in/command", json.dumps(payload)))
                self.assertTrue(cmd_done.wait(8.0), f"命令回环超时: {len(rx_cmd)}/4")

                executed_tasks = []

                def on_cmd(env):
                    executed_tasks.append(env["payload"]["task_id"])
                    return ("accepted", "started")

                # 第 1 条为过期命令 -> 拒绝且不执行
                ok0, ack0, reason0 = gw_reloaded.handle_incoming(rx_cmd[0], on_command=on_cmd, now_utc=now)
                self.assertFalse(ok0)
                self.assertEqual(reason0, "command_expired")
                self.assertEqual(ack0["payload"]["result"], "rejected")

                # 后 3 条为重复 message_id -> 仅执行 1 次，后 2 次幂等返回相同 ack
                ok1, ack1, reason1 = gw_reloaded.handle_incoming(rx_cmd[1], on_command=on_cmd, now_utc=now)
                ok2, ack2, reason2 = gw_reloaded.handle_incoming(rx_cmd[2], on_command=on_cmd, now_utc=now)
                ok3, ack3, reason3 = gw_reloaded.handle_incoming(rx_cmd[3], on_command=on_cmd, now_utc=now)
                self.assertTrue(ok1 and ok2 and ok3)
                self.assertEqual(reason1, "command_accepted")
                self.assertEqual(reason2, "duplicate_command_ignored")
                self.assertEqual(reason3, "duplicate_command_ignored")
                self.assertEqual(ack1["message_id"], ack2["message_id"])
                self.assertEqual(ack1["message_id"], ack3["message_id"])
                self.assertEqual(executed_tasks, ["t-valid"])
                self.assertEqual(gw_reloaded.rejected_expired_count, 1)
                self.assertEqual(gw_reloaded.duplicate_command_count, 2)
                print(
                    f"[PASS] SIL-007 broker={host}:{port} spool_flushed=3/3 "
                    f"expired_rejected=1 dup_ignored=2 executed={executed_tasks}"
                )
        finally:
            client.loop_stop()
            client.disconnect()

    def test_sim_mqtt_bridge_bidirectional_comm_hold(self):
        """验证仿真 mqtt_bridge.py 在 comm_hold 期间阻断入站 cmd 且保留 debug 救援通道。"""
        rclpy_mod = types.ModuleType("rclpy")
        node_mod = types.ModuleType("rclpy.node")

        class DummyLogger:
            def info(self, m): pass
            def warn(self, m): pass

        class DummyPub:
            def __init__(self):
                self.msgs = []

            def publish(self, m):
                self.msgs.append(m.data)

        class DummyNode:
            def __init__(self, name):
                self._logger = DummyLogger()

            def create_publisher(self, t, topic, q):
                return DummyPub()

            def create_subscription(self, t, topic, cb, q):
                return None

            def get_logger(self):
                return self._logger

        node_mod.Node = DummyNode
        std_mod = types.ModuleType("std_msgs")
        std_msg = types.ModuleType("std_msgs.msg")

        class RosString:
            def __init__(self):
                self.data = ""

        std_msg.String = RosString

        saved = {}
        for k, v in [("rclpy", rclpy_mod), ("rclpy.node", node_mod), ("std_msgs", std_mod), ("std_msgs.msg", std_msg)]:
            saved[k] = sys.modules.get(k)
            sys.modules[k] = v
        os.environ["SCENE_YAML"] = str(
            REPO_ROOT / "06_simulation" / "仿真环境" / "sim" / "src" / "sim_core" / "config" / "scene.yaml"
        )
        try:
            from sim_core.mqtt_bridge import MqttBridge

            # 避免实际连 broker：直接构造未启动 loop 的实例核心属性
            bridge = MqttBridge.__new__(MqttBridge)
            bridge._logger = DummyLogger()
            bridge.topic_mqtt_cmd = "pt/robot/r1/cmd"
            bridge.topic_mqtt_debug = "pt/sim/debug"
            bridge.pub_cmd = DummyPub()
            bridge.pub_debug = DummyPub()
            bridge.ros_map = {
                bridge.topic_mqtt_cmd: bridge.pub_cmd,
                bridge.topic_mqtt_debug: bridge.pub_debug,
            }
            bridge.hold_until = time.monotonic() + 30.0

            class FakeMsg:
                def __init__(self, topic, payload):
                    self.topic = topic
                    self.payload = payload

            # 断链期间入站业务 cmd 被阻断，但 debug 救援仍放行
            bridge._on_mqtt_message(None, None, FakeMsg("pt/robot/r1/cmd", b'{"action":"task_start"}'))
            bridge._on_mqtt_message(None, None, FakeMsg("pt/sim/debug", b'{"action":"rescue"}'))
            self.assertEqual(len(bridge.pub_cmd.msgs), 0)
            self.assertEqual(len(bridge.pub_debug.msgs), 1)

            # 断链结束后入站业务 cmd 恢复放行
            bridge.hold_until = 0.0
            bridge._on_mqtt_message(None, None, FakeMsg("pt/robot/r1/cmd", b'{"action":"task_start"}'))
            self.assertEqual(len(bridge.pub_cmd.msgs), 1)
            print("[PASS] sim mqtt_bridge bidirectional comm_hold blocks cmd & keeps debug rescue")
        finally:
            for k, old in saved.items():
                if old is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
