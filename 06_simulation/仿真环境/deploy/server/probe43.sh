#!/usr/bin/env bash
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui_now.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui_now.png /tmp/gui_now.png && echo FRAME_OK
echo ===ROBOT_POSE===
wget -qO- http://127.0.0.1:8000/api/v1/tasks 2>/dev/null | head -c 400
