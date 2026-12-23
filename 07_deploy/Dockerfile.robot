FROM ros:jazzy-ros-base

SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3-colcon-common-extensions \
    python3-serial \
    ros-jazzy-ament-cmake-python \
    ros-jazzy-sensor-msgs \
    ros-jazzy-ament-cmake \
    ros-jazzy-launch-ros \
    ros-jazzy-slam-toolbox \
    ros-jazzy-nav2-map-server \
    ros-jazzy-robot-state-publisher \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/robot_ws
COPY 04_robot_ws/src ./src
RUN source /opt/ros/jazzy/setup.bash && colcon build --symlink-install

CMD ["bash", "-c", "source /opt/ros/jazzy/setup.bash && source /opt/robot_ws/install/setup.bash && exec ros2 launch bot_bringup robot.launch.py"]
