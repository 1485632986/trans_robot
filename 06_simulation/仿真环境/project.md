# project.md — 项目总览 · 巡检机器人 Gazebo 仿真环境

> 版本 v1.0 · 2026-12-22 · 维护者：lead · 状态：已上线可用
> 定位：**Gazebo 侧仿真验证与调试环境**。巡检平台已开发完成；本项目负责仿真侧，
> 让平台对接与调试者在不依赖实体机器人的前提下完成测试、验证与仿真熟悉。

## 1. 项目三大用途
| # | 用途 | 说明 |
|---|---|---|
| 1 | **平台对接验证** | 已开发的巡检平台通过开放协议（MQTT/REST/WS/WebRTC）接入仿真环境，完成遥测、任务、视频、告警的功能验证 |
| 2 | **Gazebo 原生调试** | 全功能 gzclient 经 noVNC 浏览器直达：插入障碍物、拖拽模型、调物理参数、遥移机器人，观察仿真反应 |
| 3 | **仿真熟悉（教学）** | 以本环境为教学样本，掌握 Gazebo/ROS2/数字孪生的概念、协议与调试方法（学习路径见 §7） |

## 2. 已部署系统（全部实测在线）
| 组件 | 技术 | 容器 / 端口 | 职责 |
|---|---|---|---|
| 仿真内核 | Gazebo Classic 11.10.2（无头 gzserver + Xvfb 1920×1080 + GPU 渲染） | `dc-sim-core` / 无宿主端口（GUI 走 6080） | 物理、场景、传感器渲染 |
| 机器人框架 | ROS 2 Humble，包 `sim_core`（mqtt_bridge / waypoint_controller / camera_streamer / env_injector 四节点） | 同上 | 遥测、航点导航、视频推流、环境与异常注入 |
| 机器人模型 | 差速底盘 + 2D 激光 + 2DOF 云台 + 可见光相机（URDF/Xacro） | `sim/models/robot/robot.xacro` | 被测对象 |
| 场景 | 12×8m 机房：中央走廊 + 10 机柜（P01-P10 巡检点） | `sim/world/datacenter.world` | 测试环境 |
| 原生 GUI | gzclient（1920×1080 最大化）+ x11vnc + websockify | `:6080` noVNC 网页 | Gazebo 原生调试界面（浏览器直达） |
| 对接网关 | FastAPI + paho-mqtt | `dc-gateway` / **:8000** | REST 任务/控制/注入/快照 + WS 遥测 |
| 消息总线 | mosquitto 2 | `dc-mqtt` / **:1883** | `pt/robot/r1/*` 遥测与指令 |
| 视频流 | mediamtx（ffmpeg 推流 H264） | `dc-media` / **:8554 RTSP · :8889 WHEP · :8888 HLS** | 可见光实时流 |

## 3. 访问入口（内网，均无鉴权）
| 入口 | 地址 | 用途 |
|---|---|---|
| 调试台 | `http://192.168.3.189:8000/console` | 视频+遥测+任务+注入一页式（最小对接范本） |
| Gazebo 原生 GUI | `http://192.168.3.189:6080/vnc.html?autoconnect=true&resize=scale` | 插障碍物/拖模型/调物理 |
| REST API | `http://192.168.3.189:8000/api/v1/...` | 程序化对接 |
| MQTT | `mqtt://192.168.3.189:1883`，前缀 `pt/robot/r1/` | 遥测订阅/指令下发 |
| WS 遥测 | `ws://192.168.3.189:8000/ws/telemetry` | 实时遥测流（接入回放 50 条） |
| 一键演示 | 服务器执行 `bash /opt/inspection-sim/deploy/server/demo.sh` | 6 步演示自动判定 PASS/FAIL |

## 4. 总体数据流
```
巡检平台 / 调试台 / Gazebo GUI
   │ REST(任务/点动/云台/注入)  WS·MQTT(遥测/事件)  WebRTC/RTSP/HLS(视频)  HTTP(快照)
   ▼
服务器 192.168.3.189 · Docker Compose（dc-gateway ⇄ dc-mqtt ⇄ dc-sim-core → dc-media）
dc-sim-core 内：gzserver(world+robot) ← spawn_entity；业务四节点用 ROS 话题互联，
对外统一经 mqtt_bridge 折算成 pt/robot/r1/* 协议（详见 docs/interface-spec.md）。
```

## 5. 目录与文档体系
| 路径 | 内容 |
|---|---|
| `project.md` | 本文件：项目总览 |
| `rules.md` | 硬性规则（服务器红线 + 仿真铁律，源自 9 条实战教训） |
| `workflow.yaml` | 结构化工作流：部署 / 日常调试 / 场景持久化 / 测试执行 / 故障排查 |
| `testspec.md` | 测试规格：FT 功能 / IC 接口符合性 / ST 稳定性 / GT 场景GUI / PT 平台对接 |
| `risk.md` | 风险登记册 |
| `agent.md` | Agent 协作章程（团队、凭据、写范围） |
| `status.md` | 状态单一事实源（探测/决策/风险/部署日志/变更日志） |
| `docs/` | design.md（方案 v1.0）· interface-spec.md（对接规范）· mvp-checklist.md · uat-report.md |
| `docs/gui-guide.md` | **Gazebo 原生 GUI 使用指南**（面板详解/插障碍物/经典测试剧本） |
| `deploy/` | docker-compose.yml · server/setup.sh · server/demo.sh · server/soak.sh · probe*.sh 诊断脚本 |
| `sim/` | world + robot.xacro + `sim_core` ROS2 包 |
| `gateway/` | FastAPI 应用 + console.html 调试台 |
| `logs/` | 探测/截图/验收证据 |

## 6. 角色
| 角色 | 谁 | 职责 |
|---|---|---|
| lead（总控） | lead | 部署编排、集成审查、服务器变更、文档维护 |
| sim-models / sim-nodes / gateway-dev | Agent 团队 | 镜像模型 / ROS2 节点 / 网关与规范（已交付） |
| 调试者/学习者 | 用户 | 用 console 与 Gazebo GUI 做验证、调试与仿真练习 |

## 7. 仿真熟悉路径（教学）
1. **看**：console 打开视频流 + 发一个全路线任务，对照 GUI（noVNC）里机器人物理行走
2. **玩**：GUI 里 Insert 一个箱子堵走廊 → 发任务 → 观察机器人卡住/告警（理解物理与导航关系）
3. **懂**：读 docs/interface-spec.md 理解协议（MQTT 主题、JSON Schema、并发语义）
4. **改**：改 `sim/world/datacenter.world` 或 `scene.yaml`（坐标/机柜/参数）→ 上传 → `docker compose restart sim-core` 验证
5. **精**：读 `sim_core` 四节点源码，理解 bridge/控制/推流/注入的实现

## 8. 里程碑
M0 需求共创 ✅ · M1 方案定稿 ✅ · M2 部署上线 ✅ · M3 网关与规范 ✅ · M5 异常注入 ✅ ·
M4 平台对接（等用户把已开发平台接入，规范与范本就绪）· M6 二期路线（nav2/真实红外/AI 数据闭环/多机器人）
