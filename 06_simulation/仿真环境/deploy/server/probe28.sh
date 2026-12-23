#!/usr/bin/env bash
echo ===INJECT_THERMAL_FOR_VISUAL_QA===
wget -qO- --header="Content-Type: application/json" --post-data='{"type":"thermal","point":"P05","params":{"temp":88},"duration":30}' http://127.0.0.1:8000/api/v1/sim/inject >/dev/null; echo sent
sleep 6
echo ===STABILITY_SNAPSHOT===
for c in dc-sim-core dc-gateway dc-mqtt dc-media; do
  RC=$(docker inspect $c | grep '"RestartCount"' | head -1 | grep -oE '[0-9]+')
  echo "$c restarts=$RC"
done
docker stats --no-stream --format "{{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}" 2>/dev/null | grep dc- || docker stats --no-stream | head -6
