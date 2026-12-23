#!/usr/bin/env bash
echo ===ODOM_FIRST===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 10 ros2 topic echo /odom --once 2>/dev/null | grep -A3 'position'" | head -6
echo ===CAMERA_HZ===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic hz /cam_visible/image_raw 2>&1 | tail -2"
echo ===MQTT_STATUS_FRESH===
docker exec dc-gateway python3 /tmp/mqtt_probe.py
echo ===SNAPSHOT===
wget -qO /tmp/snap.jpg http://127.0.0.1:8000/api/v1/snapshot?cam=visible && ls -la /tmp/snap.jpg && file /tmp/snap.jpg || echo SNAPSHOT_FAIL
echo ===MEDIA_STREAMS===
wget -qO- -T 4 http://127.0.0.1:8889/ 2>/dev/null | head -5 || true
