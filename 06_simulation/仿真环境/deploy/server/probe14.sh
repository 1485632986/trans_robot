#!/usr/bin/env bash
sleep 30
echo ===SNAPSHOT_VISIBLE===
wget -qO /tmp/snap.jpg "http://127.0.0.1:8000/api/v1/snapshot?cam=visible" && file /tmp/snap.jpg || echo SNAPSHOT_FAIL
echo ===SNAPSHOT_THERMAL===
wget -qO /tmp/therm.png "http://127.0.0.1:8000/api/v1/snapshot?cam=thermal" && file /tmp/therm.png || echo THERMAL_FAIL
echo ===MEDIA_SESSION===
docker logs dc-media --since 90s 2>&1 | grep -E "publishing" | tail -2
echo ===CREATE_TASK===
TASK=$(wget -qO- --header="Content-Type: application/json" --post-data='{"route":"full"}' http://127.0.0.1:8000/api/v1/tasks)
echo "$TASK"
echo ===WAIT_50S===
sleep 50
TID=$(echo "$TASK" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo ===TASK_DETAIL===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID"
echo
echo ===MQTT_STATUS===
docker exec dc-gateway python3 /tmp/mqtt_probe.py
echo ===INSPECTION_SNAPSHOTS===
docker exec dc-sim-core ls /ros_ws/snapshots/ | grep -E "^P[0-9]" | head -5
