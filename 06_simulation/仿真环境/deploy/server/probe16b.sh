#!/usr/bin/env bash
echo ===GATEWAY_TMP===
docker exec dc-gateway ls /tmp/ | head -5
echo ===BG_RUN===
docker exec dc-gateway python3 /tmp/mqtt_probe2b.py > /tmp/exec_out.log 2>&1 &
sleep 2
echo ===INJECT_THERMAL_P05===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"thermal","point":"P05","params":{"temp":88},"duration":20}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo sent
echo ===INJECT_SMOKE_P06===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"smoke","point":"P06","duration":15}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo sent
sleep 30
echo ===EXEC_OUT===
cat /tmp/exec_out.log
echo ===EVENTS===
docker exec dc-gateway cat /tmp/events.log 2>&1 | head -30
