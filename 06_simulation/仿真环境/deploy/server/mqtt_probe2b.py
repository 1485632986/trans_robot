import time

import paho.mqtt.client as m

lines = []
c = m.Client()
c.on_message = lambda a, b, msg: lines.append(
    msg.topic.split('r1/')[-1] + ' | ' + msg.payload.decode()[:200])
c.connect("mqtt", 1883)
c.loop_start()
c.subscribe("pt/robot/r1/event", 1)
c.subscribe("pt/robot/r1/env", 1)
time.sleep(30)
c.loop_stop()
events = [l for l in lines if l.startswith('event')]
env_p05 = [l for l in lines if 'P05' in l]
env_p06 = [l for l in lines if 'P06' in l]
with open('/tmp/events.log', 'w') as f:
    f.write(f"total={len(lines)} events={len(events)}\n")
    f.write("--EVENTS--\n")
    f.write("\n".join(events) + "\n")
    f.write("--P05 env sample--\n")
    f.write("\n".join(env_p05[-3:]) + "\n")
    f.write("--P06 env sample--\n")
    f.write("\n".join(env_p06[-3:]) + "\n")
