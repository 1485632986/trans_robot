#!/usr/bin/env bash
echo ===EVENT_LOG_FULL===
cat /tmp/ev2.log
echo ===CONTROLLER_LOG===
docker logs dc-sim-core --since 30m 2>&1 | grep -E 'hold|HOLD|ESTOP|task|teleport|spawn|rescue' | tail -50
echo ===CMDVEL_TRACE===
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 10 ros2 topic echo /cmd_vel --once 2>/dev/null | head -8'
echo ===LIDAR_ONESHOT===
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 10 ros2 topic echo /scan --once 2>/dev/null | grep -E "range_min|range_max" | head -4'
