#!/usr/bin/env bash
echo ===BLOCK_TEST_EXISTS===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m block_test 2>&1 | head -6'
echo ===SPAWN_WITH_VISIBLE_OUTPUT===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -m block_qa -f /ros_ws/sim/models/crate_box/model.sdf -x 1.2 -y 0 -z 0.5; echo spawn_exit=$?'
echo ===VERIFY===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; gz model -i -m block_qa 2>&1 | head -4'
