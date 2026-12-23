#!/usr/bin/env bash
echo ===RESTART_SIM_CORE===
cd /opt/inspection-sim/deploy && docker compose -p inspection-sim restart sim-core
sleep 55
echo ===CAMERA_AFTER_RESTART===
docker exec dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic hz /cam_visible/image_raw 2>&1 | tail -1"
echo ===SNAPSHOT_AFTER_RESTART===
wget -qO /tmp/snap2.jpg "http://127.0.0.1:8000/api/v1/snapshot?cam=visible" && file /tmp/snap2.jpg || echo SNAP_FAIL
echo ===WS_AFTER_RESTART===
docker exec dc-gateway python3 /tmp/ws_test.py
echo ===PS_HEALTH===
docker ps | grep dc- | head -4
echo ===IDEMPOTENCY_SETUP_RERUN===
bash /opt/inspection-sim/deploy/server/setup.sh 2>&1 | tail -5
echo ===IDEMPOTENCY_UP_RERUN===
docker compose -p inspection-sim up -d 2>&1 | tail -3
