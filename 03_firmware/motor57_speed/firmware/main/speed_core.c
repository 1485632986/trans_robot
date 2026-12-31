#include "speed_core.h"

#include <math.h>
#include <stddef.h>
#include <stdlib.h>

static uint32_t clamp_u32(uint32_t v, uint32_t lo, uint32_t hi)
{
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}

static int32_t clamp_i32(int32_t v, int32_t lo, int32_t hi)
{
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}

static int8_t sign_i32(int32_t v)
{
    if (v > 0) {
        return 1;
    }
    if (v < 0) {
        return -1;
    }
    return 0;
}

static void fill_zero_output(const speed_ctrl_t *ctrl, speed_out_t *out)
{
    out->step_hz = 0u;
    out->dir = ctrl->last_dir;
    out->signed_hz = 0;
    out->state = ctrl->state;
    out->fault = ctrl->fault;
}

void speed_default_cfg(speed_cfg_t *cfg)
{
    if (cfg == NULL) {
        return;
    }
    cfg->max_hz = 12000u;
    cfg->min_hz = 10u;
    cfg->default_accel_hz_s = 4000u;
    cfg->default_decel_hz_s = 8000u;
    cfg->watchdog_ms = 500u;
    cfg->dir_setup_ms = 10u;
}

bool speed_init(speed_ctrl_t *ctrl, const speed_cfg_t *cfg, int64_t now_ms)
{
    if (ctrl == NULL || cfg == NULL) {
        return false;
    }
    if (cfg->min_hz == 0u || cfg->max_hz < cfg->min_hz || cfg->max_hz > SPEED_HARD_MAX_HZ ||
        cfg->default_accel_hz_s == 0u || cfg->default_decel_hz_s == 0u ||
        cfg->watchdog_ms < 50u) {
        return false;
    }
    ctrl->cfg = *cfg;
    ctrl->state = SPEED_IDLE;
    ctrl->fault = SPEED_FAULT_NONE;
    ctrl->cur_hz = 0.0;
    ctrl->target_hz = 0;
    ctrl->active_accel_hz_s = clamp_u32(cfg->default_accel_hz_s, 100u, SPEED_HARD_MAX_ACCEL_HZ_S);
    ctrl->active_decel_hz_s = clamp_u32(cfg->default_decel_hz_s, 100u, SPEED_HARD_MAX_DECEL_HZ_S);
    ctrl->active_max_hz = cfg->max_hz;
    ctrl->last_dir = 0;
    ctrl->pending_dir = 0;
    ctrl->last_step_ms = now_ms;
    ctrl->last_cmd_ms = now_ms;
    ctrl->dir_wait_start_ms = now_ms;
    ctrl->step_initialized = true;
    return true;
}

bool speed_set_target(speed_ctrl_t *ctrl,
                      int32_t signed_hz,
                      uint32_t accel_hz_s,
                      uint32_t max_hz,
                      int64_t now_ms)
{
    if (ctrl == NULL || ctrl->state == SPEED_LATCHED) {
        return false;
    }
    uint32_t eff_max = (max_hz == 0u) ? ctrl->cfg.max_hz : max_hz;
    eff_max = clamp_u32(eff_max, ctrl->cfg.min_hz, ctrl->cfg.max_hz);
    uint32_t eff_accel = (accel_hz_s == 0u) ? ctrl->cfg.default_accel_hz_s : accel_hz_s;
    eff_accel = clamp_u32(eff_accel, 100u, SPEED_HARD_MAX_ACCEL_HZ_S);

    int32_t clamped = clamp_i32(signed_hz, -(int32_t)eff_max, (int32_t)eff_max);
    if (clamped != 0 && (uint32_t)llabs((long long)clamped) < ctrl->cfg.min_hz) {
        clamped = 0;
    }

    ctrl->active_max_hz = eff_max;
    ctrl->active_accel_hz_s = eff_accel;
    ctrl->active_decel_hz_s = clamp_u32(
        (eff_accel * 2u > ctrl->cfg.default_decel_hz_s) ? (eff_accel * 2u) : ctrl->cfg.default_decel_hz_s,
        100u, SPEED_HARD_MAX_DECEL_HZ_S);
    ctrl->target_hz = clamped;
    ctrl->last_cmd_ms = now_ms;
    return true;
}

