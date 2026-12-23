# risk.md — 风险登记册 · 巡检机器人 Gazebo 仿真环境

> 版本 v1.0 · 2026-12-22 · 维护者：lead · 与 rules.md（对策已固化为规则的项标注「已固化」）
> 等级定义：高=可能中断验收目标；中=增加返工或限制能力；低=已知边界可接受

## 1. 技术风险
| ID | 风险 | 等级 | 影响 | 对策 | 状态 |
|---|---|---|---|---|---|
| R1 | **Gazebo Classic 11 已 EOL**（官方 2025 年 1 月停止维护） | 中 | 无安全更新、新特性停滞 | 当前版本稳定且场景自研可控；二期路线已列迁移评估（Ignition/Gz Sim 或 Isaac） | 接受，跟踪 |
| R2 | RTX3070 8G 显存 + GUI/相机渲染叠加 | 中 | 高负载时渲染降速（当前 FPS 59 充裕） | 监控 docker stats；必要时 USE_SOFTWARE_RENDER 或降低分辨率 | 观察 |
| R3 | 快照文件无界累积（≈10 文件/任务） | 低 | 长期高频运行占盘 | 11TB 磁盘余量极大；高频场景加定时清理 | 接受 |
| R4 | comm_loss 注入期间原仅出站静默、入站指令仍转发 | 低 | 「断链期间发指令」测试与真实双向断网有差异 | 2026-12-23 已在 `mqtt_bridge.py` 补齐 `comm_hold` 期间对入站 `pt/robot/r1/cmd` 的阻断（保留 `debug` 救援通道），待热更新服务器生效 | 本地已修复，待部署 |
| R5 | 云台为记录级（MVP 无关节控制） | 中 | ptz 指令不影响画面朝向 | 二期接 gazebo 关节控制器 | 已声明 |
| R6 | diff-drive odom 为 encoder 模式（odometry_source 被污染） | 中 | 依赖出生点=原点这一强约束（rules.md B1） | 规则固化 + spawn 固定；二期可修 URDF→SDF 转换或换插件 | 已固化缓解 |
| R7 | 热成像为合成俯视热图（非真实红外渲染） | 低 | 保真度受限（设计取舍，Q6 确认） | 二期 Gazebo 红外渲染 | 已声明 |
| R8 | 单 GPU 单服务器，无高可用 | 中 | 宿主故障=全部不可用 | 场景/代码全在版本库可迁移；重装脚本可复现（workflow first-deploy） | 接受 |

## 2. 安全与运维风险
| ID | 风险 | 等级 | 影响 | 对策 | 状态 |
|---|---|---|---|---|---|
| R9 | **密码登录 + 全服务无鉴权** | 中 | 内网嗅探/误用面 | 内网专用边界声明；建议尽快切 SSH 密钥 + 按 interface-spec 加固清单加 mosquitto 账号/网关 token | 待用户决策 |
| R10 | 宿主机 easy_darwin 容器长期崩溃循环（占 555/10007） | 低 | 端口噪声、日志噪声 | 他人资产勿动；建议所有者清理 | 已声明 |
| R11 | 部署依赖外网源（TUNA/docker.1panel.live）可用性 | 中 | 镜像构建失败 | setup.sh 已选实测可用源；失败时换源或本地 docker save/load 迁移 | 已缓解 |
| R12 | GUI 内场景改动不可持久（重启复位） | 低 | 用户误以为丢失 | rules.md B7 + project.md 已声明持久化路径 | 已固化 |

## 3. 教训登记（已全部转化为 rules.md 硬规则）
| # | 事故/教训 | 对应规则 |
|---|---|---|
| L1 | 手动 cmd_vel 无人发零速 → 机器人穿墙逃逸 | B2/B3 |
| L2 | odometry_source URDF→SDF 污染 → 坐标系错位 | B1 |
| L3 | PIL/sensor_msgs `Image` 命名冲突 → camera_streamer 崩溃 | B4 |
| L4 | 相机 remap 私有名形式不生效 | B4 |
| L5 | Xvfb 陈旧锁 → 渲染禁用 | B5（清锁逻辑） |
| L6 | x11vnc 无 -nopw 后台即死 | B6 |
| L7 | entrypoint bash 监督 SIGCHLD 死锁 | B5 |
| L8 | 网关丢 jog.duration → 点动只走 1s | B10 |
| L9 | 并发 task_start 被忽略 → 平台需先取消再下发 | B9 |
