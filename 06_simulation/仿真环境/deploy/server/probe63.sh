#!/usr/bin/env bash
echo ===ROBOT_WORLD_POSE_NOW===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "4,12p"'
echo ===GEN_URDF===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; xacro /ros_ws/sim/models/robot/robot.xacro -o /tmp/robot_gen.urdf 2>&1 | tail -2; ls -la /tmp/robot_gen.urdf 2>&1'
echo ===GEN_SDF===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; gz sdf -p /tmp/robot_gen.urdf > /tmp/robot_gen.sdf 2>/tmp/sdf_err.txt; echo rc=$?; head -3 /tmp/sdf_err.txt; wc -l /tmp/robot_gen.sdf'
echo ===SDF_PLUGIN_CHECK===
docker exec dc-sim-core bash -c 'grep -n "odometry_source\|diff_drive_plugin\|libgazebo_ros\|frame_name\|output_type\|left_joint\|update_rate\|remapping" /tmp/robot_gen.sdf | head -40'
echo ===INSTALL_SYMLINKS===
docker exec dc-sim-core bash -c 'ls -la /ros_ws/install/sim_core/lib/python3.10/site-packages/sim_core/waypoint_controller.py /ros_ws/install/sim_core/share/sim_core/launch/sim_core.launch.py 2>&1'
echo ===WS_LAYOUT===
docker exec dc-sim-core bash -c 'ls /ros_ws/sim 2>&1; ls /ros_ws/sim/src 2>&1'
