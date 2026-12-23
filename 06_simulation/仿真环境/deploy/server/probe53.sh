#!/usr/bin/env bash
echo ===DISPATCH_HOME_THROUGH_CRATE===
T=$(wget -qO- --header="Content-Type: application/json" --post-data='{"waypoints":[{"x":0,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks)
TID=$(echo "$T" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo "task=$TID"
sleep 10
echo ===HELD_CHECK===
docker logs dc-sim-core --since 30s 2>&1 | grep "held:" | tail -1
docker exec dc-gateway python3 /tmp/mqtt_probe.py 2>/dev/null | tail -1 || (docker cp /tmp/mqtt_probe.py dc-gateway:/tmp/ 2>/dev/null && docker exec dc-gateway python3 /tmp/mqtt_probe.py | tail -1)
echo ===REMOVE_CRATE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -d -m block_qa' >/dev/null 2>&1; echo removed
sleep 12
echo ===RESUMED===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID"; echo
