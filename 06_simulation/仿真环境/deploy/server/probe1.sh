#!/usr/bin/env bash
echo ===SIM_LOG===
docker logs dc-sim-core --tail 20 2>&1
echo ===EASY_DARWIN_OBSERVE===
docker logs easy_darwin --tail 5 2>&1
docker inspect easy_darwin | grep -E '"Status"|"RestartCount"|"StartedAt"' | head -4
echo ===MQTT_STATUS_TEST===
docker cp /tmp/mqtt_probe.py dc-gateway:/tmp/mqtt_probe.py
docker exec dc-gateway python3 /tmp/mqtt_probe.py
