#!/usr/bin/env bash
# probe88: light regression - overlap guard + world cleanliness.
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
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 60 ros2 topic echo /sim/event --field data' > /tmp/ev3.log 2>&1 &
echo "-- spawn o1 at (4.0,2.5) expect ALLOW:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":4.0,"y":2.5,"name":"o1"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 4
echo "-- spawn o2 at same spot expect OVERLAP REJECT:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":4.0,"y":2.5,"name":"o2"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 3
echo "-- o1 present / o2 absent:"
docker exec dc-sim-core bash -lc 'gz model -i -m o1 2>/dev/null | grep -qE "name.*o1" && echo O1_PRESENT || echo O1_MISSING; gz model -i -m o2 2>/dev/null | grep -qE "name.*o2" && echo O2_PRESENT || echo O2_ABSENT'
echo "-- o1 pose:"
docker exec dc-sim-core bash -lc 'gz model -i -m o1 2>/dev/null | sed -n "4,8p"'
echo "-- rescue clears:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 5
CARPOSE
docker exec dc-sim-core bash -lc 'gz model -i -m o1 2>/dev/null | grep -qE "name.*o1" && echo O1_STILL || echo O1_GONE'
echo "-- events:"
grep -E '已放置|拒绝' /tmp/ev3.log | head -4
echo "-- leftover debug models in world:"
docker exec dc-sim-core bash -lc 'gz model -l 2>/dev/null | grep -E "^o[0-9]|^t[0-9]|^ta|^tb|^tc|^zprobe|^dbg" || echo WORLD_CLEAN'
echo "-- tasks:"
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
echo "-- CPU:"
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}}' dc-sim-core
echo DONE
