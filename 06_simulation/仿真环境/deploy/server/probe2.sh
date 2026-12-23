#!/usr/bin/env bash
echo ===PROCESSES===
docker exec dc-sim-core ps aux | head -25
echo ===ROS_NODES===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash 2>/dev/null; timeout 10 ros2 node list"
echo ===ROS_TOPICS===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash 2>/dev/null; timeout 10 ros2 topic list"
echo ===GAZEBO_CHECK===
docker exec dc-sim-core bash -c "ls -la /ros_ws/sim/world/ /ros_ws/sim/models/robot/ 2>&1 | head -10"
