#!/usr/bin/env bash
echo ===YAML_CHECK===
docker exec dc-sim-core python3 -c 'import yaml; yaml.safe_load(open("/ros_ws/sim/src/sim_core/config/scene.yaml")); print("YAML_OK")'
echo ===RESTART===
docker compose -p inspection-sim restart sim-core >/dev/null 2>&1
sleep 45
echo ===CLEANUP_TASKS===
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1; done; echo cleaned
echo ===BOOT_LOG===
docker logs dc-sim-core --since 2m 2>&1 | grep -E "Successfully spawned|Unable to set value|ground-truth|Traceback" | head -6
echo ===MODEL_STATES_HZ===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic hz /gazebo/model_states --window 5 2>&1 | tail -2'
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
echo "-- odom:"
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /odom --once 2>/dev/null | grep -A4 "position:" | head -5'
echo "-- world:"
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
echo "-- controller status:"
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | sed -n "2p" | head -c 260; echo'
echo ===TELEPORT_TO_2_1_90===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 10 ros2 service call /gazebo/set_entity_state gazebo_msgs/srv/SetEntityState "{state: {name: inspection_robot, pose: {position: {x: 2.0, y: 1.0, z: 0.05}, orientation: {z: 0.70710678, w: 0.70710678}}, reference_frame: world}}" 2>&1 | grep success'
sleep 2
echo ===STATUS_AFTER_TELEPORT===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | sed -n "2p" | head -c 260; echo'
echo ===RUN_USER_TASK===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; python3 - <<PY
import rclpy, json, time
from rclpy.node import Node
from std_msgs.msg import String
rclpy.init()
n = rclpy.create_node("taskpub")
p = n.create_publisher(String, "/sim/cmd", 10)
time.sleep(0.5)
m = String(); m.data = json.dumps({"action":"task_start","task_id":"mirrorfix01","waypoints":[{"x":4,"y":0.5},{"x":-4,"y":0.5},{"x":-4,"y":-0.5},{"x":4,"y":-0.5}]})
for _ in range(2):
    p.publish(m); time.sleep(0.3)
print("task started")
PY'
sleep 8
echo ===MIDRUN_STATUS===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | sed -n "2p" | head -c 300; echo'
sleep 25
echo ===LATER_STATUS===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | sed -n "2p" | head -c 300; echo'
