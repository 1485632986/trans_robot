#!/usr/bin/env bash
echo ===NOW===
date '+%F %T %z'
echo ===SIMCORE_STARTED_AT===
docker inspect -f '{{.State.StartedAt}}' dc-sim-core
echo ===GATEWAY_LOG_30M===
docker logs dc-gateway --since 30m 2>&1 | grep -Ei 'tasks|task|error' | tail -60
echo ===SIMCORE_LOG_30M===
docker logs dc-sim-core --since 30m 2>&1 | grep -E 'task|held|jog|error|ERROR|WARN|warn' | tail -80
echo ===ROBOT_WORLD_POSE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | head -20'
echo ===ODOM_POSE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /odom --once 2>/dev/null | sed -n "1,24p"'
echo ===SCAN_HZ===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic hz /scan --window 10 2>&1 | tail -3'
echo ===SCAN_HEADER===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic echo /scan --once 2>/dev/null | sed -n "1,8p"'
echo ===MODELS===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -l 2>&1'
echo ===ROS_NODES===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 node list 2>/dev/null'
echo ===TASKS_API===
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
echo ===GUI_FRAME===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui_crash.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui_crash.png /tmp/gui_crash.png && echo FRAME_SAVED
echo ===HEALTH===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
