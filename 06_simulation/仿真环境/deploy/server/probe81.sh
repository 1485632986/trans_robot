#!/usr/bin/env bash
echo ===WAIT_READY===
MS=""
for i in $(seq 1 60); do
  MS=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once 2>/dev/null | grep -m1 "inspection_robot"')
  ND=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 4 ros2 node list 2>/dev/null' 2>/dev/null | grep -c sim_debug)
  echo "wait#$i model_states=$MS nodes_sim_debug=$ND"
  [ -n "$MS" ] && [ "$ND" -ge 1 ] && break
  sleep 5
done
[ -n "$MS" ] || { echo WORLD_NEVER_STARTED; exit 1; }
sleep 5
echo ===CLEAN_ALL_TASK_RECORDS===
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do
  wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1
done
echo ===WORLD_LEFTOVER_CHECK===
docker exec dc-sim-core bash -lc 'gz model -l 2>/dev/null | grep -E "ta1|tb1|tc1|zprobe" || echo NO_LEFTOVER_DEBUG_MODELS'
echo ===TEST_A_IDLE_SPAWN_EXACT===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","ahead":0.8,"name":"ta1"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 4
echo "-- ta1 pose (expect x=0.80, z=1.005):"
docker exec dc-sim-core bash -lc 'gz model -i -m ta1 2>/dev/null | sed -n "1,9p"'
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"remove_obstacle","name":"ta1"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
echo ===TEST_B_MOVING_SPAWN_GUARDS===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"set_params","linear_speed":0.8}' http://127.0.0.1:8000/api/v1/debug >/dev/null
TID=$(wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":4,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4)
echo "drive task: $TID"
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 60 ros2 topic echo /sim/event --field data' > /tmp/ev.log 2>&1 &
sleep 5
echo "-- car pose after 5s drive (expect x>0, moving):"
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /gazebo/model_states --once' | grep -A5 'inspection_robot' | head -6
echo "-- absolute close spawn at (1.6,0) while driving (expect REJECT, tb1 absent):"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":1.6,"y":0,"name":"tb1"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
echo "-- moving ahead spawn 0.8m (expect AUTO PUSH OUT or safe accept):"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","ahead":0.8,"name":"tc1"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 7
echo "-- car pose now:"
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /gazebo/model_states --once' | grep -A5 'inspection_robot' | head -6
echo "-- tc1 pose (must be >=1.6m from car's position at spawn moment):"
docker exec dc-sim-core bash -lc 'gz model -i -m tc1 2>/dev/null | sed -n "1,9p"'
echo "-- tb1 must be absent:"
docker exec dc-sim-core bash -lc 'gz model -i -m tb1 2>/dev/null | grep -qE "name.*tb1" && echo TB1_PRESENT || echo TB1_ABSENT'
echo "-- guard events captured:"
grep -E '拒绝|安全外推|已放置' /tmp/ev.log | head -6
echo ===TEST_D_ESTOP_RESCUE===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"estop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 6
echo "-- car pose after rescue (expect origin):"
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /gazebo/model_states --once' | grep -A5 'inspection_robot' | head -6
echo "-- obstacles after rescue:"
docker exec dc-sim-core bash -lc 'for n in tc1 tb1 ta1; do if gz model -i -m $n 2>/dev/null | grep -qE "name.*$n"; then echo "$n STILL PRESENT"; fi; done; echo OBSTACLE_CHECK_DONE'
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"reset_params"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
[ -n "$TID" ] && wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$TID >/dev/null 2>&1
echo ===EVENT_TAIL===
tail -24 /tmp/ev.log
echo ===CPU===
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}}' dc-sim-core
echo ===TASKS_FINAL===
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
echo ===DONE===
