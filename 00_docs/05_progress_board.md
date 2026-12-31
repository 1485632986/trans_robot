# 00_docs/05_progress_board.md · 共享进度板

> 主仓级集成进度看板：记录跨目录、跨子项目的集成里程碑与待办。
> 各子项目自身的详细进度仍以目录内的单一事实源为准（如 `06_simulation/仿真环境/status.md`）。
> 约定：完成阶段性工作后在表格顶部追加一行；状态 ✅ 完成 / 🚧 进行中 / ⏸ 待启动 / ❌ 受阻；负责人署名或写 lead。

| 日期 | 事项 | 负责人 | 状态 | 产出 / 备注 |
| --- | --- | --- | --- | --- |
| 2026-12-31 | R02 机架、采购进度与整车联调交接 | Codex | 🚧 | [Gemini 入口](../GEMINI.md) · [底盘集成与离线回归](08_rk3588_integration.md) · [R02 评审](../01_hardware/mechanical/frame_r02/README.md) · [采购图例](datasheets/机械器材/outputs/01a2c65e-fd80-7db0-bc29-d4463013bbc2/R02-机架采购进度.xlsx)。已购 9 项、未购 3 项、待核对 5 项。J57 目标编译、主机 C 三组与 Python 23 项通过。待 RK3588 M0、机架试装、双轮与实测反馈 |
| 2026-12-31 | 单台 ISS1-57 裸轴点动与 RK3588 交接 | Codex | 🚧 | [实测](../08_verification/08_motor57_bench_report.md) · [接手入口](#motor57-handoff)：Windows + J57 空载双向通过；RK3588 从 M0 开始，未验运动中急停、双轮或实际里程 |
| 2026-12-25 | 双端实机部署与全链路验收闭环（RK3588 真机安全控制链 3/3 + ARM64 37/37 单测 + `192.168.3.189` 抓拍去重热部署与 `pose_source=odom` 巡检对比） | Gemini | ✅ | [追加实测报告](../08_verification/07_offline_and_sim_integration_report.md)：①同步更新 `bom.csv` & `c0_electrical_prefreeze.md`（登记已采购 `13–38V→12V 6A` 降压模块与朗泰沣 8S2P 30A 电池套装）；②优化 `mcu_bridge_node.py` `/mcu/connected` 10Hz 节流与 `test_safety_chain_ros.py` 单线程执行器，**RK3588 ARM64 容器 5 包编译 `7.30s`、全量 `37 passed in 8.85s`**（含 `test_lidar_ros` & `test_safety_chain_ros`）；③交付并在 RK3588 实机跑通 `08_verification/check_rk3588_live_safety_chain.py`（`--send-start`）**3/3 全绿**（真实前障 `0.232 m` 阻断前进并放行 `-0.15 m/s` 后退脱困至 `-22.037 rpm`、人工抢占 Nav2、强杀真雷达触发 `scan_timeout` 锁存真实 ESP32 进入 `stopped` 归零；`dmesg` 新增 0 行，`BOTH_PORTS_FREE`）；④将 `0827c8f` 的 `gateway/app/main.py` 与 `camera_streamer.py` 热部署至 `192.168.3.189` 重启生效，`check_mission_sim_e2e.py` 全绿且 `P01`（`8,513 B`, `53b01f83...`）/`P02`（`8,499 B`, `9da7f76f...`）SHA-256 严格独立；⑤`192.168.3.189` 受控验证 `pose_source=odom` 跑完 `P01→P04`（任务 `8851c4a4`, `62.58s`, 4 抓拍, `done`）并已复原默认 `ground_truth`。全仓门禁 `PASS`；剩余待办：桌面 `SPPS-C3010` 降压模块测压及 H5（电池/57 电机到货后实车闭环） |
| 2026-12-25 | 仿真抓拍图哈希重复根因修复 + 远程 `origin/main` 推送（已由上行完成 `192.168.3.189` 热部署与 RK3588 实机验收闭环） | Gemini | ✅ | ①**抓拍防重复三件套**：[camera_streamer.py](../06_simulation/仿真环境/sim/src/sim_core/sim_core/camera_streamer.py) 订阅 `/sim/status`，在每张 JPEG 左上角叠加点位/位姿/时间戳 OSD 水印 + 写入标准 `COM(0xFFFE)` 元数据段 + 同目录 `.tmp` 原子 `os.replace()` 防半截读 + 到点抓拍同步刷新 `latest_visible.jpg`；[gateway/app/main.py](../06_simulation/仿真环境/gateway/app/main.py) `/api/v1/snapshot` 支持按 `point=Pxx` 返回最新抓拍并加 `Cache-Control: no-store`；[backends.py](../04_robot_ws/src/bot_mission/bot_mission/backends.py) 自动附带 `point` 查询参数；②**单测验证**：新增 `test_sim_snapshot_uniqueness.py`，在 `diy-inspection-robot/sim:dev` 容器内对两帧像素完全相同的纯灰画面验证 **SHA-256 严格唯一**（`P01=eb0c31ddb22e(4539B)` vs `P02=45f6f01266d7(4550B)`，Pillow 全解码通过、无 `.tmp` 残留），本机 19/19 与全仓门禁 `PASS`；③**已闭环**：已于本轮完成 `192.168.3.189` 热更新复测与 RK3588 安全链路实机部署调试 |
| 2026-12-25 | 无硬件现场全栈开发与离线/仿真联调闭环（C0 电气预冻结、ESP32 `chassis_runtime`/HAL、`bot_mission` 真后端、`vision_service`、`mqtt_gateway` 独立服务、ROS 2 PTY 安全闭环） | Gemini | ✅ | [实测报告](../08_verification/07_offline_and_sim_integration_report.md)：①**C0 资料归档与电气预冻结**：归档 `rk3588`（3图）/`可控稳压电源`（1图）/`电池`（6图）并校 SHA-256，更新 `bom.csv`/`power_budget.csv`/`pinout_map.csv` 与 [c0_electrical_prefreeze.md](../01_hardware/electrical/c0_electrical_prefreeze.md)，预警 3 项装车高危风险（**缺 `24V→12V` 模块**、`HD-6N137-8N` 5V 禁灌 ESP32 3.3V IO、`DC5.5×2.1` 细口禁带双电机峰值）；②**ESP32-S3 固件层**：新增 `stepper_hal.h`/`stepper_hal_stub.c`/`chassis_runtime.[ch]`（兼容 `0.1.1-bench`），`gcc -std=c11 -Werror` 主机测试 `test_motion_core` + `test_chassis_runtime` 全过；③**`bot_mission` 真后端**：落地 `SimRestBackend` 与 `Nav2ActionBackend`；修复抓拍路由为真实 `/api/v1/snapshot?cam=visible`；`check_mission_sim_e2e.py` 在 `192.168.3.189` 通过 `P01→P02`（`36.23s`, `completed`）与中途取消 `P03→P04`（`cancelled`, 远端 `404`；注：两张有效 JPEG SHA-256 相同，后续 T7 核查 `sim-core` 抓拍刷新）；④**`vision_service` & `mqtt_gateway`**：落地 `VisionCaptureService`/`vision_node`（2/2 单测通过，无设备显式失败不伪装）与 `MqttGatewayService`（`192.168.3.189:1883` `SIL-002` 11/11、`SIL-007` 与服务全生命周期 3/3 全过）；⑤**ROS 2 安全全链路闭环**：新增 `test_safety_chain_ros.py`，**抓出并根治 `SafetySupervisor` 冷启与恢复期两处 `mcu_disconnected` 死锁竞态 Bug**（新增 `_armed` 启动待命期），`sim:dev` 离线容器 5 包编译 `6.81s`、5 步 PTY 安全闭环全绿（`35 passed`，另 2 项仅因容器挂载路径/`pyserial` 缺失）；⑥**本机回归与门禁**：离线单测 **44/44 OK**，`check_repository.py` 输出 **`PASS`**。**安全边界**：未触碰 RK3588 与 ESP32 实板，H5 待电池/57电机/`24V→12V` 到位后实车验收 |
| 2026-12-24 | 软件层 P0～P2 全栈闭环（控制仲裁/安全监督、巡检任务编排、ESP32 步进斜坡 C 算法、全仓门禁首次全绿、仿真进阶回归） | Gemini | ✅ | ①**P0-1**：`bot_driver` 新增 `cmd_vel_mux`（急停 > 人工点动 > Nav2 唯一仲裁+切源零速缓冲+斜坡限幅）与 `safety_supervisor`（`/scan` 前向减速/停障区+断流/MCU失联锁存触发 `/mcu/stop`）及 `safety_control.launch.py`，6 项单测全绿；②**P0-2**：新建 `04_robot_ws/src/bot_mission` 包，实现 `MissionFSM`（幂等去重、防串图、取消/急停不续跑）与 `ProtocolAdapter`（主仓 `cloud_mqtt_schema.json` + 仿真 `pt/robot/r1` 双向适配），6 项单测含 Schema 强校验全绿；③**P1-1**：`03_firmware/mcu_base/main/motion_core.[ch]` 纯 C11 步进梯形斜坡与急停/报警硬联锁，主机 `gcc -Werror` 编译并全断言通过（不破坏 `0.1.1-bench`）；④**P1-2**：补齐 `bot_nav/package.xml` Nav2 依赖与 `inspection-robot.service`；按方案 A 清理仿真历史调试截图/日志并修复 `deploy.ps1` 凭据变量与 LF 换行，**全仓 `check_repository.py` 首次达到 `PASS`（0 报错）**；⑤**P2**：ROS 2 Jazzy 五包容器隔离编译 `5.48s` + `30 passed`；`08_verification/check_sim_advanced_scenarios.py` 在 `192.168.3.189` 通过中途取消（`8b42715e`）、无残留重派 `P01→P02`（`d637490b`, `36.08s`）与有效 JPEG 抓拍校验。剩余待办：H5 等待电池与 57 电机到货后实机联调 |
| 2026-12-24 | 57 一体化电机 PDF 与拼多多商品截图归档 | Codex | ✅ | [资料与摘要](datasheets/57电机/README.md)：原始 PDF 和商品图片已按字节收录并校验 SHA-256，更新资料索引。仅完成资料归档；图纸与实物型号对应关系、供电、控制时序、USB 用途和真实编码器反馈待确认，电机上电/运动未验收 |
| 2026-12-24 | 仿真服务器（`192.168.3.189`）热部署 `FT-01` 与 `R4` 补丁并完成全路线与双向断链实测闭环 | Gemini | ✅ | 将本仓已修补的 `waypoint_controller.py`（`sha256: 4bab5a5e`）与 `mqtt_bridge.py`（`sha256: 7627d2b0`）备份并热部署至 `/opt/inspection-sim/sim/src/sim_core/sim_core/`，重启 `dc-sim-core` 生效。①**`FT-01` 全路线巡检（`P01→P10`，任务 `4243c807`）通过**：`P01` 不再 `hold=rotate` 死锁，10/10 点位全部到达并保存 10 张抓拍图，总耗时 **`165.89 s`**（`status=done, progress=100.0`）；②**`risk.md R4` 双向 `comm_loss` 断链隔离通过**：注入 `comm_loss` 后上行 `status/env` 与下行 `pt/robot/r1/cmd` 任务指令均被 `mqtt_bridge` 阻断（`dropped inbound MQTT cmd`），同时 `/api/v1/debug` 运维 `rescue` 通道仍保持畅通并正常复位。待办：可选人工浏览器可视化验收（`http://192.168.3.189:8000/console` WebRTC 与 `:6080` noVNC GUI）及 H5 实车硬件到货验收 |
| 2026-12-24 | RK3588 H2 急停锁存加固、H3 实机 Launch、H2 实板异常/防伪造里程计与 H1/H4 600 秒长稳并发验收 | Gemini | ✅ | [600s 长稳与安全复测记录](../08_verification/06_rk3588_usb_hub_concurrency_report.md)：①H2 新增 `stopped_latched` 锁存与 `/mcu/resume` 显式恢复（防急停后 0.5s 自动重握手），交付 `08_verification/check_mcu_safety_and_odom_guard.py`；②RK3588 ARM64 3 包编译 `5.63s`、容器 `pytest` 12/12 通过；③**H3 实机 Launch 通过**（`dual_bench.launch.py` 与 `robot.launch.py enable_lidar:=true enable_mcu:=true` 均输出 `/scan`、`/mcu/status`、`/mcu/connected`，后者额外输出 `/tf_static: base_link->laser_link`）；④**H2 实板安全 Case A/B/C 全绿**（`odom_node` 对 `feedback_valid=false` 输出 0 帧 `/odom` 与 0 帧动态 TF；`/mcu/stop` 锁存 1.2s 拒收 `/cmd_vel` 直至 `/mcu/resume`；`SIGKILL` 强杀触发 MCU 500ms 超时归零且重启不恢复旧预览速度）；⑤**H1/H4 600.12s 长稳双 ROS 节点并发通过**（雷达 4,205 帧 / 221,244 包 / `7.0058 Hz` / `CRC=0` / `dropped=0` / **实测命中 `overlaps=3` 全平滑吸收** / max gap `147.79 ms` / 进程树 CPU `72.12%` RSS `90.66 MiB`；MCU 5,768 状态 / 2,913 预览指令 / 8,575 ACK 全接受 / `ack_rejected=0` / `ack_timeouts=0` / `forged_feedback_seen=false` / CPU `44.55%` RSS `90.44 MiB`；`dmesg` 新增 0 行，`BOTH_PORTS_FREE`）。边缘 MQTT 网关按用户要求跳过（服务端已配置）；待办：仿真机 `192.168.3.189` 热部署补丁复测及 H5（等待电机/电池到货） |
| 2026-12-24 | H1～H4 雷达边界修复、MCU ROS 串口桥、udev 稳定别名与 RK3588 双节点同域并发实机验证 | Gemini | ✅ | [复测追加记录](../08_verification/06_rk3588_usb_hub_concurrency_report.md)：①H1 `lidar.py` 四重有界守卫（≤0.10°+时间/尾角推进），9 项单测全绿；②H2 新增独立进程 `mcu_bridge_node` + `odom_node` 严守 `feedback_valid=true`；③H3 RK3588 实板生效 `/dev/inspection_lidar` & `/dev/inspection_mcu` 持久别名，补齐 `CMakeLists`/`package.xml`/launch/compose；④H4 交付 `check_dual_device_concurrency.py`，RK3588 ARM64 3 包编译与 12 项容器测试通过，**120 秒双 ROS 节点同域并发实测通过**（雷达 842 帧/46,321 包/`7.0061 Hz`/CRC=0/丢圈=0/最大间隔 147.41 ms；MCU 1,158 状态/583 预览指令/1,725 ACK 全接受/`ack_rejected=0`/`ack_timeouts=0`/`feedback_valid=false` 无伪造轮速；`dmesg` 无 USB 异常，串口已释放）。待办：600 秒长稳复测及 H5（等待电机/电池到货） |
| 2026-12-24 | RK3588 USB HUB 雷达与 ESP32-S3 双设备并发验证及 AI 交接 | Codex | 🚧 | [详细实测报告](../08_verification/06_rk3588_usb_hub_concurrency_report.md) · [后续任务与入口](#rk-hub-handoff)：双设备 USB 供电累计测试超过 20 分钟，无掉线/重枚举及内核过流日志；独立进程 MCU 600 秒 6,001 组指令、12,002 ACK、5 轮超时保护通过。雷达 620 秒 4,338 帧约 7 Hz、CRC=0，但角度回退 0.03°～0.05° 触发 3 次丢圈，严格零丢圈验收未通过。驱动修复、MCU ROS 桥与持久设备名待开发，C2 整体未完成 |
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

<a id="motor57-handoff"></a>

## 57 电机现场复测（2026-12-31）

[Gemini 接手 M0～M6](07_motor57_rk3588_handoff.md) · [R3 接线 PDF](datasheets/57电机/R3/pdf/ISS1-57-bench-wiring-R3.pdf) · [J57 源码](../03_firmware/motor57_jog/) · [台架记录](../08_verification/08_motor57_bench_report.md)

在 [M5、M6 集成说明](08_rk3588_integration.md) 里核对参数。R02 采用 20 齿带 60 齿，若电机为 7200 脉冲/圈，轮端理论为 21600 脉冲/圈。第二台拨码与装车方向未确认。不要直接套用运动核心默认的 3200 脉冲/圈。

从裸轴端看，A400 顺时针、B400 逆时针；本台拨码 7200 脉冲/圈，未量角。下一步先做 RK3588 离线检查和设备枚举，获现场断电确认后再做空闲握手。下方 12 月 24 日的 `0.1.1-bench` 是历史配置，**不能对 J57 运行旧 ROS 串口用例**。

<a id="rk-hub-handoff"></a>

## AI 开发交接：RK3588 双设备并发（2026-12-24）

**接手先读 [本次实测报告](../08_verification/06_rk3588_usb_hub_concurrency_report.md)。** 本次硬件测试基线为 `6f7c03b`，本交接提交只更新文档，尚未修改雷达驱动或新增 MCU ROS 节点。先保留本地改动并同步 `origin/main`；`D:/trans_robot` 与 Codex worktree 是独立 checkout，不能假设同步更新。

### 当前已验证与结束状态

- RK3588 `192.168.3.177` → Genesys Logic HUB → CH340 雷达 `/dev/ttyUSB0`（230400 8N1）与 CH343 ESP32-S3 `/dev/ttyACM0`（115200 8N1）。DC 5V 留空，板端仍为始终禁能的 `0.1.1-bench`，无电机。此前黑色上行线未枚举，换已验证的数据线后正常；不要只凭灯亮判断识别成功。
- 两轮并发超过 20 分钟，未见 USB 断连、重枚举或内核过流日志。第二轮拆为独立容器后 MCU 达到约 10 Hz，6,001 组指令全部收到双 ACK，5 轮超时保护通过。只能确认本负载下通信稳定，电压、电流及供电余量未测。
- 第二轮雷达发布/接收均为 4,338 帧，6.9997 Hz，CRC=0，丢圈=3；三个 CRC 正常的相邻包在约 94° 位置回退 0.03°～0.05°，触发现有 0.02° 容差。按实测字段构造数据已离线复现，未保存完整原始录包，第一轮单次丢圈的包级原因未捕获。**不能把双设备通信通过写成雷达零丢圈通过。**
- 2026-12-24 06:24:35 UTC 收尾检查：两个临时测试容器均已退出且自动清理，两个串口无进程占用；MCU 最终 `disabled`、`fault_code=none`、左右目标 0、`feedback_valid=false`。SSH 已正常关闭，未配置自启动。雷达 USB 未断电，可能继续旋转；下次执行前重新检查设备和端口占用。仿真机 `192.168.3.189` 本轮未变更，登录凭据另行提供。

### 接手任务（按依赖顺序）

| 编号 / 优先级 | 当前状态 | 下一步与验收依据 | 代码入口 |
| --- | --- | --- | --- |
| H1 / P0 雷达包边界处理 | ✅ 已修复并 600s 实机命中验证通过 | `lidar.py` 增加四重有界守卫（包首射线、回退 `<=0.10°`、`0 < dt <= 30ms`、包尾推进 `0.10°~18°`）与 `boundary_overlaps` 计数；`test_lidar.py` 扩展至 9 项；RK3588 600.12s 双节点长稳实测 221,244 包 / 4,205 帧、`CRC=0`、`dropped=0`，**实测命中 `overlaps=3` 并全部平滑吸收无丢圈** | `04_robot_ws/src/bot_driver/bot_driver/lidar.py`、`lidar_node.py`、`test/test_lidar.py` |
| H2 / P0 MCU ROS 串口桥 | ✅ 已实现并完成实板安全闭环 | 独立进程 `mcu_bridge_node.py` + `mcu_bridge.py`（被动识别、hello/10Hz heartbeat/ACK、限幅 `/cmd_vel` 预览、`/mcu/stop` 锁存与 `/mcu/resume` 显式恢复、失联复位不恢复旧速度、严禁伪造轮速）；实板 `check_mcu_safety_and_odom_guard.py` Case A/B/C 全绿（`odom_node` 对 `feedback_valid=false` 输出 0 帧 `/odom` 与 0 帧动态 TF；`SIGKILL` 强杀触发 MCU 500ms 超时归零且重启不恢复旧速度）；600s 实机 8,575 ACK 全接受、`ack_rejected=0`、`ack_timeouts=0` | `04_robot_ws/src/bot_driver/bot_driver/mcu_bridge.py`、`mcu_bridge_node.py`、`odom_node.py`、`08_verification/check_mcu_safety_and_odom_guard.py` |
| H3 / P0 稳定设备映射与安装启动 | ✅ 已落地并实机 Launch 验证通过 | RK3588 实板生效 `/dev/inspection_mcu` & `/dev/inspection_lidar` 持久别名；`CMakeLists.txt`、`package.xml`、`dual_bench.launch.py`、`robot.launch.py`、`docker-compose.robot.yml` 已齐备；实机运行 `dual_bench.launch.py` 与 `robot.launch.py enable_lidar:=true enable_mcu:=true` 均通过（含 `/tf_static: base_link->laser_link`） | `07_deploy/udev/99-inspection-robot.rules`、`04_robot_ws/src/bot_driver/`、`bot_bringup/`、`07_deploy/docker-compose.robot.yml` |
| H4 / P1 联合回归与可复用测试 | ✅ 工具交付并 600s 长稳实机通过 | `08_verification/check_dual_device_concurrency.py`（进程树 CPU/RSS 采集 + `/scan` NDJSON 落盘 + JSON 报告）在 RK3588 完成 600.12s 长稳并发验收通过，容器与临时目录已清理、`dmesg` 新增 0 行、`BOTH_PORTS_FREE` | `08_verification/check_dual_device_concurrency.py`、[并发报告](../08_verification/06_rk3588_usb_hub_concurrency_report.md) |
| H5 / P1 真实反馈、移动 SLAM 与导航 | 🚧 [单机空载通过，双轮待验](#motor57-handoff) | 完成电机/驱动器/反馈/急停与 C0 确认，接真实轮速并验证动态 TF；按既有 L1→L4 推进标定、移动建图和 Nav2。保留既有离线成果，实物标靶、运动和物理制动分别验收 | [商业化 C0～C6 计划](06_commercialization_implementation_plan.md)、[L1～L4 交接](#lidar-handoff)、`bot_driver/bot_driver/odom_node.py` |

> **[历史快照说明]**：以下为 2026-12-24 早间交接时的旧状态描述，其中 `bot_driver/CMakeLists.txt` 缺少节点安装及 `check_repository.py` 26 项失败均已于后续提交关闭，最新全仓门禁状态为 **`PASS`（见顶部表格）**。
> 原文：已有集成缺口本次代码复核仍存在：`odom_node.py` 接收顶层 `left_rpm/right_rpm`，bench 状态没有这些实测字段；`bot_driver/CMakeLists.txt` 仅安装 `lidar_node`，`package.xml` 缺少该里程计节点使用的 `geometry_msgs/nav_msgs/std_msgs/tf2_ros` 运行依赖。本次全仓静态门禁实际为 26 项失败：仿真子项目 25 项，加 `Schema accepted invalid timestamp`；不能写成全仓通过或只剩 25 项。检查范围和限制见实测报告末节。

<a id="lidar-handoff"></a>

## Gemini 开发交接：巡检小车二维雷达（2026-12-23）

**先确认代码齐全。** 本次交接基于 `main` 的 `751f8d6` 开发，驱动、建图配置、测试和文档随本交接记录一起提交。接手前先执行 `git status --short -uall`，保留本地改动；同步 `origin/main` 后核对下方代码入口。原始录包、地图文件及板端 Docker 镜像不在 Git 仓库内。

### 已验证到哪里

- **实机数据**：[CH340 驱动](../04_robot_ws/src/bot_driver/README.md) → `/scan`（`LaserScan`，`laser_link`，Best Effort）→ [Windows 点云查看器](../08_verification/lidar_view.py)。重启后 75 秒直读 27,034 包、CRC 错误 0；包边界 0.02° 重叠修正后同一原始流回放 524 圈、丢圈 0。新版实时订阅 977 帧，7.002 Hz，有效格中位数 598/600。
- **静止地图**：[启动与复现步骤](../04_robot_ws/src/bot_nav/README.md) · [启动文件](../04_robot_ws/src/bot_nav/launch/mapping.launch.py) · [验收脚本](../08_verification/check_stationary_map.py)。独立镜像复测收到 70 条扫描、9 条地图，TF 连通；首次保存的 38 × 28 格地图（5 cm/格）经独立回读逐格一致。仅 `stationary_bench:=true` 发布固定 `bench_odom → laser_link`，关闭扫描匹配及回环，**不得用于移动建图**。默认模式缺少外部 TF 时会丢弃扫描。
- **环境**：RK3588（`192.168.3.177`）为 Ubuntu 22.04，Docker 内 ARM64 ROS 2 Jazzy，已验证镜像 `trans-robot-lidar:slam-20261223`（`7d1a3bbcd25d`）。上次结束时容器已停、串口已释放，未设自启动；USB 断连及整机重启均为人工操作。再次启动前核对物理端口、串口归属和占用，上次为 `/dev/ttyUSB0`，230400 8N1。仿真机（`192.168.3.189`，Humble）与实机隔离，避免同域重复发布 `/scan`。凭据另行提供。
- **回归基线**：板端四包构建、7 项协议单测及 1 项 ROS 虚拟串口集成测试通过。`[历史快照，已于 2026-12-24 后续提交关闭，最新门禁见顶部记录]` 当时全仓 `08_verification/check_repository.py` 仍有 25 项既有失败，均在 `06_simulation/仿真环境/`。

### 剩余任务（按依赖顺序）

| 编号 | 状态 | 工作与验收依据 |
| --- | --- | --- |
| L1 标靶与安装外参 | 🚧 软件就绪待实测 | 已补齐 `inspection_robot.urdf` 的 `base_link -> laser_link` 标称固定关节，并交付 `08_verification/check_lidar_calibration.py` + `test_l1_calibration.py`（4/4 PASS：-153°/114mm 近距回波检出、前/左/右 0.50m 标靶距离与零位误差校验、左右符号反转拦截）；待现场人员完成物理固定调平、放置 0.50 m 平板并量取实测外参回填 URDF。 |
| L2 里程计与时间同步 | 🚧 软件就绪待接入 | 已实现 `bot_driver/odometry.py` + `odom_node.py`（动态 `odom -> base_link`，禁用固定 TF）及 `08_verification/check_odom_and_sync.py` + `test_l2_odom_sync.py`（3/3 PASS：直行/转向积分、连续性检查、顺时针负 `time_increment` 扫描窗口覆盖校验）；待底盘编码器接入实车验证（若暂时仅手持雷达，需单独评估激光扫描匹配里程计在长直走廊的退化局限）。 |
| L3 移动 SLAM | 🚧 软件就绪待实测 | 已增强 `mapping.launch.py`（支持 `use_sim_time`，默认 `stationary_bench:=false` 绝不发固定 TF）并交付 `08_verification/check_mobile_slam.py` + `test_l3_mobile_slam.py`（3/3 PASS：配置 7/7 校验、PGM 重影/双影检测、往返闭环误差检验）；待 L1/L2 实车就绪后低速移动录包并验收 `map → odom → base_link → laser_link`、地图重影与闭环误差。 |
| L4 定位与 Nav2 路线规划 | 🚧 离线与配置验证通过 | 已新增 `bot_nav/config/nav2_params.yaml`（对齐 `0.45×0.35 m` 轮廓、AMCL 与代价地图）、`launch/navigation.launch.py` 及离线规划器 `bot_nav/route_planner.py` + `test_l4_nav2_and_sil006.py`（3/3 PASS：多点巡检回起点、动态障绕行、不可达目标精准拒绝、重定位位姿校验，闭环主仓 `SIL-006` 离线部分）；待 L3 交付实机可复现地图后做 Nav2 联调，实车运动须另行授权并完成急停与底盘反馈台架验收。 |
