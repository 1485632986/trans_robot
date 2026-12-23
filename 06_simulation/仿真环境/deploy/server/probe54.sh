#!/usr/bin/env bash
echo ===CRATE_STILL_THERE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m block_qa 2>&1 | head -3'
echo ===DELETE_WITH_OUTPUT===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -d -m block_qa; echo del_exit=$?'
sleep 3
echo ===VERIFY_GONE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m block_qa 2>&1 | head -3'
sleep 10
echo ===ROBOT_RESUMED===
wget -qO- http://127.0.0.1:8000/api/v1/tasks/ffb5692f; echo
