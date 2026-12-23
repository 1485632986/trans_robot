#!/usr/bin/env bash
echo ===ODOM_FIRST===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic echo /odom --once 2>/dev/null | grep -A3 position" | head -5
echo ===CAMERA_HZ===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic hz /cam_visible/image_raw 2>&1 | tail -2"
echo ===MQTT_FRESH===
docker exec dc-gateway python3 /tmp/mqtt_probe.py
echo ===SNAPSHOT===
wget -qO /tmp/snap.jpg "http://127.0.0.1:8000/api/v1/snapshot?cam=visible" && file /tmp/snap.jpg && ls -la /tmp/snap.jpg || echo SNAPSHOT_FAIL
echo ===MEDIA_LOG===
docker logs dc-media --tail 6 2>&1
echo ===CREATE_TASK===
TASK=$(wget -qO- --header="Content-Type: application/json" --post-data='{"route":"full"}' http://127.0.0.1:8000/api/v1/tasks)
echo "$TASK"
echo ===WAIT_20S_MOVING===
sleep 20
TID=$(echo "$TASK" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo "task_id=$TID"
echo ===TASK_DETAIL===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID"
echo
echo ===MQTT_AFTER_TASK===
docker exec dc-gateway python3 /tmp/mqtt_probe.py
