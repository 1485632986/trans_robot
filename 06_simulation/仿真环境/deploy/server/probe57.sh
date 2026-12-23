#!/usr/bin/env bash
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui_check.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui_check.png /tmp/gui_check.png && echo FRAME_OK
