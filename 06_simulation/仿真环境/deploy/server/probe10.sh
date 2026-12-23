#!/usr/bin/env bash
echo ===X11_SOCKET===
docker exec dc-sim-core ls -la /tmp/.X11-unix/ 2>&1 | head -5
echo ===CURRENT_RUN_RENDER_LOG===
docker logs dc-sim-core 2>&1 | grep -E "X window|RenderEngine|CameraSensor|camera_plugin|render" | tail -12
echo ===XVFB_PROC===
docker exec dc-sim-core ps aux | grep -E "Xvfb|gzserver" | grep -v grep | head -4
