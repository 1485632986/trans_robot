"""P0-1 多源速度仲裁器与斜坡限幅回归测试。"""

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot_driver.cmd_vel_mux import CmdVelMux, SourceConfig


class TestCmdVelMux(unittest.TestCase):
    """验证唯一控制权仲裁、超时释放、切源缓冲、斜坡限幅与急停锁存。"""

    def test_priority_preemption_and_zero_handoff(self):
        mux = CmdVelMux(
            sources=(SourceConfig("teleop", 50, 0.4), SourceConfig("nav", 10, 0.5)),
            max_acc_x=2.0,
            max_dec_x=2.0,
        )
        # 1) Nav2 先发指令，平滑加速
        mux.update_source("nav", 0.3, 0.0, now_mono=1.0)
        out1 = mux.step(1.0)
        self.assertEqual(out1.active_source, "nav")
        self.assertGreater(out1.linear_x, 0.0)

        # 2) 人工点动抢占 Nav2（更高优先级）
        mux.update_source("teleop", -0.2, 0.4, now_mono=1.1)
        out2 = mux.step(1.1)
        self.assertEqual(out2.active_source, "teleop")
        self.assertLess(out2.linear_x, out1.linear_x)

        # 3) 人工点动超时后切回 Nav2：首帧必须插入零速缓冲防止跳变
        mux.update_source("nav", 0.3, 0.0, now_mono=1.55)
        out_handoff = mux.step(1.60)
        self.assertEqual(out_handoff.linear_x, 0.0)
        self.assertEqual(out_handoff.angular_z, 0.0)
        self.assertEqual(out_handoff.active_source, "handoff->nav")

        # 下一帧才平滑接管 Nav2
        out_nav = mux.step(1.65)
        self.assertEqual(out_nav.active_source, "nav")
        self.assertGreater(out_nav.linear_x, 0.0)

    def test_ramp_limits_and_nan_rejected(self):
        mux = CmdVelMux(max_linear_mps=0.5, max_acc_x=0.5, max_dec_x=0.8)
        mux.update_source("nav", math.nan, 0.0, now_mono=0.0)
        self.assertEqual(mux.step(0.0).linear_x, 0.0)

        # 0.1s 内最大增速 0.5 * 0.1 = 0.05 m/s（保护步进电机不丢步）
        mux.update_source("nav", 0.5, 0.0, now_mono=0.1)
        out_a = mux.step(0.1)
        self.assertAlmostEqual(out_a.linear_x, 0.05, places=4)
        out_b = mux.step(0.2)
        self.assertAlmostEqual(out_b.linear_x, 0.10, places=4)

    def test_estop_lock_immediate_zero(self):
        mux = CmdVelMux(max_acc_x=5.0)
        mux.update_source("teleop", 0.4, 0.5, now_mono=1.0)
        self.assertGreater(mux.step(1.0).linear_x, 0.0)

        # 急停锁存瞬间立即清零，不走斜坡延迟
        mux.set_estop_lock(True)
        out_e = mux.step(1.05)
        self.assertTrue(out_e.estop_locked)
        self.assertEqual(out_e.linear_x, 0.0)
        self.assertEqual(out_e.angular_z, 0.0)
        self.assertEqual(out_e.active_source, "estop_lock")

        # 即使人工继续发点动，锁存期间仍输出 0
        mux.update_source("teleop", 0.4, 0.0, now_mono=1.1)
        self.assertEqual(mux.step(1.1).linear_x, 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
