#!/usr/bin/env bash
# probe89: user-journey E2E regression with the new spawn guard.
CARPOSE() {
  docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once >/tmp/ms.yaml 2>/dev/null'
  docker exec dc-sim-core python3 /tmp/robot_pose.py 2>/dev/null
}
MS=""
for i in $(seq 1 60); do
  MS=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once 2>/dev/null | grep -m1 "inspection_robot"')
  ND=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 4 ros2 node list 2>/dev/null' 2>/dev/null | grep -c sim_debug)
  [ -n "$MS" ] && [ "$ND" -ge 1 ] && break
  sleep 5
done
[ -n "$MS" ] || { echo NOT_READY; exit 1; }
echo READY; sleep 6
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do
  wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1
done
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 120 ros2 topic echo /sim/event --field data' > /tmp/ev4.log 2>&1 &
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"set_params","linear_speed":0.3}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 1
TID=$(wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":4,"y":0.5},{"x":-4,"y":0.5}]}' http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4)
echo "E2E task: $TID"
sleep 4
CARPOSE
echo "-- J1: pillar right on path (2.0,0.5) while driving -> expect REJECT:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":2.0,"y":0.5,"name":"j1"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
echo "-- J2: pillar further (2.9,0.5) -> expect ALLOW, then hold as car approaches:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":2.9,"y":0.5,"name":"j2"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 12
echo "-- car pose (expect held ~2.4):"
CARPOSE
echo "-- hold/front_min:"
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /sim/status --once' 2>/dev/null | grep -oE '"front_min":[0-9.]+|"hold":"[a-z_]+"'
echo "-- J2 pose (expect 2.9,0.5,1.0 intact):"
docker exec dc-sim-core bash -lc 'gz model -i -m j2 2>/dev/null | sed -n "4,8p"'
echo "-- J3: one-click rescue while task held:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 3
echo "-- car pose (expect resumed toward -4):"
CARPOSE
echo "-- waiting for task completion..."
for i in $(seq 1 24); do
  sleep 5
  S=$(wget -qO- http://127.0.0.1:8000/api/v1/tasks 2>/dev/null)
  echo "$S" | grep -q "\"task_id\":\"$TID\"" || { echo "TASK_RECORD_GONE after $((i*5))s"; break; }
  echo "$S" | grep -q '"status":"done"' && { echo "TASK_DONE after $((i*5))s"; echo "$S"; break; }
done
echo "-- final rescue cleanup:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"estop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"reset_params"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 6
CARPOSE
echo "-- world leftovers:"
docker exec dc-sim-core bash -lc 'gz model -l 2>/dev/null | grep -E "^j[0-9]|^t[0-9]|^o[0-9]|^dbg|^zprobe" || echo WORLD_CLEAN'
echo "-- E2E events:"
grep -E '拒绝|已放置|一键救援|安全外推' /tmp/ev4.log | head -8
echo "-- controller key log:"
docker logs dc-sim-core --since 4m 2>&1 | grep -E 'held|task (started|completed|cancelled)|ESTOP' | tail -10
echo "-- CPU:"
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}}' dc-sim-core
echo "-- final tasks:"
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
echo DONE
