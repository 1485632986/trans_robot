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
