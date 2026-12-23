#!/usr/bin/env bash
echo ===EXIT_CODE_TEST===
docker exec dc-sim-core bash -c 'DISPLAY=:99 timeout 6 x11vnc -display :99 -nopw -rfbport 5901 > /tmp/xv.log 2>&1; echo exit=$?'
echo ===XV_LOG===
docker exec dc-sim-core bash -c 'tail -25 /tmp/xv.log'
echo ===WHICH===
docker exec dc-sim-core bash -c 'which x11vnc; x11vnc -version 2>&1 | head -2'
