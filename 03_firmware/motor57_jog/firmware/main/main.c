#include "jog.h"
#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include <stdio.h>
#include <string.h>

#define PU GPIO_NUM_4
#define DR GPIO_NUM_5
#define PORT UART_NUM_0
static QueueHandle_t events;
static void outputs(const jog_t *j) {
    if (!j->pu) ESP_ERROR_CHECK(gpio_set_level(PU,0));
    ESP_ERROR_CHECK(gpio_set_level(DR,j->dr));
    if (j->pu) ESP_ERROR_CHECK(gpio_set_level(PU,1));
}
static void say(const char *s) {
    uart_write_bytes(PORT,s,strlen(s));
}
static bool failure(void) {
    uart_event_t e;
    bool bad=false;
    while (xQueueReceive(events,&e,0)==pdTRUE) {
        if (e.type!=UART_DATA) bad=true;
    }
    return bad;
}
static void execute(jog_t *job) {
    char buf[64];
    outputs(job);
    say("RUNNING\n");
    outcome_t result;
    do {
        vTaskDelay(1);
        int n=uart_read_bytes(PORT,buf,sizeof buf,0);
        bool stop=failure() || n<0 || n>2;
        for (int i=0;i<n;i++) if (buf[i]!='k') stop=true;
        result=tick(job,esp_timer_get_time(),n>0,stop);
        outputs(job);
    } while (result==ACTIVE);
    snprintf(buf,sizeof buf,"%s %d\n",result==COMPLETE?"DONE":"STOPPED",job->sent);
    say(buf);
}
void app_main(void) {
    static jog_t job;
    ESP_ERROR_CHECK(gpio_set_level(PU,0));
    ESP_ERROR_CHECK(gpio_set_level(DR,0));
    const gpio_config_t pins={.pin_bit_mask=(1ULL<<PU)|(1ULL<<DR),
        .mode=GPIO_MODE_OUTPUT,.pull_down_en=GPIO_PULLDOWN_ENABLE,
        .pull_up_en=GPIO_PULLUP_DISABLE,.intr_type=GPIO_INTR_DISABLE};
    ESP_ERROR_CHECK(gpio_config(&pins));
    outputs(&job);
    const uart_config_t cfg={.baud_rate=115200,.data_bits=UART_DATA_8_BITS,
        .parity=UART_PARITY_DISABLE,.stop_bits=UART_STOP_BITS_1,
        .flow_ctrl=UART_HW_FLOWCTRL_DISABLE,.source_clk=UART_SCLK_DEFAULT};
    ESP_ERROR_CHECK(uart_driver_install(PORT,1024,512,16,&events,0));
    ESP_ERROR_CHECK(uart_param_config(PORT,&cfg));
    char line[40],prefix[24]={0},out[64];
    int len=0;
    bool discard=false;
    int64_t until=0;
    for (;;) {
        char c;
        int n=uart_read_bytes(PORT,&c,1,pdMS_TO_TICKS(50));
        int64_t now=esp_timer_get_time();
        if (failure() || n<0) {
            uart_flush_input(PORT); len=0; discard=false; until=0;
            continue;
        }
        if (n==0) continue;
        if (c!='\n') {
            if (c<32 || c>126 || len>=(int)sizeof(line)-1) discard=true;
            else if (!discard) line[len++]=c;
            continue;
        }
        line[len]=0;
        if (!discard && !strcmp(line,"READY?")) {
            snprintf(prefix,sizeof prefix,"J57 %08lx ",(unsigned long)esp_random());
            snprintf(out,sizeof out,"%sIDLE\n",prefix);
            say(out);
            until=now+1500000;
        } else if (!discard && now<until && !strncmp(line,prefix,strlen(prefix))
                   && arm(&job,line+strlen(prefix),now)) {
            until=0;
            execute(&job);
            uart_flush_input(PORT);
        } else until=0;
        len=0;
        discard=false;
    }
}
