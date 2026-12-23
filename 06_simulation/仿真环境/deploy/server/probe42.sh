#!/usr/bin/env bash
TASK=$(wget -qO- --header="Content-Type: application/json" --post-data='{"waypoints":[{"x":1,"y":0.8},{"x":-1,"y":0.8}],"loop":true}' http://127.0.0.1:8000/api/v1/tasks)
echo "$TASK"
TID=$(echo "$TASK" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
sleep 40
echo ===CONTROLLER_LOG===
docker logs dc-sim-core 2>&1 | grep -E "$TID|task loop" | tail -5
echo ===CANCEL===
wget -qO- --method=DELETE "http://127.0.0.1:8000/api/v1/tasks/$TID" >/dev/null 2>&1; echo cancelled
