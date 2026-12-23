#!/usr/bin/env bash
echo ===LAUNCH_FOREGROUND_TEST===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; export PYTHONUNBUFFERED=1; timeout 20 ros2 launch sim_core sim_core.launch.py" 2>&1 | head -40
echo ===EXIT_CODE_ABOVE===
