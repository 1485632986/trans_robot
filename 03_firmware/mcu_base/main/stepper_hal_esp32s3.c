#include "stepper_hal_esp32s3.h"

#include "driver/gpio.h"
#include "driver/gptimer.h"

#include <stdbool.h>
#include <stdint.h>

#define HAL_TIMER_RES_HZ 1000000u
#define HAL_MIN_HALF_US 25u /* 绝对硬上限 20,000 Hz */

typedef struct {
    int pu_gpio;
    int dr_gpio;
    gptimer_handle_t timer;
    volatile uint32_t pu_level;
    bool running;
    uint32_t applied_hz;
} axis_hw_t;

typedef struct {
    stepper_esp32s3_pins_t pins;
    axis_hw_t left;
    axis_hw_t right;
    bool initialized;
} esp32s3_hal_ctx_t;

static esp32s3_hal_ctx_t s_ctx;

static bool IRAM_ATTR on_axis_alarm(gptimer_handle_t timer,
                                    const gptimer_alarm_event_data_t *edata,
                                    void *user_ctx)
{
    (void)timer;
    (void)edata;
    axis_hw_t *axis = (axis_hw_t *)user_ctx;
    axis->pu_level ^= 1u;
    gpio_set_level((gpio_num_t)axis->pu_gpio, (int)axis->pu_level);
    return false;
}

static void init_output_pin(int gpio_num)
{
    if (gpio_num < 0) {
        return;
    }
    ESP_ERROR_CHECK(gpio_set_level((gpio_num_t)gpio_num, 0));
    const gpio_config_t cfg = {
        .pin_bit_mask = (1ULL << gpio_num),
        .mode = GPIO_MODE_OUTPUT,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&cfg));
}

static void init_input_pin(int gpio_num)
{
    if (gpio_num < 0) {
        return;
    }
    const gpio_config_t cfg = {
        .pin_bit_mask = (1ULL << gpio_num),
        .mode = GPIO_MODE_INPUT,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&cfg));
}

static void init_axis(axis_hw_t *axis, int pu_gpio, int dr_gpio)
{
    axis->pu_gpio = pu_gpio;
    axis->dr_gpio = dr_gpio;
    axis->pu_level = 0u;
    axis->running = false;
    axis->applied_hz = 0u;
    init_output_pin(pu_gpio);
    init_output_pin(dr_gpio);

    gptimer_config_t tcfg = {
        .clk_src = GPTIMER_CLK_SRC_DEFAULT,
        .direction = GPTIMER_COUNT_UP,
        .resolution_hz = HAL_TIMER_RES_HZ,
    };
    ESP_ERROR_CHECK(gptimer_new_timer(&tcfg, &axis->timer));
    gptimer_event_callbacks_t cbs = {
        .on_alarm = on_axis_alarm,
    };
    ESP_ERROR_CHECK(gptimer_register_event_callbacks(axis->timer, &cbs, axis));
    ESP_ERROR_CHECK(gptimer_enable(axis->timer));
}

static void apply_axis(axis_hw_t *axis, uint32_t step_hz, int8_t dir)
{
    if (step_hz == 0u || dir == 0) {
        if (axis->running) {
            ESP_ERROR_CHECK(gptimer_stop(axis->timer));
            axis->running = false;
        }
        axis->pu_level = 0u;
        axis->applied_hz = 0u;
        if (axis->pu_gpio >= 0) {
            ESP_ERROR_CHECK(gpio_set_level((gpio_num_t)axis->pu_gpio, 0));
        }
        return;
    }

    if (axis->dr_gpio >= 0) {
        ESP_ERROR_CHECK(gpio_set_level((gpio_num_t)axis->dr_gpio, (dir > 0) ? 0 : 1));
    }

    if (step_hz != axis->applied_hz || !axis->running) {
        uint64_t half_us = (uint64_t)(HAL_TIMER_RES_HZ / (2u * step_hz));
        if (half_us < HAL_MIN_HALF_US) {
            half_us = HAL_MIN_HALF_US;
        }
        gptimer_alarm_config_t acfg = {
            .alarm_count = half_us,
            .reload_count = 0,
            .flags.auto_reload_on_alarm = true,
        };
        if (axis->running) {
            ESP_ERROR_CHECK(gptimer_stop(axis->timer));
            axis->running = false;
        }
        ESP_ERROR_CHECK(gptimer_set_raw_count(axis->timer, 0));
        ESP_ERROR_CHECK(gptimer_set_alarm_action(axis->timer, &acfg));
        ESP_ERROR_CHECK(gptimer_start(axis->timer));
        axis->running = true;
        axis->applied_hz = step_hz;
    }
}

