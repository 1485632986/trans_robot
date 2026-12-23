#!/usr/bin/env bash
sleep 35
echo ===RENDER_LOG===
docker logs dc-sim-core 2>&1 | grep -E "X window|RenderEngine|CameraSensor|camera_plugin" | tail -6
echo ===CAMERA_HZ===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic hz /cam_visible/image_raw 2>&1 | tail -2"
echo ===SNAPSHOT===
wget -qO /tmp/snap.jpg "http://127.0.0.1:8000/api/v1/snapshot?cam=visible" && file /tmp/snap.jpg || echo SNAPSHOT_FAIL
echo ===THERMAL_SNAPSHOT===
wget -qO /tmp/therm.png "http://127.0.0.1:8000/api/v1/snapshot?cam=thermal" && file /tmp/therm.png || echo THERMAL_FAIL
echo ===MQTT_FRESH===
docker exec dc-gateway python3 /tmp/mqtt_probe.py
echo ===MEDIA_PUBLISHER===
docker logs dc-media --tail 3 2>&1
echo ===STALE_TASK_CLEANUP===
wget -qO- -X DELETE http://127.0.0.1:8000/api/v1/tasks/589e9e2b 2>/dev/null; echo "cleanup sent"
