# 00_docs/05_progress_board.md · 共享进度板

> 主仓级集成进度看板：记录跨目录、跨子项目的集成里程碑与待办。
> 各子项目自身的详细进度仍以目录内的单一事实源为准（如 `06_simulation/仿真环境/status.md`）。
> 约定：完成阶段性工作后在表格顶部追加一行；状态 ✅ 完成 / 🚧 进行中 / ⏸ 待启动 / ❌ 受阻；负责人署名或写 lead。

| 日期 | 事项 | 负责人 | 状态 | 产出 / 备注 |
| --- | --- | --- | --- | --- |
| 2026-12-23 | 巡检小车：从静止台架到移动建图与路线规划 | Gemini（待接手） | ⏸ | [开发交接与验收顺序](#lidar-handoff)：先完成标靶与安装外参，再接入里程计。当前只有静止地图，不能据此启动实车导航 |
| 2026-12-23 | 静止台架点云与栅格地图 | lead | ✅ | [实机记录](../04_robot_ws/src/bot_nav/README.md)：977 帧实时扫描，SLAM Toolbox 发布地图，独立回读 1,064 格一致；移动建图、定位与路线规划待验 |
| 2026-12-23 | CH340 二维雷达 ROS 2 驱动 | lead | ✅ | [驱动与台架记录](../04_robot_ws/src/bot_driver/README.md)：RK3588 USB 直插 1,051 帧；手动重启后重新启动雷达并完成 75 秒复测，装车坐标待验 |
| 2026-12-23 | 仿真子项目「仿真环境」整体并入 `06_simulation/`（Gazebo11+ROS2Humble+网关+MQTT+视频完整栈） | lead | ✅ | 新增 `06_simulation/README.md`；主仓 README 目录职责表同步更新 |
| 2026-12-23 | 服务器凭据脱敏（rules.md A5：agent.md / rules.md / deploy/deploy.ps1） | lead | ✅ | 真实凭据仅内网渠道分发，不入公网仓库 |
| 2026-12-23 | 建立本共享进度板（00_docs/05_progress_board.md） | lead | ✅ | 后续集成事项在此登记 |
| — | 骨架（worlds/launch/tests）与「仿真环境」完整栈的 launch/包结构统一评估 | 待认领 | ⏸ | 建议先完成平台↔仿真端到端对接 |
| — | `07_deploy/docker-compose.sim.yml` 与 `仿真环境/deploy/docker-compose.yml` 编排边界梳理 | 待认领 | ⏸ | 两套 compose 并存，先明确使用场景 |

<a id="lidar-handoff"></a>

## Gemini 开发交接：巡检小车二维雷达（2026-12-23）

**先确认代码齐全。** 本次交接基于 `main` 的 `751f8d6` 开发，驱动、建图配置、测试和文档随本交接记录一起提交。接手前先执行 `git status --short -uall`，保留本地改动；同步 `origin/main` 后核对下方代码入口。原始录包、地图文件及板端 Docker 镜像不在 Git 仓库内。

### 已验证到哪里

- **实机数据**：[CH340 驱动](../04_robot_ws/src/bot_driver/README.md) → `/scan`（`LaserScan`，`laser_link`，Best Effort）→ [Windows 点云查看器](../08_verification/lidar_view.py)。重启后 75 秒直读 27,034 包、CRC 错误 0；包边界 0.02° 重叠修正后同一原始流回放 524 圈、丢圈 0。新版实时订阅 977 帧，7.002 Hz，有效格中位数 598/600。
- **静止地图**：[启动与复现步骤](../04_robot_ws/src/bot_nav/README.md) · [启动文件](../04_robot_ws/src/bot_nav/launch/mapping.launch.py) · [验收脚本](../08_verification/check_stationary_map.py)。独立镜像复测收到 70 条扫描、9 条地图，TF 连通；首次保存的 38 × 28 格地图（5 cm/格）经独立回读逐格一致。仅 `stationary_bench:=true` 发布固定 `bench_odom → laser_link`，关闭扫描匹配及回环，**不得用于移动建图**。默认模式缺少外部 TF 时会丢弃扫描。
- **环境**：RK3588（`192.168.3.177`）为 Ubuntu 22.04，Docker 内 ARM64 ROS 2 Jazzy，已验证镜像 `trans-robot-lidar:slam-20261223`（`7d1a3bbcd25d`）。上次结束时容器已停、串口已释放，未设自启动；USB 断连及整机重启均为人工操作。再次启动前核对物理端口、串口归属和占用，上次为 `/dev/ttyUSB0`，230400 8N1。仿真机（`192.168.3.189`，Humble）与实机隔离，避免同域重复发布 `/scan`。凭据另行提供。
- **回归基线**：板端四包构建、7 项协议单测及 1 项 ROS 虚拟串口集成测试通过。全仓 `08_verification/check_repository.py` 仍有 25 项既有失败，均在 `06_simulation/仿真环境/`；不要将全仓检查标为通过。

### 剩余任务（按依赖顺序）

| 编号 | 状态 | 工作与验收依据 |
| --- | --- | --- |
| L1 标靶与安装外参 | ⏸ | 请现场人员固定并调平雷达，核对约 −153°、114 mm 的近距回波，先查实物，不直接屏蔽。前、左、右逐次放竖直平板，建议距旋转中心 0.50 m、每次保持 5 秒。记录距离误差、零位和左右符号；量取装车位姿后更新[示意 URDF](../04_robot_ws/src/bot_description/urdf/inspection_robot.urdf)，验证 `base_link → laser_link`。 |
| L2 里程计与时间同步 | ⏸ | 先确认底盘能否反馈轮速或编码器数据。装车接入真实里程计；若暂时只有手持雷达，单独评估激光扫描匹配里程计并标注局限。验证 `odom → base_link` 连续、每条扫描时刻可查 TF，检查负 `time_increment` 的下游兼容性。禁止用固定 TF 代替运动。 |
| L3 移动 SLAM | ❌ | 等待 L1、L2。使用[移动配置](../04_robot_ws/src/bot_nav/config/mapping.yaml)，保持 `stationary_bench:=false`。低速手动移动并返回起点，录制 `/scan`、`/tf`、`/tf_static` 及可用的 `/odom`，检查 `map → odom → base_link → laser_link`、墙体重影和闭环误差；交付录包、地图及实测误差。 |
| L4 定位与 Nav2 路线规划 | ⏸ | 在可复现的移动地图上验证重定位、机器人轮廓、代价地图和多巡检点路径，先离线或仿真验证可达与不可达目标。地图服务回读不代表规划通过。实车运动需另行授权并先验证急停、底盘反馈和安全保护。 |
