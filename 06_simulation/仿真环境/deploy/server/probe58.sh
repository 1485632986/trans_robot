#!/usr/bin/env bash
echo ===ROBOT_WORLD_POSE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | head -22'
