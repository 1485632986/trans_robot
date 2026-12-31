idf_component_register(SRCS "app_main.c" "bench_protocol.c" "motion_core.c" "stepper_hal_stub.c" "stepper_hal_esp32s3.c" "chassis_runtime.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES esp_driver_gpio esp_driver_gptimer esp_driver_uart esp_timer esp_system esp_app_format json)
