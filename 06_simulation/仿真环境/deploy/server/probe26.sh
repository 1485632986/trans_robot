#!/usr/bin/env bash
docker cp /tmp/mqtt_probe.py dc-gateway:/tmp/mqtt_probe.py 2>/dev/null
echo ===POSE_NOW===
docker exec dc-gateway python3 /tmp/mqtt_probe.py | tail -1
echo ===COAST_CHECK_STATIC===
rm -f /tmp/jog_marker
docker exec dc-gateway bash -c "rm -f /tmp/jog.log"
docker exec -d dc-gateway python3 /tmp/jog_probe.py
sleep 17
echo ===DISPLACEMENT_OVER_14S===
docker exec dc-gateway cat /tmp/jog.log | head -1
