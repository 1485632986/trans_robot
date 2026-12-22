# ROS 2 工作空间

四个包均采用 `ament_cmake`，初始状态可被 colcon 发现；仅 `bot_description` 和 `bot_bringup` 安装示意描述与启动文件。`bot_driver`、`bot_nav` 目前只安装空配置目录，不包含驱动或导航节点。

```sh
source /opt/ros/jazzy/setup.bash
make build-ros
source 04_robot_ws/install/setup.bash
ros2 launch bot_bringup robot.launch.py
```

URDF 是用于走通描述发布的单刚体示意，尺寸不是实测设计，尚无轮组、传感器、惯量和运动关节。`package.xml` 中 maintainer 是占位地址，`UNLICENSED` 表示尚未设置开源授权；发布前由项目负责人补齐。
