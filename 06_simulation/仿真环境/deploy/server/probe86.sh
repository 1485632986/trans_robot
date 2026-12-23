#!/usr/bin/env bash
# probe86: probe85 + proper readiness gate after sim-core restart.
CARPOSE() {
  docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once >/tmp/ms.yaml 2>/dev/null'
  docker exec dc-sim-core python3 /tmp/robot_pose.py 2>/dev/null
}
echo ===WAIT_READY===
MS=""
for i in $(seq 1 60); do
  MS=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once 2>/dev/null | grep -m1 "inspection_robot"')
  ND=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 4 ros2 node list 2>/dev/null' 2>/dev/null | grep -c sim_debug)
  echo "wait#$i model_states=$MS nodes_sim_debug=$ND"
  [ -n "$MS" ] && [ "$ND" -ge 1 ] && break
  sleep 5
done
[ -n "$MS" ] || { echo NOT_READY; exit 1; }
sleep 8
CARPOSE
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do
  wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1
done
docker exec dc-sim-core bash -lc 'rm -f /tmp/trace.jsonl /tmp/tracer.out; nohup python3 /tmp/tracer.py >/tmp/tracer.out 2>&1 & echo TRACER_PID=$!'
sleep 2
echo "MARK_A $(date +%s.%N) task_start_no_obstacle"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"set_params","linear_speed":0.8}' http://127.0.0.1:8000/api/v1/debug >/dev/null
TID=$(wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":4,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4)
echo "drive task: $TID"
sleep 1
echo "MARK_B1 $(date +%s.%N) absolute spawn (1.8,0) while moving -> expect REJECT"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":1.8,"y":0,"name":"t1rej"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 1
echo "-- car pose while driving:"
CARPOSE
echo "MARK_B2 $(date +%s.%N) absolute spawn (4.5,0) while moving -> expect ALLOW + later hold"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":4.5,"y":0,"name":"t2app"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 15
echo "-- car pose (expect held around x=4.0):"
CARPOSE
echo "-- t2app pose (expect 4.5,0,1.0 untouched):"
docker exec dc-sim-core bash -lc 'gz model -i -m t2app 2>/dev/null | sed -n "1,9p"'
echo "-- t1rej absent:"
docker exec dc-sim-core bash -lc 'gz model -i -m t1rej 2>/dev/null | grep -qE "name.*t1rej" && echo T1REJ_PRESENT || echo T1REJ_ABSENT'
echo "MARK_C $(date +%s.%N) estop+rescue"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"estop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"reset_params"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
[ -n "$TID" ] && wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$TID >/dev/null 2>&1
echo ===WAIT_TRACER_END===
sleep 10
docker cp dc-sim-core:/tmp/trace.jsonl /tmp/trace.jsonl >/dev/null 2>&1 || echo CP_FAILED
echo ===TRACER_STDOUT===
docker exec dc-sim-core cat /tmp/tracer.out 2>/dev/null | head -5
echo ===TRACE_SUMMARY===
python3 - <<'PYEOF'
import json
try:
    rows = [json.loads(l) for l in open('/tmp/trace.jsonl')]
except FileNotFoundError:
    print('TRACE MISSING')
    raise SystemExit
t0 = rows[0]['t'] if rows else 0
pose = [r for r in rows if r['k'] == 'pose']
obs = [r for r in rows if r['k'] == 'obs']
ev = [r for r in rows if r['k'] == 'event']
st = [r for r in rows if r['k'] == 'status']
print('== events ==')
for r in ev:
    d = json.loads(r['d'])
    print('t=%6.2f %s | %s' % (r['t']-t0, d.get('level'), d.get('detail','')))
print('== pose (2s stride) ==')
last = -10
for r in pose:
    if r['t'] - last >= 2.0:
        print('t=%6.2f x=%7.3f v=%4.2f' % (r['t']-t0, r['x'], r['v']))
        last = r['t']
print('== debug pillar positions ==')
seen = {}
for r in obs:
    seen.setdefault(r['n'], []).append((round(r['t']-t0,1), r['x'], r['y'], r['z']))
for n, ts in seen.items():
    print(n, '->', ts[:6])
print('== status hold/front_min transitions ==')
prev = None
for r in st:
    key = (r.get('hold'), r.get('fm'))
    if key != prev:
        print('t=%6.2f x=%s hold=%s front_min=%s' % (r['t']-t0, r.get('x'), key[0], key[1]))
        prev = key
PYEOF
echo ===CONTROLLER_LOG===
docker logs dc-sim-core --since 3m 2>&1 | grep -E 'held|ESTOP|task (started|completed|cancelled)|spawn pose|get_entity|REJECT' | tail -15
echo ===DONE===
