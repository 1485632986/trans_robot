#!/usr/bin/env bash
echo ===BOOT_LOG===
docker logs dc-sim-core --since 3m 2>&1 | grep -Ei "spawn|error|died|waypoint_controller ready|model.sdf|gazebo_ros_state" | head -20
echo ===NODES===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 node list 2>/dev/null'
echo ===STATE_SERVICES===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 service list 2>/dev/null | grep -i -E "state|entity"'
echo ===ODOM_AT_SPAWN===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /odom --once 2>/dev/null | sed -n "1,14p"'
echo ===WORLD_POSE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "4,10p"'
echo ===SCAN_HZ===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic hz /scan --window 5 2>&1 | tail -2'
echo ===INSTALL_LAYOUT===
docker exec dc-sim-core bash -c 'ls -la /ros_ws/install/sim_core/lib/python3.10/site-packages/ 2>&1 | head -6'
echo ===MODEL_SDF===
docker exec dc-sim-core bash -c 'grep -n odometry_source /ros_ws/sim/models/robot/model.sdf; ls -la /ros_ws/sim/models/robot/model.sdf'
