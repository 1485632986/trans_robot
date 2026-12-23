#!/usr/bin/env bash
docker cp /tmp/mqtt_probe2b.py dc-gateway:/tmp/mqtt_probe2b.py
docker exec -d dc-gateway python3 /tmp/mqtt_probe2b.py
sleep 2
echo ===INJECT_THERMAL_P05===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"thermal","point":"P05","params":{"temp":88},"duration":20}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo sent
echo ===INJECT_SMOKE_P06===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"smoke","point":"P06","duration":15}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo sent
sleep 28
echo ===EVENTS_CAPTURED===
docker exec dc-gateway cat /tmp/events.log
