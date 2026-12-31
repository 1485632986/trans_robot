#include "../main/chassis_runtime.h"

#include <assert.h>
#include <math.h>
#include <stdio.h>

typedef struct {
    bool enabled;
    uint32_t left_hz;
    int8_t left_dir;
    uint32_t right_hz;
    int8_t right_dir;
    bool estop_active;
    bool alarm_left;
    bool alarm_right;
    uint32_t enable_calls;
} mock_hal_state_t;

static void mock_set_enable(void *ctx, bool enable)
{
    mock_hal_state_t *s = (mock_hal_state_t *)ctx;
    s->enabled = enable;
    s->enable_calls++;
}

static void mock_set_left(void *ctx, uint32_t step_hz, int8_t dir)
{
    mock_hal_state_t *s = (mock_hal_state_t *)ctx;
    s->left_hz = step_hz;
    s->left_dir = dir;
}

static void mock_set_right(void *ctx, uint32_t step_hz, int8_t dir)
{
    mock_hal_state_t *s = (mock_hal_state_t *)ctx;
    s->right_hz = step_hz;
    s->right_dir = dir;
}

static void mock_read_safety(void *ctx, stepper_safety_state_t *out)
{
    mock_hal_state_t *s = (mock_hal_state_t *)ctx;
    out->estop_active = s->estop_active;
    out->alarm_left = s->alarm_left;
    out->alarm_right = s->alarm_right;
}

static void mock_read_feedback(void *ctx, stepper_feedback_t *out)
{
    (void)ctx;
    /* 未接真实编码器前严禁伪造轮速 */
    out->valid = false;
    out->left_rpm = 0.0;
    out->right_rpm = 0.0;
}

static stepper_hal_t make_mock_hal(mock_hal_state_t *s)
{
    static const stepper_hal_ops_t ops = {
        .set_enable = mock_set_enable,
        .set_left = mock_set_left,
        .set_right = mock_set_right,
        .read_safety = mock_read_safety,
        .read_feedback = mock_read_feedback,
    };
    stepper_hal_t hal = { .ops = &ops, .ctx = s };
    return hal;
}

static void test_bench_disabled_never_outputs(void)
{
    motion_config_t cfg;
    motion_default_config(&cfg);
    chassis_runtime_t rt;
    stepper_hal_t stub = stepper_hal_stub_create();
    assert(chassis_runtime_init(&rt, CHASSIS_MODE_BENCH_DISABLED, &cfg, stub, 500000, 0));

    chassis_runtime_set_session(&rt, true, 0);
    chassis_runtime_set_cmd(&rt, 0.4, 0.5);
    chassis_runtime_tick(&rt, 0.1, 100000);

    assert(!rt.last_out.driver_enable);
    assert(rt.last_out.left_step_hz == 0u);
    assert(rt.last_out.right_step_hz == 0u);
    assert(!rt.last_feedback.valid);
}

static void test_active_ramp_and_zero_cross_reversal(void)
{
    motion_config_t cfg;
    motion_default_config(&cfg);
    cfg.max_accel_rpm_s = 100.0;
    cfg.max_decel_rpm_s = 200.0;

    mock_hal_state_t hs = {0};
    chassis_runtime_t rt;
    assert(chassis_runtime_init(&rt, CHASSIS_MODE_ACTIVE_CONTROL, &cfg, make_mock_hal(&hs), 500000, 0));

    chassis_runtime_set_session(&rt, true, 0);
    chassis_runtime_set_cmd(&rt, 0.2, 0.0);
    chassis_runtime_tick(&rt, 0.1, 100000);
    assert(hs.enabled);
    assert(hs.left_dir == 1 && hs.right_dir == 1);
    assert(hs.left_hz > 0u && hs.left_hz == hs.right_hz);
    assert(!rt.last_feedback.valid);

    /* 反向指令必须先经 0 Hz 过零再切 DIR */
    chassis_runtime_set_cmd(&rt, -0.2, 0.0);
    chassis_runtime_tick(&rt, 0.1, 200000);
    assert(hs.left_hz == 0u && hs.left_dir == 0);

    chassis_runtime_tick(&rt, 0.1, 300000);
    assert(hs.left_hz > 0u && hs.left_dir == -1 && hs.right_dir == -1);
}

