#!/usr/bin/env bash
echo ===NODE_ERRORS===
docker logs dc-sim-core --since 40m 2>&1 | grep -E "process has died|Traceback|Error|error" | tail -10
echo ===CONTROLLER_RECENT===
docker logs dc-sim-core --since 40m 2>&1 | grep "waypoint_controller" | tail -8
echo ===ODOM===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic echo /odom --once --field pose.pose.position 2>&1 | head -4"
echo ===SCAN_ALIVE===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic hz /scan 2>&1 | tail -1"
echo ===ROBOT_STATE_MSG===
docker exec dc-gateway python3 /tmp/mqtt_probe.py 2>/dev/null | tail -1 || echo probe_missing
