#!/usr/bin/env bash
echo ===SIMDEBUG_LOGS===
docker logs dc-sim-core --since 15m 2>&1 | grep -E "teleport|spawn|removed|debug" | tail -12
echo ===SERVICE_TYPE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 service type /gazebo/set_entity_state 2>/dev/null'
echo ===RETRY_TELEPORT===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"teleport","x":1.0,"y":0.0,"yaw":0.0}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 4
docker logs dc-sim-core --since 1m 2>&1 | grep -E "teleport" | tail -4
echo ===STATUS_FULL===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | head -c 700; echo'
echo ===WORLD_POSE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
