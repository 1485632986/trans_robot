# CH340 二维激光雷达驱动

只使用雷达串口。底盘协议库不负责雷达收发；本节点不发布速度、不启动电机控制、不提供里程计或 TF。不要与 Gazebo 在同一 ROS 域同时发布 `/scan`。

## 连接和运行

1. 断电接线，先确认供电、电平和雷达线序。通过 CH340 的 TX/RX 与雷达交叉连接并共地。保留已验证的接线。关闭所有占用串口的上位机。
2. 在 Linux 上先后插拔确认 `ls -l /dev/serial/by-path/`、`lsusb` 和 `udevadm info -q property -n /dev/ttyUSB0`。下例只在确认雷达确为该设备后执行。不要仅凭 CH340 的 VID/PID 选择串口，避免给底盘发启动字节。
3. 在 ROS 2 Jazzy 环境中，从仓库根目录构建。宿主机不是 Ubuntu 24.04 时也可按下文使用 ARM64 容器。确保串口用户有访问权限。

```bash
source /opt/ros/jazzy/setup.bash
cd 04_robot_ws
rosdep install --from-paths src/bot_driver --ignore-src -r -y
colcon build --symlink-install --packages-select bot_driver
source install/setup.bash
ros2 launch bot_driver lidar.launch.py port:=/dev/ttyUSB0
```

默认打开后发送一次启动帧 `54 A0 04 00 00 00 00 5E`。如果雷达已自行输出，追加 `send_start:=false` 以只读监听。串口断开或连续 3 秒无有效整圈会报错退出，排除故障后手动重启。退出释放串口，不保证雷达停转。若需停止转动请断开雷达电源。

另开已加载 ROS 的终端：

```bash
ros2 topic info /scan -v
ros2 topic echo /scan sensor_msgs/msg/LaserScan --qos-reliability best_effort --once
ros2 topic hz /scan
ros2 bag record -o lidar_bench /scan
```

RViz2 的 Fixed Frame 设为 `laser_link`，添加 LaserScan，话题 `/scan`，Reliability 选 Best Effort。回放前先停止实机节点，再执行 `ros2 bag play lidar_bench`。

## ARM64 容器

网络正常时可从仓库根目录构建项目镜像。默认 Compose 不映射实机设备；下例只映射雷达，不影响现有服务。

```bash
docker build -f 07_deploy/Dockerfile.robot -t diy-inspection-robot/robot:dev .
docker run --rm -it --name lidar-bench --network none \
  --device=/dev/ttyUSB0:/dev/lidar diy-inspection-robot/robot:dev \
  bash -c 'source /opt/robot_ws/install/setup.bash && ros2 launch bot_driver lidar.launch.py port:=/dev/lidar'
```

另开终端，在同一容器里运行 `docker exec lidar-bench bash -c 'source /opt/ros/jazzy/setup.bash && ros2 topic hz /scan'`。此处使用隔离网络，在其他容器或其他主机上无法直接发现该话题。

下面的原始 ARM64 驱动快照不含后续包边界修正及建图服务。复现实测请优先使用[新台架镜像及点云查看器](../bot_nav/README.md)。仅回归旧版时用下例，已加载时跳过第一行，同样要先核实设备路径。

```bash
docker load -i lidar-jazzy-arm64.tar
docker run --rm -it --name lidar-bench --network none \
  --device=/dev/ttyUSB0:/dev/lidar trans-robot-lidar:bench-20261223 \
  ros2 launch bot_driver lidar.launch.py port:=/dev/lidar
```

## 扫描约定

