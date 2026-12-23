#!/usr/bin/env bash
echo ===LAUNCH_REALPATH===
docker exec dc-sim-core bash -c 'readlink -f /ros_ws/install/sim_core/share/sim_core/launch/sim_core.launch.py 2>&1'
echo ===CONTROLLER_INSTALLED===
docker exec dc-sim-core bash -c 'find /ros_ws/install -name "waypoint_controller.py" 2>/dev/null | head -3'
docker exec dc-sim-core bash -c 'find /ros_ws/install -name "waypoint_controller.py" 2>/dev/null | head -1 | xargs -r readlink -f 2>&1'
echo ===PYVER===
docker exec dc-sim-core bash -c 'python3 --version'
echo ===GAZEBO_ROS_PLUGINS===
docker exec dc-sim-core bash -c 'ls /opt/ros/humble/lib/ | grep -E "gazebo_ros_(state|init|factory)"'
echo ===WORLD_PLUGIN_BLOCK===
docker exec dc-sim-core bash -c 'grep -n "plugin name" /ros_ws/sim/world/datacenter.world | head -8'
