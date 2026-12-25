# 07 无硬件现场全栈离线与仿真联调验证报告

日期：2026-12-25。执行边界：**严禁触碰 RK3588（`192.168.3.177`）宿主机与 ESP32-S3 实板刷机**；全部验证均在本机仓库、离线隔离 Docker 容器（`diy-inspection-robot/sim:dev`，`--rm --network none`）以及仿真服务器 `192.168.3.189` 公开 HTTP/MQTT 接口内完成。

## 1. 总览结论

| 模块 | 验证方式 | 结果 | 关键证据 / 实测缺陷闭环 |
| --- | --- | --- | --- |
| **C0 硬件资料归档与电气预冻结** | SHA-256 校验 + CSV/门禁检查 | ✅ 资料侧完成 | 归档 `rk3588`（3 图）、`可控稳压电源`（1 图）、`电池`（6 图），更新 `03_datasheets_index.md`、`bom.csv`、`power_budget.csv`、`pinout_map.csv` 与 [c0_electrical_prefreeze.md](../01_hardware/electrical/c0_electrical_prefreeze.md)；**识别出 3 项装车高危风险**（缺 `24V→12V` 模块、`HD-6N137-8N` 5V 输出禁接 ESP32 3.3V IO、`DC5.5×2.1` 细口禁带双电机峰值） |
| **ESP32-S3 `motion_core` + HAL 集成** | `gcc -std=c11 -Wall -Wextra -Werror` | ✅ 2/2 通过 | 新增 `stepper_hal.h`、`stepper_hal_stub.c`、`chassis_runtime.[ch]`、`test_chassis_runtime.c`；`test_motion_core: ALL PASSED`、`test_chassis_runtime: ALL PASSED`（保留 `0.1.1-bench` 行为零破坏，反馈恒 `valid=false`） |
| **`bot_mission` 真实执行后端（`sim_rest` + `nav2`）** | 单测 + `192.168.3.189:8000` 实测 | ✅ 通过 | 修复 `fetch_visible_jpeg()` 真实路由 `/api/v1/snapshot?cam=visible`；`check_mission_sim_e2e.py` 完成 `P01→P02`（`36.23s`, `completed`）与中途取消 `P03→P04`（`cancelled`, 远端 `GET 404`） |
| **`vision_service` 边缘采集服务** | 本机单测（含 `MissionFSM`） | ✅ 2/2 通过 | 双模式（`v4l2` / `synthetic_test`）、唯一 `media_id` + `.jpg/.json` SHA-256 防串图、缺失 `/dev/video_nonexistent_99` 显式报错并将任务标记 `failed` |
| **`mqtt_gateway` 独立运行桥接服务** | `192.168.3.189:1883` 真实 Broker | ✅ 3/3 通过 | `SIL-002`（11/11）、`SIL-007`（spool 3/3、过期拒 1、去重 2）、`MqttGatewayService`（4 ACK、断网补传 `tel=1, alm=1`、`start→cancel` 全闭环） |
| **ROS 2 五包编译与 PTY 5 步安全闭环** | `diy-inspection-robot/sim:dev` 隔离容器 | ✅ 核心全过 | 5 包 `colcon build` 耗时 `6.81s`；`test_safety_chain_ros.py` **抓出并根治两处冷启/恢复死锁竞态 Bug**，最终 5 步全绿（`35 passed`；另 2 项仅受容器路径挂载/`pyserial` 缺失影响，本机与 RK3588 已有对应通过记录） |
| **本机全量 Python 回归 & 仓库门禁** | `.venv/bin/python` | ✅ 全绿 | 离线单测 **44/44 OK**（`4.079s`）；`check_repository.py` 输出 **`Repository gate: PASS`** |

## 2. 本轮联调实测抓出并修复的 3 个真实 Bug

