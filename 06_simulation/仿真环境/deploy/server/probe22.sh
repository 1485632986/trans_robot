#!/usr/bin/env bash
echo ===FULL_STACK_RESTART===
cd /opt/inspection-sim/deploy && docker compose -p inspection-sim restart
sleep 60
echo ===PS===
docker ps | grep dc- | head -4
echo ===SNAPSHOT===
wget -qO /tmp/snap3.jpg "http://127.0.0.1:8000/api/v1/snapshot?cam=visible" && file /tmp/snap3.jpg || echo SNAP_FAIL
echo ===WS===
docker cp /tmp/ws_test.py dc-gateway:/tmp/ws_test.py 2>/dev/null
docker exec dc-gateway python3 /tmp/ws_test.py
echo ===JOG_BACKWARD_TEST===
docker cp /tmp/jog_probe.py dc-gateway:/tmp/jog_probe.py
docker exec -d dc-gateway python3 /tmp/jog_probe.py
sleep 2
wget -qO- --header="Content-Type: application/json" --post-data='{"action":"jog","jog":{"linear":-0.3,"angular":0.0,"duration":4}}' http://127.0.0.1:8000/api/v1/robot/cmd >/dev/null; echo "jog sent (backward, away from racks)"
sleep 8
docker exec dc-gateway cat /tmp/jog.log
