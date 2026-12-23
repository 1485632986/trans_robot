#!/usr/bin/env bash
echo ===JOG_FORWARD===
wget -qO- --header="Content-Type: application/json" --post-data='{"action":"jog","jog":{"linear":0.2,"angular":0.0,"duration":3}}' http://127.0.0.1:8000/api/v1/robot/cmd; echo
sleep 6
docker exec dc-gateway python3 /tmp/mqtt_probe.py | tail -1
echo ===PTZ===
wget -qO- --header="Content-Type: application/json" --post-data='{"action":"ptz","ptz":{"yaw":0.3,"pitch":-0.2}}' http://127.0.0.1:8000/api/v1/robot/cmd; echo
echo ===COMM_LOSS_TEST===
docker cp /tmp/mqtt_probe3.py dc-gateway:/tmp/mqtt_probe3.py
docker exec -d dc-gateway python3 /tmp/mqtt_probe3.py
sleep 2
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"comm_loss","point":null,"params":{},"duration":8}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo "comm_loss injected"
sleep 18
docker exec dc-gateway cat /tmp/status_gap.log
