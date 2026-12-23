#!/usr/bin/env bash
# =====================================================================
# sim-core entrypoint
#   1. source ROS 2 Humble
#   2. build the mounted workspace (sim/src) if any package exists
#   3. optional software-rendering fallback (no GPU / no nvidia runtime)
#   4. start Gazebo via sim_core.launch.py under a virtual X display
# =====================================================================
set -e

# --- ROS 2 Humble environment ---------------------------------------
source /opt/ros/humble/setup.bash

# Make the bundled models (sim/models) visible to Gazebo so that world
# files and spawnable models resolve without extra env files.
export GAZEBO_MODEL_PATH="/ros_ws/sim/models:${GAZEBO_MODEL_PATH:-}"

cd /ros_ws

# --- Build mounted ROS 2 packages (optional) -------------------------
# The image stays generic: if no package.xml exists under sim/src the
# container still boots in Gazebo-only mode; otherwise the workspace is
# rebuilt (incremental) on every start with symlink install.
if find sim/src -maxdepth 3 -name package.xml -print -quit 2>/dev/null | grep -q .; then
    echo "[entrypoint] package.xml found under sim/src -> colcon build --symlink-install"
    colcon build --symlink-install
    source install/setup.bash
else
    echo "[entrypoint] no package.xml under sim/src -> skip colcon build"
    if [ -f install/setup.bash ]; then
        # Overlay left over from a previous build inside this container.
        source install/setup.bash
    fi
fi

# --- Rendering mode --------------------------------------------------
# Fallback path when the container has NO GPU / no nvidia runtime:
# LIBGL_ALWAYS_SOFTWARE=1 forces Mesa llvmpipe (CPU) rendering. Camera
# sensors keep publishing /cam_visible/image_raw, just slower. Enabled
# with USE_SOFTWARE_RENDER=1 in docker-compose environment.
if [ "${USE_SOFTWARE_RENDER:-0}" = "1" ]; then
    echo "[entrypoint] USE_SOFTWARE_RENDER=1 -> LIBGL_ALWAYS_SOFTWARE=1 (llvmpipe software rendering, no nvidia runtime required)"
    export LIBGL_ALWAYS_SOFTWARE=1
fi

# --- Start the simulation stack --------------------------------------
# Start Xvfb directly instead of the xvfb-run wrapper: the wrapper's arg
# handling and auth steps proved fragile as PID 1, and its child launch
# died silently twice. Xvfb + DISPLAY + exec is fully observable.
#
# Stale-lock cleanup: a docker restart SIGTERMs the previous Xvfb without
# cleanup, leaving /tmp/.X99-lock and the socket behind; a new Xvfb then
# refuses display :99 ("server already active") and gzserver loses
# rendering. Remove both before starting.
export PYTHONUNBUFFERED=1
XVFB_DISPLAY=":99"
XVFB_NUM="${XVFB_DISPLAY#:}"
rm -f "/tmp/.X${XVFB_NUM}-lock" "/tmp/.X11-unix/X${XVFB_NUM}"
# 1920x1080 matches common browser windows; noVNC (resize=scale) then
# fills the user's window nicely instead of 1:1 top-left with black bars.
Xvfb "${XVFB_DISPLAY}" -screen 0 1920x1080x24 -nolisten tcp &
for _ in $(seq 1 20); do
    [ -S "/tmp/.X11-unix/X${XVFB_NUM}" ] && break
    sleep 0.5
done
# Seed the Gazebo client window geometry so gzclient opens maximized on
# the remote screen (Gazebo persists real geometry here after first use).
mkdir -p /root/.gazebo
cat > /root/.gazebo/gui.ini <<'EOF'
[geometry]
x=0
y=0
width=1920
height=1060
maximized=true
EOF
export DISPLAY="${XVFB_DISPLAY}"
echo "[entrypoint] Xvfb ready on ${XVFB_DISPLAY}; starting ros2 launch"
# NOTE: the native Gazebo GUI (gzclient) + x11vnc + websockify are
# supervised by sim_core.launch.py (ExecuteProcess with respawn=True).
# A bash supervisor here deadlocked on a blocked SIGCHLD — see the
# launch file comments before touching this again.

exec ros2 launch sim_core sim_core.launch.py
