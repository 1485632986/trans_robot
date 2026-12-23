#!/usr/bin/env bash
echo ===CONTROLLER_FULL_RECENT===
docker logs dc-sim-core --since 20m 2>&1 | grep "waypoint_controller" | tail -25
echo ===NODE_ALIVE===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 node list 2>/dev/null | grep -E 'waypoint|mqtt|camera|env'"
