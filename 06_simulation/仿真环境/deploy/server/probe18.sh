#!/usr/bin/env bash
echo ===CREATE_TASK===
TASK=$(wget -qO- --header="Content-Type: application/json" --post-data='{"points":["P01","P02"]}' http://127.0.0.1:8000/api/v1/tasks)
echo "$TASK"
sleep 8
TID=$(echo "$TASK" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo ===CANCEL_$TID===
wget -qO- --method=DELETE "http://127.0.0.1:8000/api/v1/tasks/$TID" >/dev/null 2>&1; echo "delete sent"
sleep 2
echo ===TASK_AFTER_CANCEL===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID" ; echo
echo ===METER_INTRUSION_CAPTURE===
docker cp /tmp/mqtt_probe2b.py dc-gateway:/tmp/mqtt_probe2b.py
docker exec dc-gateway python3 /tmp/mqtt_probe2b.py > /tmp/exec_out.log 2>&1 &
sleep 2
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"meter","point":"P07","duration":10}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo meter_sent
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"intrusion","point":"P03","duration":5}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo intrusion_sent
sleep 30
echo ===EVENTS===
docker exec dc-gateway cat /tmp/events.log 2>&1 | grep -E "^total|--EVENTS--|event" | head -8
