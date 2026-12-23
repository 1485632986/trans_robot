#!/usr/bin/env bash
echo ===SDF_BYTES===
docker exec dc-sim-core bash -c "sed -n '476,506p' /ros_ws/sim/models/robot/model.sdf | cat -A | head -40"
echo ===JOG_TEST===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; python3 - <<PY
import rclpy, json, time
from rclpy.node import Node
from std_msgs.msg import String
rclpy.init()
n = rclpy.create_node("jogpub")
p = n.create_publisher(String, "/sim/cmd", 10)
time.sleep(0.5)
m = String(); m.data = json.dumps({"action":"jog","jog":{"linear":0.3,"angular":0.0,"duration":2.0}})
for _ in range(3):
    p.publish(m); time.sleep(0.2)
print("jog sent")
PY'
sleep 4
echo ===ODOM_AFTER_JOG===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /odom --once 2>/dev/null | grep -A5 "position:" | head -6'
echo ===WORLD_AFTER_JOG===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,8p"'
echo ===TELEPORT_TEST===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 service call /gazebo/set_entity_state gazebo_msgs/srv/SetEntityState "{state: {name: inspection_robot, pose: {position: {x: 2.0, y: 1.0, z: 0.05}, orientation: {z: 0.70710678, w: 0.70710678}}, reference_frame: world}, reference_frame: world}" 2>/dev/null | tail -2'
sleep 2
echo ===ODOM_AFTER_TELEPORT===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /odom --once 2>/dev/null | grep -E "x:|y:|w:" | head -6'
echo ===WORLD_AFTER_TELEPORT===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "4,10p"'
