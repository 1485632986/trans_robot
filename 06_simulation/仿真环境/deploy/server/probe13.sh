#!/usr/bin/env bash
echo ===FFMPEG_PROC===
docker exec dc-sim-core ps aux | grep ffmpeg | grep -v grep | head -3
echo ===CAMERA_STREAMER_LOG===
docker logs dc-sim-core 2>&1 | grep "camera_streamer" | tail -8
echo ===ECHO_TEST===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic echo /cam_visible/image_raw --once --field header 2>&1 | head -6"
