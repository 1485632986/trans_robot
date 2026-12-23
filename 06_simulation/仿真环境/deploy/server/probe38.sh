#!/usr/bin/env bash
sleep 35
echo ===SPAWN_TEST===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; export GAZEBO_MODEL_PATH=/ros_ws/sim/models:/usr/share/gazebo-11/models; gz model -m test_crate -f /ros_ws/sim/models/crate_box/model.sdf -x 3 -y 0 -z 0.5 2>&1 | tail -2'
echo ===DELETE_TEST===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; export GAZEBO_MODEL_PATH=/ros_ws/sim/models:/usr/share/gazebo-11/models; gz model -d -m test_crate 2>&1 | tail -1'
echo ===MODEL_LIST_IN_GUI_PATH===
docker exec dc-sim-core bash -c 'ls /ros_ws/sim/models'
