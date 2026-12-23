#!/usr/bin/env bash
sleep 40
echo ===CLEANUP===
for t in 41a90a94 8618b01b; do wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$t >/dev/null 2>&1; done; echo done
echo ===A_NAMED_REGRESSION===
T=$(wget -qO- --header="Content-Type: application/json" --post-data='{"points":["P01","P02"]}' http://127.0.0.1:8000/api/v1/tasks)
TID=$(echo "$T" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo "task=$TID"
sleep 75
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID"; echo
echo ===B_SPAWN_OBSTACLE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -m block_test -f /ros_ws/sim/models/crate_box/model.sdf -x 0.9 -y 0 -z 0.5' >/dev/null 2>&1
sleep 2
echo ===C_FREE_TRAJ_INTO_OBSTACLE===
T2=$(wget -qO- --header="Content-Type: application/json" --post-data='{"waypoints":[{"x":2,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks)
TID2=$(echo "$T2" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
echo "task=$TID2"
sleep 14
echo ===HOLD_EVIDENCE===
docker logs dc-sim-core --since 40s 2>&1 | grep "held:" | tail -1
echo ===D_REMOVE_OBSTACLE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -d -m block_test' >/dev/null 2>&1
sleep 14
echo ===RESUMED===
wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$TID2"; echo
