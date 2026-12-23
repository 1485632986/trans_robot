#!/usr/bin/env bash
sleep 45
echo ===LAUNCH_PROCESSES===
docker exec dc-sim-core ps aux | grep -E "gzclient|x11vnc|websockify|gzserver" | grep -v grep | head -6
echo ===LISTENERS===
docker exec dc-sim-core bash -c "timeout 2 bash -c 'cat < /dev/null > /dev/tcp/127.0.0.1/5900' 2>/dev/null && echo VNC5900_OK || echo VNC5900_FAIL; timeout 2 bash -c 'cat < /dev/null > /dev/tcp/127.0.0.1/6080' 2>/dev/null && echo NOVNC6080_OK || echo NOVNC6080_FAIL"
echo ===NOVNC_HTTP===
wget -qS -O /dev/null -T 5 http://127.0.0.1:6080/vnc.html 2>&1 | grep "HTTP/" | head -1
echo ===GUI_FRAME===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1280x1024 -i :99 -frames:v 1 /tmp/gui3.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui3.png /tmp/gui3.png && echo FRAME_OK
