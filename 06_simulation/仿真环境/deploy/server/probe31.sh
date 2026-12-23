#!/usr/bin/env bash
sleep 40
echo ===PORTS===
docker exec dc-sim-core ss -tln 2>/dev/null | grep -E "5900|6080"
echo ===PROCESSES===
docker exec dc-sim-core ps aux | grep -E "gzclient|x11vnc" | grep -v grep | head -3
echo ===NOVNC===
wget -qS -O /dev/null -T 5 http://127.0.0.1:6080/vnc.html 2>&1 | grep "HTTP/" | head -1
echo ===GUI_FRAME===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1280x1024 -i :99 -frames:v 1 /tmp/gui2.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui2.png /tmp/gui2.png && echo FRAME_OK
