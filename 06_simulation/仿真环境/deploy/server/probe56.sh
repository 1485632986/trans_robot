#!/usr/bin/env bash
docker exec dc-sim-core bash -c 'source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; timeout 6 ros2 topic echo /scan --once --field ranges 2>/dev/null > /tmp/scan2.txt; python3 - <<PY
import math, re
txt = open("/tmp/scan2.txt").read()
vals = []
for tok in re.findall(r"[-+0-9.eE]+", txt):
    try:
        v = float(tok)
    except ValueError:
        continue
    if math.isfinite(v):
        vals.append(v)
print("total beams:", len(vals))
shorts = [(i, v) for i, v in enumerate(vals) if 0 < v < 0.6]
print("beams under 0.6m:", len(shorts))
for i, v in shorts[:30]:
    ang = -math.pi / 2 + i * (math.pi / 179.0)
    print(f"beam {i:3d} angle {ang:+.3f} rad ({math.degrees(ang):+6.1f} deg) range {v:.3f} m")
PY'
