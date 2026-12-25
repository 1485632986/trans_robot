#!/usr/bin/env python3
"""边缘视觉采集服务（VisionCaptureService）与 MissionFSM 集成单元测试。"""

import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "05_edge_bridge"))
sys.path.insert(0, str(REPO_ROOT / "04_robot_ws" / "src" / "bot_mission"))

from bot_mission.mission_fsm import MissionFSM, MissionState
from vision_service.capture_service import VisionCaptureService, is_valid_jpeg


class TestVisionService(unittest.TestCase):
    """验证多点抓拍防串图、元数据追溯及无设备显式失败不伪装完成。"""

    def test_synthetic_multi_point_capture_and_fsm_traceability(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = VisionCaptureService(Path(tmp), mode="synthetic_test")
            fsm = MissionFSM("r1")
            self.assertTrue(fsm.start_task("t-vis-01", ["P01", "P02"]).accepted)
            run_id = fsm.active.run_id

            media_ids = []
            for pt in ["P01", "P02"]:
                self.assertTrue(fsm.on_nav_arrived(pt).accepted)
                res = svc.capture_for_point("t-vis-01", run_id, pt)
                self.assertTrue(res.capture_ok)
                self.assertTrue(res.is_simulated)
                self.assertIsNotNone(res.media_id)
                self.assertIsNotNone(res.metadata_path)
                media_ids.append(res.media_id)

                jpg_path = Path(res.image_uri.replace("file://", ""))
                meta = json.loads(Path(res.metadata_path).read_text(encoding="utf-8"))
                self.assertTrue(is_valid_jpeg(jpg_path.read_bytes()))
                self.assertEqual(meta["task_id"], "t-vis-01")
                self.assertEqual(meta["run_id"], run_id)
                self.assertEqual(meta["point_id"], pt)
                self.assertEqual(meta["media_id"], res.media_id)
                self.assertEqual(meta["sha256"], res.sha256)
                self.assertTrue(meta["is_simulated"])

                ev = res.to_mission_event()
                self.assertTrue(
                    fsm.on_capture_result(
                        pt,
                        capture_ok=ev["capture_ok"],
                        media_id=ev["media_id"],
                        image_uri=ev["image_uri"],
                        is_simulated=ev["is_simulated"],
                    ).accepted
                )

            self.assertEqual(len(set(media_ids)), 2)
            self.assertEqual(fsm.state, MissionState.COMPLETED)

    def test_missing_v4l2_device_fails_explicitly_and_marks_mission_failed(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = VisionCaptureService(
                Path(tmp),
                mode="v4l2",
                device="/dev/video_nonexistent_99",
            )
            fsm = MissionFSM("r1")
            fsm.start_task("t-vis-fail", ["P01"])
            run_id = fsm.active.run_id
            fsm.on_nav_arrived("P01")

            res = svc.capture_for_point("t-vis-fail", run_id, "P01")
            self.assertFalse(res.capture_ok)
            self.assertFalse(res.is_simulated)
            self.assertIn("camera_device_missing", res.error)
            self.assertEqual(list(Path(tmp).glob("*.jpg")), [])

            fsm.on_capture_result("P01", capture_ok=res.capture_ok, error=res.error)
            self.assertEqual(fsm.state, MissionState.FAILED)
            self.assertTrue(fsm.history[-1].records[0].arrived)
            self.assertFalse(fsm.history[-1].records[0].capture_ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
