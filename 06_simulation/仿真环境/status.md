# status.md — 项目状态单一事实源

> 维护者：lead。任何 Agent 完成阶段性工作后在此追加记录；冲突时以本文件最新内容为准。
> 最后更新：2026-12-22 11:26

## 1. 当前状态总览
- **阶段**：Phase 4 — 平台已开发完成；本项目进入「Gazebo 仿真验证与调试 + 用户熟悉」运营期
- **当前里程碑**：M4 平台对接（等用户把已开发平台接入）· 日常调试/教学流程已就绪
- **整体进度**：90%（部署+自测+浸泡+GUI 全绿 ✅ · 文档体系 v1.0 建立 ✅ · UAT 报告除 P 组外就绪）
- **阻塞项**：平台对接联调（等用户启动；调试台与 GUI 可随时演示）

## 2. 服务器环境基线（已探测 ✅ 2026-12-22 11:24）
| 探测项 | 结果 | 结论 |
|---|---|---|
| SSH 连通性 | ✅ 192.168.3.189:22 可达 | 凭据有效（密码含结尾 @） |
| 操作系统 | Ubuntu 20.04.6 LTS / 内核 5.15.0-122 | 稳定但偏旧，建议容器内用 22.04+ 镜像 |
| CPU | 56 逻辑核（Xeon v4 代） | 充裕 |
| 内存 | 62 GiB（可用约 60 GiB） | 充裕 |
| 磁盘 | 11 TB，已用 5% | 充裕 |
| GPU | RTX 3070 / 8 GB | Gazebo 轻松；Isaac Sim 临界（中场景） |
| Docker | 24.0.7 ✅；compose 插件缺失 ⚠️ | 部署时补装 docker-compose-plugin |
| 已占用端口 | 22 / 555 / 10007 / 631 / 6010-6012 | 新服务避开，规划 8000-8100、1883、8554 段 |
| 负载 | load≈0，已连续运行 178 天 | 基本空闲；**禁止重启** |

原始探测输出：`logs/env-probe-20261222.txt`

## 3. 需求共创问题（Q1-Q10）
| # | 主题 | 问题摘要 | 回答 | 状态 |
|---|---|---|---|---|
| Q1 | 机器人形态 | 本体形态（轮式/轨道/足式/组合）？ | 轮式底盘+云台 | ✅ |
| Q2 | 巡检场景 | 场景类型与地图规模？ | 机房/数据中心 | ✅ |
| Q3 | 仿真器选型 | Gazebo / Isaac Sim / Web 数字孪生 / 按硬件自动？ | 按硬件自动选 → 方案 A（Gazebo+ROS2） | ✅ |
| Q4 | 服务器权限 | 可安装范围、端口避让、维护窗口？ | 基本空闲，可自由安装；不重启宿主机 | ✅ |
| Q5 | 平台对接 | 巡检平台技术栈与对接协议？ | 自研 Web 平台，协议可定义 | ✅ |
| Q6 | 传感与异常 | 需要哪些传感器数据与异常事件？ | 相机+热成像+环境量 | ✅ |
| Q7 | 控制粒度 | 任务级 / 点动 / 实时遥控？ | 任务级+点动 | ✅ |
| Q8 | AI 数据闭环 | 是否需要仿真生成训练/验证数据？ | 二期再说，先跑通仿真 | ✅ |
| Q9 | MVP 验收 | 第一版验收标准与时间？ | 1 周端到端演示（目标 2026-12-29） | ✅ |
| Q10 | 协作方式 | 团队分工与产出物约定？ | lead 主导 + 用户关键点确认 | ✅ |

## 4. 方案设计
**→ 正式文档：`docs/design.md`（v0.1，2026-12-22，待评审）**
一句话结论：Gazebo Classic 11 + ROS2 Humble 容器化仿真核心 + FastAPI 网关 + mosquitto MQTT 总线 + mediamtx 视频流，端口 1883/8000/8001/8554/8889/8888/8080（全部实测空闲），MVP 目标 2026-12-29 端到端演示。

## 5. 决策记录（ADR）
| 日期 | 决策点 | 选项 | 结论 | 原因 |
|---|---|---|---|---|
| 2026-12-22 | 部署方式 | 裸机 vs Docker | Docker（Q4 确认） | 服务器 178 天未重启，容器化可复现、可回滚 |
| 2026-12-22 | 仿真器选型 | Gazebo / Isaac Sim / Web | 方案 A：Gazebo 11 + ROS2 Humble（自动选型，待评审） | RTX3070 8G 对 Isaac 临界；Gazebo 生态与迭代速度最优 |
| 2026-12-22 | 网关技术栈 | FastAPI / Node | FastAPI + paho-mqtt（草案） | 快速迭代，Python 与 ROS2 桥接生态顺 |
| 2026-12-22 | 视频链路 | RTSP / WebRTC / HLS | mediamtx 三协议并出，平台优先 WebRTC | 自研 Web 平台，浏览器原生低延迟 |
| 2026-12-22 | 热成像实现 | 真实渲染 vs 合成热图 | MVP 合成热图，二期真实渲染 | 1 周 MVP 风险最低 |
| 2026-12-22 | **方案设计定稿** | docs/design.md v0.1 评审 | **用户确认「通过」→ 定稿 v1.0** | 部署实测修订并入（status.md §6.2） |

