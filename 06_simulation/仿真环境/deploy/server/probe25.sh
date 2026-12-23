#!/usr/bin/env bash
sleep 30
echo ===POSE_AFTER_RESPAWN===
docker exec dc-gateway python3 /tmp/mqtt_probe.py | tail -1
echo ===CREATE_2PT_TASK===
TASK=$(wget -qO- --header="Content-Type: application/json" --post-data='{"points":["P01","P02"]}' http://127.0.0.1:8000/api/v1/tasks)
echo "$TASK"
sleep 70
TID=$(echo "$TASK" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo ===TASK_DETAIL===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID"
echo
echo ===COAST_CHECK_STATIC_10S===
docker exec -d dc-gateway python3 /tmp/jog_probe.py
sleep 12
docker exec dc-gateway cat /tmp/jog.log | head -1
