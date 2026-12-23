#!/usr/bin/env bash
echo ===PS_NOW===
docker exec dc-sim-core ps aux | head -20
echo ===XAUTH_CHECK===
docker exec dc-sim-core bash -c "command -v xauth || echo NO_XAUTH"
echo ===LAUNCH_DETACHED_TEST===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; export PYTHONUNBUFFERED=1; (nohup ros2 launch sim_core sim_core.launch.py > /tmp/launch.log 2>&1 &); sleep 15; echo ---launch.log---; tail -25 /tmp/launch.log; echo ---ps---; ps aux | grep -E 'ros2|gzserver|spawn' | grep -v grep | head -8"
