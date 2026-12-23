#!/usr/bin/env bash
sleep 45
echo ===YAML===
docker exec dc-sim-core python3 -c 'import yaml; yaml.safe_load(open("/ros_ws/sim/src/sim_core/config/scene.yaml")); print("YAML_OK")'
echo ===BOOT===
docker logs dc-sim-core --since 3m 2>&1 | grep -E "sim_debug ready|waypoint_controller ready|Traceback" | head -4
echo ===NODES===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 node list 2>/dev/null | grep -E "sim_debug|waypoint"'
echo ===T1_SET_PARAMS===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"set_params","linear_speed":0.5}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 2
docker logs dc-sim-core --since 1m 2>&1 | grep "set_params" | tail -2
echo ===T2_TELEPORT===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"teleport","x":1.0,"y":0.0,"yaw":0.0}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 3
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | head -c 400; echo'
echo ===T3_SPAWN_AND_HOLD===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"teleport","x":0.0,"y":0.0,"yaw":0.0}' http://127.0.0.1:8000/api/v1/debug >/dev/null; sleep 2
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","ahead":1.0}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 2
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m dbg_pillar_1 2>&1 | sed -n "1,2p;5,7p"'
echo "-- task into pillar:"
wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":2.5,"y":0.0}]}' http://127.0.0.1:8000/api/v1/tasks >/dev/null
sleep 7
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | head -c 400; echo'
docker logs dc-sim-core --since 1m 2>&1 | grep -E "held" | tail -2
echo "-- remove obstacle, expect resume:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"clear_obstacles"}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 15
docker logs dc-sim-core --since 2m 2>&1 | grep -E "task completed|task cancelled" | tail -2
echo ===T4_ESTOP===
wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":4,"y":0.5},{"x":-4,"y":0.5}]}' http://127.0.0.1:8000/api/v1/tasks >/dev/null
sleep 4
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"estop"}' http://127.0.0.1:8000/api/v1/debug; echo
sleep 3
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | head -c 300; echo'
docker logs dc-sim-core --since 1m 2>&1 | grep -E "ESTOP|task cancelled" | tail -2
echo ===CLEANUP===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"clear_obstacles"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"teleport","x":0.0,"y":0.0,"yaw":0.0}' http://127.0.0.1:8000/api/v1/debug >/dev/null
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1; done
sleep 2
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
