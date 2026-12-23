# ROS 2 工作空间

四个包均采用 `ament_cmake`。`bot_driver` 提供 [CH340 实机激光雷达节点](src/bot_driver/README.md) 和底盘协议库。`bot_nav` 提供 [SLAM Toolbox 启动与静止台架验证](src/bot_nav/README.md)。雷达和建图单独启动，默认的 `bot_bringup` 不打开串口。

```sh
source /opt/ros/jazzy/setup.bash
make build-ros
source 04_robot_ws/install/setup.bash
ros2 launch bot_bringup robot.launch.py
```

URDF 是用于走通描述发布的单刚体示意，尺寸不是实测设计，尚无轮组、传感器、惯量和运动关节。`package.xml` 中 maintainer 是占位地址，`UNLICENSED` 表示尚未设置开源授权；发布前由项目负责人补齐。
