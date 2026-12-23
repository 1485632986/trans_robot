#!/usr/bin/env bash
echo ===WEBSOCKETS_LIB===
docker exec dc-gateway python3 -c 'import websockets; print(websockets.__version__)'
echo ===WS_TEST===
docker cp /tmp/ws_test.py dc-gateway:/tmp/ws_test.py
docker exec dc-gateway python3 /tmp/ws_test.py