## 6. 风险与阻塞
| 风险/阻塞 | 等级 | 缓解 |
|---|---|---|
| 密码登录方式安全性弱 | 中 | 改用 SSH 密钥（待用户同意） |
| docker-compose 组件缺失 | 低 | 部署首日补装 docker-compose-plugin（实测确认缺失） |
| nvidia runtime 未注册到 Docker | 中 | nvidia-ctk runtime configure + reload docker（实测确认） |
| Gazebo 无头渲染兼容性 | 中 | Xvfb+EGL，兜底 ffmpeg 合成流 |

### 6.1 部署日志（2026-12-22）
- 11:50 网络探测：TUNA（pypi/apt/docker-ce 仓库）✅；docker hub 与多数国内 registry 镜像源 ❌；`docker.1panel.live` ✅（唯一可用 registry 镜像源）；服务器无 curl（用 wget）。
- 11:53 服务器准备完成：docker-compose-plugin v2.35.1（TUNA docker-ce 仓库）✅；daemon.json registry-mirrors 统一替换为 docker.1panel.live + nvidia runtime 注册成功（SIGHUP reload，宿主既有容器未受影响）✅；eclipse-mosquitto:2 拉取自检 ✅。
- 11:55 项目上传 /opt/inspection-sim（32 文件）。
- 11:56 首次构建失败：gateway Dockerfile `COPY app` 与根构建上下文不匹配 → 修正为 `COPY gateway/app`（与 sim-core 根上下文约定一致）；移除 compose 废弃 version 键。
- 11:58 重新构建中（后台，日志 /opt/inspection-sim/build.log）。
- 12:08 栈全部启动（4 容器）；网关 mqtt:true；发现宿主 easy_darwin 容器（占 555/10007）长期崩溃循环（重启 236742 次），与本项目无关、未触碰，建议用户择期处理。
- 12:18-12:22 部署调优四连（详见本节末「部署修订记录」）：①出生点改世界原点对齐 odom 系 ②相机 remap 改绝对路径 ③camera_streamer PIL/Image 命名冲突修复 ④Xvfb 陈旧锁清理。
- 12:22 网关快照卷挂载点修正（/data → /data/snapshots）。
- 12:28-12:35 端到端自测全绿：RTSP H264 推流稳定、可见光 JPEG/热成像 PNG 快照、full route 任务 P01→P10 done/100%、到点自动抓拍、5 类异常注入事件全部符合预期、comm_loss 8.5s 精确空洞、运行中任务取消 204/404。T4/T5/T6 验收达成。

