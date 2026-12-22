#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"

static const char *TAG = "mcu_base";

void app_main(void)
{
    /* No GPIO or motor outputs are configured by this scaffold. */
    ESP_LOGI(TAG, "Inspection robot firmware scaffold: motion not implemented");
    for (;;) {
        ESP_LOGI(TAG, "Scaffold alive; serial protocol and watchdog pending");
        vTaskDelay(pdMS_TO_TICKS(5000));
    }
}
