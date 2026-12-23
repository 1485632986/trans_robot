# 系统架构与模块责任

状态：设计草案。接口详见 `02_interfaces/`；硬件尺寸、电气参数未冻结。

```mermaid
flowchart LR
    Cloud[巡检平台] <-->|MQTT 契约| Gateway[05 mqtt_gateway]
    Camera[USB 摄像头] --> Vision[05 vision_service]
    Vision --> Gateway
    Gateway <--> Bringup[ROS 2 任务与状态]
    Lidar[2D 雷达 / CH340] --> Driver[bot_driver]
    Driver -->|/scan| Nav[bot_nav / SLAM Toolbox]
    Nav -->|/map| Grid[二维占用栅格]
    Driver <-->|串口草案| MCU[ESP32-S3]
    MCU -->|脉冲 / 方向，待实现| Motor[两路闭环步进驱动器]
    Stop[独立硬件急停回路] --> Motor
    Sim[Gazebo Harmonic] -.替代物理设备.-> Driver
```

| 模块 | 输入 / 输出 | 当前实现 |
| --- | --- | --- |
| bot_description | 几何与 TF | 示意 URDF，尺寸待确认 |
| bot_driver | 串口、轮速、里程计、雷达数据 | CH340 雷达独立发布 `/scan`；已有底盘串口协议库，实车轮速和里程计待接入 |
| bot_nav | 扫描、TF / 栅格地图 | [SLAM Toolbox](../04_robot_ws/src/bot_nav/README.md) 静止链路与地图存取已验证；移动建图和 Nav2 规划控制未验证 |
| bot_bringup | 模式和配置 / 启动组合 | 仅 robot_state_publisher |
| mcu_base | 速度与停止 / 状态与故障 | 仅启动日志，无电机控制 |
| vision_service | 图像 / 识别事件 | 目录占位，模型不入仓 |
| mqtt_gateway | 巡检消息 / 状态、告警、回执 | 目录占位，无网络连接 |
| simulation | 世界 / 仿真时钟 | 静态场景、时钟桥接 |

## 数据与故障处理设计

- ROS 层区分系统时间和仿真时间。串口序号、任务 ID、消息 ID 用于关联；遥测不能作为命令执行成功的替代证据。
- MCU 本地看门狗、驱动器故障输入和失联停止独立于云端。心跳超时初始提案为 500 ms，须结合链路抖动和停车距离评审；尚未实现。
- 机器人上电默认不使能电机。运行准入需具备有效接线、急停验证、驱动器配置和台架证据。
- RK3588 视觉加速与模型部署后续单独配置；ROS 基础容器不包含 RKNN 驱动或推理环境。

## 环境选择依据

本仓库选用 Ubuntu 24.04 / ROS 2 Jazzy 与 Gazebo Harmonic；这是模板选择，不要求更改当前 Windows 系统。参考官方资料：

- ROS 镜像定义：<https://github.com/docker-library/official-images/blob/master/library/ros>
- ROS 与 Gazebo 配对：<https://gazebosim.org/docs/harmonic/ros_installation/>
- ESP-IDF 5.5 工具：<https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/api-guides/tools/idf-py.html>

发布前记录实际镜像 digest、SDK 版本和配置；当前镜像标签不是不可变发布基线。
