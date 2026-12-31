#pragma once

#include "stepper_hal.h"

typedef struct {
    int left_pu_gpio;
    int left_dr_gpio;
    int right_pu_gpio;
    int right_dr_gpio;
    int en_gpio;         /* < 0 表示未接 EN */
    int estop_fb_gpio;   /* < 0 表示未接急停辅助触点反馈 */
    int alm_left_gpio;   /* < 0 表示未接独立 3.3V 隔离左报警 */
    int alm_right_gpio;  /* < 0 表示未接独立 3.3V 隔离右报警 */
} stepper_esp32s3_pins_t;

stepper_hal_t stepper_hal_esp32s3_create(const stepper_esp32s3_pins_t *pins);
