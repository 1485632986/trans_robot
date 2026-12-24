#include "motion_core.h"

#include <math.h>
#include <stddef.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static double clamp_abs(double v, double limit)
{
    if (!isfinite(v)) {
        return 0.0;
    }
    if (v > limit) {
        return limit;
    }
    if (v < -limit) {
        return -limit;
    }
    return v;
}

static double ramp_rpm_axis(double cur,
                            double target,
                            double max_accel_rpm_s,
                            double max_decel_rpm_s,
                            double dt_s,
                            double deadband_rpm)
{
    if (dt_s <= 0.0 || !isfinite(dt_s)) {
        return cur;
    }
    /* 换向必须先平滑减速至 0，防止步进电机未停稳直接切 DIR 导致丢步与过流 */
    bool reversing = (cur > deadband_rpm && target < -deadband_rpm) ||
                     (cur < -deadband_rpm && target > deadband_rpm);
    double effective_target = reversing ? 0.0 : target;
    double diff = effective_target - cur;
    if (fabs(diff) <= 1e-9) {
        return effective_target;
    }

    bool accelerating = (cur * effective_target >= 0.0) && (fabs(effective_target) > fabs(cur));
    double rate = accelerating ? max_accel_rpm_s : max_decel_rpm_s;
    double step = rate * dt_s;
    double next = (fabs(diff) <= step) ? effective_target : (cur + ((diff > 0.0) ? step : -step));

    if (fabs(next) < deadband_rpm && fabs(effective_target) < deadband_rpm) {
        next = 0.0;
    }
    return next;
}

static int8_t rpm_to_dir(double rpm, double deadband_rpm)
{
    if (rpm > deadband_rpm) {
        return 1;
    }
    if (rpm < -deadband_rpm) {
        return -1;
    }
    return 0;
}

void motion_default_config(motion_config_t *cfg)
{
    if (cfg == NULL) {
        return;
    }
    cfg->wheel_radius_m = 0.065;
    cfg->wheel_separation_m = 0.350;
    cfg->steps_per_rev = 200u;
    cfg->microsteps = 16u;
    cfg->max_rpm = 120.0;
    cfg->max_accel_rpm_s = 60.0;
    cfg->max_decel_rpm_s = 120.0;
    cfg->deadband_rpm = 0.25;
}

bool motion_init(motion_ctrl_t *ctrl, const motion_config_t *cfg)
{
    if (ctrl == NULL || cfg == NULL) {
        return false;
    }
    if (cfg->wheel_radius_m <= 0.0 || cfg->wheel_separation_m <= 0.0 ||
        cfg->steps_per_rev == 0u || cfg->microsteps == 0u ||
        cfg->max_rpm <= 0.0 || cfg->max_accel_rpm_s <= 0.0 || cfg->max_decel_rpm_s <= 0.0) {
        return false;
    }
    ctrl->cfg = *cfg;
    ctrl->cur_left_rpm = 0.0;
    ctrl->cur_right_rpm = 0.0;
    ctrl->fault = MOTION_FAULT_NONE;
    ctrl->fault_latched = false;
    return true;
}

void motion_twist_to_rpm(const motion_config_t *cfg,
                         double linear_mps,
                         double angular_rps,
                         double *left_rpm,
                         double *right_rpm)
{
    if (cfg == NULL || left_rpm == NULL || right_rpm == NULL) {
        return;
    }
    if (!isfinite(linear_mps) || !isfinite(angular_rps) || cfg->wheel_radius_m <= 0.0) {
        *left_rpm = 0.0;
        *right_rpm = 0.0;
        return;
    }
    double v_left = linear_mps - angular_rps * (cfg->wheel_separation_m * 0.5);
    double v_right = linear_mps + angular_rps * (cfg->wheel_separation_m * 0.5);
    double mps_to_rpm = 60.0 / (2.0 * M_PI * cfg->wheel_radius_m);
    *left_rpm = clamp_abs(v_left * mps_to_rpm, cfg->max_rpm);
    *right_rpm = clamp_abs(v_right * mps_to_rpm, cfg->max_rpm);
}

uint32_t motion_rpm_to_step_hz(const motion_config_t *cfg, double abs_rpm)
{
    if (cfg == NULL || !isfinite(abs_rpm) || abs_rpm <= 0.0) {
        return 0u;
    }
    double pulses_per_rev = (double)cfg->steps_per_rev * (double)cfg->microsteps;
    double hz = (abs_rpm / 60.0) * pulses_per_rev;
    if (hz < 0.5) {
        return 0u;
    }
    return (uint32_t)llround(hz);
}

