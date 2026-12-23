#!/usr/bin/env bash
sleep 45
echo ===BOOT_SPAWN===
docker logs dc-sim-core --since 4m 2>&1 | grep -E "Loading entity|Successfully spawned|odometry_source" | head -6
echo ===JOG_FWD===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; python3 - <<PY
import rclpy, json, time
from rclpy.node import Node
from std_msgs.msg import String
rclpy.init()
n = rclpy.create_node("jogpub")
p = n.create_publisher(String, "/sim/cmd", 10)
time.sleep(0.5)
m = String(); m.data = json.dumps({"action":"jog","jog":{"linear":0.3,"angular":0.0,"duration":1.0}})
for _ in range(2):
    p.publish(m); time.sleep(0.2)
print("jog sent")
PY'
sleep 4
echo ===POSES_AFTER_JOG===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /odom --once 2>/dev/null | grep -A4 "position:" | head -5'
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
echo ===TELEPORT_SERVICE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 10 ros2 service call /gazebo/set_entity_state gazebo_msgs/srv/SetEntityState "{state: {name: inspection_robot, pose: {position: {x: 2.0, y: 1.0, z: 0.05}, orientation: {z: 0.70710678, w: 0.70710678}}, reference_frame: world}}" 2>&1 | tail -3'
sleep 2
echo ===POSES_AFTER_TELEPORT===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /odom --once 2>/dev/null | grep -E "x:|y:|z:" | head -3'
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "4,10p"'