1. **`SafetySupervisor` 启动期竞态死锁**：多节点同步启动初期，`/mcu/connected` 尚为 `false`（握手耗时 ~200ms）且 `/scan` 未到，旧逻辑首个 50ms 周期即触发 `mcu_disconnected` 并发射 `/mcu/stop` 毒化 `mcu_bridge_node` 导致无法完成握手。已修复：引入 `_armed` 启动待命期（首次同时收到 `/scan` 与 `/mcu/connected=true` 前恒输出零速且不提前发 `/mcu/stop`）。
2. **`SafetySupervisor` 人工恢复期重锁死锁**：执行 `/safety/reset` + `/mcu/resume` 时，`mcu_bridge_node` 需 ~150ms 重新完成 `hello+heartbeat`，旧逻辑 `clear_latch()` 未重置 `_armed`，导致下一拍立刻误判 `mcu_disconnected` 二次锁存。已修复：`clear_latch()` 将 `_armed` 重置为 `false`，重连完成前恒零速且不阻断握手。
3. **`SimRestBackend` 抓拍接口路径错误**：原代码请求 `/api/v1/snapshots/visible` 实测返回 `HTTP 404`（`MissionFSM` 如实标记任务 `failed`）；经查 `192.168.3.189:8000/openapi.json` 真实接口为 `/api/v1/snapshot?cam=visible`（实测 `200 image/jpeg`），修正后 E2E 全绿。

## 3. 实测数据明细

### 3.1 `check_mission_sim_e2e.py`（`192.168.3.189:8000`）

- 前置健康状态：`{'status': 'ok', 'mqtt': True, 'tasks': 4}`
- 两点巡检任务 `e2e-sim-1798165889`（终态 `completed`，总耗时 **`36.23s`**）：
  - `P01`：远端任务 `dbfbd93c`，耗时 `22.339s`，`media_id=e2e-sim-1798165889_run-f659d6312c_P01_794cad`，有效 JPEG `5,428 bytes`
  - `P02`：远端任务 `f13857ac`，耗时 `13.892s`，`media_id=e2e-sim-1798165889_run-f659d6312c_P02_f8b96d`，有效 JPEG `5,428 bytes`
  - **诚实观测记录**：两次抓拍 JPEG 魔数合法且 `media_id` 独立，但 SHA-256 均相同（`19e5158c734d488cacc2a3fc0287abf518da6aef9abae4664b04b6dcc3e90401`），提示仿真服务端 `/api/v1/snapshot?cam=visible` 在无头模式下可能返回了缓存帧或未刷新动态画面，后续需在平台对接（T7）时核查 `sim-core` 相机刷新策略。
- 中途取消任务 `e2e-cancel-1798165926`：远端任务 `9a3f90ae`，返回 `exec_error=cancelled`、`fsm_state=cancelled`、取消后远端 `GET` 返回 **`404`**。
- 收尾状态：`{'status': 'ok', 'mqtt': True, 'tasks': 6}`（注：仿真健康接口累计历史任务记录总数；已完成 `reset_params`、`rescue` 与 `gui_stop`）。

### 3.2 `test_safety_chain_ros.py`（`diy-inspection-robot/sim:dev` 隔离容器）

- Step 1 `nav forward`：`fake_mcu_v=0.400`, `cmds=19` -> PASS
- Step 2 `teleop priority`：`source=teleop`, `w=0.300` -> PASS
- Step 3 `obstacle block`：`zone=stop_obstacle`, `v=0.0` -> PASS
- Step 4 `scan_timeout latch`：`reason=scan_timeout`, `stops=1` -> PASS
- Step 5 `latch-hold & explicit reset/resume verified` -> PASS

## 4. 边界声明（不得冒充实机通过）

- 本轮**未连接、未操作、未刷写** RK3588（`192.168.3.177`）与 ESP32-S3 实板。
- 实车动力电池、57 电机、`24V→12V` DC-DC 模块、独立 3.3V 报警回传隔离与物理急停回路尚未到货/装配，**H5 / C2 运动 / C3 标定与真实里程计 / C4 实车建图导航 / C5 实车巡检均仍待硬件到位后现场验收**。
- `test_lidar_ros.py` 因离线 `sim:dev` 镜像未预装 `python3-serial` 在容器内未跑通（该用例已在 RK3588 含 `pyserial` 镜像中通过）。

## 5. 2026-12-25 后续实机安全链与仿真抓拍去重/`pose_source=odom` 追加验收

针对上述遗留项（RK3588 新安全链路实机验证、仿真两点抓拍哈希重复、`pose_source=odom` 脱离真值巡检对比及 `24V→12V` 台账同步），完成以下改动与双端实测闭环：

