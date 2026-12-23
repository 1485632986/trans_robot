#!/usr/bin/env bash
echo ===XACRO_ON_SERVER===
grep -A2 'remapping' /opt/inspection-sim/sim/models/robot/robot.xacro | head -5
echo ===ALL_TOPICS===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic list 2>/dev/null"
echo ===CAMERA_PUBS===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic info /front_camera/image_raw 2>&1; timeout 8 ros2 topic info /cam_visible/image_raw 2>&1"
echo ===GAZEBO_CAMERA_LOG===
docker logs dc-sim-core 2>&1 | grep -i -E "camera|render" | head -10
