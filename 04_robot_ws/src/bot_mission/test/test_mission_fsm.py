"""P0-2 巡检任务有限状态机回归测试。"""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot_mission.mission_fsm import MissionFSM, MissionState


class TestMissionFSM(unittest.TestCase):
    """验证任务全生命周期、幂等去重、防串图、取消中断及急停隔离。"""

    def test_full_patrol_and_traceability(self):
        fsm = MissionFSM("r1")
        self.assertEqual(fsm.state, MissionState.IDLE)

        r0 = fsm.start_task("task-001", ["P01", "P02"])
        self.assertTrue(r0.accepted)
        self.assertEqual(r0.next_nav_point, "P01")
        self.assertEqual(fsm.state, MissionState.NAVIGATING)
        self.assertEqual(fsm.telemetry_state_name(), "running")

        # 重复 task_id 必须幂等拒绝
        dup = fsm.start_task("task-001", ["P01"])
        self.assertFalse(dup.accepted)
        self.assertEqual(dup.reason, "duplicate_task_id")

        # P01 到站与采集
        self.assertTrue(fsm.on_nav_arrived("P01").accepted)
        r1 = fsm.on_capture_result(
            "P01",
            capture_ok=True,
            media_id="img-p01-01",
            image_uri="https://example.invalid/media/img-p01-01.jpg",
            is_simulated=True,
        )
        self.assertTrue(r1.accepted)
        self.assertEqual(r1.next_nav_point, "P02")

        # P02 若复用 P01 的 media_id（防串图校验），必须拒绝
        self.assertTrue(fsm.on_nav_arrived("P02").accepted)
        bad_dup_media = fsm.on_capture_result("P02", capture_ok=True, media_id="img-p01-01")
        self.assertFalse(bad_dup_media.accepted)
        self.assertIn("duplicate_media_id", bad_dup_media.reason)

        # 使用独立 media_id 完成 P02 -> 整体 COMPLETED
        r2 = fsm.on_capture_result("P02", capture_ok=True, media_id="img-p02-01", is_simulated=True)
        self.assertTrue(r2.accepted)
        self.assertEqual(fsm.state, MissionState.COMPLETED)
        self.assertIsNone(fsm.active)
        self.assertEqual(len(fsm.history), 1)
        recs = fsm.history[0].records
        self.assertEqual([r.point_id for r in recs], ["P01", "P02"])
        self.assertEqual([r.media_id for r in recs], ["img-p01-01", "img-p02-01"])
        self.assertTrue(all(r.is_simulated for r in recs))

    def test_capture_failure_not_masked_as_completed(self):
        fsm = MissionFSM("r1")
        fsm.start_task("task-cap-fail", ["P01"])
        fsm.on_nav_arrived("P01")
        res = fsm.on_capture_result("P01", capture_ok=False, error="camera_timeout")
        self.assertTrue(res.accepted)
        self.assertEqual(fsm.state, MissionState.FAILED)
        self.assertEqual(fsm.history[-1].records[0].arrived, True)
        self.assertEqual(fsm.history[-1].records[0].capture_ok, False)

    def test_cancel_and_estop_never_auto_resume(self):
        fsm = MissionFSM("r1")
        fsm.start_task("task-cancel", ["P01", "P02"])
        c = fsm.cancel_task("task-cancel", "user_abort")
        self.assertTrue(c.accepted)
        self.assertTrue(c.cancel_nav)
        self.assertTrue(c.trigger_stop)
        self.assertEqual(fsm.state, MissionState.CANCELLED)

        # 新任务中途触发急停 -> 立即中止并锁存 ESTOPPED
        self.assertTrue(fsm.start_task("task-estop", ["P03"]).accepted)
        e = fsm.on_estop_or_fault("hw_estop_pressed")
        self.assertTrue(e.cancel_nav)
        self.assertTrue(e.trigger_stop)
        self.assertEqual(fsm.state, MissionState.ESTOPPED)
        self.assertEqual(fsm.telemetry_state_name(), "estop")

        # 急停期间拒接新任务
        self.assertFalse(fsm.start_task("task-blocked", ["P04"]).accepted)

        # 显式解除急停回到 IDLE，绝不恢复旧任务 task-estop
        self.assertTrue(fsm.clear_estop_to_idle().accepted)
        self.assertEqual(fsm.state, MissionState.IDLE)
        self.assertIsNone(fsm.active)


if __name__ == "__main__":
    unittest.main(verbosity=2)