### 6.2 部署修订记录（服务器实测发现的实现问题与修法）
1. **spawn 坐标系**：xacro 的 `odometry_source=world` 在 Gazebo URDF→SDF 转换中值被污染（"world "带尾随空格）被拒，退化 encoder 模式 → odom 系=出生点系。对策：出生点固定世界原点 (0,0,0)，odom 系与场景系天然对齐（launch 文件已注释）。
2. **相机话题 remap**：`~/image_raw` 私有名形式未生效（节点名=传感器名 front_camera）→ 改绝对路径 `/front_camera/image_raw:=/cam_visible/image_raw`。
3. **PIL/sensor_msgs 命名冲突**：`from PIL import Image` 与 `from sensor_msgs.msg import Image` 冲突，首次写快照即 AttributeError 崩溃 → `from PIL import Image as PilImage`。
4. **Xvfb 陈旧锁**：容器重启时旧 Xvfb 被 SIGTERM 未清 `/tmp/.X99-lock` → 新 Xvfb 拒启 → 渲染禁用。entrypoint 启动前清锁并等待 socket 就绪（entrypoint 已改用「手动 Xvfb + DISPLAY + exec」替代不可靠的 xvfb-run）。
5. **快照卷挂载**：网关侧卷挂载 `/data` 与 SNAP_DIR `/data/snapshots` 差一层 → compose 改挂 `/data/snapshots`。
6. **jog duration 透传丢失**：网关重建 jog 字典时丢 `duration`（两次实测位移≈1s，即控制器缺省值）→ main.py 透传并校验 [0.05,30]；控制器日志确认 `for 4.00s`，位移恢复 ~1.2m/4s。对接规范已同步。
7. **diff-drive 锁存导致穿墙（重要教训）**：gazebo_ros diff drive 会锁存最后一条 cmd_vel；诊断用手动 `ros2 topic pub /cmd_vel` 结束后无零速 → 机器人以 0.3m/s 倒车 6 分钟挤穿墙逃出房间（物理_solver 慢速渗透）。修复：控制器 idle 分支由 `return` 改为**持续发零速心跳（20Hz）**；回归：2 点任务后静止 14s 位移仅 0.002m。**规程：任何手动 cmd_vel 诊断后立即发零速或重启 sim-core**。
8. **x11vnc 后台即死（-nopw 教训）**：x11vnc 无密码运行时打交互警告横幅，后台（无 stdin）读到 EOF 即退出，未监听 5900 → 浏览器 noVNC 无法连接。修复：加 `-nopw`。
9. **entrypoint bash 监督死锁（重要）**：entrypoint 子 shell 上下文中 bash 监督循环死锁于 do_wait（SigBlk 含 SIGCHLD，僵尸子进程永不回收，对照 `docker exec -d` 同构监督循环正常）。对策：gzclient/x11vnc/websockify 全部改由 **ros2 launch 的 ExecuteProcess(respawn=True, respawn_delay) 监督**（launch 原生进程管理，日志可见、自动重启）；entrypoint 内已注释警告勿移回。世界文件新增 `<gui><camera>` 初始俯瞰视角（打开即见机房全景）。
10. **车轮关节轴符号错误——一天三撞的最终根因（重要）**：xacro drive_wheel 宏 `rpy="${pi/2} 0 0"` + `<axis xyz="0 0 1">` 在数学上把子系 z 轴映射到父系 **-y**，正转即倒车 → **车身相对 cmd_vel 镜像行驶**（cmd 向东车身向西），而 encoder odom 按指令轮转积分、自洽"正确"。机柜布局 x/y 完美对称、环线预设以原点为中心（镜像不变）、快照永远对着"某个"机柜——三层对称把镜像掩盖了整个 MVP 期。暴露方式：用户矩形路线 (±4,±0.5) 行驶中，无摩擦前滚球在"倒着开"时失去侧向约束 → 12-20° 横向漂移，4m 长边累计 ~1m，车身斜插南排机柜区（激光停障 0.25m 救停）。修复：rpy 改 `-pi/2`；jog 前进实测 odom 与世界 x 一致到 0.1mm、长边直行 y=0.500 精确在线（旧侧漂消失）。此前两起"GUI 遥移撞柜"事故（§7 15:05/17:15 条目）的"遥移失联"判定部分为误诊——镜像才是主因，encoder odom 不跟传送的问题真实存在但被镜像掩盖放大。附带发现：`<odometry_source>` 无论 world/WORLD、无论 topic/file spawn 均被 Param 拒绝（此前"转换污染"记录即此），已从 xacro 移除（行为仍为 encoder）；曾尝试 `gz sdf -p` 预转换产物 + `-file` spawn，因离线转换同样镜像轮轴且参数仍被拒而**放弃并删除产物**（gen_robot_sdf.sh 弃用）。

