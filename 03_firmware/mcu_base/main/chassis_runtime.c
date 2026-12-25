#include "chassis_runtime.h"

#include <stddef.h>

static void apply_hal_output(const chassis_runtime_t *rt, const motion_output_t *out)
{
    if (rt->hal.ops == NULL) {
        return;
    }
    if (rt->hal.ops->set_enable != NULL) {
        rt->hal.ops->set_enable(rt->hal.ctx, out->driver_enable);
    }
    if (rt->hal.ops->set_left != NULL) {
        rt->hal.ops->set_left(rt->hal.ctx, out->left_step_hz, out->left_dir);
    }
    if (rt->hal.ops->set_right != NULL) {
        rt->hal.ops->set_right(rt->hal.ctx, out->right_step_hz, out->right_dir);
    }
}

bool chassis_runtime_init(chassis_runtime_t *rt,
                          chassis_mode_t mode,
                          const motion_config_t *cfg,
                          stepper_hal_t hal,
                          int64_t heartbeat_timeout_us,
                          int64_t now_us)
{
    if (rt == NULL || cfg == NULL || hal.ops == NULL || heartbeat_timeout_us <= 0) {
        return false;
    }
    *rt = (chassis_runtime_t){0};
    if (!motion_init(&rt->ctrl, cfg)) {
        return false;
    }
    rt->mode = mode;
    rt->hal = hal;
    rt->heartbeat_timeout_us = heartbeat_timeout_us;
    rt->last_heartbeat_us = now_us;
    rt->session_active = false;
    rt->software_estop = false;
    rt->target_linear_mps = 0.0;
    rt->target_angular_rps = 0.0;
    rt->last_feedback.valid = false;
    apply_hal_output(rt, &rt->last_out);
    return true;
}

void chassis_runtime_set_session(chassis_runtime_t *rt, bool active, int64_t now_us)
{
    if (rt == NULL) {
        return;
    }
    rt->session_active = active;
    rt->last_heartbeat_us = now_us;
    if (!active) {
        rt->target_linear_mps = 0.0;
        rt->target_angular_rps = 0.0;
    }
}

void chassis_runtime_heartbeat(chassis_runtime_t *rt, int64_t now_us)
{
    if (rt == NULL) {
        return;
    }
    rt->last_heartbeat_us = now_us;
}

void chassis_runtime_set_cmd(chassis_runtime_t *rt, double linear_mps, double angular_rps)
{
    if (rt == NULL) {
        return;
    }
    rt->target_linear_mps = linear_mps;
    rt->target_angular_rps = angular_rps;
}

void chassis_runtime_set_software_estop(chassis_runtime_t *rt, bool estop_active)
{
    if (rt == NULL) {
        return;
    }
    rt->software_estop = estop_active;
    if (estop_active) {
        rt->target_linear_mps = 0.0;
        rt->target_angular_rps = 0.0;
    }
}

static bool is_heartbeat_timed_out(const chassis_runtime_t *rt, int64_t now_us)
{
    if (!rt->session_active) {
        return false;
    }
    return (now_us - rt->last_heartbeat_us) >= rt->heartbeat_timeout_us;
}

void chassis_runtime_tick(chassis_runtime_t *rt, double dt_s, int64_t now_us)
{
    if (rt == NULL) {
        return;
    }

    stepper_safety_state_t safety = {0};
    if (rt->hal.ops != NULL && rt->hal.ops->read_safety != NULL) {
        rt->hal.ops->read_safety(rt->hal.ctx, &safety);
    }

    stepper_feedback_t fb = { .valid = false, .left_rpm = 0.0, .right_rpm = 0.0 };
    if (rt->hal.ops != NULL && rt->hal.ops->read_feedback != NULL) {
        rt->hal.ops->read_feedback(rt->hal.ctx, &fb);
    }
    rt->last_feedback = fb;

    bool allow_enable = (rt->mode == CHASSIS_MODE_ACTIVE_CONTROL) && rt->session_active;
    motion_input_t in = {
        .enable_requested = allow_enable,
        .estop_active = rt->software_estop || safety.estop_active,
        .alarm_left = safety.alarm_left,
        .alarm_right = safety.alarm_right,
        .heartbeat_timeout = is_heartbeat_timed_out(rt, now_us),
        .target_linear_mps = allow_enable ? rt->target_linear_mps : 0.0,
        .target_angular_rps = allow_enable ? rt->target_angular_rps : 0.0,
    };

    motion_step(&rt->ctrl, &in, dt_s, &rt->last_out);
    if (rt->last_out.fault_latched) {
        rt->target_linear_mps = 0.0;
        rt->target_angular_rps = 0.0;
    }
    apply_hal_output(rt, &rt->last_out);
}

bool chassis_runtime_clear_fault(chassis_runtime_t *rt)
{
    if (rt == NULL) {
        return false;
    }
    stepper_safety_state_t safety = {0};
    if (rt->hal.ops != NULL && rt->hal.ops->read_safety != NULL) {
        rt->hal.ops->read_safety(rt->hal.ctx, &safety);
    }
    motion_input_t in = {
        .enable_requested = false,
        .estop_active = rt->software_estop || safety.estop_active,
        .alarm_left = safety.alarm_left,
        .alarm_right = safety.alarm_right,
        .heartbeat_timeout = false,
        .target_linear_mps = rt->target_linear_mps,
        .target_angular_rps = rt->target_angular_rps,
    };
    return motion_clear_fault(&rt->ctrl, &in);
}
