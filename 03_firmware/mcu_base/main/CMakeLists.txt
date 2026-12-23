idf_component_register(SRCS "app_main.c" "bench_protocol.c"
                       INCLUDE_DIRS "."
                       PRIV_REQUIRES esp_driver_uart esp_timer esp_system esp_app_format json)
