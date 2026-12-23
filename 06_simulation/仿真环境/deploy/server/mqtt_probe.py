import time

import paho.mqtt.client as m

received = []
c = m.Client()
c.on_message = lambda a, b, msg: received.append(msg.payload.decode())
c.connect("mqtt", 1883)
c.loop_start()
c.subscribe("pt/robot/r1/status", 1)
time.sleep(8)
c.loop_stop()
print("received", len(received))
if received:
    print("LAST:", received[-1])
