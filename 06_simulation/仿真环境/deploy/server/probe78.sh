#!/usr/bin/env bash
sleep 42
echo ===BOOT_CHECK===
docker logs dc-sim-core --since 3m 2>&1 | grep -E "sim_debug ready|gzclient" | tail -3
echo "-- gzclient processes (expect 0):"
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo $p; done | wc -l'
echo ===CPU_IDLE_NO_GUI===
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}} MEM {{.MemUsage}}' dc-sim-core
echo ===T1_MANUAL_GUI_START===
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"gui_start"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 15
echo "-- gzclient processes (expect 1):"
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo $p; done | wc -l'
docker exec dc-sim-core bash -c "ffmpeg -y -f x11grab -video_size 1920x1080 -i :99 -frames:v 1 /tmp/gui_ondemand.png 2>/dev/null"
docker cp dc-sim-core:/tmp/gui_ondemand.png /tmp/gui_ondemand.png && echo FRAME_OK
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}}' dc-sim-core
echo ===T2_VIEWER_AUTOSTART===
docker exec dc-sim-core bash -c 'nohup timeout 25 python3 -c "
import socket, time
s = socket.create_connection((\"127.0.0.1\", 5900), timeout=5)
s.recv(12)
s.sendall(b\"RFB 003.008\\n\")
time.sleep(20)
s.close()
" >/dev/null 2>&1 & echo VIEWER_STARTED'
sleep 3
echo "-- kill gzclient while viewer connected:"
docker exec dc-sim-core bash -c 'pkill -f gzclient; sleep 2; ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo ALIVE; done | wc -l'
sleep 16
echo "-- gzclient after autopilot poll (expect restarted ALIVE=1):"
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo ALIVE; done | wc -l'
docker logs dc-sim-core --since 2m 2>&1 | grep -E "viewer|auto-starting|started" | tail -3
echo ===T3_GUI_STOP_AFTER_VIEWER_GONE===
sleep 12
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"gui_stop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 4
echo "-- gzclient processes (expect 0):"
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo $p; done | wc -l'
sleep 6
echo "-- still 0 after autopilot cycle:"
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo $p; done | wc -l'
echo ===FINAL_CPU===
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}} MEM {{.MemUsage}}' dc-sim-core
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
