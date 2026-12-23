#!/usr/bin/env bash
sleep 40
echo ===DISPLAY_GEOMETRY===
docker exec dc-sim-core bash -c "DISPLAY=:99 xdpyinfo 2>/dev/null | grep dimensions || echo xdpyinfo_missing"
echo ===GUI_INI===
docker exec dc-sim-core cat /root/.gazebo/gui.ini 2>/dev/null
echo ===PROCESSES===
docker exec dc-sim-core ps aux | grep -E "gzclient|x11vnc|websockify" | grep -v grep | head -3
echo ===GUI_FRAME===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui4.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui4.png /tmp/gui4.png && echo FRAME_OK
