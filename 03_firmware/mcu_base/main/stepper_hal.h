#pragma once

/*
 * 步进底盘硬件抽象层（HAL）接口（纯 C11，零 ESP-IDF 强耦合）。
 *
 * 约定：
 * 1. 未接通真实 GPIO/RMT/MCPWM 与真实编码器反馈之前，必须使用 stepper_hal_stub，
 *    且 read_feedback 恒返回 feedback_valid = false，严禁将已发脉冲数当作实测轮速；
 * 2. 硬件引脚冻结后（C0 关闭），只需新增 stepper_hal_esp32s3.c 实现相同 ops 表，
 *    即可无改动复用 motion_core 与 chassis_runtime 全部安全联锁逻辑。
 */

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool estop_active;
    bool alarm_left;
    bool alarm_right;
} stepper_safety_state_t;

typedef struct {
    bool valid;
    double left_rpm;
    double right_rpm;
} stepper_feedback_t;

typedef struct {
    void (*set_enable)(void *ctx, bool enable);
    void (*set_left)(void *ctx, uint32_t step_hz, int8_t dir);
    void (*set_right)(void *ctx, uint32_t step_hz, int8_t dir);
    void (*read_safety)(void *ctx, stepper_safety_state_t *out);
    void (*read_feedback)(void *ctx, stepper_feedback_t *out);
} stepper_hal_ops_t;

typedef struct {
    const stepper_hal_ops_t *ops;
    void *ctx;
} stepper_hal_t;

/* 无电机台架占位 HAL：不驱动任何 GPIO，且反馈恒 invalid */
stepper_hal_t stepper_hal_stub_create(void);
