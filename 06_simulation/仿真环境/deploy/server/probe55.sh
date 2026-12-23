#!/usr/bin/env bash
echo ===NODE_ALIVE===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 node list 2>/dev/null | grep waypoint"
echo ===CONTROLLER_LOG_LAST===
docker logs dc-sim-core --since 15m 2>&1 | grep "waypoint_controller" | tail -12
echo ===POSE_NOW===
docker exec dc-gateway python3 /tmp/mqtt_probe.py | tail -1
echo ===SCAN_MIN_NOW===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic echo /scan --once --field range_max 2>/dev/null | head -1'