static void hal_set_enable(void *ctx, bool enable)
{
    esp32s3_hal_ctx_t *c = (esp32s3_hal_ctx_t *)ctx;
    if (!enable) {
        apply_axis(&c->left, 0u, 0);
        apply_axis(&c->right, 0u, 0);
    }
    if (c->pins.en_gpio >= 0) {
        ESP_ERROR_CHECK(gpio_set_level((gpio_num_t)c->pins.en_gpio, enable ? 1 : 0));
    }
}

static void hal_set_left(void *ctx, uint32_t step_hz, int8_t dir)
{
    esp32s3_hal_ctx_t *c = (esp32s3_hal_ctx_t *)ctx;
    apply_axis(&c->left, step_hz, dir);
}

static void hal_set_right(void *ctx, uint32_t step_hz, int8_t dir)
{
    esp32s3_hal_ctx_t *c = (esp32s3_hal_ctx_t *)ctx;
    apply_axis(&c->right, step_hz, dir);
}

static void hal_read_safety(void *ctx, stepper_safety_state_t *out)
{
    esp32s3_hal_ctx_t *c = (esp32s3_hal_ctx_t *)ctx;
    if (out == NULL) {
        return;
    }
    /* 常闭急停触点：拍下断开被上拉为高电平 -> estop_active = true */
    out->estop_active = (c->pins.estop_fb_gpio >= 0)
                            ? (gpio_get_level((gpio_num_t)c->pins.estop_fb_gpio) != 0)
                            : false;
    out->alarm_left = (c->pins.alm_left_gpio >= 0)
                          ? (gpio_get_level((gpio_num_t)c->pins.alm_left_gpio) == 0)
                          : false;
    out->alarm_right = (c->pins.alm_right_gpio >= 0)
                           ? (gpio_get_level((gpio_num_t)c->pins.alm_right_gpio) == 0)
                           : false;
}

static void hal_read_feedback(void *ctx, stepper_feedback_t *out)
{
    (void)ctx;
    if (out == NULL) {
        return;
    }
    /* M6 接入实测 3.3V 霍尔/光电测速前严禁伪造轮速 */
    out->valid = false;
    out->left_rpm = 0.0;
    out->right_rpm = 0.0;
}

stepper_hal_t stepper_hal_esp32s3_create(const stepper_esp32s3_pins_t *pins)
{
    static const stepper_hal_ops_t ops = {
        .set_enable = hal_set_enable,
        .set_left = hal_set_left,
        .set_right = hal_set_right,
        .read_safety = hal_read_safety,
        .read_feedback = hal_read_feedback,
    };
    if (!s_ctx.initialized && pins != NULL) {
        s_ctx.pins = *pins;
        init_output_pin(pins->en_gpio);
        init_input_pin(pins->estop_fb_gpio);
        init_input_pin(pins->alm_left_gpio);
        init_input_pin(pins->alm_right_gpio);
        init_axis(&s_ctx.left, pins->left_pu_gpio, pins->left_dr_gpio);
        init_axis(&s_ctx.right, pins->right_pu_gpio, pins->right_dr_gpio);
        s_ctx.initialized = true;
    }
    stepper_hal_t hal = { .ops = &ops, .ctx = &s_ctx };
    return hal;
}
