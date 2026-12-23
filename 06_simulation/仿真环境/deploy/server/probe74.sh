#!/usr/bin/env bash
sleep 40
echo ===RETRY_TELEPORT===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"teleport","x":1.0,"y":0.0,"yaw":1.5708}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 3
docker logs dc-sim-core --since 1m 2>&1 | grep -E "teleport" | tail -3
echo ===STATUS_FIELDS===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null > /tmp/st.txt; python3 -c "
import json
line = open(\"/tmp/st.txt\").read()
start = line.index(chr(39)) + 1
end = line.rindex(chr(39))
s = json.loads(line[start:end].replace(chr(39)+chr(39), chr(34)))
print(\"pose:\", s[\"pose\"])
print(\"pose_odom:\", s.get(\"pose_odom\"))
print(\"pose_truth:\", s.get(\"pose_truth\"))
print(\"front_min:\", s.get(\"front_min\"), \"hold:\", s.get(\"hold\"))
"'
echo ===WORLD_POSE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,7p"'
echo ===CLEANUP===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"teleport","x":0.0,"y":0.0,"yaw":0.0}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "5,6p"'
