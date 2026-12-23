#!/usr/bin/env bash
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; python3 - <<PY
import rclpy, json, time
from rclpy.node import Node
from std_msgs.msg import String
rclpy.init()
n = rclpy.create_node("status_peek")
done = []
def cb(m):
    try:
        d = json.loads(m.data)
        print("KEYS:", sorted(d.keys()))
        print("front_min:", d.get("front_min"), "hold:", d.get("hold"))
        print("pose_odom:", d.get("pose_odom"))
        print("pose_truth:", d.get("pose_truth"))
    except Exception as e:
        print("PARSE_FAIL len=%d err=%s" % (len(m.data), e))
        print("HEAD:", m.data[:100])
        print("TAIL:", m.data[-100:])
    done.append(True)
n.create_subscription(String, "/sim/status", cb, 10)
t0 = time.time()
while not done and time.time() - t0 < 6:
    rclpy.spin_once(n, timeout_sec=0.5)
if not done:
    print("NO MESSAGE in 6s")
PY'
