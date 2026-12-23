#!/usr/bin/env bash
# 稳定性浸泡测试：连续 3 个全路线任务（P01→P10）+ 每轮资源检查点
BASE=http://127.0.0.1:8000/api/v1
echo "[soak] start $(date +%F' '%T)"
for i in 1 2 3; do
  T=$(wget -qO- --header="Content-Type: application/json" --post-data='{"route":"full"}' $BASE/tasks)
  TID=$(echo "$T" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
  echo "[soak] task $i/3 started: $TID at $(date +%T)"
  done_flag=0
  for w in $(seq 1 24); do
    sleep 15
    D=$(wget -qO- $BASE/tasks/$TID 2>/dev/null)
    case "$D" in
      *'"status":"done"'*) echo "[soak] task $i done $(echo "$D" | grep -oE '"progress":[0-9.]+') at $(date +%T)"; done_flag=1; break;;
      *'"status":"failed"'*) echo "[soak] task $i FAILED at $(date +%T)"; done_flag=1; break;;
    esac
  done
  [ "$done_flag" = "0" ] && echo "[soak] task $i TIMEOUT"
  echo "[soak] resources after task $i:"
  for c in dc-sim-core dc-gateway dc-mqtt dc-media; do
    RC=$(docker inspect $c | grep '"RestartCount"' | head -1 | grep -oE '[0-9]+')
    M=$(docker stats --no-stream --format "{{.Name}} {{.MemUsage}}" | grep "^$c ")
    echo "  $c restarts=$RC mem=$M"
  done
done
echo "[soak] snapshot files total: $(docker exec dc-sim-core sh -c 'ls /ros_ws/snapshots | wc -l')"
echo "[soak] end $(date +%F' '%T)"
