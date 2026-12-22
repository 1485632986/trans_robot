SHELL := /bin/sh
.DEFAULT_GOAL := help
PYTHON ?= python3
DOCKER ?= docker
IDF_PY ?= idf.py
PORT ?=
SIM_COMPOSE := $(DOCKER) compose -f 07_deploy/docker-compose.sim.yml
ROBOT_COMPOSE := $(DOCKER) compose -f 07_deploy/docker-compose.robot.yml

.PHONY: help check sim-up sim-down sim-logs robot-up robot-down build-ros build-fw flash-fw clean

help:
	@printf '%s\n' 'diy-inspection-robot' '  check        Validate repository before staging' '  sim-up       Build and start headless amd64 simulation' '  sim-down     Stop simulation' '  sim-logs     Follow simulation logs' '  robot-up     Build and start arm64 robot description' '  robot-down   Stop robot stack' '  build-ros    Build ROS packages in the loaded ROS environment' '  build-fw     Build ESP32-S3 firmware in the loaded ESP-IDF environment' '  flash-fw     Flash firmware; requires PORT=/dev/ttyACM0' '  clean        Remove only local ROS / firmware build outputs'

check:
	$(PYTHON) 08_verification/check_repository.py

sim-up:
	$(SIM_COMPOSE) up -d --build

sim-down:
	$(SIM_COMPOSE) down

sim-logs:
	$(SIM_COMPOSE) logs -f --tail=100

robot-up:
	$(ROBOT_COMPOSE) up -d --build

robot-down:
	$(ROBOT_COMPOSE) down

build-ros:
	cd 04_robot_ws && colcon build --symlink-install

build-fw:
	cd 03_firmware/mcu_base && $(IDF_PY) -DIDF_TARGET=esp32s3 build

flash-fw:
	@test -n "$(PORT)" || { printf '%s\n' 'Set PORT explicitly, for example PORT=/dev/ttyACM0'; exit 2; }
	cd 03_firmware/mcu_base && $(IDF_PY) -DIDF_TARGET=esp32s3 -p "$(PORT)" flash

clean:
	$(PYTHON) 08_verification/clean_build.py
