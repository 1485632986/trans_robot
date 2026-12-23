# 06_simulation · 仿真

本目录承载 DIY 巡检机器人的全部仿真资产，当前包含两部分：

## 1. 轻量无头骨架（随本仓初始化）

- `worlds/inspection_room.sdf` — 静态世界
- `launch/sim.launch.py` — 启动入口
- `tests/README.md` — 测试说明
- 运行：`make sim-up / sim-logs / sim-down`（容器编排见 `07_deploy/Dockerfile.sim` 与 `07_deploy/docker-compose.sim.yml`）

## 2. 「仿真环境」完整部署版（2026-12-23 并入）

`仿真环境/` 为已上线运营的巡检机器人 Gazebo 数字孪生完整栈
（Gazebo Classic 11 + ROS 2 Humble + FastAPI 网关 + mosquitto MQTT + mediamtx 视频流，
部署于内网服务器 192.168.3.189，Compose 项目 `inspection-sim`）：

| 入口 | 说明 |
| --- | --- |
| `仿真环境/README.md` | 项目总览与文档地图 |
| `仿真环境/project.md` | 项目定位、系统组件、访问入口 |
| `仿真环境/status.md` | 单一事实源进度（变更日志在此追加） |
| `仿真环境/rules.md` | 服务器红线与仿真铁律（含凭据管理 A5） |
| `仿真环境/deploy/deploy.ps1` | Windows 一键部署脚本 |
| 调试台 | http://192.168.3.189:8000/console |
| Gazebo 原生 GUI | http://192.168.3.189:6080/vnc.html?autoconnect=true&resize=scale |

> ⚠️ 安全：并入时已按 `仿真环境/rules.md` A5 对 `agent.md`、`rules.md`、
> `deploy/deploy.ps1` 中的服务器凭据脱敏；真实凭据仅经内网渠道分发，严禁入库。

### 为什么并入这里

主仓 `06_simulation/` 的职责即「无头世界、启动文件、测试入口（SIL）」；
`仿真环境` 是同一职责的完整实现（在骨架之上扩展了网关、视频、异常注入与调试台），
归入本目录保持 V 模型目录语义一致，同时保留骨架用于轻量 CI/SIL。

### 后续待办

- 骨架 launch 与 `仿真环境/sim/src` ROS 2 包结构的统一方案评估；
- `07_deploy/docker-compose.sim.yml` 与 `仿真环境/deploy/docker-compose.yml` 的编排边界梳理。
  以上已登记 `00_docs/05_progress_board.md`。
