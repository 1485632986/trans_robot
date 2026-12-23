# 二维实机扫描与静止建图

`mapping.launch.py` 只订阅现有的 `/scan`。不打开串口，不下发速度，不启动 Nav2 导航或底盘。静止模式仅用于验证设备、坐标链路和栅格生成，禁止装车运动时使用。

## 在 RK3588 复现

板端已加载离线镜像 `trans-robot-lidar:slam-20261223`（ARM64 Jazzy，ID `7d1a3bbcd25d`），工作空间为 `/opt/robot/install`。以下在 RK3588 的 Bash 中执行。重新构建项目 `07_deploy/Dockerfile.robot` 时工作空间为 `/opt/robot_ws/install`，需相应更换镜像和路径并先加载工作空间。

1. 按[驱动说明](../bot_driver/README.md)确认物理接口、VID/PID、串口归属和空闲状态。不要单靠 `ttyUSB0` 猜测；同型号 CH340 也可能接的是底盘。使用独立容器，确保雷达静止、扫描平面无遮挡。

```bash
ls -l /dev/serial/by-path/
udevadm info -q property -n /dev/ttyUSB0
fuser -v /dev/ttyUSB0
```

2. 核实后启动。以下按本次结束时雷达仍在出数的状态只读打开。若刚上电且尚未启动，改成 `send_start:=true` 发送一次启动帧。没有完整扫描时节点会退出，查看日志确认。

```bash
docker run -d --rm --init --name lidar-bench --network none --pull=never \
  --device=/dev/ttyUSB0:/dev/lidar trans-robot-lidar:slam-20261223 \
  ros2 launch bot_driver lidar.launch.py port:=/dev/lidar send_start:=false
docker logs --tail 10 lidar-bench
```

3. 在 Windows 项目根目录的 PowerShell 中执行以下命令查看实时点云。需 Python 3、Tk 和 OpenSSH；SSH 按提示登录，首次连接须核实主机指纹。只经 SSH 传输订阅数据，不开放网络端口。缩放不改变采集范围；角度相对雷达零位。关闭窗口后若管道仍运行，按 Ctrl+C。

```powershell
ssh -T root@192.168.3.177 "docker exec lidar-bench bash -c 'source /opt/robot/install/setup.bash && python3 -m bot_driver.scan_stream'" | python 08_verification/lidar_view.py
```

也可将同一条 SSH 命令的输出经 `Set-Content -Encoding ascii scan.ndjson` 保存至新文件，再执行 `python 08_verification/lidar_view.py --replay scan.ndjson`。这是简化的显示流（弧度、毫米、纳秒、缺测为 null），不能代替完整 ROS 录包。

4. 在 RK3588 运行下列命令，单独启动静止建图，保持前台运行。仅本模式发布固定 `bench_odom → laser_link`，以雷达为基准，SLAM Toolbox 发布 `map → bench_odom`。不做扫描匹配及回环，不能估计运动。

```bash
docker exec -it lidar-bench bash -c 'source /opt/robot/install/setup.bash && exec ros2 launch bot_nav mapping.launch.py stationary_bench:=true'
```

5. 另开板端终端保存地图。将下面的目标目录换成新目录，停止容器前先导出。可选：从项目根目录将 [验收脚本](../../../08_verification/check_stationary_map.py) 复制到板端，执行 `docker cp check_stationary_map.py lidar-bench:/tmp/`，再在容器中加载工作空间并运行 `python3 /tmp/check_stationary_map.py`。要求扫描递增且新鲜，坐标链路连通，地图中有空闲和占用格。

```bash
docker exec lidar-bench bash -c 'source /opt/robot/install/setup.bash && cd /tmp && ros2 run nav2_map_server map_saver_cli -f bench --ros-args -p save_map_timeout:=6.0'
mkdir bench-result
docker cp lidar-bench:/tmp/bench.pgm bench-result/
docker cp lidar-bench:/tmp/bench.yaml bench-result/
```

6. 在前台建图窗口按一次 Ctrl+C。退出查看器，然后执行 `docker stop -s SIGINT -t 10 lidar-bench` 释放串口。退出驱动不保证雷达停转；本流程不安装开机服务。

## 验收记录与装车条件

2026-12-23，RK3588 USB 直连，独立网络。四包构建完成，驱动测试汇总零失败。实时查看流 977 个不同时间戳，139.381 s，7.002 Hz，有效格数 593–600/600，中位数 598，最大消息时间戳间隔 147.2 ms。最近回波中位数 114 mm，方向约 −153°，需查验实物，不能直接屏蔽。

- 首次验收独立收到 70 条扫描、9 条地图消息，TF 连通。38 × 28 格、0.05 m/格；占用 75、空闲 302、未知 687。Nav2 map_server 在另一隔离容器重新发布，PGM 逐格对照 1,064 格相同。
- 最终镜像不挂载构建目录复测，同样收到 70 条扫描、9 条地图，TF 连通。第二次实测占用 75、空闲 301、未知 688；两次独立采样无需逐格相同。
- 默认 `ros2 launch bot_nav mapping.launch.py` 不发布固定 TF。无外部坐标变换时实测 `/tf_static` 发布者为 0，扫描被消息过滤器丢弃，不能用于移动建图。

**下一步**：雷达固定且水平，先清理扫描平面内的临近遮挡。用卷尺从旋转中心量到竖直平板，在拟定车头、左、右逐次放置（例如 0.50 m，确保无遮挡），每次保持 5 秒，记录零位偏差、左右符号与距离误差。再量取安装位姿，提供 `base_link → laser_link` 和真实、连续、同一时钟的 `odom → base_link`。先录包校验运动与扫描的时序（含负 `time_increment`），再做低速移动、回到起点和地图重叠检查。未验收前不启动导航或实车运动。
