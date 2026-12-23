#include "bench_protocol.h"
#include "driver/uart.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

static const uart_port_t port = UART_NUM_0;

bool bench_send(const char *line, size_t len)
{
    size_t space = 0;
    // Saturated telemetry must not block the deadline checks.
    return uart_get_tx_buffer_free_size(port, &space) == ESP_OK &&
           space >= len + 64 && uart_write_bytes(port, line, len) == (int)len;
}

void app_main(void)
{
    static bench_t bench;
    bench_init(&bench);
    const uart_config_t config = {
        .baud_rate = 115200,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    QueueHandle_t events;
    ESP_ERROR_CHECK(uart_driver_install(port, 4096, 4096, 32, &events, 0));
    ESP_ERROR_CHECK(uart_param_config(port, &config));
    ESP_ERROR_CHECK(esp_task_wdt_add(NULL));
    int64_t next_status = 0;
    for (;;) {
        ESP_ERROR_CHECK(esp_task_wdt_reset());
        uart_event_t event;
        while (xQueueReceive(events, &event, 0) == pdTRUE) {
            if (event.type == UART_FIFO_OVF || event.type == UART_BUFFER_FULL ||
                event.type == UART_FRAME_ERR || event.type == UART_PARITY_ERR ||
                event.type == UART_BREAK) {
                bench_link_error(&bench);
                ESP_ERROR_CHECK(uart_flush_input(port));
                xQueueReset(events);
                break;
            }
        }
        uint8_t bytes[128];
        int n = uart_read_bytes(port, bytes, sizeof(bytes), 1);
        if (n < 0) {
            bench_link_error(&bench);
        }
        for (int i = 0; i < n; ++i) {
            bench_feed(&bench, bytes[i], esp_timer_get_time());
        }
        int64_t now = esp_timer_get_time();
        bench_tick(&bench, now);
        if (now >= next_status) {
            bench_status(&bench, now);
            next_status = now + 100000;
        }
    }
}
