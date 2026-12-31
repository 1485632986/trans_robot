#include "main/speed_core.h"

#include <assert.h>
#include <stdio.h>

static void test_init_and_ramp(void)
{
    speed_cfg_t cfg;
    speed_default_cfg(&cfg);
    speed_ctrl_t ctrl;
    assert(speed_init(&ctrl, &cfg, 0));

    speed_out_t out;
    speed_step(&ctrl, 10, &out);
    assert(out.step_hz == 0u);
    assert(out.state == SPEED_IDLE);
    assert(out.fault == SPEED_FAULT_NONE);

    /* 下发正向 3600 Hz（R02 3:1 对应轮端 10 RPM），加速度 4000 Hz/s */
    assert(speed_set_target(&ctrl, 3600, 4000, 12000, 100));

    /* 首个 tick 应进入 DIR_WAIT（10 ms DIR 建立缓冲）且暂不发脉冲 */
    speed_step(&ctrl, 100, &out);
    assert(out.state == SPEED_DIR_WAIT);
    assert(out.step_hz == 0u);
    assert(out.dir == 1);

    /* 经过 10 ms DIR 建立后进入加速斜坡 */
    speed_step(&ctrl, 110, &out);
    assert(out.state == SPEED_RUNNING);
    assert(out.dir == 1);

    /* 逐步推进 1000 ms（期间持续 PING 续命），最终稳定到达 3600 Hz */
    for (int64_t t = 120; t <= 1200; t += 10) {
        if (t % 200 == 0) {
            assert(speed_ping(&ctrl, t));
        }
        speed_step(&ctrl, t, &out);
    }
    assert(out.state == SPEED_RUNNING);
    assert(out.step_hz == 3600u);
    assert(out.signed_hz == 3600);
    assert(out.dir == 1);
}

static void test_clamp_and_reversal_zero_cross(void)
{
    speed_cfg_t cfg;
    speed_default_cfg(&cfg);
    speed_ctrl_t ctrl;
    assert(speed_init(&ctrl, &cfg, 0));

    /* 超上限请求 50000 Hz 必须被钳位到 cfg.max_hz (12000 Hz) */
    assert(speed_set_target(&ctrl, 50000, 20000, 50000, 0));
    assert(ctrl.target_hz == 12000);

    speed_out_t out;
    for (int64_t t = 0; t <= 800; t += 10) {
        if (t % 200 == 0) {
            assert(speed_ping(&ctrl, t));
        }
        speed_step(&ctrl, t, &out);
    }
    assert(out.step_hz == 12000u);
    assert(out.dir == 1);

    /* 运行中直接反向下发 -2000 Hz：必须先减速到 0 再进入 DIR_WAIT，绝不带速直接切向 */
    assert(speed_set_target(&ctrl, -2000, 4000, 12000, 810));
    bool saw_dir_wait = false;
    int8_t prev_dir = out.dir;
    uint32_t prev_hz = out.step_hz;
    /* 12000 Hz 以 8000 Hz/s 减速到 0 需 1500 ms，外加 10 ms DIR_WAIT 与 500 ms 反向加速到 -2000 Hz */
    for (int64_t t = 820; t <= 3200; t += 10) {
        if (t % 200 == 0) {
            assert(speed_ping(&ctrl, t));
        }
        speed_step(&ctrl, t, &out);
        if (out.dir == -1 && prev_dir == 1) {
            /* 方向翻转瞬间必须已经停脉冲（0 Hz） */
            assert(out.step_hz == 0u);
            assert(out.state == SPEED_DIR_WAIT);
            saw_dir_wait = true;
        }
        if (out.state == SPEED_DIR_WAIT) {
            assert(out.step_hz == 0u);
        }
        prev_dir = out.dir;
        prev_hz = out.step_hz;
    }
    (void)prev_hz;
    assert(saw_dir_wait);
    assert(out.state == SPEED_RUNNING);
    assert(out.dir == -1);
    assert(out.step_hz == 2000u);
    assert(out.signed_hz == -2000);
}

static void test_watchdog_and_estop_latch(void)
{
    speed_cfg_t cfg;
    speed_default_cfg(&cfg);
    speed_ctrl_t ctrl;
    assert(speed_init(&ctrl, &cfg, 0));

    speed_out_t out;
    assert(speed_set_target(&ctrl, 1800, 4000, 12000, 100));
    for (int64_t t = 100; t <= 500; t += 10) {
        speed_step(&ctrl, t, &out);
    }
    assert(out.state == SPEED_RUNNING);
    assert(out.step_hz > 0u);

    /* 超过 watchdog_ms (500 ms) 无新心跳 -> 610 ms 必须立即归零并锁存 WDG */
    speed_step(&ctrl, 610, &out);
    assert(out.state == SPEED_LATCHED);
    assert(out.fault == SPEED_FAULT_WATCHDOG);
    assert(out.step_hz == 0u);

    /* 锁存期间必须拒绝 SET 与 PING */
    assert(!speed_set_target(&ctrl, 1000, 4000, 12000, 620));
    assert(!speed_ping(&ctrl, 620));

    /* 显式 CLEAR 后回到 IDLE，且不会自动恢复旧速度 */
    assert(speed_clear(&ctrl, 630));
    speed_step(&ctrl, 640, &out);
    assert(out.state == SPEED_IDLE);
    assert(out.fault == SPEED_FAULT_NONE);
    assert(out.step_hz == 0u);

    /* 再次启动后触发急停 STOP -> 立即归零并锁存 STOP */
    assert(speed_set_target(&ctrl, 1800, 4000, 12000, 700));
    for (int64_t t = 700; t <= 900; t += 10) {
        speed_step(&ctrl, t, &out);
    }
    assert(out.step_hz > 0u);

    speed_estop(&ctrl);
    speed_step(&ctrl, 910, &out);
    assert(out.state == SPEED_LATCHED);
    assert(out.fault == SPEED_FAULT_STOP);
    assert(out.step_hz == 0u);
    assert(!speed_set_target(&ctrl, 500, 4000, 12000, 920));
}

int main(void)
{
    test_init_and_ramp();
    test_clamp_and_reversal_zero_cross();
    test_watchdog_and_estop_latch();
    puts("test_speed_core: ALL PASSED");
    return 0;
}
