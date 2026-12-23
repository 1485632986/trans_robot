import time

import paho.mqtt.client as m

rows = []
c = m.Client()
c.on_message = lambda a, b, msg: rows.append(
    (round(time.monotonic(), 1), msg.payload.decode()[:120]))
c.connect("mqtt", 1883)
c.loop_start()
c.subscribe("pt/robot/r1/status", 1)
time.sleep(18)
c.loop_stop()
with open('/tmp/status_gap.log', 'w') as f:
    f.write(f"total={len(rows)}\n")
    f.write("\n".join(f"{t} {p}" for t, p in rows) + "\n")
