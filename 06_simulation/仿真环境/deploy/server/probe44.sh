#!/usr/bin/env bash
echo ===RESET_SCENE_AND_ROBOT===
docker compose -p inspection-sim restart sim-core 2>&1 | tail -1
sleep 40
echo ===DELETE_STUCK_TASK===
wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/e9eeac35 >/dev/null 2>&1; echo done
echo ===HEALTH===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
echo ===ROBOT_POSE_NOW===
docker exec dc-gateway python3 /tmp/mqtt_probe.py 2>/dev/null | tail -1 || docker cp /tmp/mqtt_probe.py dc-gateway:/tmp/ && docker exec dc-gateway python3 /tmp/mqtt_probe.py | tail -1
echo ===FRAME===
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui_reset.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui_reset.png /tmp/gui_reset.png && echo FRAME_OK
