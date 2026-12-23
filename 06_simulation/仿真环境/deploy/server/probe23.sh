#!/usr/bin/env bash
echo ===PLUGIN_STRINGS_TIMEOUT===
docker exec dc-sim-core bash -c "strings /opt/ros/humble/lib/libgazebo_ros_diff_drive.so | grep -iE 'command_timeout|command_ages|max_velocity' | head -6"
echo ===ODOM_BEFORE===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 4 ros2 topic echo /odom --once --field pose.pose.position 2>/dev/null | head -4"
echo ===MANUAL_PUB_45S_AT_-0.3===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 4.5 ros2 topic pub -r 20 /cmd_vel geometry_msgs/msg/Twist '{linear: {x: -0.3}, angular: {z: 0.0}}' >/dev/null 2>&1; echo pub_done"
echo ===ODOM_AFTER===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 4 ros2 topic echo /odom --once --field pose.pose.position 2>/dev/null | head -4"
