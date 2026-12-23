#!/usr/bin/env bash
CARPOSE() {
  docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once >/tmp/ms.yaml 2>/dev/null'
  docker exec dc-sim-core python3 -c 'import yaml;d=yaml.safe_load(open("/tmp/ms.yaml"));i=d["name"].index("inspection_robot");p=d["pose"][i]["position"];print("ROBOT_POSE x=%.3f y=%.3f"%(p["x"],p["y"]))'
}
echo ===PRECHECK===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
CARPOSE
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do
  wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1
done
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 90 ros2 topic echo /sim/event --field data' > /tmp/ev2.log 2>&1 &
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"set_params","linear_speed":0.8}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 1
echo ===START_DRIVE===
TID=$(wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":4,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4)
echo "drive task: $TID"
echo "-- T1 absolute close spawn at (1.2,0) ~1s after start (expect REJECT):"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":1.2,"y":0,"name":"t1abs"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 1
echo "-- T2 moving ahead 0.5m (expect PUSH OUT event):"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","ahead":0.5,"name":"t2ahead"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 8
echo "-- car pose (expect held short of t2ahead pillar):"
CARPOSE
echo "-- t2ahead pose:"
docker exec dc-sim-core bash -lc 'gz model -i -m t2ahead 2>/dev/null | sed -n "1,9p"'
echo "-- t1abs must be absent:"
docker exec dc-sim-core bash -lc 'gz model -i -m t1abs 2>/dev/null | grep -qE "name.*t1abs" && echo T1ABS_PRESENT || echo T1ABS_ABSENT'
echo "-- stop-obstacle status (front_min/hold):"
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /sim/status --once' > /tmp/st.json 2>/dev/null
grep -o '"front_min":[0-9.]*' /tmp/st.json | head -1
grep -o '"hold":"[a-z_]*"' /tmp/st.json | head -1
echo ===RESCUE_CYCLE===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"estop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 6
echo "-- car pose after rescue (expect origin):"
CARPOSE
echo "-- obstacles after rescue:"
docker exec dc-sim-core bash -lc 'for n in t1abs t2ahead; do if gz model -i -m $n 2>/dev/null | grep -qE "name.*$n"; then echo "$n STILL PRESENT"; fi; done; echo OBSTACLE_CHECK_DONE'
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"reset_params"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
[ -n "$TID" ] && wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$TID >/dev/null 2>&1
echo ===GUARD_EVENTS===
grep -E '拒绝|安全外推|已放置|一键救援' /tmp/ev2.log | head -8
echo ===TASKS_FINAL===
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
echo ===CPU===
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}}' dc-sim-core
echo ===DONE===
