#!/usr/bin/env bash
echo ===TASK_MIRRORFIX01===
wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"mirrorfix01"[^}]*' | head -c 300; echo
echo ===SIMCORE_TASK_LOGS===
docker logs dc-sim-core --since 10m 2>&1 | grep -E "task (started|completed|cancelled)|held" | head -10
echo ===WORLD_POSE_NOW===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,9p"'
echo ===STATUS_FN===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | head -c 300; echo'
echo ===START_TASK_FOR_TELEPORT_TEST===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; python3 - <<PY
import rclpy, json, time
from rclpy.node import Node
from std_msgs.msg import String
rclpy.init()
n = rclpy.create_node("taskpub")
p = n.create_publisher(String, "/sim/cmd", 10)
time.sleep(0.5)
m = String(); m.data = json.dumps({"action":"task_start","task_id":"tpt_test","waypoints":[{"x":4,"y":0.5},{"x":-4,"y":0.5}]})
for _ in range(2):
    p.publish(m); time.sleep(0.3)
print("task tpt_test started")
PY'
sleep 10
echo ===STATUS_BEFORE_TP===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | head -c 300; echo'
echo ===TELEPORT_MID_TASK===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 10 ros2 service call /gazebo/set_entity_state gazebo_msgs/srv/SetEntityState "{state: {name: inspection_robot, pose: {position: {x: 1.0, y: 1.0, z: 0.05}, orientation: {z: 0.3826834, w: 0.9238795}}, reference_frame: world}}" 2>&1 | grep success'
sleep 6
echo ===STATUS_AFTER_TP===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | head -c 300; echo'
sleep 30
echo ===TPT_TEST_RESULT===
wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"tpt_test"[^}]*' | head -c 300; echo
docker logs dc-sim-core --since 3m 2>&1 | grep -E "held|task completed|task cancelled" | tail -5
echo ===WORLD_POSE_END===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
