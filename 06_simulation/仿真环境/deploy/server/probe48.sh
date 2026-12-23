#!/usr/bin/env bash
sleep 40
echo ===CLEANUP_STALE===
for t in 43be09e3 f33dbf7b; do wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$t >/dev/null 2>&1; done; echo done
echo ===REGRESSION_NAMED_TASK===
T=$(wget -qO- --header="Content-Type: application/json" --post-data='{"points":["P01","P02"]}' http://127.0.0.1:8000/api/v1/tasks)
TID=$(echo "$T" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo "task=$TID"
sleep 75
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID"; echo
echo ===SPAWN_OBSTACLE_AHEAD===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -m block_test -f /ros_ws/sim/models/crate_box/model.sdf -x 0.9 -y 0 -z 0.5' >/dev/null 2>&1
sleep 2
echo ===TASK_THROUGH_OBSTACLE===
T2=$(wget -qO- --header="Content-Type: application/json" --post-data='{"waypoints":[{"x":2,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks)
TID2=$(echo "$T2" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo "task=$TID2"
sleep 15
echo ===HOLD_LOG===
docker logs dc-sim-core --since 30s 2>&1 | grep -E "held:|task started" | tail -2
echo ===REMOVE_OBSTACLE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -d -m block_test' >/dev/null 2>&1
sleep 14
echo ===TASK_AFTER_CLEAR===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID2"; echo
