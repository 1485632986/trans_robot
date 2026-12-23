#!/usr/bin/env bash
# probe87: full guard-branch matrix with fixed tracer (ROS-sourced).
CARPOSE() {
  docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once >/tmp/ms.yaml 2>/dev/null'
  docker exec dc-sim-core python3 /tmp/robot_pose.py 2>/dev/null
}
echo ===WAIT_READY===
MS=""
for i in $(seq 1 60); do
  MS=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 8 ros2 topic echo /gazebo/model_states --once 2>/dev/null | grep -m1 "inspection_robot"')
  ND=$(docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash >/dev/null 2>&1; timeout 4 ros2 node list 2>/dev/null' 2>/dev/null | grep -c sim_debug)
  [ -n "$MS" ] && [ "$ND" -ge 1 ] && break
  sleep 5
done
[ -n "$MS" ] || { echo NOT_READY; exit 1; }
echo READY
sleep 8
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do
  wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1
done
docker exec dc-sim-core bash -lc 'rm -f /tmp/trace.jsonl /tmp/tracer.out'
docker exec dc-sim-core bash -lc 'source /opt/ros/humble/setup.bash && nohup python3 /tmp/tracer.py >/tmp/tracer.out 2>&1 & echo TRACER_PID=$!'
sleep 2
echo "MARK_A $(date +%s.%N) drive start"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"set_params","linear_speed":0.8}' http://127.0.0.1:8000/api/v1/debug >/dev/null
TID=$(wget -qO- --header='Content-Type: application/json' --post-data='{"waypoints":[{"x":4,"y":0}]}' http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4)
echo "drive task: $TID"
sleep 1
echo "MARK_B1 $(date +%s.%N) absolute (2.5,0) while fast -> expect REJECT"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":2.5,"y":0,"name":"t1rej"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 1.5
echo "MARK_B2 $(date +%s.%N) ahead 0.5 while fast -> expect AUTO PUSH OUT"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","ahead":0.5,"name":"t2push"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 7
echo "-- car pose (task done?):"
CARPOSE
echo "MARK_B3 $(date +%s.%N) absolute (5.4,0) while idle -> expect ALLOW"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"spawn_obstacle","model":"pillar","x":5.4,"y":0,"name":"t3ok"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 4
echo "-- poses:"
CARPOSE
echo "-- t1rej absent / t2push pushed / t3ok at 5.4:"
docker exec dc-sim-core bash -lc 'gz model -i -m t1rej 2>/dev/null | grep -qE "name.*t1rej" && echo T1REJ_PRESENT || echo T1REJ_ABSENT; gz model -i -m t2push 2>/dev/null | sed -n "4,8p"; gz model -i -m t3ok 2>/dev/null | sed -n "4,8p"'
echo "MARK_C $(date +%s.%N) estop+rescue"
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"estop"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
sleep 2
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"rescue"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
wget -qO- --header='Content-Type: application/json' --post-data='{"action":"reset_params"}' http://127.0.0.1:8000/api/v1/debug >/dev/null
[ -n "$TID" ] && wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$TID >/dev/null 2>&1
echo ===WAIT_TRACER_END===
sleep 14
docker cp dc-sim-core:/tmp/trace.jsonl /tmp/trace.jsonl >/dev/null 2>&1 || echo CP_FAILED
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
print('== events ==')
for r in ev:
    d = json.loads(r['d'])
    print('t=%6.2f %s | %s' % (r['t']-t0, d.get('level'), d.get('detail','')[:110]))
print('== pose (2s stride) ==')
last = -10
for r in pose:
    if r['t'] - last >= 2.0:
        print('t=%6.2f x=%7.3f v=%4.2f' % (r['t']-t0, r['x'], r['v']))
        last = r['t']
print('== debug pillars ==')
seen = {}
for r in obs:
    seen.setdefault(r['n'], []).append((round(r['t']-t0,1), r['x'], r['y'], r['z']))
for n, ts in seen.items():
    print(n, '->', ts[:5])
PYEOF
echo ===CONTROLLER_LOG===
docker logs dc-sim-core --since 3m 2>&1 | grep -E 'held|ESTOP|task (started|completed|cancelled)|spawn pose|get_entity' | tail -12
echo ===DONE===