bool speed_ping(speed_ctrl_t *ctrl, int64_t now_ms)
{
    if (ctrl == NULL || ctrl->state == SPEED_LATCHED) {
        return false;
    }
    ctrl->last_cmd_ms = now_ms;
    return true;
}

void speed_estop(speed_ctrl_t *ctrl)
{
    if (ctrl == NULL) {
        return;
    }
    ctrl->cur_hz = 0.0;
    ctrl->target_hz = 0;
    ctrl->state = SPEED_LATCHED;
    ctrl->fault = SPEED_FAULT_STOP;
}

bool speed_clear(speed_ctrl_t *ctrl, int64_t now_ms)
{
    if (ctrl == NULL) {
        return false;
    }
    ctrl->cur_hz = 0.0;
    ctrl->target_hz = 0;
    ctrl->state = SPEED_IDLE;
    ctrl->fault = SPEED_FAULT_NONE;
    ctrl->last_cmd_ms = now_ms;
    ctrl->last_step_ms = now_ms;
    return true;
}

void speed_step(speed_ctrl_t *ctrl, int64_t now_ms, speed_out_t *out)
{
    if (ctrl == NULL || out == NULL) {
        return;
    }
    if (!ctrl->step_initialized) {
        ctrl->last_step_ms = now_ms;
        ctrl->step_initialized = true;
    }

    int64_t dt_ms = now_ms - ctrl->last_step_ms;
    if (dt_ms < 0) {
        dt_ms = 0;
    }
    ctrl->last_step_ms = now_ms;

    if (ctrl->state == SPEED_LATCHED) {
        ctrl->cur_hz = 0.0;
        ctrl->target_hz = 0;
        fill_zero_output(ctrl, out);
        return;
    }

    bool active = (ctrl->target_hz != 0) || (fabs(ctrl->cur_hz) > 0.0) ||
                  (ctrl->state == SPEED_RUNNING) || (ctrl->state == SPEED_DIR_WAIT);
    if (active && (now_ms - ctrl->last_cmd_ms) > (int64_t)ctrl->cfg.watchdog_ms) {
        ctrl->cur_hz = 0.0;
        ctrl->target_hz = 0;
        ctrl->state = SPEED_LATCHED;
        ctrl->fault = SPEED_FAULT_WATCHDOG;
        fill_zero_output(ctrl, out);
        return;
    }

    if (ctrl->state == SPEED_DIR_WAIT) {
        if (ctrl->target_hz == 0) {
            ctrl->cur_hz = 0.0;
            ctrl->state = SPEED_IDLE;
            fill_zero_output(ctrl, out);
            return;
        }
        int8_t want_dir = sign_i32(ctrl->target_hz);
        if (want_dir != ctrl->pending_dir) {
            ctrl->pending_dir = want_dir;
            ctrl->last_dir = want_dir;
            ctrl->dir_wait_start_ms = now_ms;
            fill_zero_output(ctrl, out);
            return;
        }
        if ((now_ms - ctrl->dir_wait_start_ms) < (int64_t)ctrl->cfg.dir_setup_ms) {
            fill_zero_output(ctrl, out);
            return;
        }
        ctrl->state = SPEED_RUNNING;
    }

    /* 静止起动时若需要切换方向，先进入 DIR_WAIT 留足建立时间 */
    if (fabs(ctrl->cur_hz) <= 1e-6 && ctrl->target_hz != 0) {
        int8_t want_dir = sign_i32(ctrl->target_hz);
        if (want_dir != ctrl->last_dir && ctrl->cfg.dir_setup_ms > 0u) {
            ctrl->pending_dir = want_dir;
            ctrl->last_dir = want_dir;
            ctrl->dir_wait_start_ms = now_ms;
            ctrl->state = SPEED_DIR_WAIT;
            fill_zero_output(ctrl, out);
            return;
        }
        ctrl->last_dir = want_dir;
        ctrl->state = SPEED_RUNNING;
    }

    double dt_s = (double)dt_ms / 1000.0;
    bool reversing = (ctrl->cur_hz > 0.0 && ctrl->target_hz < 0) ||
                     (ctrl->cur_hz < 0.0 && ctrl->target_hz > 0);
    double eff_target = reversing ? 0.0 : (double)ctrl->target_hz;
    double diff = eff_target - ctrl->cur_hz;

    if (dt_s > 0.0 && fabs(diff) > 1e-6) {
        bool accelerating = (ctrl->cur_hz * eff_target >= 0.0) && (fabs(eff_target) > fabs(ctrl->cur_hz));
        double rate = accelerating ? (double)ctrl->active_accel_hz_s : (double)ctrl->active_decel_hz_s;
        double delta = rate * dt_s;
        if (fabs(diff) <= delta) {
            ctrl->cur_hz = eff_target;
        } else {
            ctrl->cur_hz += (diff > 0.0) ? delta : -delta;
        }
    }

    /* 换向减速到零后，进入 DIR_WAIT 等待方向引脚建立 */
    if (reversing && fabs(ctrl->cur_hz) <= 1e-6) {
        int8_t want_dir = sign_i32(ctrl->target_hz);
        ctrl->cur_hz = 0.0;
        ctrl->pending_dir = want_dir;
        ctrl->last_dir = want_dir;
        ctrl->dir_wait_start_ms = now_ms;
        ctrl->state = (ctrl->cfg.dir_setup_ms > 0u) ? SPEED_DIR_WAIT : SPEED_RUNNING;
        fill_zero_output(ctrl, out);
        return;
    }

    double abs_hz = fabs(ctrl->cur_hz);
    if (ctrl->target_hz == 0 && abs_hz < (double)ctrl->cfg.min_hz) {
        ctrl->cur_hz = 0.0;
        ctrl->state = SPEED_IDLE;
        fill_zero_output(ctrl, out);
        return;
    }

    if (abs_hz <= 1e-6) {
        ctrl->state = SPEED_IDLE;
        fill_zero_output(ctrl, out);
        return;
    }

    uint32_t out_hz = (uint32_t)llround(abs_hz);
    if (out_hz < ctrl->cfg.min_hz) {
        out_hz = ctrl->cfg.min_hz;
    }
    if (out_hz > ctrl->active_max_hz) {
        out_hz = ctrl->active_max_hz;
    }
    int8_t dir = (ctrl->cur_hz > 0.0) ? 1 : -1;
    ctrl->last_dir = dir;
    ctrl->state = SPEED_RUNNING;

    out->step_hz = out_hz;
    out->dir = dir;
    out->signed_hz = (dir > 0) ? (int32_t)out_hz : -(int32_t)out_hz;
    out->state = ctrl->state;
    out->fault = ctrl->fault;
}

const char *speed_state_name(speed_state_t state)
{
    switch (state) {
    case SPEED_IDLE:
        return "IDLE";
    case SPEED_DIR_WAIT:
        return "DIR_WAIT";
    case SPEED_RUNNING:
        return "RUN";
    case SPEED_LATCHED:
        return "LATCHED";
    default:
        return "UNKNOWN";
    }
}

const char *speed_fault_name(speed_fault_t fault)
{
    switch (fault) {
    case SPEED_FAULT_NONE:
        return "NONE";
    case SPEED_FAULT_STOP:
        return "STOP";
    case SPEED_FAULT_WATCHDOG:
        return "WDG";
    default:
        return "UNKNOWN";
    }
}
