#!/usr/bin/env bash
for id in $(wget -qO- http://127.0.0.1:8000/api/v1/tasks | grep -o '"task_id":"[a-f0-9]*"' | cut -d'"' -f4); do
  wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/$id >/dev/null 2>&1
done
echo "tasks: $(wget -qO- http://127.0.0.1:8000/api/v1/tasks)"
echo "health: $(wget -qO- http://127.0.0.1:8000/api/v1/health)"
docker stats --no-stream --format '{{.Name}} {{.CPUPerc}}' dc-sim-core
docker exec dc-sim-core bash -lc 'gz model -l 2>/dev/null | grep -E "^j[0-9]|^t[0-9]|^o[0-9]|^dbg|^zprobe" || echo WORLD_CLEAN'
