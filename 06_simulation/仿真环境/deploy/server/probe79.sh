#!/usr/bin/env bash
sleep 40
echo ===RETEST_GUI_CYCLE===
echo "-- gui_start:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"gui_start"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 6
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo RUNNING $p; done | wc -l'
echo "-- gui_stop:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"gui_stop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 4
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo RUNNING $p; done | wc -l'
echo "-- after autopilot cycle (reap check):"
sleep 10
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo RUNNING $p; done | wc -l'
echo "-- gui_start again (must not be blocked by zombie):"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"gui_start"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 8
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo RUNNING $p; done | wc -l'
echo "-- final stop:"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"gui_stop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 4
docker exec dc-sim-core bash -c 'ls /proc | grep -E "^[0-9]+$" | while read p; do grep -qs "^gzclient$" /proc/$p/comm && echo RUNNING $p; done | wc -l'
echo ===CPU_FINAL===
docker stats --no-stream --format '{{.Name}} CPU {{.CPUPerc}} MEM {{.MemUsage}}' dc-sim-core
echo ===TASK_TABLE===
wget -qO- http://127.0.0.1:8000/api/v1/tasks; echo
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1; done
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