1. **硬件台账同步**：更新 [bom.csv](../01_hardware/bom.csv) 与 [c0_electrical_prefreeze.md](../01_hardware/electrical/c0_electrical_prefreeze.md)，将 `HW-011` 更新为已采购的 `13–38V → 12V 6A`（72W）DC-DC 降压模块（待 `SPPS-C3010` 空载复核），将 `HW-014` 更新为已下单的朗泰沣 8S2P `25.6V 12Ah` 30A 保护板电池套装。
2. **RK3588（`192.168.3.177`）ARM64 全量测试与真机安全控制链闭环**：
   - 修复实机测试中发现的 ARM64 多线程 GIL 抖动问题：`mcu_bridge_node.py` 将 `/mcu/connected` 发布由 100Hz 节流为状态变更或 10Hz 周期发布；`test_safety_chain_ros.py` 改用 `SingleThreadedExecutor`。
   - ARM64 离线容器 `trans-robot-lidar:slam-20261223`（含 `pyserial`）内：**5 包编译 `7.30s`**、全量 **`37 passed in 8.85s`**（含 `test_lidar_ros.py` 与 `test_safety_chain_ros.py`）。
   - 新增并执行 [check_rk3588_live_safety_chain.py](check_rk3588_live_safety_chain.py)（`--send-start`，真实 `/dev/inspection_lidar` + 真实 `/dev/inspection_mcu` + `cmd_vel_mux_node` + `safety_supervisor_node` + `mission_node`），**3/3 全绿通过**：
     - **Case 1（真实障碍阻断 + 后退脱困）**：真实雷达测得前向最近障碍 `front_min_m=0.232 m`（`<= 0.35 m`），`safety_supervisor_node` 进入 `stop_obstacle` 将 `/cmd_vel_nav` 前进 `0.20 m/s` 阻断为 `0.0 rpm`；下发后退 `-0.15 m/s` 脱困指令穿透至真实 ESP32-S3，计算目标 `-22.037 rpm`；`mission_node` 初始安全态 `idle`。
     - **Case 2（人工抢占）**：`/cmd_vel_teleop` 成功抢占 `/cmd_vel_nav`（`active_source="teleop"`）。
     - **Case 3（真雷达断流急停锁存）**：`SIGKILL` 杀掉真实 `lidar_node` 后，触发 `latched_fault(scan_timeout)` 自动发布 `/mcu/stop`，真实 ESP32-S3 切入 `stopped` 锁存态并归零，后续 1.0s 内 10/10 帧全部保持 `stopped`、`stopped_latched=true`、`forged_feedback_seen=false`。
   - 宿主机收尾核验：`dmesg` 前后均为 `1,221` 行（新增 0 行）、`BOTH_PORTS_FREE`、`/tmp/rk_safety_live` 已清理、无关容器未触碰。
3. **仿真服务器（`192.168.3.189`）抓拍去重修复与 `pose_source=odom` 巡检对比**：
   - 定位到远端运行的仍是旧版 `gateway/app/main.py` 与 `camera_streamer.py`（未同步本地 `&point=` 按点位取最新抓拍及原子刷新逻辑）；备份至 `/tmp/sim_backup_20261225/` 后热部署最新两份文件并校验 `sha256sum` 一致，重启 `dc-gateway` 与 `dc-sim-core`。
   - 重跑 `check_mission_sim_e2e.py` **全绿通过**：`P01`（`8,513 bytes`, `sha256: 53b01f83090d...`）与 `P02`（`8,499 bytes`, `sha256: 9da7f76fb066...`）哈希完全独立（`SNAP_UNIQUE: True`），中途取消 `P03→P04` 通过。
   - 临时切换 `sim_core.launch.py` `pose_source=odom` 重启 `dc-sim-core` 并执行 `P01→P04` 巡检（任务 `8851c4a4`）：脱离 Gazebo 真值下 4/4 点位依次精准到站并完成 4 张抓拍，耗时 **`62.58 s`**（`status="done"`, `progress=100.0`）；随后立即恢复默认 `pose_source=ground_truth` 并重启确认 `/api/v1/health` 正常。
