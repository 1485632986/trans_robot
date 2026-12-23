#!/usr/bin/env bash
echo ===XACRO_ODOM_SOURCE===
grep -n odometry_source /ros_ws/sim/models/robot/robot.xacro 2>&1
echo ===XACRO_MD5===
md5sum /ros_ws/sim/models/robot/robot.xacro 2>&1
echo ===WS_SRC===
ls /ros_ws/src 2>&1
echo ===LAUNCH_SPAWN_ARGS===
grep -n "spawn\|-file\|-topic\|robot_xacro\|odometry" /ros_ws/src/sim_core/launch/sim_core.launch.py 2>&1 | head -12
echo ===SCAN_SECTOR_NOW===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic echo /scan --once --field ranges 2>/dev/null > /tmp/scan3.txt; python3 - <<PY
import math, re
txt = open("/tmp/scan3.txt").read()
vals = []
for tok in re.findall(r"[-+0-9.eE]+", txt):
    try: v = float(tok)
    except ValueError: continue
    if math.isfinite(v): vals.append(v)
print("beams:", len(vals))
shorts = [(i,v) for i,v in enumerate(vals) if 0 < v < 0.5]
print("beams under 0.5m:", len(shorts))
for i,v in shorts[:40]:
    ang = -math.pi/2 + i*(math.pi/179.0)
    print(f"beam {i:3d} ang {ang:+.2f} rad ({math.degrees(ang):+6.1f} deg) r={v:.3f}")
PY'
echo ===STATUS_NOW===
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 5 ros2 topic echo /sim/status --once 2>/dev/null | sed -n "1,10p"'
