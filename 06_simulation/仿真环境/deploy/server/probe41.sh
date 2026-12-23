#!/usr/bin/env bash
sleep 35
echo ===CREATE_LOOP_RECTANGLE===
TASK=$(wget -qO- --header="Content-Type: application/json" --post-data='{"waypoints":[{"x":4,"y":0.8},{"x":-4,"y":0.8},{"x":-4,"y":-0.8},{"x":4,"y":-0.8}],"loop":true}' http://127.0.0.1:8000/api/v1/tasks)
echo "$TASK"
TID=$(echo "$TASK" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo ===POSE_TRACE_50S===
docker cp /tmp/jog_probe.py dc-gateway:/tmp/jog_probe.py
docker exec -d dc-gateway python3 /tmp/jog_probe.py
sleep 52
docker exec dc-gateway cat /tmp/jog.log | head -3
echo ===CANCEL===
wget -qO- --method=DELETE "http://127.0.0.1:8000/api/v1/tasks/$TID" >/dev/null 2>&1; echo cancelled
sleep 3
echo ===TASK_AFTER_CANCEL===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID"; echo " (404 expected)"
