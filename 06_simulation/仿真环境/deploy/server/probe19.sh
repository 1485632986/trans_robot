#!/usr/bin/env bash
echo ===WS_TEST===
docker exec dc-gateway python3 - <<'PY'
import asyncio
import json

import websockets


async def main():
    async with websockets.connect("ws://127.0.0.1:8000/ws/telemetry") as ws:
        n = 0
        kinds = {}
        try:
            while n < 8:
                msg = await asyncio.wait_for(ws.recv(), timeout=6)
                d = json.loads(msg)
                k = d.get("kind", "?")
                kinds[k] = kinds.get(k, 0) + 1
                n += 1
        except asyncio.TimeoutError:
            pass
        print("received:", n, "kinds:", kinds)


asyncio.run(main())
PY
echo ===HLS_TEST===
wget -qO- -T 5 http://127.0.0.1:8888/cam_visible/index.m3u8 2>&1 | head -4
echo ===WHEP_OPTIONS===
wget -qS -O /dev/null -T 5 --server-response --method=OPTIONS http://127.0.0.1:8889/cam_visible/whep 2>&1 | grep -iE "^ *HTTP|Content-Type" | head -4
echo ===MQTT_IMAGE_TOOLS===
docker exec dc-mqtt sh -c "which nc mosquitto_sub 2>&1"
echo ===MEDIA_IMAGE_SHELL===
docker exec dc-media ls / 2>&1 | head -4
