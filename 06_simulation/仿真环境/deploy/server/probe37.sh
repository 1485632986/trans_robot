#!/usr/bin/env bash
echo ===GAZEBO_SYSTEM_MODELS===
docker exec dc-sim-core ls /usr/share/gazebo-11/models 2>/dev/null | head -40
echo ===SIM_MODELS===
docker exec dc-sim-core ls /ros_ws/sim/models
echo ===USER_MODELS===
docker exec dc-sim-core ls /root/.gazebo/models 2>/dev/null || echo no_user_models
echo ===MODEL_PATH===
docker exec dc-sim-core bash -c 'echo $GAZEBO_MODEL_PATH'
