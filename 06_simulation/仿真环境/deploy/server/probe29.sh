#!/usr/bin/env bash
for t in 01a79a3d 7e3dd115 56aedf49 a4ee9182; do
  echo "--- $t ---"
  wget -qO- "http://127.0.0.1:8000/api/v1/tasks/$t"
  echo
done
echo ===CONTROLLER_LOG_TASK_EVENTS===
docker logs dc-sim-core 2>&1 | grep -E "waypoint_controller" | grep -iE "task|start|cancel" | tail -8
