idf_component_register(SRCS "main.c" "speed_core.c" INCLUDE_DIRS "." PRIV_REQUIRES esp_driver_gpio esp_driver_uart esp_driver_gptimer esp_timer esp_system esp_hw_support)