static void test_safety_interlocks_and_heartbeat_timeout(void)
{
    motion_config_t cfg;
    motion_default_config(&cfg);
    mock_hal_state_t hs = {0};
    chassis_runtime_t rt;
    assert(chassis_runtime_init(&rt, CHASSIS_MODE_ACTIVE_CONTROL, &cfg, make_mock_hal(&hs), 500000, 0));

    chassis_runtime_set_session(&rt, true, 0);
    chassis_runtime_set_cmd(&rt, 0.25, 0.0);
    chassis_runtime_tick(&rt, 0.1, 100000);
    assert(hs.enabled && hs.left_hz > 0u);

    /* 1) 硬件急停 */
    hs.estop_active = true;
    chassis_runtime_tick(&rt, 0.01, 110000);
    assert(!hs.enabled && hs.left_hz == 0u && hs.right_hz == 0u);
    assert(rt.last_out.fault == MOTION_FAULT_ESTOP && rt.last_out.fault_latched);

    /* 松开急停后仍锁存且不恢复旧速度 */
    hs.estop_active = false;
    chassis_runtime_tick(&rt, 0.1, 210000);
    assert(!hs.enabled && hs.left_hz == 0u && rt.last_out.fault_latched);

    /* 非零目标禁止清故障；清故障前 target 已归零 */
    chassis_runtime_set_cmd(&rt, 0.2, 0.0);
    assert(!chassis_runtime_clear_fault(&rt));
    chassis_runtime_set_cmd(&rt, 0.0, 0.0);
    assert(chassis_runtime_clear_fault(&rt));

    /* 2) 左驱动器报警 */
    chassis_runtime_heartbeat(&rt, 210000);
    chassis_runtime_set_cmd(&rt, 0.2, 0.0);
    chassis_runtime_tick(&rt, 0.1, 310000);
    assert(hs.enabled && hs.left_hz > 0u);
    hs.alarm_left = true;
    chassis_runtime_tick(&rt, 0.01, 320000);
    assert(!hs.enabled && hs.left_hz == 0u && rt.last_out.fault == MOTION_FAULT_ALARM_LEFT);
    hs.alarm_left = false;
    assert(chassis_runtime_clear_fault(&rt));

    /* 3) 右驱动器报警 */
    chassis_runtime_heartbeat(&rt, 320000);
    chassis_runtime_set_cmd(&rt, 0.2, 0.0);
    chassis_runtime_tick(&rt, 0.1, 420000);
    hs.alarm_right = true;
    chassis_runtime_tick(&rt, 0.01, 430000);
    assert(!hs.enabled && hs.right_hz == 0u && rt.last_out.fault == MOTION_FAULT_ALARM_RIGHT);
    hs.alarm_right = false;
    assert(chassis_runtime_clear_fault(&rt));

    /* 4) 心跳超时 */
    chassis_runtime_heartbeat(&rt, 500000);
    chassis_runtime_set_cmd(&rt, 0.2, 0.0);
    chassis_runtime_tick(&rt, 0.1, 600000);
    assert(hs.enabled && hs.left_hz > 0u);
    chassis_runtime_tick(&rt, 0.01, 1000000); /* 距离 500000 刚好 500ms */
    assert(!hs.enabled && hs.left_hz == 0u);
    assert(rt.last_out.fault == MOTION_FAULT_HEARTBEAT_TIMEOUT && rt.last_out.fault_latched);
}

static void test_r02_dual_wheel_diff_and_reconnect_no_resume(void)
{
    motion_config_t cfg;
    motion_r02_candidate_config(&cfg);
    mock_hal_state_t hs = {0};
    chassis_runtime_t rt;
    assert(chassis_runtime_init(&rt, CHASSIS_MODE_ACTIVE_CONTROL, &cfg, make_mock_hal(&hs), 500000, 0));

    /* 启动未握手前绝不输出脉冲 */
    chassis_runtime_tick(&rt, 0.05, 50000);
    assert(!hs.enabled && hs.left_hz == 0u && hs.right_hz == 0u);

    /* 建立会话并下发差速转向指令（linear=0.06545 m/s, angular=0.2 rad/s） */
    chassis_runtime_set_session(&rt, true, 50000);
    chassis_runtime_set_cmd(&rt, 0.06545, 0.2);
    for (int i = 1; i <= 20; ++i) {
        int64_t now = 50000 + (int64_t)i * 50000;
        if (i % 4 == 0) {
            chassis_runtime_heartbeat(&rt, now);
        }
        chassis_runtime_tick(&rt, 0.05, now);
    }
    assert(hs.enabled);
    /* 右轮转得更快且因镜像装车极性取反 */
    assert(hs.right_hz > hs.left_hz && hs.left_hz > 0u);
    assert(hs.left_dir == 1 && hs.right_dir == -1);
    assert(!rt.last_feedback.valid);

    /* 单侧左轮报警必须同时切停左右两轮 */
    hs.alarm_left = true;
    chassis_runtime_tick(&rt, 0.01, 1060000);
    assert(!hs.enabled && hs.left_hz == 0u && hs.right_hz == 0u);
    assert(rt.last_out.fault == MOTION_FAULT_ALARM_LEFT && rt.last_out.fault_latched);

    /* 断线重连（先清报警、目标归零再重新握手）后绝不自动恢复旧速度 */
    hs.alarm_left = false;
    chassis_runtime_set_session(&rt, false, 1070000);
    assert(chassis_runtime_clear_fault(&rt));
    chassis_runtime_set_session(&rt, true, 1080000);
    chassis_runtime_tick(&rt, 0.05, 1130000);
    assert(hs.enabled && hs.left_hz == 0u && hs.right_hz == 0u);
}

int main(void)
{
    test_bench_disabled_never_outputs();
    test_active_ramp_and_zero_cross_reversal();
    test_safety_interlocks_and_heartbeat_timeout();
    test_r02_dual_wheel_diff_and_reconnect_no_resume();
    printf("test_chassis_runtime: ALL PASSED\n");
    return 0;
}
