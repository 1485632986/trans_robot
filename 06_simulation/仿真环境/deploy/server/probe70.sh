#!/usr/bin/env bash
echo ===MIRRORFIX01_FINAL===
wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"mirrorfix01"[^}]*status[^,]*[^}]*' | head -c 200; echo
echo ===CLEANUP_PREV===
wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/tpt_test >/dev/null 2>&1; wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/mirrorfix01 >/dev/null 2>&1; echo done
echo ===HOME_TELEPORT===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 10 ros2 service call /gazebo/set_entity_state gazebo_msgs/srv/SetEntityState "{state: {name: inspection_robot, pose: {position: {x: 0.0, y: 0.0, z: 0.05}, orientation: {z: 0.0, w: 1.0}}, reference_frame: world}}" 2>&1 | grep success'
sleep 2
echo ===SPAWN_PILLAR_ON_ROUTE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -f /ros_ws/sim/models/pillar/model.sdf -m test_pillar -x 2.0 -y 0.5 -z 0 2>&1 | head -2; gz model -i -m test_pillar 2>&1 | sed -n "1,2p;5,7p"'
echo ===START_USER_TASK===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; python3 - <<PY
import rclpy, json, time
from rclpy.node import Node
from std_msgs.msg import String
rclpy.init()
n = rclpy.create_node("taskpub")
p = n.create_publisher(String, "/sim/cmd", 10)
time.sleep(0.5)
m = String(); m.data = json.dumps({"action":"task_start","task_id":"e2e_stop","waypoints":[{"x":4,"y":0.5},{"x":-4,"y":0.5},{"x":-4,"y":-0.5},{"x":4,"y":-0.5}]})
for _ in range(2):
    p.publish(m); time.sleep(0.3)
print("task e2e_stop started")
PY'
sleep 24
echo ===EXPECT_HELD_NEAR_PILLAR===
docker logs dc-sim-core --since 2m 2>&1 | grep -E "held|task completed" | tail -3
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
echo ===DELETE_PILLAR===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -d -m test_pillar 2>&1 | head -2'
sleep 10
echo ===RESUME_CHECK===
docker logs dc-sim-core --since 3m 2>&1 | grep -E "held|task completed" | tail -4
sleep 30
echo ===E2E_RESULT===
wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"e2e_stop"[^}]*' | head -c 240; echo
docker logs dc-sim-core --since 4m 2>&1 | grep -E "task completed|held" | tail -4
echo ===WORLD_POSE_FINAL===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
echo ===GUI_FRAME===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui_final.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui_final.png /tmp/gui_final.png && echo FRAME_SAVED
