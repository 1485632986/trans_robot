#include "speed_core.h"

#include "driver/gpio.h"
#include "driver/gptimer.h"
#include "driver/uart.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PIN_PU GPIO_NUM_4
#define PIN_DR GPIO_NUM_5
#define UART_PORT UART_NUM_0
#define TIMER_RES_HZ 1000000u

static gptimer_handle_t s_timer = NULL;
static volatile uint32_t s_pu_level = 0u;
static bool s_timer_running = false;
static uint32_t s_applied_hz = 0u;

static bool IRAM_ATTR on_pulse_alarm(gptimer_handle_t timer,
                                     const gptimer_alarm_event_data_t *edata,
                                     void *user_ctx)
{
    (void)timer;
    (void)edata;
    (void)user_ctx;
    s_pu_level ^= 1u;
    gpio_set_level(PIN_PU, (int)s_pu_level);
    return false;
}

static void uart_say(const char *s)
{
    uart_write_bytes(UART_PORT, s, strlen(s));
}

static void apply_hardware(const speed_out_t *out)
{
    if (out->step_hz == 0u) {
        if (s_timer_running) {
            ESP_ERROR_CHECK(gptimer_stop(s_timer));
            s_timer_running = false;
        }
        s_pu_level = 0u;
        s_applied_hz = 0u;
        ESP_ERROR_CHECK(gpio_set_level(PIN_PU, 0));
        if (out->dir != 0) {
            ESP_ERROR_CHECK(gpio_set_level(PIN_DR, (out->dir > 0) ? 0 : 1));
        }
        return;
    }

    ESP_ERROR_CHECK(gpio_set_level(PIN_DR, (out->dir > 0) ? 0 : 1));

    if (out->step_hz != s_applied_hz || !s_timer_running) {
        uint64_t half_us = (uint64_t)(TIMER_RES_HZ / (2u * out->step_hz));
        if (half_us < 25u) {
            half_us = 25u; /* 绝对硬上限 20,000 Hz */
        }
        gptimer_alarm_config_t alarm_cfg = {
            .alarm_count = half_us,
            .reload_count = 0,
            .flags.auto_reload_on_alarm = true,
        };
        if (s_timer_running) {
            ESP_ERROR_CHECK(gptimer_stop(s_timer));
            s_timer_running = false;
        }
        ESP_ERROR_CHECK(gptimer_set_raw_count(s_timer, 0));
        ESP_ERROR_CHECK(gptimer_set_alarm_action(s_timer, &alarm_cfg));
        ESP_ERROR_CHECK(gptimer_start(s_timer));
        s_timer_running = true;
        s_applied_hz = out->step_hz;
    }
}

static void reply_status(const char *prefix, const speed_ctrl_t *ctrl, const speed_out_t *out)
{
    char buf[128];
    snprintf(buf, sizeof(buf),
             "%s STATE=%s FAULT=%s HZ=%ld TGT=%ld MAX=%lu\n",
             prefix,
             speed_state_name(out->state),
             speed_fault_name(out->fault),
             (long)out->signed_hz,
             (long)ctrl->target_hz,
             (unsigned long)ctrl->cfg.max_hz);
    uart_say(buf);
}

void app_main(void)
{
    ESP_ERROR_CHECK(gpio_set_level(PIN_PU, 0));
    ESP_ERROR_CHECK(gpio_set_level(PIN_DR, 0));
    const gpio_config_t pins = {
        .pin_bit_mask = (1ULL << PIN_PU) | (1ULL << PIN_DR),
        .mode = GPIO_MODE_OUTPUT,
        .pull_down_en = GPIO_PULLDOWN_ENABLE,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    ESP_ERROR_CHECK(gpio_config(&pins));

    gptimer_config_t timer_cfg = {
        .clk_src = GPTIMER_CLK_SRC_DEFAULT,
        .direction = GPTIMER_COUNT_UP,
        .resolution_hz = TIMER_RES_HZ,
    };
    ESP_ERROR_CHECK(gptimer_new_timer(&timer_cfg, &s_timer));
    gptimer_event_callbacks_t cbs = {
        .on_alarm = on_pulse_alarm,
    };
    ESP_ERROR_CHECK(gptimer_register_event_callbacks(s_timer, &cbs, NULL));
    ESP_ERROR_CHECK(gptimer_enable(s_timer));

    const uart_config_t ucfg = {
        .baud_rate = 115200,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(UART_PORT, 1024, 512, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(UART_PORT, &ucfg));

    speed_cfg_t cfg;
    speed_default_cfg(&cfg);
    speed_ctrl_t ctrl;
    int64_t now_ms = esp_timer_get_time() / 1000;
    speed_init(&ctrl, &cfg, now_ms);

    speed_out_t out = {0};
    char line[96];
    int len = 0;

    for (;;) {
        uint8_t rx[32];
        int n = uart_read_bytes(UART_PORT, rx, sizeof(rx), pdMS_TO_TICKS(10));
        now_ms = esp_timer_get_time() / 1000;

        for (int i = 0; i < n; i++) {
            char c = (char)rx[i];
            if (c == '!') {
                speed_estop(&ctrl);
                speed_step(&ctrl, now_ms, &out);
                apply_hardware(&out);
                uart_say("STOPPED\n");
                len = 0;
                continue;
            }
            if (c == '\r') {
                continue;
            }
            if (c != '\n') {
                if (len < (int)sizeof(line) - 1) {
                    line[len++] = c;
                }
                continue;
            }
            line[len] = '\0';
            len = 0;
            if (line[0] == '\0') {
                continue;
            }

            if (strcmp(line, "READY?") == 0) {
                speed_step(&ctrl, now_ms, &out);
                reply_status("S57 1.0-speed", &ctrl, &out);
            } else if (strcmp(line, "STOP") == 0) {
                speed_estop(&ctrl);
                speed_step(&ctrl, now_ms, &out);
                apply_hardware(&out);
                uart_say("STOPPED\n");
            } else if (strcmp(line, "CLEAR") == 0) {
                speed_clear(&ctrl, now_ms);
                speed_step(&ctrl, now_ms, &out);
                apply_hardware(&out);
                uart_say("CLEARED\n");
            } else if (strcmp(line, "PING") == 0) {
                bool ok = speed_ping(&ctrl, now_ms);
                speed_step(&ctrl, now_ms, &out);
                reply_status(ok ? "OK" : "ERR", &ctrl, &out);
            } else if (strncmp(line, "SET ", 4) == 0) {
                long signed_hz = 0;
                unsigned long accel = 0;
                unsigned long max_hz = 0;
                int parsed = sscanf(line + 4, "%ld %lu %lu", &signed_hz, &accel, &max_hz);
                if (parsed >= 1) {
                    bool ok = speed_set_target(&ctrl,
                                               (int32_t)signed_hz,
                                               (parsed >= 2) ? (uint32_t)accel : 0u,
                                               (parsed >= 3) ? (uint32_t)max_hz : 0u,
                                               now_ms);
                    speed_step(&ctrl, now_ms, &out);
                    apply_hardware(&out);
                    reply_status(ok ? "OK" : "ERR", &ctrl, &out);
                } else {
                    uart_say("ERR BAD_ARG\n");
                }
            } else {
                uart_say("ERR UNKNOWN\n");
            }
        }

        speed_step(&ctrl, now_ms, &out);
        apply_hardware(&out);
    }
}
