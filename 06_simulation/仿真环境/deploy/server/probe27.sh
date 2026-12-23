#!/usr/bin/env bash
docker restart dc-gateway
sleep 6
echo ===CONSOLE_HTTP===
wget -S -O /dev/null -T 5 http://127.0.0.1:8000/console 2>&1 | grep -E "HTTP|Content-Type" | head -3
echo ===HEALTH===
wget -qO- -T 5 http://127.0.0.1:8000/api/v1/health; echo
