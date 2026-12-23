#!/usr/bin/env bash
echo ===RESET===
docker compose -p inspection-sim restart sim-core 2>&1 | tail -1
sleep 40
echo ===CLEANUP===
for t in ffb5692f fa0c026c 41a90a94; do wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$t >/dev/null 2>&1; done; echo done
echo ===VERIFY_POSE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m inspection_robot 2>&1 | sed -n "4,14p"'
echo ===HEALTH===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
