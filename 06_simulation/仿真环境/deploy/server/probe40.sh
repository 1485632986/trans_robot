#!/usr/bin/env bash
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash 2>/dev/null; export GAZEBO_MODEL_PATH=/ros_ws/sim/models:/usr/share/gazebo-11/models; { gz model -m qa_crate -f /ros_ws/sim/models/crate_box/model.sdf -x 3 -y 0 -z 0.5; sleep 1; echo ==INFO_AFTER_SPAWN==; gz model -i -m qa_crate; gz model -d -m qa_crate; sleep 1; echo ==INFO_AFTER_DELETE==; gz model -i -m qa_crate; echo ==DONE==; } > /tmp/qa.log 2>&1'
docker exec dc-sim-core cat /tmp/qa.log
