#!/usr/bin/env bash
echo ===WAIT_TASK_DONE===
sleep 170
echo ===TASK_DETAIL===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/df2815f5"
echo
echo ===RECPLOY_MQTT_PROBE===
docker cp /tmp/mqtt_probe2.py dc-gateway:/tmp/mqtt_probe2.py
echo ===INJECT_THERMAL===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"thermal","point":"P05","params":{"temp":88},"duration":20}' http://127.0.0.1:8000/api/v1/sim/inject; echo
echo ===INJECT_SMOKE===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"smoke","point":"P06","duration":15}' http://127.0.0.1:8000/api/v1/sim/inject; echo
echo ===INJECT_METER===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"meter","point":"P07","duration":10}' http://127.0.0.1:8000/api/v1/sim/inject; echo
echo ===INJECT_INTRUSION===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"intrusion","point":"P03","duration":5}' http://127.0.0.1:8000/api/v1/sim/inject; echo
echo ===MQTT_ENV_EVENTS===
docker exec dc-gateway python3 /tmp/mqtt_probe2.py
