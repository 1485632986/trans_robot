#!/usr/bin/env bash
echo ===STALE_TASK_DELETE===
wget -qO- --method=DELETE http://127.0.0.1:8000/api/v1/tasks/589e9e2b 2>&1 | head -2; echo "(delete done)"
echo ===SNAPSHOT===
wget -qO /tmp/snap.jpg "http://127.0.0.1:8000/api/v1/snapshot?cam=visible" && file /tmp/snap.jpg || echo SNAPSHOT_FAIL
echo ===THERMAL===
wget -qO /tmp/therm.png "http://127.0.0.1:8000/api/v1/snapshot?cam=thermal" && file /tmp/therm.png || echo THERMAL_FAIL
echo ===MEDIA_PUBLISHER_NEW===
docker logs dc-media --tail 8 2>&1 | grep -E "publishing|opened" | tail -3
