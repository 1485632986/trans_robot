import time

import paho.mqtt.client as m

received = []
c = m.Client()
c.on_message = lambda a, b, msg: received.append(
    msg.topic.split('r1/')[-1] + ' ' + msg.payload.decode()[:160])
c.connect("mqtt", 1883)
c.loop_start()
c.subscribe("pt/robot/r1/env", 1)
c.subscribe("pt/robot/r1/event", 1)
c.subscribe("pt/robot/r1/#", 1)
time.sleep(10)
c.loop_stop()
print("received", len(received))
for line in received[-8:]:
    print(line)
