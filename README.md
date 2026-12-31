# diy-inspection-robot

面向 DIY 室内巡检机器人的轻量单仓工程，使用 V 模型管理需求、设计、集成和验收证据。项目目录位于 `trans_robot`，产品名称为 `diy-inspection-robot`。

**[Gemini 接手入口](GEMINI.md)** · [单机复测 M0～M6](00_docs/07_motor57_rk3588_handoff.md) · [底盘集成与离线回归](00_docs/08_rk3588_integration.md) · [R3 接线图](00_docs/datasheets/57电机/R3/pdf/ISS1-57-bench-wiring-R3.pdf) · [R02 机架](01_hardware/mechanical/frame_r02/README.md) · [进度板](00_docs/05_progress_board.md#motor57-handoff)

此前 Windows 与 RK3588 已完成 J57 单台固定裸轴双向低速点动。2026-12-31 最近一次烧录记录为 [S57 `1.0-speed`：Windows 编译、烧录与空板自检 4/4 通过](08_verification/10_motor57_speed_flash_report.md)，收尾 IDLE/NONE/HZ=0、COM5 已释放。S57 接回 RK3588、动态急停、带载提速、双轮与实车运动待验证；旧版 ROS 无电机串口用例仅适用于 `0.1.1-bench`。

## 硬件与软件基线

| 项目 | 基线 |
| --- | --- |
| 机械 | 3030 欧标铝型材差速底盘 |
| 上位机 | RK3588，运行 ROS 2 与边缘视觉 |
| 下位机 | ESP32-S3，ATK-MWS3S，16 MB Flash / 8 MB PSRAM |
| 驱动 | 两台 57 闭环步进电机，脉冲 + 方向，1.8°，4.0 A |
| 传感器 | 2D 激光雷达（USB-TTL CH340）、USB 摄像头 |
| 开发环境 | Ubuntu 24.04、ROS 2 Jazzy、Gazebo Harmonic；ESP-IDF 5.5 系列 |

已确认单台 [ISS1-57 实物与 10 针接口](00_docs/datasheets/57电机/README.md)，整车仍需逐台核对拨码、轮径、轮距、传动比、GPIO、使能与反馈。历史 RK3588 实测使用 Ubuntu 22.04 宿主和 ARM64 ROS 2 Jazzy 容器。

## 目录职责

| 目录 | 职责 | 对应验证 |
| --- | --- | --- |
| `00_docs/` | 需求、架构、资料索引和迁移清单 | 需求追踪、设计评审 |
| `01_hardware/` | BOM、机械、PCB、供电和接线 | 设计评审、台架 |
| `02_interfaces/` | MCU 串口和云端 MQTT 契约草案 | 接口一致性、SIL |
| `03_firmware/` | ESP-IDF 下位机工程 | 台架、超时和急停 |
| `04_robot_ws/` | 描述、驱动、导航、启动 ROS 包 | SIL、真机集成 |
| `05_edge_bridge/` | 视觉与 MQTT 服务边界 | 端到端验收 |
| `06_simulation/` | 无头世界、启动文件、测试入口；已并入完整仿真栈「仿真环境/」（见 06_simulation/README.md） | SIL |
| `07_deploy/` | x86_64 仿真、ARM64 机载容器和系统服务 | 部署与恢复 |
| `08_verification/` | 四阶段检查表与仓库质量门禁 | 评审至现场验收 |

原 `docs/` 中的 70 个文件已归档到 `00_docs/datasheets/`，原文件内容不变，SHA-256 记录在 `00_docs/04_migration_manifest.json`。安装包、压缩包、固件二进制和刷机缓存仅在本地保留，不推送到 Git；第三方文本保留原编码与换行。不得把供应商示例当作已集成的机器人驱动。

## 常用命令

在 Linux、WSL2 或具备 GNU Make 与 POSIX shell 的终端，从仓库根目录运行。Windows 原生 PowerShell 可直接运行 Python 质量门禁；不要直接用 PowerShell 解释 Makefile 配方。

```sh
make help
make check
make sim-up
make sim-logs
make sim-down
make build-ros
make build-fw
make flash-fw PORT=/dev/ttyACM0
make robot-up
make robot-down
make clean
```

仿真使用 Docker Engine / Docker Desktop 与 Compose v2，默认 `linux/amd64`，主仓的静态场景和 [独立巡检仿真环境](06_simulation/README.md) 有不同的启动入口。机载部署在 RK3588 Linux ARM64 上执行，首次运行前按 `07_deploy/README.md` 配置设备标识。`robot-up` 当前仅发布机器人描述，不会控制电机。

本机 ROS 构建需要先加载 Jazzy 环境及安装 colcon、ament_cmake、launch_ros、robot_state_publisher。固件使用 ESP-IDF 5.5.7；`flash-fw` 会执行实际烧录，必须先备份并显式指定 `PORT`。[ESP32-S3 无电机台架固件](03_firmware/mcu_base/README.md) 已完成 [Windows 串口实板验证](08_verification/05_mcu_bench_report.md)，只计算轮速目标，不配置电机输出或 PSRAM。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r 08_verification/requirements.txt
.\.venv\Scripts\python.exe -X utf8 08_verification/check_repository.py
```

完整的 Schema 和 YAML 检查额外使用 `08_verification/requirements.txt` 中的 Python 依赖。`make clean` 只清理本仓库明确列出的 ROS / ESP-IDF 构建目录。

## V 模型推进

需求与验收指标 → 系统与接口设计 → 硬件/软件实现 → SIL → 台架上电 → 现场端到端验收。每个阶段记录提交号、环境、实测数据、问题单和负责人；需求编号与验证报告必须互相引用。具体需求见 `00_docs/01_prd_and_spec.md`。
