#include "stepper_hal.h"

#include <stddef.h>

static void stub_set_enable(void *ctx, bool enable)
{
    (void)ctx;
    (void)enable;
}

static void stub_set_axis(void *ctx, uint32_t step_hz, int8_t dir)
{
    (void)ctx;
    (void)step_hz;
    (void)dir;
}

static void stub_read_safety(void *ctx, stepper_safety_state_t *out)
{
    (void)ctx;
    if (out == NULL) {
        return;
    }
    out->estop_active = false;
    out->alarm_left = false;
    out->alarm_right = false;
}

static void stub_read_feedback(void *ctx, stepper_feedback_t *out)
{
    (void)ctx;
    if (out == NULL) {
        return;
    }
    /* 无真实编码器前严禁伪造轮速 */
    out->valid = false;
    out->left_rpm = 0.0;
    out->right_rpm = 0.0;
}

static const stepper_hal_ops_t k_stub_ops = {
    .set_enable = stub_set_enable,
    .set_left = stub_set_axis,
    .set_right = stub_set_axis,
    .read_safety = stub_read_safety,
    .read_feedback = stub_read_feedback,
};

stepper_hal_t stepper_hal_stub_create(void)
{
    stepper_hal_t hal = {
        .ops = &k_stub_ops,
        .ctx = NULL,
    };
    return hal;
}
