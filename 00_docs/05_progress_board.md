# 00_docs/05_progress_board.md · 共享进度板

> 主仓级集成进度看板：记录跨目录、跨子项目的集成里程碑与待办。
> 各子项目自身的详细进度仍以目录内的单一事实源为准（如 `06_simulation/仿真环境/status.md`）。
> 约定：完成阶段性工作后在表格顶部追加一行；状态 ✅ 完成 / 🚧 进行中 / ⏸ 待启动 / ❌ 受阻；负责人署名或写 lead。

| 日期 | 事项 | 负责人 | 状态 | 产出 / 备注 |
| --- | --- | --- | --- | --- |
| 2026-12-23 | C2-01 ESP32-S3 台式机无电机串口验证（C2 整体仍在进行） | Codex | ✅ | [实板报告](../08_verification/05_mcu_bench_report.md) · [固件与复测](../03_firmware/mcu_base/README.md)：原 Flash 双读一致；已烧录 `0.1.1-bench`，120 秒 1,200 条目标指令及 20 轮超时复测通过。只计算目标，始终禁能。板留台式机；待 C2-02 RK3588 串口联调和 C0 电气确认，真实反馈、急停与运动未验收 |
| 2026-12-23 | 商业化实施与验收计划（计划完成，实施未启动） | Codex | ✅ | [C0～C6 分阶段计划](06_commercialization_implementation_plan.md)：基于 `4724817`；仿真 health/scene/tasks 本次只读检查通过；下一重点为 ESP32 底盘控制与真实反馈，并行平台业务闭环；未下发运动、未重部署、未宣称实车验收完成 |
| 2026-12-23 | L1 实机前/右双方向对照锁死符号与零位（RK3588 `ttyUSB0`） | Gemini | 🚧 | 第 3 轮 39 帧 / `7.005 Hz`（有效格 `599/600`）：撤回右障后 `0°` 恢复 `589 mm`，操作者“正前方”放置障碍精准落于雷达 **`+90°` 扇区**（`[38.7°, 131.1°]` 中心 `84.9°`，最近 `99 mm @ +95.7°`，中位 `437 -> 104 mm`）。**结论**：① `clockwise=true` 左右符号 **100% 正确**（右→前为逆时针 `+90°`）；② 雷达当前 `0°` 指向右侧、偏车头约 `-90°`（装车时物理逆时针转 `90°` 或 URDF `base_to_laser_joint` 设 `yaw=-1.5708`）。仅余空旷环境 `0.50 m` 平板精测距离误差与装车 xyz 回填即可签批 L1 |
| 2026-12-23 | L1 实机右障挪近对照（RK3588 `ttyUSB0`） | Gemini | 🚧 | 39 帧 / `7.003 Hz`（有效格 `597/600`）；操作者挪近“右侧障碍物”后，实测剧烈变近区落在雷达 **`[-47.7°, +38.1°]`**（中心近 `0°`，144 格由 `604 mm -> 136–151 mm`，其余扇区变动 `≤±4 mm`），**定位出关键安装零位发现：雷达当前 `0°` 零位指向操作者定义的“右侧”（偏约 90°）**；待再做一次“正前方”移动对照以同时锁定 `clockwise` 符号与准确 `yaw` 外参 |
| 2026-12-23 | L1 实机调整后采流复测（RK3588 `ttyUSB0`） | Gemini | 🚧 | 53 帧 / 7.425s / `7.003 Hz`（有效格中位 `598/600`，CRC=0，丢圈=0）；检测到左侧障碍物最近 `261 mm @ +98.1°`（另 `+62.7° / 275 mm`），右侧障碍物最近 `87 mm @ -122.1°`（`<200 mm` 中位 `110 mm @ -122.1°`，相对旧 `-153°/114mm` 偏移约 `+31°`）；周遭近距杂物密集，待清场后按 `0.50 m` 单板逐向精确标定零位 |
| 2026-12-23 | L4 定位/Nav2 路线规划与 `SIL-006` 离线闭环（待 L3 实机地图复验，实车需另行授权） | Gemini | 🚧 | 新增 `nav2_params.yaml`、`navigation.launch.py`、`bot_nav/route_planner.py` 与 `test_l4_nav2_and_sil006.py`（3/3 PASS：轮廓对齐、多点巡检/绕障回起点、不可达拒绝、重定位检验） |
| 2026-12-23 | L3 移动 SLAM 配置增强与闭环误差验收（软件/离线验证完成，待实车推车建图） | Gemini | 🚧 | `mapping.launch.py` 支持 `use_sim_time` 且默认无固定 TF；新增 `08_verification/check_mobile_slam.py` 与 `test_l3_mobile_slam.py`（3/3 PASS，`mapping.yaml` 7/7 合规） |
| 2026-12-23 | L2 差速里程计与负 `time_increment` 时序同步（软件/离线验证完成，待实车编码器接入） | Gemini | 🚧 | 新增 `bot_driver/odometry.py`、`odom_node.py`、`check_odom_and_sync.py` 与 `test_l2_odom_sync.py`（3/3 PASS，`test_lidar.py` 7/7 零回归）；若无编码器须单独评估激光里程计退化局限 |
| 2026-12-23 | L1 标靶校验工具与 URDF 外参（软件/离线验证完成，待现场物理标靶实测） | Gemini | 🚧 | 更新 `inspection_robot.urdf`（`base_link -> laser_link`）；新增 `08_verification/check_lidar_calibration.py` 与 `test_l1_calibration.py`（4/4 PASS，兼容 `scan_stream` ndjson） |
| 2026-12-23 | 巡检小车：从静止台架到移动建图与路线规划 | Gemini（接手推进） | 🚧 | [开发交接与验收顺序](#lidar-handoff)：按 L1→L4 依次推进软件/配置/离线闭环，现场物理实测另行签批 |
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
| L1 标靶与安装外参 | 🚧 软件就绪待实测 | 已补齐 `inspection_robot.urdf` 的 `base_link -> laser_link` 标称固定关节，并交付 `08_verification/check_lidar_calibration.py` + `test_l1_calibration.py`（4/4 PASS：-153°/114mm 近距回波检出、前/左/右 0.50m 标靶距离与零位误差校验、左右符号反转拦截）；待现场人员完成物理固定调平、放置 0.50 m 平板并量取实测外参回填 URDF。 |
| L2 里程计与时间同步 | 🚧 软件就绪待接入 | 已实现 `bot_driver/odometry.py` + `odom_node.py`（动态 `odom -> base_link`，禁用固定 TF）及 `08_verification/check_odom_and_sync.py` + `test_l2_odom_sync.py`（3/3 PASS：直行/转向积分、连续性检查、顺时针负 `time_increment` 扫描窗口覆盖校验）；待底盘编码器接入实车验证（若暂时仅手持雷达，需单独评估激光扫描匹配里程计在长直走廊的退化局限）。 |
| L3 移动 SLAM | 🚧 软件就绪待实测 | 已增强 `mapping.launch.py`（支持 `use_sim_time`，默认 `stationary_bench:=false` 绝不发固定 TF）并交付 `08_verification/check_mobile_slam.py` + `test_l3_mobile_slam.py`（3/3 PASS：配置 7/7 校验、PGM 重影/双影检测、往返闭环误差检验）；待 L1/L2 实车就绪后低速移动录包并验收 `map → odom → base_link → laser_link`、地图重影与闭环误差。 |
| L4 定位与 Nav2 路线规划 | 🚧 离线与配置验证通过 | 已新增 `bot_nav/config/nav2_params.yaml`（对齐 `0.45×0.35 m` 轮廓、AMCL 与代价地图）、`launch/navigation.launch.py` 及离线规划器 `bot_nav/route_planner.py` + `test_l4_nav2_and_sil006.py`（3/3 PASS：多点巡检回起点、动态障绕行、不可达目标精准拒绝、重定位位姿校验，闭环主仓 `SIL-006` 离线部分）；待 L3 交付实机可复现地图后做 Nav2 联调，实车运动须另行授权并完成急停与底盘反馈台架验收。 |
