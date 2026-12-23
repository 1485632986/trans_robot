#!/usr/bin/env bash
echo ===NOVNC_HTTP===
wget -qS -O /dev/null -T 5 http://127.0.0.1:6080/ 2>&1 | grep -E "HTTP/" | head -2
echo ===PROCESSES===
docker exec dc-sim-core ps aux | grep -E "gzclient|x11vnc|websockify|gzserver" | grep -v grep | head -6
echo ===GUI_FRAME_GRAB===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1280x1024 -i :99 -frames:v 1 /tmp/gui.png 2>&1 | tail -2"
docker exec dc-sim-core ls -la /tmp/gui.png
docker cp dc-sim-core:/tmp/gui.png /tmp/gui.png && echo GRAB_OK
