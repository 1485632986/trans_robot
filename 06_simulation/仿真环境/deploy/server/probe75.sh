#!/usr/bin/env bash
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic echo /sim/status --once 2>/dev/null | grep "^data" | cut -c 1-900; echo; echo "---raw---"; timeout 6 ros2 topic echo /sim/status --once 2>/dev/null | sed -n "1,40p" | cut -c 1-100'
