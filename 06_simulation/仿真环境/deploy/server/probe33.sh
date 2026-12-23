#!/usr/bin/env bash
echo ===EXACT_FLAGS_5901===
docker exec dc-sim-core bash -c 'DISPLAY=:99 timeout 6 x11vnc -display :99 -forever -shared -nopw -quiet -rfbport 5901 </dev/null >/tmp/xv2.log 2>&1; echo exit=$?'
docker exec dc-sim-core bash -c 'tail -6 /tmp/xv2.log'
echo ===SIMPLE_5900===
docker exec dc-sim-core bash -c 'DISPLAY=:99 timeout 4 x11vnc -display :99 -forever -shared -nopw -rfbport 5900 </dev/null >/tmp/xv3.log 2>&1; echo exit=$?'
docker exec dc-sim-core bash -c 'tail -6 /tmp/xv3.log'
echo ===SUPERVISOR_STILL_ALIVE===
docker exec dc-sim-core ps aux | grep -E "entrypoint|x11vnc|gzclient" | grep -v grep
