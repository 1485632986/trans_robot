#pragma once

/*
 * ESP32-S3 差速步进运动控制核心（纯 C11 硬件无关模块，借鉴 FastAccelStepper / FluidNC 分层思想）。
 *
 * 职责：
 * 1. 差速逆解与 RPM <-> 步进脉冲频率（Hz）换算（参数化轮径、轮距、1.8°步距角与微步细分）；
 * 2. 固定周期梯形加减速斜坡规划（限加速度、平滑减速、换向必先过零再切 DIR，防 57 步进电机丢步）；
 * 3. 安全硬联锁：急停（estop）、左右驱动器报警（alm_left/alm_right）、心跳超时或未使能时，
 *    零延迟切断脉冲频率与使能信号并锁存故障码，需显式复位且目标归零后才允许重新使能。
 *
 * 注：本模块不含任何 ESP-IDF GPIO/MCPWM 硬件引脚硬编码，不改变 0.1.1-bench 无电机台架固件行为。
 */

#include <stdbool.h>
#include <stdint.h>

#define MOTION_HARD_MAX_STEP_HZ 20000u

typedef enum {
    MOTION_FAULT_NONE = 0,
    MOTION_FAULT_ESTOP = 1,
    MOTION_FAULT_ALARM_LEFT = 2,
    MOTION_FAULT_ALARM_RIGHT = 3,
    MOTION_FAULT_HEARTBEAT_TIMEOUT = 4
} motion_fault_t;

typedef struct {
    double wheel_radius_m;      /* 车轮半径（m），如 bench 0.065 / R02 0.0625 */
    double wheel_separation_m;  /* 左右轮距（m），如 bench 0.350 / R02 0.409 */
    uint32_t steps_per_rev;     /* 电机单圈步数（1.8°满步 200，或一体化驱动器拨码如 7200） */
    uint32_t microsteps;        /* 细分倍率（若 steps_per_rev 已含拨码细分则设 1） */
    double gear_ratio;          /* 电机到车轮减速比（如 bench 1.0，R02 60T/20T = 3.0） */
    double max_rpm;             /* 单轮允许最大轮端转速（RPM） */
    uint32_t max_step_hz;       /* 单路脉冲频率上限（Hz，0 表示仅受 MOTION_HARD_MAX_STEP_HZ 约束） */
    double max_accel_rpm_s;     /* 允许最大加速斜率（RPM/s） */
    double max_decel_rpm_s;     /* 允许最大减速斜率（RPM/s） */
    double deadband_rpm;        /* 零速死区（低于此值视为 0 RPM） */
    bool left_dir_invert;       /* 左轮方向极性取反（适配左右镜像装车） */
    bool right_dir_invert;      /* 右轮方向极性取反（适配左右镜像装车） */
} motion_config_t;

typedef struct {
    bool enable_requested;      /* 上层会话允许驱动使能 */
    bool estop_active;          /* 物理/软件急停触发（true = 急停有效） */
    bool alarm_left;            /* 左驱动器 ALM 报警 */
    bool alarm_right;           /* 右驱动器 ALM 报警 */
    bool heartbeat_timeout;     /* 通信心跳/指令看门狗超时 */
    double target_linear_mps;   /* 期望线速度（m/s） */
    double target_angular_rps;  /* 期望角速度（rad/s） */
} motion_input_t;

typedef struct {
    bool driver_enable;         /* 最终下发到驱动器 EN 的安全使能状态 */
    double left_rpm;            /* 当前斜坡规划后的左轮转速（带符号） */
    double right_rpm;           /* 当前斜坡规划后的右轮转速（带符号） */
    uint32_t left_step_hz;      /* 左驱动器 PUL 目标脉冲频率（Hz） */
    uint32_t right_step_hz;     /* 右驱动器 PUL 目标脉冲频率（Hz） */
    int8_t left_dir;            /* 左轮方向：+1 正转，-1 反转，0 静止 */
    int8_t right_dir;           /* 右轮方向：+1 正转，-1 反转，0 静止 */
    motion_fault_t fault;       /* 当前锁存故障码 */
    bool fault_latched;         /* 是否处于安全故障锁存态 */
} motion_output_t;

typedef struct {
    motion_config_t cfg;
    double cur_left_rpm;
    double cur_right_rpm;
    motion_fault_t fault;
    bool fault_latched;
} motion_ctrl_t;

void motion_default_config(motion_config_t *cfg);
void motion_r02_candidate_config(motion_config_t *cfg);
bool motion_init(motion_ctrl_t *ctrl, const motion_config_t *cfg);
void motion_twist_to_rpm(const motion_config_t *cfg,
                         double linear_mps,
                         double angular_rps,
                         double *left_rpm,
                         double *right_rpm);
uint32_t motion_rpm_to_step_hz(const motion_config_t *cfg, double abs_rpm);
void motion_step(motion_ctrl_t *ctrl,
                 const motion_input_t *in,
                 double dt_s,
                 motion_output_t *out);
bool motion_clear_fault(motion_ctrl_t *ctrl, const motion_input_t *in);
