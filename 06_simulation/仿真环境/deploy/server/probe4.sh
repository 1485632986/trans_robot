#!/usr/bin/env bash
sleep 30
echo ===SIM_LOG===
docker logs dc-sim-core --tail 30 2>&1
echo ===ODOM_FIRST===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic echo /odom --once 2>/dev/null | head -20"
echo ===MQTT_STATUS===
docker exec dc-gateway python3 /tmp/mqtt_probe.py
