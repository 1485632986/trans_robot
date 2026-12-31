#pragma once

/*
 * ESP32-S3 单轴 57 闭环步进电机可调速脉冲控制核心（纯 C11 硬件无关）。
 *
 * 特性：
 * 1. 梯形加减速斜坡（支持运行中在线调速、加减速度限幅、硬频率上限 20,000 Hz）；
 * 2. 换向过零与 DIR 提前建立缓冲（避免带载/提速切向时丢步或驱动器保护）；
 * 3. 三重安全锁存：500 ms 通信看门狗超时锁停、软件急停 STOP/! 锁停、显式 CLEAR 归零恢复。
 */

#include <stdbool.h>
#include <stdint.h>

#define SPEED_HARD_MAX_HZ 20000u
#define SPEED_HARD_MAX_ACCEL_HZ_S 30000u
#define SPEED_HARD_MAX_DECEL_HZ_S 50000u

typedef enum {
    SPEED_IDLE = 0,
    SPEED_DIR_WAIT = 1,
    SPEED_RUNNING = 2,
    SPEED_LATCHED = 3
} speed_state_t;

typedef enum {
    SPEED_FAULT_NONE = 0,
    SPEED_FAULT_STOP = 1,
    SPEED_FAULT_WATCHDOG = 2
} speed_fault_t;

typedef struct {
    uint32_t max_hz;            /* 运行允许最大频率（Hz），默认 12000，不超过 SPEED_HARD_MAX_HZ */
    uint32_t min_hz;            /* 最小输出脉冲频率（Hz），默认 10 */
    uint32_t default_accel_hz_s;/* 默认加速斜率（Hz/s），默认 4000 */
    uint32_t default_decel_hz_s;/* 默认减速斜率（Hz/s），默认 8000 */
    uint32_t watchdog_ms;       /* 上位机心跳看门狗超时（ms），默认 500 */
    uint32_t dir_setup_ms;      /* 方向信号切换后脉冲前建立等待（ms），默认 10 */
} speed_cfg_t;

typedef struct {
    uint32_t step_hz;           /* 下发给硬件定时器的无符号脉冲频率（0 表示停脉冲） */
    int8_t dir;                 /* 方向：+1 正向，-1 反向，0 保持/静止 */
    int32_t signed_hz;          /* 带符号当前频率（便于状态回传） */
    speed_state_t state;
    speed_fault_t fault;
} speed_out_t;

typedef struct {
    speed_cfg_t cfg;
    speed_state_t state;
    speed_fault_t fault;
    double cur_hz;              /* 带符号当前斜坡频率 */
    int32_t target_hz;          /* 带符号目标频率 */
    uint32_t active_accel_hz_s;
    uint32_t active_decel_hz_s;
    uint32_t active_max_hz;
    int8_t last_dir;            /* 上一次实际输出到硬件的 DIR（+1 / -1 / 0） */
    int8_t pending_dir;         /* DIR_WAIT 期间等待建立的方向 */
    int64_t last_step_ms;
    int64_t last_cmd_ms;
    int64_t dir_wait_start_ms;
    bool step_initialized;
} speed_ctrl_t;

void speed_default_cfg(speed_cfg_t *cfg);
bool speed_init(speed_ctrl_t *ctrl, const speed_cfg_t *cfg, int64_t now_ms);
bool speed_set_target(speed_ctrl_t *ctrl,
                      int32_t signed_hz,
                      uint32_t accel_hz_s,
                      uint32_t max_hz,
                      int64_t now_ms);
bool speed_ping(speed_ctrl_t *ctrl, int64_t now_ms);
void speed_estop(speed_ctrl_t *ctrl);
bool speed_clear(speed_ctrl_t *ctrl, int64_t now_ms);
void speed_step(speed_ctrl_t *ctrl, int64_t now_ms, speed_out_t *out);
const char *speed_state_name(speed_state_t state);
const char *speed_fault_name(speed_fault_t fault);
