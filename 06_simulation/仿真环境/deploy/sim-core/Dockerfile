# =====================================================================
# sim-core: ROS 2 Humble + Gazebo 11 simulation core for the inspection
# robot digital-twin project (docs/design.md, plan A).
#
# Build context MUST be the repository root (the directory containing
# deploy/ and sim/), because the entrypoint is copied from
# deploy/sim-core/entrypoint.sh:
#
#   docker build -f deploy/sim-core/Dockerfile -t sim-core:latest .
#
# sim/src (ROS packages), sim/world and sim/models are bind-mounted into
# /ros_ws/sim/... by docker-compose; this image itself stays generic.
# =====================================================================
FROM ros:humble-ros-base

# USE_CN_MIRROR=1 -> switch apt (Ubuntu archive) to Tsinghua mirror and
# pip to TUNA's PyPI index. NOTE: ros:humble-ros-base is based on Ubuntu
# 22.04 (jammy), not focal: the codename is therefore kept from
# /etc/os-release and only the mirror host is rewritten (a literal
# "focal" rewrite would break apt on this image).
ARG USE_CN_MIRROR=0
ARG DEBIAN_FRONTEND=noninteractive

ENV TZ=Asia/Shanghai \
    ROS_DOMAIN_ID=42

# Keep container clock in Asia/Shanghai as required by the deployment.
RUN ln -fs /usr/share/zoneinfo/Asia/Shanghai /etc/localtime \
    && echo "Asia/Shanghai" > /etc/timezone

# Optional mirror switch (only when USE_CN_MIRROR=1).
RUN if [ "${USE_CN_MIRROR}" = "1" ]; then \
        CODENAME="$(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME:-jammy}")"; \
        sed -i -e 's|http://archive.ubuntu.com/ubuntu/|https://mirrors.tuna.tsinghua.edu.cn/ubuntu/|g' \
               -e 's|http://security.ubuntu.com/ubuntu/|https://mirrors.tuna.tsinghua.edu.cn/ubuntu/|g' \
               /etc/apt/sources.list; \
        sed -i -e 's|http://packages.ros.org/ros2/ubuntu|https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu|g' \
               /etc/apt/sources.list.d/ros2*.list 2>/dev/null || true; \
        echo "[dockerfile] apt mirror switched to TUNA (${CODENAME}), ros2 -> TUNA"; \
    fi

# ROS 2 / Gazebo stack plus headless-rendering and tooling packages:
#  - ros-humble-gazebo-ros-pkgs : pulls in Gazebo 11 + gazebo_ros plugins
#    (diff_drive, ray_sensor, camera used by robot.xacro)
#  - robot-state-publisher + xacro : robot model pipeline (URDF/xacro -> TF)
#  - cv-bridge + image-transport : camera image pipeline for bridge nodes
#  - ffmpeg : stream generation / debugging (mediamtx pipeline)
#  - xvfb : virtual X display for headless rendering
#  - mesa-utils : glxinfo for render troubleshooting
#  - tzdata : timezone database
#  - python3-pip + colcon : defensive additions so pip/colcon always exist
RUN apt-get update && apt-get install -y --no-install-recommends \
        ros-humble-gazebo-ros-pkgs \
        ros-humble-robot-state-publisher \
        ros-humble-xacro \
        ros-humble-cv-bridge \
        ros-humble-image-transport \
        ffmpeg \
        xvfb \
        mesa-utils \
        tzdata \
        python3-pip \
        python3-colcon-common-extensions \
    && rm -rf /var/lib/apt/lists/*

# Python dependencies for the sim-side bridge / injector tooling.
# paho-mqtt is pinned to 1.6.1 to keep the classic v1 client API
# (mqtt.Client(...)) that the bridge node scripts are written against.
RUN if [ "${USE_CN_MIRROR}" = "1" ]; then \
        PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"; \
    else \
        PIP_INDEX_URL="https://pypi.org/simple"; \
    fi; \
    pip3 install --no-cache-dir -i "${PIP_INDEX_URL}" \
        paho-mqtt==1.6.1 \
        pyyaml \
        pillow \
        numpy

# Workspace layout inside the container. docker-compose bind-mounts the
# repository into /ros_ws/sim/... (sim/src, sim/world, sim/models); the
# mkdir keeps the image usable even when started without any mounts.
RUN mkdir -p /ros_ws/sim/src /ros_ws/sim/world /ros_ws/sim/models

# Native Gazebo GUI (gzclient) exposed to the browser via noVNC: the user
# inserts models / drags obstacles / tests the robot in the full GUI.
RUN apt-get update -qq \
    && apt-get install -y -qq --no-install-recommends \
       x11vnc novnc websockify x11-apps \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /ros_ws

# Launch-time entrypoint: builds the mounted workspace (if any) and then
# starts Gazebo via sim_core.launch.py under Xvfb.
COPY deploy/sim-core/entrypoint.sh /ros_ws/entrypoint.sh
RUN chmod +x /ros_ws/entrypoint.sh

ENTRYPOINT ["/ros_ws/entrypoint.sh"]
