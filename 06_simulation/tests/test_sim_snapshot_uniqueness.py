#!/usr/bin/env python3
"""验证仿真抓拍图防哈希重复（OSD 水印 + COM 元数据 + 原子写盘）与点位路由参数。"""

import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_mission"))
sys.path.insert(0, str(REPO_ROOT / "06_simulation" / "仿真环境" / "sim" / "src" / "sim_core"))

from bot_mission.backends import SimRestBackend

try:
    import numpy as np
    from PIL import Image as PilImage
    HAS_IMAGING = True
except ImportError:
    HAS_IMAGING = False


class TestSimSnapshotUniqueness(unittest.TestCase):
    """验证外观完全相同的纯色机柜抓拍仍产生严格唯一的合法 JPEG。"""

    @unittest.skipUnless(HAS_IMAGING, "需要 Pillow 与 numpy（在 diy-inspection-robot/sim:dev 容器内执行）")
    def test_identical_frames_produce_unique_sha256_and_atomic_write(self):
        import types

        saved_mods = {}
        for name in ("rclpy", "rclpy.node", "rclpy.qos", "sensor_msgs", "sensor_msgs.msg", "std_msgs", "std_msgs.msg"):
            saved_mods[name] = sys.modules.get(name)

        rclpy_mod = types.ModuleType("rclpy")
        node_mod = types.ModuleType("rclpy.node")
        qos_mod = types.ModuleType("rclpy.qos")
        qos_mod.qos_profile_sensor_data = 1

        class DummyLogger:
            def info(self, msg): pass
            def warn(self, msg): pass

        class DummyPub:
            def __init__(self):
                self.msgs = []

            def publish(self, msg):
                self.msgs.append(msg.data)

        class DummyNode:
            def __init__(self, name):
                self._logger = DummyLogger()

            def get_logger(self):
                return self._logger

        node_mod.Node = DummyNode
        sensor_mod = types.ModuleType("sensor_msgs")
        sensor_msg = types.ModuleType("sensor_msgs.msg")
        sensor_msg.Image = object
        std_mod = types.ModuleType("std_msgs")
        std_msg = types.ModuleType("std_msgs.msg")

        class RosString:
            def __init__(self, data=""):
                self.data = data

        std_msg.String = RosString

        sys.modules["rclpy"] = rclpy_mod
        sys.modules["rclpy.node"] = node_mod
        sys.modules["rclpy.qos"] = qos_mod
        sys.modules["sensor_msgs"] = sensor_mod
        sys.modules["sensor_msgs.msg"] = sensor_msg
        sys.modules["std_msgs"] = std_mod
        sys.modules["std_msgs.msg"] = std_msg
        try:
            from sim_core.camera_streamer import CameraStreamer

            with tempfile.TemporaryDirectory() as tmp:
                snap_dir = Path(tmp)
                node = CameraStreamer.__new__(CameraStreamer)
                node._logger = DummyLogger()
                node.snapshots_dir = snap_dir
                node.pub_saved = DummyPub()
                node.jpg_error_warned = False
                node.last_status = {"current_point": "P01", "pose": {"x": -4.0, "y": 1.3, "theta": 1.57}}
                # 两帧像素完全相同的纯灰画面（复现纯色机柜 P01 与 P02）
                node.last_frame = np.full((240, 320, 3), 120, dtype=np.uint8)

                node._on_snapshot_request(RosString(json.dumps({"point": "P01", "task_id": "t-dup"})))
                node._on_snapshot_request(RosString(json.dumps({"point": "P02", "task_id": "t-dup"})))

                self.assertEqual(len(node.pub_saved.msgs), 2)
                p1 = Path(json.loads(node.pub_saved.msgs[0])["path"])
                p2 = Path(json.loads(node.pub_saved.msgs[1])["path"])
                b1 = p1.read_bytes()
                b2 = p2.read_bytes()
                self.assertEqual(b1[:2], b"\xff\xd8")
                self.assertEqual(b1[-2:], b"\xff\xd9")
                self.assertEqual(b2[:2], b"\xff\xd8")
                self.assertEqual(b2[-2:], b"\xff\xd9")

                # Pillow 完整解码确认图像无损坏
                img1 = PilImage.open(io.BytesIO(b1))
                img1.load()
                img2 = PilImage.open(io.BytesIO(b2))
                img2.load()
                self.assertEqual(img1.size, (320, 240))
                self.assertEqual(img2.size, (320, 240))

                # 严格验证像素与文件哈希均唯一，且无残留 .tmp 文件
                h1 = hashlib.sha256(b1).hexdigest()
                h2 = hashlib.sha256(b2).hexdigest()
                self.assertNotEqual(h1, h2)
                self.assertIn(b"pt=P01 task=t-dup", b1)
                self.assertIn(b"pt=P02 task=t-dup", b2)
                self.assertEqual(list(snap_dir.glob("*.tmp.*")), [])
                self.assertTrue((snap_dir / "latest_visible.jpg").is_file())
                print(f"[PASS] unique snapshots: P01={h1[:12]}({len(b1)}B) P02={h2[:12]}({len(b2)}B)")
        finally:
            for name, old in saved_mods.items():
                if old is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = old

    def test_backend_includes_point_query_param(self):
        captured = {}
        backend = SimRestBackend(base_url="http://example.invalid:8000")

        def fake_request(method, path, body=None):
            captured["method"] = method
            captured["path"] = path
            return 200, b"\xff\xd8\xff\xe0" + (b"\x00" * 1200) + b"\xff\xd9"

        backend._request = fake_request
        backend.fetch_visible_jpeg(point_id="p03")
        self.assertEqual(captured, {"method": "GET", "path": "/api/v1/snapshot?cam=visible&point=P03"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
