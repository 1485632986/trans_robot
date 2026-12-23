#!/usr/bin/env bash
echo ===TASKS===
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
echo ===CONTROLLER_LOG_RECENT===
docker logs dc-sim-core --since 90m 2>&1 | grep -E "waypoint_controller" | tail -12
echo ===GUI_FRAME===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui_coll.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui_coll.png /tmp/gui_coll.png && echo FRAME_OK
