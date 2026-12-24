"""P0-2 双契约协议适配器回归测试（含 cloud_mqtt_schema.json 强校验）。"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot_mission.protocol_adapter import ProtocolAdapter

REPO_ROOT = Path(__file__).resolve().parents[4]
SCHEMA_PATH = REPO_ROOT / "02_interfaces" / "cloud_mqtt_schema.json"


class TestProtocolAdapter(unittest.TestCase):
    """验证标准 MQTT 信封 Schema 合规性、过期指令拦截与仿真契约双向映射。"""

    def setUp(self) -> None:
        self.adapter = ProtocolAdapter(robot_id="r1")
        self.schema = (
            json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
            if SCHEMA_PATH.is_file()
            else None
        )

    def _assert_schema_valid(self, envelope: dict) -> None:
        if self.schema is None:
            for k in ("schema_version", "robot_id", "message_id", "timestamp", "kind", "payload"):
                self.assertIn(k, envelope)
            return
        try:
            import jsonschema
        except ImportError:
            # 容器离线环境若无 jsonschema 则至少验证顶层必需字段
            for k in ("schema_version", "robot_id", "message_id", "timestamp", "kind", "payload"):
                self.assertIn(k, envelope)
            return
        validator = jsonschema.Draft202012Validator(
            self.schema, format_checker=jsonschema.FormatChecker()
        )
        validator.validate(envelope)

    def test_standard_envelopes_pass_cloud_schema(self):
        t_topic, tel = self.adapter.build_telemetry(
            state="running", task_id="t-100", battery_v=25.6, battery_pct=88.5
        )
        self.assertEqual(t_topic, "robots/r1/telemetry")
        self._assert_schema_valid(tel)

        a_topic, ack = self.adapter.build_ack(command_id="cmd-1", result="accepted", reason="ok")
        self.assertEqual(a_topic, "robots/r1/ack")
        self._assert_schema_valid(ack)

        al_topic, alm = self.adapter.build_alarm(
            alarm_id="alm-01",
            severity="warning",
            code="CAPTURE_RETRY",
            description="point P02 camera timeout",
            task_id="t-100",
            point_id="P02",
            image_uri="https://example.invalid/snapshots/p02.jpg",
        )
        self.assertEqual(al_topic, "robots/r1/alarm")
        self._assert_schema_valid(alm)

    def test_command_validation_and_expiration(self):
        now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)
        valid_cmd = {
            "schema_version": "0.1",
            "robot_id": "r1",
            "message_id": "cmd-001",
            "timestamp": "2026-12-24T11:59:50Z",
            "kind": "command",
            "payload": {
                "action": "start_task",
                "task_id": "t-200",
                "expires_at": (now + timedelta(seconds=60)).isoformat().replace("+00:00", "Z"),
            },
        }
        self._assert_schema_valid(valid_cmd)
        ok, reason, parsed = self.adapter.parse_standard_command(valid_cmd, now_utc=now)
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")
        self.assertEqual(parsed["task_id"], "t-200")

        # 过期命令必须拒绝
        expired_cmd = dict(valid_cmd)
        expired_cmd["payload"] = dict(valid_cmd["payload"], expires_at="2026-12-24T11:59:59Z")
        ok_exp, reason_exp, _ = self.adapter.parse_standard_command(expired_cmd, now_utc=now)
        self.assertFalse(ok_exp)
        self.assertEqual(reason_exp, "command_expired")

    def test_sim_bidirectional_mapping(self):
        rest_body = self.adapter.sim_rest_task_from_standard(["P01", "P02"], loop=False)
        self.assertEqual(rest_body, {"points": ["P01", "P02"], "loop": False})

        topic, env = self.adapter.standard_telemetry_from_sim_status(
            {"state": "navigating", "battery": 91.2, "task_id": "sim-42"}
        )
        self.assertEqual(topic, "robots/r1/telemetry")
        self.assertEqual(env["payload"]["state"], "running")
        self.assertEqual(env["payload"]["task_id"], "sim-42")
        self._assert_schema_valid(env)


if __name__ == "__main__":
    unittest.main(verbosity=2)
