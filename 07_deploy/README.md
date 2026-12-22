# 仿真与机载部署模板

## x86_64 仿真

在具备 Compose v2 的 Docker 环境，从仓库根目录运行 `make sim-up`、`make sim-logs`、`make sim-down`。Compose 使用 `linux/amd64`。镜像启动 Gazebo Harmonic 的无头静态场景、仿真时钟桥接以及机器人描述发布；没有 GUI、运动插件、雷达模型或 Nav2 配置。

## RK3588 ARM64

宿主需为兼容 Ubuntu 24.04 / Docker 的 ARM64 Linux。`make robot-up` 当前只启动 `robot_state_publisher`，不挂载物理设备，不接通电机。视觉、MQTT 与板卡 GPU/NPU 驱动尚待单独集成。

1. 填写 BOM、供电、引脚和台架表；先完成急停验证。
2. 使用 `udevadm info --attribute-walk --name=/dev/ttyUSB0` 等命令记录真实 VID/PID、序列号或物理 USB 路径。CH340 型号不能唯一识别两台同类设备。
3. 修改并核对 `udev/99-inspection-robot.rules` 后才复制到 `/etc/udev/rules.d/`，再由管理员执行 `udevadm control --reload-rules` 和 `udevadm trigger`。当前规则全部注释，不会产生设备别名。
4. 驱动实现后，在受 Git 忽略的 `07_deploy/docker-compose.robot.local.yml` 中配置实际设备和本机参数，并显式使用两份 Compose 文件运行。默认 Make 入口不自动加载该覆盖文件。
5. 外部 ROS 联调需要有意识地调整 `ROS_DOMAIN_ID` 与 `ROS_AUTOMATIC_DISCOVERY_RANGE`；默认限制为 LOCALHOST。

```sh
docker compose -f 07_deploy/docker-compose.robot.yml -f 07_deploy/docker-compose.robot.local.yml config
docker compose -f 07_deploy/docker-compose.robot.yml -f 07_deploy/docker-compose.robot.local.yml up -d --build
```

## systemd

`systemd/inspection-robot.service` 假设项目部署在 `/opt/diy-inspection-robot`，存在 `robot` 用户和组，且该用户有 Docker 使用权限，Docker CLI 位于 `/usr/bin/docker`。管理员应先验证上述假设，手动完成镜像构建和前台试运行，再安装服务；本仓库整理操作不安装或启用服务。

如果采用本地 Compose 覆盖文件，也必须同步修改服务中的 ExecStart/ExecStop。保留启动日志、镜像 digest、Git 提交号、系统版本和配置版本，作为现场验收证据。
