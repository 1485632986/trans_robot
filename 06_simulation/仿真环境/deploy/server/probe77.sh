#!/usr/bin/env bash
sleep 42
echo ===CAM_HZ===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 8 ros2 topic hz /cam_visible/image_raw --window 20 2>&1 | tail -2'
echo ===FFMPEG===
docker logs dc-sim-core --since 3m 2>&1 | grep -E "ffmpeg started|camera_streamer ready" | tail -2
echo ===STATUS_FIELDS_SMOKE===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic hz /sim/status --window 5 2>&1 | tail -1'
echo ===CONSOLE_STRUCTURE===
wget -qO- http://127.0.0.1:8000/console | grep -oE "grid-template-columns[^;]*|实时遥测 / 事件|任务与控制|调试 · 停障|snapVisible|setInterval\(\(\) => \{ snap\('visible'\); \}, [0-9]+\)" | head -8
echo ===CONSOLE_HTTP===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
echo ===SNAPSHOT_FRESH===
ls -la --time-style=+%H:%M:%S /var/lib/docker/volumes/inspection-sim_sim-data/_data/latest_visible.jpg 2>/dev/null | awk '{print $6, $7}'
date '+%H:%M:%S now'
echo ===DOCKER_STATS===
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}} MEM {{.MemUsage}}' dc-sim-core dc-gateway dc-mqtt dc-media
