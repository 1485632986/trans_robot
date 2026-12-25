#pragma once

/*
 * ESP32-S3 底盘运行时调度器：整合 motion_core 梯形斜坡/硬联锁与 stepper_hal 硬件抽象。
 *
 * 默认模式为 CHASSIS_MODE_BENCH_DISABLED（保持与 0.1.1-bench 一致的安全禁能语义）：
 * 即使上层下发速度指令，也始终强制输出 driver_enable = false 且脉冲频率 = 0 Hz。
 */

#include "motion_core.h"
#include "stepper_hal.h"

#include <stdbool.h>
#include <stdint.h>

typedef enum {
    CHASSIS_MODE_BENCH_DISABLED = 0,
    CHASSIS_MODE_ACTIVE_CONTROL = 1
} chassis_mode_t;

typedef struct {
    chassis_mode_t mode;
    int64_t heartbeat_timeout_us;
    int64_t last_heartbeat_us;
    bool session_active;
    bool software_estop;
    double target_linear_mps;
    double target_angular_rps;
    motion_ctrl_t ctrl;
    stepper_hal_t hal;
    motion_output_t last_out;
    stepper_feedback_t last_feedback;
} chassis_runtime_t;

bool chassis_runtime_init(chassis_runtime_t *rt,
                          chassis_mode_t mode,
                          const motion_config_t *cfg,
                          stepper_hal_t hal,
                          int64_t heartbeat_timeout_us,
                          int64_t now_us);
void chassis_runtime_set_session(chassis_runtime_t *rt, bool active, int64_t now_us);
void chassis_runtime_heartbeat(chassis_runtime_t *rt, int64_t now_us);
void chassis_runtime_set_cmd(chassis_runtime_t *rt, double linear_mps, double angular_rps);
void chassis_runtime_set_software_estop(chassis_runtime_t *rt, bool estop_active);
void chassis_runtime_tick(chassis_runtime_t *rt, double dt_s, int64_t now_us);
bool chassis_runtime_clear_fault(chassis_runtime_t *rt);