## 7. 变更日志
- 2026-12-22 11:26 创建 status.md；完成服务器只读探测；发出共创问题 Q1-Q10。
- 2026-12-22 11:35 Q1-Q10 全部回收（全选推荐项）；补装探测（compose 缺失/nvidia runtime 未注册/端口空闲）；产出 docs/design.md v0.1，待用户评审。
- 2026-12-22 11:50 设计评审期间先行本地脚手架（未动服务器）：T9-T12 并行（3 个子 Agent + lead 编排层）；细节修订：WS 与 REST 共用 8000（8001 取消）、gzweb 3D 预览顺延二期、热成像流以"俯视热力图快照"为主。
- 2026-12-22 12:00 gateway-dev 交付并经 lead 集成审查（py_compile 复验 + 冒烟 34/34 + 关键约定抽查）；T11 关闭；发布 docs/interface-spec.md v0.1（平台对接直接可用）。
- 2026-12-22 12:10 sim-nodes 交付并经 lead 集成审查（8 文件 py_compile 复验 + scene.yaml 坐标断言逐点通过 + gateway 场景解析兼容性确认：points 字典结构两侧一致）；T10 关闭。关键决策：points=null=全 10 点、thermal 注入联动事件、jog 安全上限、ffmpeg TCP 推流。
- 2026-12-22 12:20 sim-models 交付并经 lead 集成终审：world 10 机柜坐标/6 墙体段断言通过、world 零插件（插件全在 xacro）、xacro 插件与 remap 全匹配、entrypoint 纯 LF 且服务器侧 bash -n 通过、launch 默认路径与实际文件位置一致；T9 关闭。本地脚手架（T9-T12）全部完成，全部通过 lead 复验。
- 2026-12-22 12:40 服务器部署+全链路自测完成：T4（部署）/T5（网关）/T6（异常注入）关闭；验收证据见 docs/mvp-checklist.md（16 项全绿）。工作板就绪 T7（平台联调）。
- 2026-12-22 12:45 用户确认设计评审「通过」→ design.md 定稿 v1.0 并写入决策表；交付 README.md（快速开始/运维/故障排查）；T8 开工（UAT 报告部分待 T7 后补齐）。
- 2026-12-22 12:50 第 3 轮·接入前加固（全部完成）：①WS /ws/telemetry 服务端实测 ✅（秒回放 8 条：env×5+status×3）②HLS m3u8 ✅ ③WHEP OPTIONS 204+CORS ✅ ④compose 健康检查上线（mqtt/gateway/sim-core 全部 healthy；mediamtx 为 scratch 镜像无 shell 跳过）⑤sim-core 重启韧性测试 ✅（重启后相机/快照/MQTT 自动恢复，Xvfb 陈旧锁修复在反复重启下可靠）⑥幂等性复验 ✅（setup.sh 全跳过、up 全 Running）。附注：docker exec 内跑 ros2 topic hz 偶发 rcl wait-set 报错为诊断工具暂态，不影响栈（快照有帧为证）。
- 2026-12-22 12:55 第 4 轮·全栈重启演练 ✅（4 容器整体 restart 后全部自动恢复，快照/WS 立即可用）；jog duration 透传修复+复测 ✅（4.00s 生效）；发现并修复 diff-drive 锁存穿墙问题（idle 零速心跳）✅，2 点任务回归 done/100 + 静止位移 0.002m。详见 §6.2 第 6/7 条。
- 2026-12-22 13:00 第 5 轮·浏览器调试台上线：gateway 新增 GET /console（自包含 HTML：WebRTC WHEP 播放器 + WS 遥测 + 任务/点动/注入按钮 + 快照轮询）。真实浏览器（headless Chromium）实测：**WHEP 握手成功、WS 已连接、可见光快照渲染出 Gazebo 机房场景**（证据 logs/console_test.png）；视频动态播放留待用户真浏览器确认。CUA 启动 Edge 需用户授权超时未批 → 已按规则改用 headless 非交互路线。
- 2026-12-22 13:10 第 6 轮·收尾件全部完成：①deploy/server/demo.sh 一键演示脚本交付并实测 **6/6 全 PASS**（下发任务→90s 巡检观察→注入→快照→视频通道→汇总）；②热成像热力图**视觉验收通过**（logs/thermal_qa.png：P05 注入点红色 88.0°C，其余蓝色 22-28°C，含烟感计数与 R1 home 标记）；③稳定性证据：4 容器 RestartCount 全 0，sim-core 仅占 3 核/500MB（宿主 56 核/62G 余量巨大）。**服务器侧工作全部完成，仅余 T7 平台接入联调（等用户）。**
- 2026-12-22 13:20 第 7 轮·启动连续 3 个全路线任务浸泡测试（deploy/server/soak.sh，后台作业，预计 15-20 分钟）：验证多任务持续运行下的内存稳定性/零崩溃/快照文件累积情况；完成后将证据写入 docs/uat-report.md §2 并收口。
- 2026-12-22 13:15 第 8 轮·浸泡测试完成 ✅：三次干净全路线任务 **done/100**（7e3dd115 3:00 / 56aedf49 3:16 / 含演示任务 a4ee9182 共 3 次完成）；内存全程平稳（500±0.5MiB）；四容器重启计数全程 0；快照累积 44 个（线性可控）。首轮超时定性为**并发 task_start 被机器人按设计忽略**（日志 WARN 铁证），该并发语义已写入 interface-spec（「并发语义」节）并记入 uat-report §2-G。**至此服务器侧 100% 完成，唯一剩余 T7 等待用户平台接入。**
- 2026-12-22 13:40 **Gazebo 原生 GUI 上线（用户需求）**：sim-core 新增 x11vnc/novnc/websockify 组件层；gzclient+x11vnc+websockify 由 ros2 launch ExecuteProcess(respawn) 监督；宿主端口 6080 暴露；调试台新增「打开 Gazebo 原生界面」按钮。实测：三进程存活、5900/6080 双监听、noVNC HTTP 200、GUI 画面显示机房 10 机柜俯瞰（logs/gazebo_gui3.png）。历经两次失败形态（x11vnc 横幅自杀、bash 监督死锁）均记录于 §6.2-8/9。
- 2026-12-22 13:45 **GUI 观感优化（用户反馈：页面为什么是黑边小块）**：根因=noVNC 默认 1:1 左上对齐 + 远程屏 1280×1024 与浏览器 1920×911 不匹配。修复：Xvfb 升 1920×1080、预置 ~/.gazebo/gui.ini（gzclient 最大化启动）、noVNC 链接加 `?autoconnect=true&resize=scale`。实测 1920×1080 满幅（logs/gazebo_gui4.png，FPS 59）。注意：GUI 内改动的场景（如拖动机柜）在容器重启后复位。
- 2026-12-22 14:00 **文档体系 v1.0 建立（用户定位更新：平台已开发，项目聚焦 Gazebo 验证调试与仿真熟悉）**：新增 project.md（总览/三大用途/入口/教学路径）、rules.md（服务器红线 A 组 + 仿真铁律 B 组 10 条，源自 9 条实战教训 + 对接协议/安全/文档规则）、workflow.yaml（7 个结构化工作流）、testspec.md（FT/IC/ST/GT/PT 测试规格与回归口径）、risk.md（12 项风险 + 9 条教训登记）；agent.md 升 v1.1（定位与文档地图更新）。
- 2026-12-22 14:20 **障碍物模型库上线 + GUI 指南交付**：sim/models 新增 4 个障碍物模型（Crate Box 1m³ 橙 / Barrel ⌀0.6 蓝灰 / Pillar 0.4×0.4×2 灰 / Pallet Low 1.2×0.8×0.15 棕），经 gz CLI 孵化→查询→删除全生命周期实测通过；Insert 面板现含 ground_plane/sun/robot + 4 障碍物；交付 docs/gui-guide.md（面板详解/视角操作/摆放易错点/5 个经典测试剧本）。
- 2026-12-22 14:50 **自定义轨迹功能上线（用户需求：小车按指定轨迹跑起来）**：waypoints 自由坐标任务（1..50 点，|x|≤5.5/|y|≤3.5，可选 yaw/dwell/name）+ loop 循环模式（控制器回绕直到取消）。实测：矩形 4 点任务直达 (4,0.8)（位移 4.03m≈0.29m/s）；短环路 loop 日志「task loop: wrapping to lap start」；取消干净。涉及 waypoint_controller/gateway/console/interface-spec/testspec 同步更新；调试台新增「自定义轨迹」卡片（JSON 输入+循环开关）。
- 2026-12-22 15:05 **首次轨迹碰撞事故复盘与复位（用户报告撞柜）**：根因=用户 GUI 拖动的机柜停在走廊内挡路（抓帧铁证：南排机柜旋转错位、小车卡两柜之间），轨迹 JSON 本身安全。执行标准复位（restart sim-core → 场景/小车回初始、GUI 改动清零）+ 清除卡住任务 e9eeac35；复位后小车 (0,0) idle、场景整齐、FPS 59.74（logs/gui_reset.png）。经验固化为 gui-guide.md §5.1（安全巡航 JSON 六原则 + 4 条已验证路线）与 §5.2（复位三档）。
- 2026-12-22 16:40 **调试台轨迹输入体验修复（用户报告 JSON 解析失败）**：根因=用户把 4 条预设路线 JSON 一起粘贴（4 个独立 JSON 文档，JSON.parse 只吃一个，在首个 `]` 后报"position 101"）。修复：调试台轨迹卡片新增 **预设下拉框（①走廊环线/②北排巡线/③全场大环/④回原点）** 选择即填入；解析器加容错——多块粘贴自动取第 1 块并在事件流告警。页面已上线（wpPreset 3 处引用验证）。
- 2026-12-22 17:15 **撞柜二连根因+激光保护停障上线**：①用户按 gui-guide「遥移测试」剧本在 GUI 拖动机器人 → **Gazebo 传送不重置编码器里程计 → odom 与世界坐标失联**（odom (1.94,0.05) vs gz 实测 (-2.37,-1.25)）→ 控制器按错误坐标系导航撞柜；②对策：上线**激光保护停障**（前向 /scan 扇区 0.25m 内有障碍即 hold，jog 前进与自由轨迹任务生效；命名巡检点任务豁免——巡检站位 0.3m 会合法看到柜面，首次实现曾把 P01 巡检中的小车永久 hold，已语义化修复）；实测：箱子挡路 → held → 移除 → 自动恢复 done/100 ✅；③规则新增 B11（遥移后必须重启）/B12（停障生效范围）；gui-guide 遥移剧本补 ⚠️ 警告；执行标准复位，小车已回原点、odom 已对齐。
- 2026-12-22 18:10 **一天三撞最终根因修复 + 遥移安全化（重要）**：①**轮轴镜像 bug 根治**（新规则 B13，根因链见 §6.2-10）——jog 前进 odom/世界 x 一致到 0.1mm，长边直行 y=0.500 精确在线（旧 12-20° 侧漂消失）；②**控制器位姿源切换 `/gazebo/model_states` 世界真值**（遥移即时跟随；任务中遥移实测：位姿三方吻合 + 任务继续 + 停障接住；**B11 反转为"遥移安全，无需重启"**，同时 world 文件加 `gazebo_ros_state` 插件提供 set/get_entity_state 服务）；③**停障补强两道门**（B12 扩充）：fresh-scan fail-safe（雷达死=保持而非盲走）+ 0.15m 旋转相位暂停；④验收全绿：用户矩形路线 mirrorfix01 **done/100**（车真实到达 WP04 (4,-0.5)，odom=世界=控制器三方一致）、路障端到端 e2e_stop：柱挡路 → held → 删柱 → 自动恢复 → **done/100**；现场复位 tasks=0、车回原点。gui-guide 遥移剧本、testspec GT-05 同步改写。
- 2026-12-22 19:40 **真机移植准备（用户确认 RK3588 方向）**：①控制器新增 **`pose_source` 双模参数**（ground_truth=仿真真值 | odom=真机轮式里程计），launch 参数切换，仿真/真机同一套代码，启动日志校验位已实测（`pose_source=ground_truth`）；②交付 **docs/porting-rk3588.md v1.0**：三层架构梳理（业务/协议层 A 级原样复用 ≈70% · 仿真替代层 B/C 级换源/删除 · 硬件抽象层 D 级新增：底盘/雷达/相机/传感器/定位栈驱动）、文件级项目分级总表、8 段关键代码中文注释（任务状态机/停障三道门/位姿双模/零速心跳/MQTT 桥/任务入口/媒体管线/scene.yaml 锚点）、RK3588 适配清单与四阶段路线。
- 2026-12-22 20:15 **操作台调试套件上线（用户需求：路线之外的仿真调试）**：①调试通道 `/sim/debug`（MQTT `pt/sim/debug` 双向打通）；②新增仿真专用节点 **sim_debug**（teleport 走 set_entity_state 服务 / spawn_obstacle 支持 ahead 相对放置 / remove_obstacle / clear_obstacles，gz CLI 孵删全生命周期校验）；③控制器承接 **set_params**（v_drive/max_angular/arrival/dwell 运行时覆盖，限幅+重启复位）/ **reset_params** / **estop**（取消任务+清零+清点动）；④网关新增 `POST /api/v1/debug`；⑤操作台新增「调试 · 停障/场景/控制」卡片（停障演示一键剧本、放/删障碍、瞬移/回原点、调速、紧急停止）+ 顶栏「前方最近障碍」「停障徽标」+ 调试卡片 odom/truth/Δ 坐标一致性三元组（真机=里程计漂移表）；⑥status 遥测新增 front_min/hold/pose_odom/pose_truth 字段。自动测试全绿：set_params 生效（v_drive=0.500 日志）、瞬移精确到位（world pose 0.99997）、放障→held→清障→恢复→done/100、estop 即停、status 四字段消息级验证（ros2 echo 显示截断为假象）。修复：SetEntityState.Request 无顶层 reference_frame 字段（AttributeError，已移除）。gui-guide §5.3、porting-rk3588 分级表同步。
- 2026-12-22 20:50 **操作台实时性升级 + 三栏布局（用户需求）**：①相机 15→30fps（xacro update_rate 30 实测 28.1Hz）、码率 800→1200kbps、抓拍 1→2Hz 写盘 + 页面 1s 轮询；②布局改三栏（左=视频+抓拍 / 右上=遥测事件独占 / 右=任务+轨迹+注入+调试），1920 宽或 ~911px 高度下无页面滚动；③实时性结论：WebRTC 链路端到端约 0.3–1s 属实时，视频管线全程仅 ≈0.24 核（56 核服务器余量巨大）；④顺带发现：gzclient（noVNC GUI）持续渲染占 ≈19 核——无人观看时也在烧 CPU，列为可选优化（按需启动 gzclient）。gui-guide §5.4 同步。
- 2026-12-23 09:55 **gzclient 按需启停上线（用户确认：平时不开原生 GUI）**：①launch 移除 gzclient 常驻进程（x11vnc/websockify 保持 launch respawn 监督，B5 规则改写为分工语义）；②sim_debug 新增 GUI 托管：gui_start/gui_stop 动作 + 自动驾驶仪（10s 轮询 /proc/net/tcp 数 :5900 ESTABLISHED 连接=观看者数：**有观看者自动拉起、无人观看 300s 自动关闭**、30s 防抖）；③控制台「打开 Gazebo 原生界面」按钮改为先 gui_start 再开窗 + 调试卡片新增「关闭 Gazebo GUI（省CPU）」；④实测：闲置 CPU **2776% → ~500%**（省约 22 核）；观看中断线/pkill 后 10s 轮询自动恢复 GUI；启动→渲染（截图确认 Gazebo UI）→停止全周期通过；⑤修复两处：SetEntityState.Request 无顶层 reference_frame（前轮遗留）+ gui_stop 僵尸进程（Popen 句柄轮询 reap + _gzclient_pids 过滤 Z 状态，防 gui_start 被僵尸阻塞）。gui-guide §5.5 同步。
- 2026-12-23 10:55 **放障砸飞事故根治 + 一键救援上线（用户报告：放障碍时车速太快把车砸飞）**：①**根因链**（probe80~87 复盘）：spawn 决策用 /sim/status 2Hz 缓存位姿（滞后≤0.5s）+ gz CLI 孵化延迟 1~3s → 柱子在"决策后 1~3s 的车身实际位置"凭空出现 → 60kg 动态柱深度穿插 → ODE 冲量把车炸飞（trace 铁证：决策位姿 1.4s 滞后导致"外推"恰落在真实车身上，柱被弹飞至 (2.42,1.26,z=0.37)）；顺带证实 /gazebo/model_states 发布率仅 ~1Hz，也不能做放障决策源。②**修复五件套**（B14 固化）：a. 决策位姿改 `/gazebo/get_entity_state` 服务瞬时真值（2s 超时 → model_states 缓存 → status 缓存三级降级，全带日志）；b. ahead 相对放置瞄准"实体化时刻预测车位"（真实位姿+速度×2.0s）；c. 安全间距=模型半宽+0.35m+1.2×车速：不够则 ahead **自动外推** / 绝对坐标**拒绝**（force:true 可强制，事件流 warn 提示带操作指引）；d. 新落点与已有调试障碍**重叠互检**（probe88：同点叠放被拒）；e. 生成 z 按 MODEL_ORIGIN_Z 中心原点+0.005（旧代码 -z 0，若被覆盖会把柱子半埋进地板）。③**一键救援 rescue 动作**：清调试障碍+瞬移回原点+动量清零（事件流提示"任务中安全"）；控制台调试卡片新增「一键救援」按钮。④验证矩阵全绿（probe84~88）：无障碍起步无幽灵 hold、0.8m/s 行驶中绝对近点拒绝（投影距 0.25m<1.59m，数学吻合）、ahead 自动外推（请求 0.5m→落在 5.06m）、到站静止放行完好（z=1.0 稳定落定）、同点叠放拒绝、estop+rescue 复位回原点、世界零残留、任务不受干扰。⑤**用户旅程 E2E 回归（probe89）**：2 点自由轨迹任务行驶中连续两次放障被精确拒绝（0.30m<0.99m / 0.20m<0.99m）→ 任务中一键救援（复位回原点）→ **任务继续并 done/100** → 收尾救援复位、世界零残留、tasks=0、CPU 521%（无 GUI）；事故车已当场救回复位。gui-guide §5.3 同步（放障安全行为+一键救援）。
- 2026-12-23 11:25 **服务器环境盘点文档上线（用户需求：硬件/软件/网络/IP 梳理成 md）**：新增 **docs/server-info.md**（probe91/92 只读实测，可重跑复核）：①硬件=Dell PowerEdge R730xd（trans7272-P730）、2×Xeon E5-2680 v4 28核56线程、内存 62GiB（可用59Gi）、系统盘 10.9T RAID（根分区用 5%）、数据盘 43.7T @/mnt/data **已用 86%（运维关注项）**、GPU RTX 3070 8GB（驱动 535.183.01，sim-core nvidia runtime）；②软件=宿主 Ubuntu 20.04.6 + Docker 24.0.7 + Compose v2.35.1；容器内 sim-core（Ubuntu 22.04/ROS2 Humble/Gazebo 11.10.2/Python 3.10.12/ffmpeg 4.4.2/Xvfb :99）、gateway（Python 3.11.18/FastAPI 0.168.4/uvicorn 0.58.0）、mosquitto 2.1.4、mediamtx 1.11.3；③网络=内网 eno4 192.168.3.189/24（网关 192.168.3.1，仅内网可达）、simnet 172.18.0.0/16（media=.2/mqtt=.3/sim-core=.4/gateway=.5）、**端口矩阵**（本项目发布：1883/8000/6080/8554/8888/8889 带访问 URL；保留红线：22/631/555/10007 easydarwin 宿主进程+10008/5554 easy_darwin 容器）；④运维注意=/mnt/data 86%、17GB 可回收悬空镜像（sim-core 旧层）、容器可写层 11.4GB、非专机共存 easy_darwin。README 文档地图挂链。
- 2026-12-23 11:40 **项目并入总工程 trans_robot 仓库**：应总仓归档要求，本目录整体迁入主仓 `06_simulation/仿真环境/`（原路径 `/gemini/trans_robot/仿真环境`），并在主仓新增 `06_simulation/README.md`（骨架与完整版关系说明）与 `00_docs/05_progress_board.md`（共享进度板）；同步按 rules.md A5 对 agent.md / rules.md / deploy/deploy.ps1 中的服务器凭据脱敏（真实凭据仅内网渠道分发）。本目录内部均为相对引用，迁移不影响文档与脚本。
- 2026-12-23 14:20 **远程 API 补测与 §6 回归（检出 FT-01/P01 线上回归 Bug）**：①通过项：E0 基线（health 200 ok/mqtt=true、visible JPEG 11629B、thermal PNG 19381B）、FT-12（x=6.0 / y=-4.0 / 51 点均返回 400 + detail）、IC-02（空 body / P99 / 非法 inject type / duration=0 均返回 400）、FT-04（jog 0.3m/s×3s 实测 dx=0.887m，2s 静止漂移 0.001m）、FT-05（立即停车漂移 0.000m）、FT-03（任务 21a26430 创建→DELETE 204→GET 404）、视频流与 GUI 接口（WHEP OPTIONS 204+CORS=*、HLS 200 #EXTM3U、noVNC 200、`gui_start`/`gui_stop` 202）。②回归失败（真实线上 Bug）：FT-01 全路线任务 `2e305b17` 在 `P01` 卡死 300s 超时；单点 `P01` 实时遥测诊断 `ef066bc0`（已先 `reset_params`+`rescue`）铁证：小车正常驶抵 `P01`（`(-3.987, 1.251)`）进入 `rotate_to_yaw` 转向机柜时，前向雷达实测 `front_min=0.131~0.144m < ROTATE_STOP_M (0.15m)`，持续触发 `hold=rotate` 永久死锁；根因系 `waypoint_controller.py` 第 575/629 行 `_rotate_blocked()` 未像 `drive` 阶段（第 593 行）那样对命名巡检点加 `self.task_free` 豁免（2026-12-22 18:10 上线 B12 ③ 时漏跑命名点全路线回归）。现场已自动 DELETE 并 `rescue` 复位，待用户确认后修复代码并热更新服务器重启 `sim-core` 复测。
- 2026-12-23 14:30 **本地修复 `hold=rotate` 命名点豁免 + 单元测试通过**：已修复 `waypoint_controller.py`（`rotate_to_point` 与 `rotate_to_yaw` 仅在 `self.task_free` 时触发 `_rotate_blocked()`）并同步更新 `rules.md` B12；`py_compile` 与 5 项本地单元测试（命名点豁免×2 / 自由轨迹触发×2 / 自由轨迹无阻放行×1）全通过（5/5 OK）。受阻项：因 `192.168.3.189` SSH 凭据已按规则 A5 脱敏且本机无 SSH 公钥免密，暂无法自动热更新上传并重启服务器 `sim-core` 复测 `FT-01`，需在内网持凭据终端上传 `waypoint_controller.py` 后 `docker compose restart sim-core`。
- 2026-12-23 17:25 **商业化 P0 底线补测与核心开发验证全绿**：①P0-1 主仓 `bot_driver/serial_protocol.py` 有界串口解析与安全状态机实现，经真实 Linux PTY 回环通过 `SIL-003/004/005`（3/3 OK）；②P0-2 主仓 `mqtt_gateway/gateway_core.py` 弱网缓存/过期拒绝/幂等去重通过 `192.168.3.189:1883` 真实 Broker `SIL-007` 回环，并修复仿真 `mqtt_bridge.py` `comm_hold` 入站 `cmd` 阻断（`risk.md R4` 本地已修，待随 `waypoint_controller.py` 一并热更新服务器）；③P0-3 `192.168.3.189` 多档速急停量化实测：`0.3 / 0.5 / 0.8 m/s` 制动距离 `0.019 / 0.012 / 0.018 m`，2.5s 静置漂移 `≤0.001 m`，均不自动恢复旧任务；④P0-4 `192.168.3.189` 14m 矩形环线（`969aa08d`，49.5s，78 采样点）实测 `pose_odom` 相对 `pose_truth` 最大偏差 `0.0091 m` / `1.09°`（终点 `0.0040 m` / `0.00°`），`pose_source=odom` 本地单测通过。
