import json
import time

import paho.mqtt.client as m

poses = []


def on_msg(a, b, msg):
    d = json.loads(msg.payload.decode())
    poses.append((round(time.monotonic(), 1), d.get("pose", {})))


c = m.Client()
c.on_message = on_msg
c.connect("mqtt", 1883)
c.loop_start()
c.subscribe("pt/robot/r1/status", 1)
time.sleep(14)
c.loop_stop()
if len(poses) >= 2:
    t0, p0 = poses[0]
    t1, p1 = poses[-1]
    dx = p1.get("x", 0) - p0.get("x", 0)
    dy = p1.get("y", 0) - p0.get("y", 0)
    dist = (dx * dx + dy * dy) ** 0.5
    out = (f"samples={len(poses)} "
           f"first=({p0.get('x'):.3f},{p0.get('y'):.3f}) "
           f"last=({p1.get('x'):.3f},{p1.get('y'):.3f}) "
           f"dist={dist:.3f}m over {t1 - t0:.0f}s")
else:
    out = f"samples={len(poses)}"
with open("/tmp/jog.log", "w") as f:
    f.write(out + "\n")
    f.write(repr(poses[:3]) + "\n")
    f.write(repr(poses[-3:]) + "\n")
