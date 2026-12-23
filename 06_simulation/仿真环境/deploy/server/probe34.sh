#!/usr/bin/env bash
echo ===SUBSHELL_45_STATE===
docker exec dc-sim-core bash -c 'grep -E "State|SigBlk" /proc/45/status 2>/dev/null; echo wchan=$(cat /proc/45/wchan 2>/dev/null); ls -l /proc/45/fd 2>/dev/null | head -6'
echo ===EXEC_BG_SUPERVISOR_TEST_5902===
docker exec -d dc-sim-core bash -c '(while true; do DISPLAY=:99 x11vnc -display :99 -forever -shared -nopw -quiet -rfbport 5902 </dev/null >>/tmp/xv5.log 2>&1; echo respawn >>/tmp/xv5.log; sleep 2; done) &'
sleep 5
docker exec dc-sim-core bash -c 'ss -tln 2>/dev/null | grep 590 || cat /proc/net/tcp | head -5'
echo ===PS===
docker exec dc-sim-core ps aux | grep -E "x11vnc|entrypoint" | grep -v grep