- 设备协议参考 [供应商示例](../../../00_docs/datasheets/2D雷达/示例文件/使用手册.md)。230400、8N1；47 字节测量包，12 点，CRC8 多项式 0x4D。坏包、明显跳角或时间断裂会丢弃不完整圈。启动前后的零碎数据不拼成整圈。
- 输出 `sensor_msgs/msg/LaserScan`，默认 `/scan`，传感器 QoS。按后方切圈，默认 600 个等宽格中心从 -179.7° 到 +179.7°，正前方为 X、左侧为正角。距离单位米，置信度作为强度；同格保留最近有效点。缺测、零值和范围外为 NaN，不插值、不直接推断空闲。全无效圈不发。
- [配置文件](config/lidar.yaml) 中的 0.05–8.0 m 是台架过滤参数，不是额定量程。用 `params_file:=/绝对路径/lidar.yaml` 覆盖，重启生效。默认按原始角度顺时针增加处理。装车前实测前、左、右三处靶标；若左右相反，核对安装方向与 `clockwise`。零位偏转和位置偏置应写入实测的 `base_link → laser_link`，不要假定与仿真外参相同。
- `scan_time` 用设备 16 位毫秒计数和后方过零点估算，处理 65535 → 0 回绕。`header.stamp` 为数组第一个格的估计采集时间，使用接收端 ROS 时钟，未消除 USB/网络延迟。顺时针时按 ROS 正角顺序反排，`time_increment` 为负，逆时针则为正。移动建图前请验证下游对时间方向和运动补偿的支持。硬件节点不使用仿真时钟。

## 测试与台架证据

纯 Python 协议回归在 `04_robot_ws/src/bot_driver` 执行 `python -m unittest discover -s test -p test_lidar.py -v`。Linux ROS 环境在构建并加载工作空间后执行：

```bash
colcon test --packages-select bot_driver
colcon test-result --verbose
```

2026-12-23，基于主仓 `751f8d6` 的本地改动。未向底盘、Gazebo 发布运动指令。

| 验证 | 记录 |
| --- | --- |
| Windows COM4 调位后原始流 | 30.004 s，10,815 个测量包，CRC 错误 0，129,780 个点，其中 120,340 个非零，设备计时 65535 → 2 ms |
| 离线解码 | 后方切圈 209 圈，平均 7.003 Hz，600 格中有效格数中位数 547；未拼接首尾残圈 |
| 同取末 8 秒对照 | 原始 100°–120° 非零比例约 27.4% → 95.2%，15°–25° 非零距离中位数 85 → 1072 mm，仍有近点。换位置与旋转同时发生，不能据此标定零位或证明无盲区 |
| RK3588 Ubuntu 22.04，Docker 内 ARM64 Jazzy | 4 包构建成功；协议单测 6 项、Linux PTY 到 ROS 订阅测试 1 项，以及原底盘 SIL-003～005 回归通过 |
| 实时 COM4 → SSH → 板端 PTY → 独立 ROS 订阅端 | 正式 launch 录得 167 帧，约 7.004 Hz，有效格数 555–568，中位数 563；停流后无旧帧重发，3 s 超时退出，MCAP 可回放 |
| 离线台架镜像复测 | 同链路再录得 62 帧，约 7.004 Hz；镜像导出文件 `lidar-jazzy-arm64.tar` 的 SHA-256 为 `d9385bbd6fe842bb330afda439f8b488630a3b09cdbc248ab3d477d4aaf98045` |

## RK3588 USB 直连复测（2026-12-23）

- 首次直连：实机录包和独立订阅均为 1,051 帧，149.924 s，7.004 Hz，有效格中位数 599/600，最大接收间隔 153 ms。期间记录中的 USB 断连和整机重启均已由操作者确认是手动操作，不作为故障统计。
- 手动重启后：同一物理端口，静听无数据，发送一次启动帧。启动后的 15.006 s 共 5,407 包、CRC 错误 0，启动期丢弃 2 个不完整圈。随后只读 75.007 s，27,034 包，CRC 错误 0，设备计时回绕一次。原版 523 圈，另有一次相邻包 94.42° → 94.40° 的微小回退。现仅对包首 ≤ 0.02° 的重叠沿用上一点相位，保持同格取近；同一原始流回放得到 524 圈，未丢圈。断包和明显反跳仍丢弃残圈。
- 新版独立 ROS 订阅转发 977 帧，见[实时查看和静止建图](../bot_nav/README.md)。已完成协议单测 7 项、Linux PTY / ROS 集成 1 项。再次上电仍需手动启动；未做长时间供电、标靶、装车位姿、定位或防撞验收。
