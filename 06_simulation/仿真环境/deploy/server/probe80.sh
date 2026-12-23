#!/usr/bin/env bash
echo ===HEALTH===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
echo ===TASKS===
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
echo ===MODEL_STATES_BEFORE===
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /gazebo/model_states --once' | head -60
echo ===RESCUE_CLEAR===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"clear_obstacles"}' http://127.0.0.1:8000/api/v1/debug; echo
echo ===RESCUE_TP===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"teleport","x":0,"y":0,"yaw":0}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 4
echo ===MODEL_STATES_AFTER===
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /gazebo/model_states --once' | head -60
echo ===ZPROBE_SPAWN===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":4.5,"y":3.0,"name":"zprobe1"}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 5
echo ===ZPROBE_POSE===
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /gazebo/model_states --once' | grep -A6 -B1 zprobe1 | head -20
echo ===ZPROBE_INFO===
docker exec dc-sim-core bash -lc 'gz model -i -m zprobe1 2>&1 | head -20'
echo ===ZPROBE_REMOVE===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"remove_obstacle","name":"zprobe1"}' http://127.0.0.1:8000/api/v1/debug; echo
