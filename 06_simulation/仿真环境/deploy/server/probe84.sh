#!/usr/bin/env bash
# probe84: full-trace reproduction of "obstacle on path while driving".
cat > /tmp/tracer.py <<'PYEOF'
import rclpy, json, time, math
from rclpy.node import Node
from gazebo_msgs.msg import ModelStates
from std_msgs.msg import String
rclpy.init()
n = Node('probe_tracer')
out = open('/tmp/trace.jsonl', 'w')
def ms(msg):
    try:
        i = list(msg.name).index('inspection_robot')
    except ValueError:
        return
    p = msg.pose[i].position; tw = msg.twist[i].linear
    q = msg.pose[i].orientation
    yaw = math.atan2(2.0*(q.w*q.z+q.x*q.y), 1.0-2.0*(q.y*q.y+q.z*q.z))
    out.write(json.dumps({'t': time.time(), 'k': 'pose', 'x': round(p.x,3),
                          'y': round(p.y,3), 'yaw': round(yaw,2),
                          'v': round(math.hypot(tw.x, tw.y),2)}) + '\n')
    for j, nm in enumerate(msg.name):
        if nm != 'inspection_robot' and nm.startswith('t') and not nm.startswith('tool'):
            pp = msg.pose[j].position
            out.write(json.dumps({'t': time.time(), 'k': 'obs', 'n': nm,
                                  'x': round(pp.x,3), 'y': round(pp.y,3),
                                  'z': round(pp.z,3)}) + '\n')
    out.flush()
def st(msg):
    try:
        d = json.loads(msg.data)
    except Exception:
        return
    p = (d.get('pose') or {})
    out.write(json.dumps({'t': time.time(), 'k': 'status', 'x': p.get('x'),
                          'hold': d.get('hold'), 'fm': d.get('front_min'),
                          'state': d.get('state')}) + '\n')
    out.flush()
def ev(msg):
    out.write(json.dumps({'t': time.time(), 'k': 'event', 'd': msg.data}) + '\n')
    out.flush()
n.create_subscription(ModelStates, '/gazebo/model_states', ms, 10)
n.create_subscription(String, '/sim/status', st, 10)
n.create_subscription(String, '/sim/event', ev, 10)
end = time.time() + 50
while rclpy.ok() and time.time() < end:
    rclpy.spin_once(n, timeout_sec=0.1)
out.close()
PYEOF
CARPOSE() {
  docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once >/tmp/ms.yaml 2>/dev/null'
  docker exec dc-sim-core python3 -c 'import yaml,glob
docs=list(yaml.safe_load_all(open("/tmp/ms.yaml")))
d=docs[-1] if docs else None
i=d["name"].index("inspection_robot"); p=d["pose"][i]["position"]
print("ROBOT x=%.3f y=%.3f"%(p["x"],p["y"]))'
}
echo ===PRECHECK===
wget -qO- http://127.0.0.1:8000/api/v1/health; echo
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do
  wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1
done
docker cp /tmp/tracer.py dc-sim-core:/tmp/tracer.py
docker exec dc-sim-core bash -lc 'nohup python3 /tmp/tracer.py >/tmp/tracer.out 2>&1 & echo TRACER_PID=$!'
sleep 2
echo "MARK_A $(date +%s.%N) task_start_no_obstacle"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"set_params","linear_speed":0.8}' http://127.0.0.1:8000/api/v1/debug >/dev/null
TID=$(wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":5.5,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4)
echo "drive task: $TID"
MOVED=""
for i in $(seq 1 24); do
  sleep 1
  P=$(CARPOSE 2>/dev/null | grep -oE 'x=-?[0-9.]+' | head -1 | cut -d= -f2)
  echo "poll#$i px=$P"
  case "$P" in ''|*-*) ;; *) if python3 -c "exit(0 if float('$P' or 0) > 0.5 else 1)" 2>/dev/null; then MOVED=$P; break; fi;; esac
done
if [ -z "$MOVED" ]; then
  echo "MARK_B skipped: car never exceeded 0.5m in 24s"
else
  echo "MARK_B $(date +%s.%N) car moving at x=$MOVED -> spawn tests"
  echo "-- B1: absolute (3.0,0) while moving (expect REJECT):"
  echo "MARK_B1 $(date +%s.%N)"
  wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":3.0,"y":0,"name":"t3rej"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
  sleep 2
  echo "-- B2: absolute (4.5,0) while moving (expect allow, car approaches+holds):"
  echo "MARK_B2 $(date +%s.%N)"
  wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":4.5,"y":0,"name":"t4app"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
  sleep 14
  echo "-- car pose (expect held ~4.0):"
  CARPOSE
  echo "-- t4app pose (expect still 4.5,0,1.0 = untouched):"
  docker exec dc-sim-core bash -lc 'gz model -i -m t4app 2>/dev/null | sed -n "1,9p"'
  echo "-- t3rej absent:"
  docker exec dc-sim-core bash -lc 'gz model -i -m t3rej 2>/dev/null | grep -qE "name.*t3rej" && echo T3REJ_PRESENT || echo T3REJ_ABSENT'
  echo "-- status now:"
  docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 6 ros2 topic echo /sim/status --once' 2>/dev/null | grep -oE '"front_min":[0-9.]+|"hold":"[a-z_]+"'
fi
echo "MARK_C $(date +%s.%N) estop+rescue"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"estop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"reset_params"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
[ -n "$TID" ] && wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$TID >/dev/null 2>&1
echo ===WAIT_TRACER_END===
sleep 9
docker cp dc-sim-core:/tmp/trace.jsonl /tmp/trace.jsonl >/dev/null 2>&1
echo ===TRACE_KEY_LINES===
python3 - <<'PYEOF'
import json
rows = [json.loads(l) for l in open('/tmp/trace.jsonl')]
t0 = rows[0]['t'] if rows else 0
marks = {'pose': [], 'status': [], 'event': [], 'obs': []}
for r in rows:
    marks.setdefault(r['k'], []).append(r)
print('== events ==')
for r in marks.get('event', []):
    d = json.loads(r['d'])
    print('t=%6.2f %s | %s' % (r['t']-t0, d.get('level'), d.get('detail','')))
print('== pose every ~2s ==')
last = -10
for r in marks.get('pose', []):
    if r['t'] - last >= 2.0:
        print('t=%6.2f x=%7.3f y=%6.3f v=%4.2f' % (r['t']-t0, r['x'], r['y'], r['v']))
        last = r['t']
print('== pillar traces ==')
for r in marks.get('obs', []):
    print('t=%6.2f %s x=%7.3f y=%6.3f z=%5.3f' % (r['t']-t0, r['n'], r['x'], r['y'], r['z']))
print('== status (hold/front_min, dedup) ==')
prev = None
for r in marks.get('status', []):
    key = (r.get('hold'), r.get('fm'))
    if key != prev:
        print('t=%6.2f x=%s hold=%s front_min=%s' % (r['t']-t0, r.get('x'), r.get('hold'), r.get('fm')))
        prev = key
PYEOF
echo ===CONTROLLER_HOLD_LOG===
docker logs dc-sim-core --since 3m 2>&1 | grep -E 'held|ESTOP|task (started|completed|cancelled)' | tail -20
echo ===DONE===
