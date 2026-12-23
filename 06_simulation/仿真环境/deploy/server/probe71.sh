#!/usr/bin/env bash
sleep 20
echo ===E2E_FINAL_STATUS===
wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"e2e_stop"[^}]*' | head -c 240; echo
echo ===TASK_LOGS===
docker logs dc-sim-core --since 8m 2>&1 | grep -E "task started|task completed|held" | tail -6
echo ===CLEANUP===
wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/e2e_stop >/dev/null 2>&1
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 10 ros2 service call /gazebo/set_entity_state gazebo_msgs/srv/SetEntityState "{state: {name: inspection_robot, pose: {position: {x: 0.0, y: 0.0, z: 0.05}, orientation: {z: 0.0, w: 1.0}}, reference_frame: world}}" 2>&1 | grep success'
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -d -m test_pillar 2>&1 | head -1'
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1; done
sleep 2
echo ===FINAL_STATE===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
echo ===MODEL_SDF_ARTIFACT_CLEANUP===
docker exec dc-sim-core bash -c 'rm -f /ros_ws/sim/models/robot/model.sdf && echo artifact_removed'
