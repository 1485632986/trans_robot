#include "../main/motion_core.h"

#include <assert.h>
#include <math.h>
#include <stdio.h>

static void test_kinematics_and_step_hz(void)
{
    motion_config_t cfg;
    motion_default_config(&cfg);

    double l_rpm = 0.0, r_rpm = 0.0;
    /* 直行 0.2 m/s, 半径 0.065m -> RPM ≈ 29.3827 */
    motion_twist_to_rpm(&cfg, 0.2, 0.0, &l_rpm, &r_rpm);
    assert(fabs(l_rpm - 29.3827) < 0.01);
    assert(fabs(r_rpm - 29.3827) < 0.01);

    /* 60 RPM * (200 * 16 = 3200 pulse/rev) / 60 = 3200 Hz */
    assert(motion_rpm_to_step_hz(&cfg, 60.0) == 3200u);
    assert(motion_rpm_to_step_hz(&cfg, 0.0) == 0u);
}

static void test_trapezoidal_ramp_and_zero_cross_reversal(void)
{
    motion_config_t cfg;
    motion_default_config(&cfg);
    cfg.max_accel_rpm_s = 100.0;
    cfg.max_decel_rpm_s = 200.0;

    motion_ctrl_t ctrl;
    assert(motion_init(&ctrl, &cfg));

    motion_input_t in = {0};
    in.enable_requested = true;
    in.target_linear_mps = 0.2; /* ~29.38 RPM */

    motion_output_t out;
    /* 每步 0.1s，加速斜率 100 RPM/s -> 每步最多增 10 RPM */
    motion_step(&ctrl, &in, 0.1, &out);
    assert(out.driver_enable);
    assert(fabs(out.left_rpm - 10.0) < 1e-6);
    assert(out.left_dir == 1);
    assert(out.left_step_hz == motion_rpm_to_step_hz(&cfg, 10.0));

    motion_step(&ctrl, &in, 0.1, &out);
    assert(fabs(out.left_rpm - 20.0) < 1e-6);

    /* 突然反向指令：必须先减速到 0，绝不可在单周期内从 +20 直接跳到负值 */
    in.target_linear_mps = -0.2;
    motion_step(&ctrl, &in, 0.1, &out);
    assert(fabs(out.left_rpm - 0.0) < 1e-6);
    assert(out.left_dir == 0);
    assert(out.left_step_hz == 0u);

    /* 过零后的下一周期才开始反向平滑加速 */
    motion_step(&ctrl, &in, 0.1, &out);
    assert(fabs(out.left_rpm - (-10.0)) < 1e-6);
    assert(out.left_dir == -1);
}

static void test_estop_alarm_latch_and_safe_clear(void)
{
    motion_config_t cfg;
    motion_default_config(&cfg);
    motion_ctrl_t ctrl;
    assert(motion_init(&ctrl, &cfg));

    motion_input_t in = {0};
    in.enable_requested = true;
    in.target_linear_mps = 0.3;

    motion_output_t out;
    motion_step(&ctrl, &in, 0.2, &out);
    assert(out.left_step_hz > 0u);

    /* 拍下急停 -> 零延迟瞬间切零并锁存 */
    in.estop_active = true;
    motion_step(&ctrl, &in, 0.01, &out);
    assert(!out.driver_enable);
    assert(out.left_step_hz == 0u);
    assert(out.right_step_hz == 0u);
    assert(out.fault == MOTION_FAULT_ESTOP);
    assert(out.fault_latched);

    /* 松开急停后，未显式清故障前仍保持锁存归零，绝不自动恢复旧速度 */
    in.estop_active = false;
    motion_step(&ctrl, &in, 0.1, &out);
    assert(!out.driver_enable);
    assert(out.left_step_hz == 0u);
    assert(out.fault_latched);

    /* 若目标速度仍非 0，拒绝清除故障锁存 */
    assert(!motion_clear_fault(&ctrl, &in));

    /* 目标归零后显式清除锁存才成功 */
    in.target_linear_mps = 0.0;
    assert(motion_clear_fault(&ctrl, &in));
    motion_step(&ctrl, &in, 0.1, &out);
    assert(out.driver_enable);
    assert(!out.fault_latched);
    assert(out.left_step_hz == 0u);
}

static void test_r02_candidate_kinematics_and_polarity(void)
{
    motion_config_t cfg;
    motion_r02_candidate_config(&cfg);

    /* R02: 7200 pulses/motor_rev * 3:1 belt = 21,600 pulses/wheel_rev => 1 RPM = 360 Hz */
    assert(motion_rpm_to_step_hz(&cfg, 0.0) == 0u);
    assert(motion_rpm_to_step_hz(&cfg, 1.0) == 360u);
    assert(motion_rpm_to_step_hz(&cfg, 10.0) == 3600u);
    assert(motion_rpm_to_step_hz(&cfg, 20.0) == 7200u);
    /* 超出 max_step_hz (12000 Hz) 时必须严格钳位 */
    assert(motion_rpm_to_step_hz(&cfg, 50.0) == 12000u);

    /* 拒绝非法 gear_ratio 与超硬上限 max_step_hz */
    motion_config_t bad = cfg;
    motion_ctrl_t ctrl;
    bad.gear_ratio = 0.0;
    assert(!motion_init(&ctrl, &bad));
    bad = cfg;
    bad.max_step_hz = MOTION_HARD_MAX_STEP_HZ + 1u;
    assert(!motion_init(&ctrl, &bad));

    /* 验证左右镜像装车极性：直行时 left_dir=+1、right_dir=-1，且频率相等 */
    assert(motion_init(&ctrl, &cfg));
    motion_input_t in = {0};
    in.enable_requested = true;
    in.target_linear_mps = 0.06545; /* 轮端约 10 RPM (R=0.0625m) */

    motion_output_t out;
    for (int i = 0; i < 20; ++i) {
        motion_step(&ctrl, &in, 0.05, &out);
    }
    assert(out.driver_enable);
    assert(out.left_dir == 1);
    assert(out.right_dir == -1);
    assert(out.left_step_hz == out.right_step_hz);
    assert(out.left_step_hz >= 3590u && out.left_step_hz <= 3610u);

    /* 原地左转（linear=0, angular>0）：左轮退(-1)、右轮进(+1) -> 经右轮取反后两路脉冲同为 -1 */
    in.target_linear_mps = 0.0;
    in.target_angular_rps = 0.4;
    for (int i = 0; i < 40; ++i) {
        motion_step(&ctrl, &in, 0.05, &out);
    }
    assert(out.left_rpm < 0.0 && out.right_rpm > 0.0);
    assert(out.left_dir == -1 && out.right_dir == -1);
    assert(out.left_step_hz == out.right_step_hz && out.left_step_hz > 0u);
}

int main(void)
{
    test_kinematics_and_step_hz();
    test_trapezoidal_ramp_and_zero_cross_reversal();
    test_estop_alarm_latch_and_safe_clear();
    test_r02_candidate_kinematics_and_polarity();
    printf("test_motion_core: ALL PASSED\n");
    return 0;
}
