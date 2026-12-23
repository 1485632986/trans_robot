# 02 SIL 仿真测试报告

状态：部分执行（SIL-001、SIL-002 已通过；SIL-003 ~ SIL-007 待主仓固件、驱动、导航与 MQTT 网关模块实现后执行）。对应 REQ-002、REQ-003、REQ-005。当前主仓骨架仅含静态场景、时钟桥接与 MQTT Schema 契约，尚无主仓内运动、导航和网关实现。

| 记录项 | 内容 |
| --- | --- |
| Git 提交 / 镜像 digest | 基线提交 `0fc3573`（工作区含 `test_sil002_mqtt_contract.py`）；镜像 `diy-inspection-robot/sim:dev` (`sha256:75591d78dd73949e95d18d24b242ea1c1ea3392495749b46c8fd1d3b79862049`) |
| 主机 / 架构 / ROS / Gazebo 版本 | Linux `amd64` / Docker 24.0.7 / Compose v2.40.3 / ROS 2 Jazzy (`ros:jazzy-ros-base`) / Gazebo Harmonic `8.16.0` |
| 场景 / 配置 / 随机种子 | `06_simulation/worlds/inspection_room.sdf`、`06_simulation/launch/sim.launch.py`、`02_interfaces/cloud_mqtt_schema.json` |
| 日期 / 执行人 / 日志位置 | 2026-12-23 / Agent 自动化验证 / `06_simulation/tests/test_sil002_mqtt_contract.py` |

| 用例 | 输入/操作 | 预期 | 实测与证据 | 结论 |
| --- | --- | --- | --- | --- |
| SIL-001 | `make sim-up`（宿主机 Docker 默认子网池被既有容器占满，经临时 Compose override 复用默认 `bridge` 启动同镜像与同配置） | 容器运行，无 SDF/launch 错误，`/clock` 连续更新 | 镜像构建及 4 个 ROS 2 包 `colcon build` 通过；`gazebo-1`、`parameter_bridge-2`、`robot_state_publisher-3` 均无报错启动（`Robot initialized`）；`/clock` 实测 `Publisher=1 (ros_gz_bridge)`、`Subscription=1`，采样由 `sec: 25, nanosec: 736000000` 连续递增至 `sec: 31, nanosec: 356000000`；测后已 `down` 清理 | 通过 |
| SIL-002 | 合法与非法 MQTT 四类消息（静态 + 运行时 Broker 回环） | 合法类型通过，错字段/格式被拒绝 | 1) 静态：`check_repository.py` 输出 `JSON Schema: meta-schema valid; 4 positive and 7 negative cases passed.`；2) 运行时：`test_sil002_mqtt_contract.py` 直连 `192.168.3.189:1883`（QoS 1 隔离主题 `diy_inspection_sil002/4280ad10/#`）回环 11/11：4 类合法消息（`telemetry`/`alarm`/`command`/`ack`）全通过，7 类非法消息（缺必需字段、未知 `kind`、非法 `timestamp`/`expires_at` 格式、`battery_pct=120`、非法 `severity`、额外属性）全拒绝 | 通过 |
| SIL-003 | 串口分包、粘包、超长帧、非法值 | 有界解析，错误不触发运动 | 未实现 | 未执行 |
| SIL-004 | 重复、乱序、序号回绕、断线重连 | 去重、恢复规则符合接口契约 | 未实现 | 未执行 |
| SIL-005 | 心跳中断、驱动器故障、急停输入模拟 | 输出禁能，不自动恢复旧速度 | 未实现 | 未执行 |
| SIL-006 | 模拟路线、障碍物、回到起点 | 满足冻结后的路线与误差指标 | 未实现 | 未执行 |
| SIL-007 | MQTT 断网、过期命令、重复回执 | 不执行过期/重复任务，状态可追踪 | 未实现 | 未执行 |

- [x] 已执行的 SIL-001 / SIL-002 测试参数与实测输出已存档。
- [x] Schema 静态检查与 SIL-002 运行时回环证据已分别记录。
- [ ] 所有准出需求均有通过证据，阻断问题已关闭（待 SIL-003 ~ SIL-007 补齐）。

报告结论/批准人/日期：部分通过（SIL-001、SIL-002 通过；整体 SIL 准出待 SIL-003 ~ SIL-007 完成后签批）。仓库质量门禁通过不等于整体 SIL 通过。
