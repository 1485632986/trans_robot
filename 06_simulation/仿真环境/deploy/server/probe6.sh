#!/usr/bin/env bash
echo ===XACRO_ODOM_SOURCE_BYTES===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; xacro /ros_ws/sim/models/robot/robot.xacro 2>/dev/null | grep 'odometry_source' | od -c | head -4"
echo ===NVIDIA_GL_LIBS===
docker exec dc-sim-core bash -c "ls /usr/lib/x86_64-linux-gnu/ 2>/dev/null | grep -E 'GLX_nvidia|EGL_nvidia' | head -4; echo ---; ls /usr/share/glvnd/egl_vendor.d/ 2>/dev/null"
