#!/usr/bin/env bash
docker restart dc-gateway
sleep 6
docker cp /tmp/jog_probe.py dc-gateway:/tmp/jog_probe.py
docker exec -d dc-gateway python3 /tmp/jog_probe.py
sleep 2
wget -qO- --header="Content-Type: application/json" --post-data='{"action":"jog","jog":{"linear":-0.3,"angular":0.0,"duration":4}}' http://127.0.0.1:8000/api/v1/robot/cmd >/dev/null; echo "jog sent duration=4"
sleep 18
echo ===DISPLACEMENT===
docker exec dc-gateway cat /tmp/jog.log | head -1
echo ===CONTROLLER_LOG===
docker logs dc-sim-core 2>&1 | grep "jog:" | tail -2
