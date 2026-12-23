#!/usr/bin/env bash
# 一键演示：健康 → 全路线巡检任务 → 异常注入 → 快照 → 视频通道 → 汇总
# 用法（服务器上）: bash /opt/inspection-sim/deploy/server/demo.sh
BASE=http://127.0.0.1:8000/api/v1
pass=0; fail=0
ck() { if [ "$2" = "0" ]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1"; fail=$((fail+1)); fi }

echo "=== 1/6 健康检查 ==="
H=$(wget -qO- -T 5 $BASE/health) && echo "$H"
echo "$H" | grep -q '"status":"ok"'; ck "gateway health" $?

echo "=== 2/6 下发全路线任务（P01→P10）==="
T=$(wget -qO- --header="Content-Type: application/json" --post-data='{"route":"full"}' $BASE/tasks)
echo "$T"
TID=$(echo "$T" | grep -oE '"task_id": *"[^"]+"' | head -1 | sed 's/.*"task_id": *"//; s/"//')
[ -n "$TID" ]; ck "task accepted ($TID)" $?

echo "=== 3/6 巡检进行中（等 90s，浏览器开 /console 可同步观看）==="
sleep 90
D=$(wget -qO- $BASE/tasks/$TID); echo "$D"
echo "$D" | grep -qE '"status":"(running|done)"'; ck "task progressing" $?

echo "=== 4/6 异常注入 thermal(P05) + smoke(P06) ==="
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"thermal","point":"P05","params":{"temp":88},"duration":30}' $BASE/sim/inject >/dev/null
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"smoke","point":"P06","duration":30}' $BASE/sim/inject >/dev/null
echo "injected（事件可在 /console 事件流看到）"

echo "=== 5/6 快照抓取 ==="
sleep 3
wget -qO /tmp/demo_visible.jpg "$BASE/snapshot?cam=visible" && file /tmp/demo_visible.jpg | grep -q JPEG; ck "visible snapshot JPEG" $?
wget -qO /tmp/demo_thermal.png "$BASE/snapshot?cam=thermal" && file /tmp/demo_thermal.png | grep -q PNG; ck "thermal snapshot PNG" $?

echo "=== 6/6 视频通道（WHEP）==="
wget -qS -O /dev/null -T 5 --method=OPTIONS http://127.0.0.1:8889/cam_visible/whep 2>&1 | grep -q "204"; ck "WHEP endpoint alive" $?

echo "=============================="
echo "DEMO RESULT: PASS=$pass FAIL=$fail  (task $TID 可在 /console 观看至完成)"