static void zero_output(const motion_ctrl_t *ctrl, motion_output_t *out)
{
    out->driver_enable = false;
    out->left_rpm = 0.0;
    out->right_rpm = 0.0;
    out->left_step_hz = 0u;
    out->right_step_hz = 0u;
    out->left_dir = 0;
    out->right_dir = 0;
    out->fault = ctrl->fault;
    out->fault_latched = ctrl->fault_latched;
}

void motion_step(motion_ctrl_t *ctrl,
                 const motion_input_t *in,
                 double dt_s,
                 motion_output_t *out)
{
    if (ctrl == NULL || in == NULL || out == NULL) {
        return;
    }

    /* 1) 安全硬联锁：急停 / 驱动器报警 / 心跳超时 -> 零延迟切断并锁存故障 */
    if (in->estop_active) {
        ctrl->fault = MOTION_FAULT_ESTOP;
        ctrl->fault_latched = true;
    } else if (in->alarm_left) {
        ctrl->fault = MOTION_FAULT_ALARM_LEFT;
        ctrl->fault_latched = true;
    } else if (in->alarm_right) {
        ctrl->fault = MOTION_FAULT_ALARM_RIGHT;
        ctrl->fault_latched = true;
    } else if (in->heartbeat_timeout) {
        ctrl->fault = MOTION_FAULT_HEARTBEAT_TIMEOUT;
        ctrl->fault_latched = true;
    }

    if (ctrl->fault_latched || !in->enable_requested) {
        ctrl->cur_left_rpm = 0.0;
        ctrl->cur_right_rpm = 0.0;
        zero_output(ctrl, out);
        return;
    }

    /* 2) 差速逆解与梯形斜坡限幅 */
    double tgt_l = 0.0;
    double tgt_r = 0.0;
    motion_twist_to_rpm(&ctrl->cfg, in->target_linear_mps, in->target_angular_rps, &tgt_l, &tgt_r);

    ctrl->cur_left_rpm = ramp_rpm_axis(
        ctrl->cur_left_rpm, tgt_l,
        ctrl->cfg.max_accel_rpm_s, ctrl->cfg.max_decel_rpm_s,
        dt_s, ctrl->cfg.deadband_rpm);
    ctrl->cur_right_rpm = ramp_rpm_axis(
        ctrl->cur_right_rpm, tgt_r,
        ctrl->cfg.max_accel_rpm_s, ctrl->cfg.max_decel_rpm_s,
        dt_s, ctrl->cfg.deadband_rpm);

    out->driver_enable = true;
    out->left_rpm = ctrl->cur_left_rpm;
    out->right_rpm = ctrl->cur_right_rpm;
    out->left_dir = rpm_to_dir(ctrl->cur_left_rpm, ctrl->cfg.deadband_rpm);
    out->right_dir = rpm_to_dir(ctrl->cur_right_rpm, ctrl->cfg.deadband_rpm);
    out->left_step_hz = (out->left_dir == 0) ? 0u : motion_rpm_to_step_hz(&ctrl->cfg, fabs(ctrl->cur_left_rpm));
    out->right_step_hz = (out->right_dir == 0) ? 0u : motion_rpm_to_step_hz(&ctrl->cfg, fabs(ctrl->cur_right_rpm));
    out->fault = ctrl->fault;
    out->fault_latched = ctrl->fault_latched;
}

bool motion_clear_fault(motion_ctrl_t *ctrl, const motion_input_t *in)
{
    if (ctrl == NULL || in == NULL) {
        return false;
    }
    /* 仅当所有硬件异常已解除，且上层期望速度已归零时，才允许清除故障锁存 */
    if (in->estop_active || in->alarm_left || in->alarm_right || in->heartbeat_timeout) {
        return false;
    }
    if (fabs(in->target_linear_mps) > 1e-6 || fabs(in->target_angular_rps) > 1e-6) {
        return false;
    }
    ctrl->cur_left_rpm = 0.0;
    ctrl->cur_right_rpm = 0.0;
    ctrl->fault = MOTION_FAULT_NONE;
    ctrl->fault_latched = false;
    return true;
}
