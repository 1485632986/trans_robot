# agent.md — 巡检机器人仿真环境 · Agent 协作章程

> 版本 v1.1 · 创建于 2026-12-22 · 维护者：lead
> 本文件是所有参与本项目的 Agent（lead 及其协作者）共同遵守的协作契约。
> **任何 Agent 开工前必须先通读本文件与 status.md，并在共享工作板认领任务。**
> 项目总览见 **project.md**；硬性规则见 **rules.md**（违反即复现实战事故）；
> 工作流见 **workflow.yaml**；测试规格见 **testspec.md**；风险登记见 **risk.md**。

---

## 1. 项目使命

在服务器 **192.168.3.189** 上运营一套可复现的**巡检机器人 Gazebo 仿真验证与调试环境**。
**巡检平台已开发完成**；本项目聚焦 Gazebo 仿真侧，为平台对接与调试者提供：

- 平台对接验证：MQTT/REST/WS/WebRTC 开放协议接入，官方范本 `gateway/app/static/console.html`
- Gazebo 原生 GUI 调试：noVNC 全功能 gzclient（插入障碍物、拖拽模型、调物理参数）
- 仿真熟悉教学：Gazebo/ROS2/数字孪生概念与调试方法（学习路径见 project.md §7）

## 2. 关键资产与环境事实（探测于 2026-12-22 11:24）

### 2.1 访问凭据（仅限内网会话使用）
| 项 | 值 | 备注 |
|---|---|---|
| 服务器 | 192.168.3.189，SSH 端口 22 | 内网地址 |
| 账号 | root | |
| 密码 | `********`（已脱敏，不入库） | 凭据仅经内网渠道分发；禁止提交到任何公网仓库 |
| 主机密钥指纹 | ssh-ed25519 `da:4a:89:7a:90:ac:18:f5:e0:88:7d:35:8d:63:d3:68` | 首次连接已缓存（PuTTY）；指纹变更立即上报 lead |
| 建议改进 | 改用 SSH 密钥登录 | 已记入 status.md 风险表 |

### 2.2 服务器硬件与系统基线
| 项 | 值 |
|---|---|
| 主机名 | trans7272-P730 |
| 操作系统 | Ubuntu 20.04.6 LTS（内核 5.15.0-122） |
| CPU | 56 逻辑核（Intel Xeon v4 代） |
| 内存 | 62 GiB（当前可用约 60 GiB） |
| 磁盘 | / 约 11 TB，已用 459 G（5%） |
| GPU | NVIDIA GeForce RTX 3070（8 GB 显存） |
| Docker | 24.0.7 已装；**docker compose 插件缺失** |
| 已占用端口 | 22（SSH）、555、10007、631（本机）、6010-6012（本机） |
| 负载 | load≈0，基本空闲；已连续运行 178 天 |

### 2.3 服务器操作红线
1. **不重启服务器**（uptime 178 天，可能有隐性长跑业务）。
2. 新服务一律走 Docker 容器；端口规划避开 22/555/10007/631，建议使用 8000-8100、1883、8554 等段。
3. 先探测后修改；所有变更以 `deploy/` 下版本化编排+脚本落地，禁止散装手工配置。
4. 破坏性操作（删数据、改防火墙、装系统包）必须在任务描述中显式声明，并记录到 status.md。

## 3. 本地工作区目录规划（D:\GoogleCloudSync\仿真环境）
| 路径 | 用途 |
|---|---|
| `agent.md` | 本协作章程（lead 统一维护） |
| `status.md` | 状态、需求基线、决策记录（lead 统一维护，其余 Agent 可提议） |
| `project.md` | 项目总览（定位/三大用途/入口/角色/教学路径） |
| `rules.md` | 硬性规则（服务器红线 + 仿真铁律，源自实战教训） |
| `workflow.yaml` | 结构化工作流（部署/日常调试/场景持久化/测试执行/排障） |
| `testspec.md` | 测试规格（FT/IC/ST/GT/PT 分组与回归口径） |
| `risk.md` | 风险登记册与教训登记 |
| `docs/` | 方案设计、接口规范、联调报告 |
| `deploy/` | 服务器部署编排（compose/脚本/env） |
| `sim/` | 仿真核心：场景、机器人模型、插件 |
| `gateway/` | 平台对接网关（消息总线/任务API/视频流） |
| `logs/` | 探测与部署原始日志（不进版本管理） |

### 3.1 团队花名册（动态更新）
| Agent | 角色 | 写范围 |
|---|---|---|
| lead | 总控/集成/服务器变更执行/部署编排 | agent.md、status.md、deploy/ 顶层、共享工作板 |
| sim-models | 仿真镜像与场景/机器人模型 | deploy/sim-core/、sim/world/、sim/models/ |
| sim-nodes | ROS2 业务节点（遥测/导航/视频/注入） | sim/src/ |
| gateway-dev | 平台对接网关与接口规范 | gateway/、deploy/gateway/、docs/interface-spec.md |

## 4. 协作规则
1. **任务看板**：所有工作以共享工作板为准，状态机 pending → claim → in_progress → completed；认领时写明 write_scopes，避免并行写冲突。
2. **决策留痕**：任何选型/方案变更必须写入 status.md「决策记录」表。
3. **文档语言**：沟通与文档用中文；代码/配置注释建议英文。
4. **验收自检**：任务完成前逐条核对验收项，证据（日志/命令输出）存 logs/ 或任务描述中。
5. **诚实原则**：不确定的事实先探测再回答；探测不到就明说，不猜测。
6. **凭据安全**：密码只出现在本文件与会话中；切换 SSH 密钥后从本文件删除密码条目。

## 5. 工作流程（阶段）

结构化工作流以 **workflow.yaml** 为准（first-deploy / daily-debug /
scene-persistent-change / code-hot-update / test-execution / inject-anomaly /
troubleshooting）。二期路线：nav2 自主导航 / Gazebo 真实红外渲染 / AI 数据闭环 /
多机器人 / Gazebo 迁移评估。

## 6. 变更记录
| 日期 | 变更 | 执行者 |
|---|---|---|
| 2026-12-22 | 创建本章程；完成服务器只读环境探测 | lead |
| 2026-12-22 | 建立并行脚手架分工（sim-models / sim-nodes / gateway-dev）；lead 接管 deploy/ 编排层 | lead |
| 2026-12-22 | v1.1：定位更新（平台已开发，聚焦 Gazebo 验证调试与仿真熟悉）；文档体系扩展（project/rules/workflow/testspec/risk） | lead |
