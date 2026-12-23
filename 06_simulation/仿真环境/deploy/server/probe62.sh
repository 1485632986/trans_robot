#!/usr/bin/env bash
echo ===CANCEL_STALE_TASK===
wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/04b03c23; echo
sleep 2
echo ===STATUS_AFTER_CANCEL===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | sed -n "1,6p"'
echo ===MOUNTS===
docker inspect -f '{{range .Mounts}}{{.Source}} -> {{.Destination}}{{println}}{{end}}' dc-sim-core
echo ===FIND_XACRO===
find /opt/inspection-sim -name 'robot.xacro' 2>/dev/null
echo ===XACRO_ODOM_SOURCE===
X=$(find /opt/inspection-sim -name 'robot.xacro' 2>/dev/null | head -1); grep -n odometry_source "$X" 2>&1; md5sum "$X" 2>&1
echo ===FIND_LAUNCH===
find /opt/inspection-sim -name 'sim_core.launch.py' 2>/dev/null
echo ===SIMCORE_STARTED===
docker inspect -f '{{.State.StartedAt}}' dc-sim-core
