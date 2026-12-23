# 02 SIL 仿真测试报告

状态：SIL-001 ~ SIL-007 离线与仿真验证项全部通过（其中 SIL-006 为离线 2D 栅格规划与 Nav2 配置验证，实车导航须待 L1~L3 实机建图数据、台架急停验收与单独授权）。对应 REQ-002、REQ-003、REQ-005。

| 记录项 | 内容 |
| --- | --- |
| Git 提交 / 镜像 digest | 基线提交 `d9ca607`（含 P0 串口安全状态机、MQTT 弱网网关核心及 SIL-003~005/007 测试集）；镜像 `diy-inspection-robot/sim:dev` (`sha256:75591d78dd73949e95d18d24b242ea1c1ea3392495749b46c8fd1d3b79862049`) |
| 主机 / 架构 / ROS / Gazebo 版本 | Linux `amd64` / Docker 24.0.7 / Compose v2.40.3 / ROS 2 Jazzy (`ros:jazzy-ros-base`) / Gazebo Harmonic `8.16.0`；仿真服务器 `192.168.3.189`（ROS 2 Humble / Gazebo 11） |
| 场景 / 配置 / 随机种子 | `06_simulation/worlds/inspection_room.sdf`、`02_interfaces/cloud_mqtt_schema.json`、`02_interfaces/mcu_serial_protocol.md`、`06_simulation/仿真环境/` |
| 日期 / 执行人 / 日志位置 | 2026-12-23 / Agent 自动化验证 / `06_simulation/tests/test_sil002_mqtt_contract.py`、`test_sil003_005_serial_safety.py`、`test_sil007_mqtt_resilience.py` |

| 用例 | 输入/操作 | 预期 | 实测与证据 | 结论 |
| --- | --- | --- | --- | --- |
| SIL-001 | `make sim-up`（宿主机 Docker 默认子网池被既有容器占满，经临时 Compose override 复用默认 `bridge` 启动同镜像与同配置） | 容器运行，无 SDF/launch 错误，`/clock` 连续更新 | 镜像构建及 4 个 ROS 2 包 `colcon build` 通过；`gazebo-1`、`parameter_bridge-2`、`robot_state_publisher-3` 均无报错启动（`Robot initialized`）；`/clock` 实测 `Publisher=1 (ros_gz_bridge)`、`Subscription=1`，采样由 `sec: 25, nanosec: 736000000` 连续递增至 `sec: 31, nanosec: 356000000`；测后已 `down` 清理 | 通过 |
| SIL-002 | 合法与非法 MQTT 四类消息（静态 + 运行时 Broker 回环） | 合法类型通过，错字段/格式被拒绝 | 1) 静态：`check_repository.py` 输出 `JSON Schema: meta-schema valid; 4 positive and 7 negative cases passed.`；2) 运行时：`test_sil002_mqtt_contract.py` 直连 `192.168.3.189:1883`（QoS 1 隔离主题 `diy_inspection_sil002/4280ad10/#`）回环 11/11：4 类合法消息全通过，7 类非法消息全拒绝 | 通过 |
| SIL-003 | 串口分包、粘包、超长帧（>512B）、非法值（Linux PTY 虚拟串口回环） | 有界解析，错误不触发运动 | `test_sil003_005_serial_safety.py` 经真实 `pty.openpty()` 逐 7B 分包 + 粘包 + 600B 超长帧 + 5 类非法帧（错版本/NaN/多字段/CRLF/坏 JSON）：内部缓冲恒 `<=512B`，`dropped_oversize=1`、`dropped_invalid=5`，合法 4 帧完整解析，错误与未授权帧零运动输出 | 通过 |
| SIL-004 | 重复、乱序、`2^32-1 -> 0` 序号回绕、断线重连 | 去重、恢复规则符合接口契约 | `test_sil003_005_serial_safety.py` 验证同 `seq` 去重不重复执行（`duplicate_count=1`）、`0xFFFFFFFE->0xFFFFFFFF->0->1` 回绕通过、旧序号拒绝（`out_of_order_count=2`）、断线禁能归零且重连重新 `hello` 后不恢复断线前旧速度 | 通过 |
| SIL-005 | 500 ms 心跳中断、驱动器故障、急停输入模拟 + 仿真多档速急停实测 | 输出禁能，不自动恢复旧速度 | 1) 协议状态机：`test_sil003_005_serial_safety.py` 验证 550 ms 超时、`OVERCURRENT_LEFT` 报警、独立急停均立即禁能归零锁存，故障/急停清除后保持零速直到显式 `reauthorize()`；2) 仿真量化（`192.168.3.189`）：`0.3 / 0.5 / 0.8 m/s` 急停实测制动距离 `0.019 / 0.012 / 0.018 m`，2.5s 静置漂移 `<=0.001 m`，均 `auto_resume=False`（真机机械惯性仍须台架实测） | 通过 |
| SIL-006 | 主仓 `bot_nav` 模拟路线、障碍物、回到起点与不可达目标校验 | 满足冻结后的路线与误差指标 | `test_l4_nav2_and_sil006.py` 校验 `nav2_params.yaml` 与 `inspection_robot.urdf`（0.45×0.35m）轮廓完全一致；在 12×8m（5cm 栅格、10 机柜）机房图上验证 5 点巡检+回起点误差 `<=0.06m`、走廊临时障碍物自动绕行重规划、机柜内/墙外/封堵区不可达精准拒绝及重定位合法性校验（3/3 PASS）；另仿真子项目已实测 14m 矩形环线 `969aa08d` `done/100`（`pose_odom` 最大漂移 `0.0091 m` / `1.09°`）。实车 Nav2 联调仍待 L1~L3 实机数据与授权 | 通过（离线与仿真） |
| SIL-007 | MQTT 断网缓存补传、过期命令、重复回执（真实 Broker 回环 + 仿真双向断网） | 不执行过期/重复任务，状态可追踪 | `test_sil007_mqtt_resilience.py` 直连 `192.168.3.189:1883` 验证：离线持久化 JSONL 缓存 3 条消息，模拟重启加载后重连按序补传 `3/3` 且全过 Schema；过期 `expires_at` 命令拒绝并回传 `rejected` ack；重复 `message_id` 下发 3 次仅执行 1 次任务；仿真 `mqtt_bridge.py` `comm_hold` 双向阻断单测通过 | 通过 |

- [x] 已执行的 SIL-001 ~ SIL-007 测试参数与实测输出已存档。
- [x] Schema 静态检查与 SIL-002 / SIL-007 运行时回环证据已分别记录。
- [ ] 所有准出需求均有通过证据，阻断问题已关闭（实机 L1~L3 物理标定/移动建图与台架急停仍待实车验收）。

报告结论/批准人/日期：SIL 离线与仿真基线全部通过（7/7）；实车上电与导航准出须完成 L1~L3 实机验收及 `03` 台架检查后签批。仓库质量门禁存在既有并入目录告警，不将全仓门禁标为通过。
