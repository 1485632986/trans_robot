# 服务器环境盘点（硬件 · 软件 · 网络 · IP）

> 巡检机器人 Gazebo 仿真环境（数字孪生）运行所在服务器 192.168.3.189 的完整环境清单。
> **采集口径**：2026-12-23 11:20 实测（脚本 `deploy/server/probe91.sh` / `probe92.sh`，可随时重跑复核）；
> 供运维排障、真机移植资源评估、平台对接网络配置参考。变更后请更新本页并记 status.md。

## 0. 快速总览

| 项 | 值 |
|---|---|
| 用途 | 巡检机器人 Gazebo 仿真环境（本项目）+ 用户原有服务（easydarwin 流媒体等，红线区） |
| 主机名 | `trans7272-P730` |
| 机型 | Dell PowerEdge R730xd（2U 机架式） |
| CPU | 2× Intel Xeon E5-2680 v4 @2.40GHz（28 核 56 线程，NUMA×2） |
| 内存 | 62 GiB（可用 ~59 GiB；平台最大可扩 3TB） |
| GPU | NVIDIA GeForce RTX 3070 8GB（驱动 535.183.01） |
| 系统 | Ubuntu 20.04.6 LTS（内核 5.15.0-122-generic） |
| 内网 IP | `192.168.3.189/24`（网卡 eno4，网关 192.168.3.1；**仅内网可达，无公网暴露**） |
| 容器运行时 | Docker 24.0.7 + Compose v2.35.1 + nvidia runtime |
| 本项目栈 | Compose 项目 `inspection-sim`（4 容器，见 §3） |

## 1. 硬件

| 部件 | 型号 / 规格 | 实测状态（2026-12-23） |
|---|---|---|
| 机型 | Dell PowerEdge R730xd | 持续运行 25 周+（up 25w4d） |
| CPU | 2× Intel Xeon E5-2680 v4（Broadwell，2.40GHz，14 核/颗 ×2 路，超线程共 56 线程，NUMA 2 节点） | 仿真闲置（无 GUI）约 5.2 核；gzclient GUI 常驻时曾到 27+ 核（已改按需启停） |
| 内存 | 62 GiB 总量（系统显示 2.5Gi 已用 / 59Gi 可用；最大支持 3TB） | 充裕 |
| 系统盘 | PERC H730 Mini RAID → `/dev/sda` 10.9T；根分区 `/dev/sda3` 11T 已用 465G（5%），`/boot` 920M（23%） | 充裕 |
| 数据盘 | PERC H730 Mini → `/dev/sdb` 43.7T 挂载 `/mnt/data`，**已用 36T（86%）** | ⚠ 该盘为本机共享存储（非本项目管理，easydarwin 录像等），86% 已属偏高，运维侧建议关注 |
| GPU | NVIDIA GeForce RTX 3070 8192MiB，驱动 535.183.01 | sim-core 以 `runtime: nvidia` 使用（Gazebo 渲染/相机成像）；未注册 nvidia runtime 时 compose 回退软渲染 |
| 网卡 | eno4（千兆口在用，另有 docker0 / simnet 虚拟桥） | 见 §4 |

## 2. 操作系统与基础软件（宿主机）

| 项 | 版本 | 备注 |
|---|---|---|
| 发行版 | Ubuntu 20.04.6 LTS (Focal) | 主机系统 |
| 内核 | 5.15.0-122-generic | HWE 内核 |
| Docker | 24.0.7（apt 包 `24.0.7-0ubuntu2~20.04.1`） | |
| Docker Compose | v2.35.1 | `docker compose` 子命令形态 |
| NVIDIA 驱动 | 535.183.01 | `nvidia` runtime 已注册（`deploy/server/setup.sh` 幂等注册） |
| SSH | OpenSSH sshd（监听 0.0.0.0:22） | root+密码登录；**密钥化待用户同意**（密码仅存 deploy.ps1/agent.md，本文档不写） |

容器内各栈自带系统：sim-core 镜像基于 **Ubuntu 22.04**（Python 3.10.12），gateway 镜像 Python 3.11.18——与宿主 20.04 无关，升级互不影响。

## 3. 容器栈（Compose 项目 `inspection-sim`）

部署目录 `/opt/inspection-sim/`（编排：`deploy/docker-compose.yml`，本地 `deploy/deploy.ps1` 驱动）。

| 容器 | 镜像 | 状态 | 端口发布 | 健康检查 |
|---|---|---|---|---|
| dc-sim-core | `inspection-sim/sim-core:0.1`（2.75GB） | Up (healthy) | 6080→6080 | gzserver 进程存活，start_period 150s |
| dc-gateway | `inspection-sim/gateway:0.1`（178MB） | Up (healthy) | 8000→8000 | REST /api/v1/health 自检 |
| dc-mqtt | `eclipse-mosquitto:2`（25.6MB，实际 mosquitto 2.1.4） | Up (healthy) | 1883→1883 | nc 1883 |
| dc-media | `bluenviron/mediamtx:1.11.3` | Up | 8554→8554, 8888→8888, 8889→8889 | 无（scratch 镜像无 shell） |

**sim-core 内软件栈**（Gazebo 仿真核心）：

| 软件 | 版本 | 用途 |
|---|---|---|
| ROS 2 | Humble（`ROS_DISTRO=humble`，`ROS_DOMAIN_ID=42`） | 节点运行时 |
| Gazebo Classic | 11.10.2（gzserver/gzclient） | 物理仿真 + 按需 GUI |
| Python | 3.10.12 | sim_core 包（waypoint_controller / sim_debug / camera_streamer / mqtt_bridge） |
| ffmpeg | 4.4.2 | 相机流编码推送（x264 → RTSP/WHEP/HLS） |
| X11 | Xvfb 虚拟屏 `:99` 1920×1080 | 无头渲染 + gzclient 按需显示 |
| x11vnc + websockify | 容器内 5900/6080 | Gazebo 原生界面浏览器入口（noVNC） |

**gateway 内软件栈**：Python 3.11.18 + FastAPI 0.168.4 + uvicorn 0.58.0（REST/WS/控制台/快照服务，MQTT 桥 paho）。

**磁盘占用（docker system df 实测）**：镜像 28.77GB（**可回收 17.08GB/59%**，含 3 个 2.68GB 的 sim-core 悬空旧镜像——可用 `docker image prune` 回收）；容器可写层 11.4GB（99% 可回收，主要为 sim-core 运行期累积，容器重建即释放）；卷 2.32MB；构建缓存 50KB。

## 4. 网络与 IP

### 4.1 宿主网络接口

| 接口 | IP | 说明 |
|---|---|---|
| eno4 | `192.168.3.189/24` | 唯一物理在用网口（内网 LAN）；默认网关 `192.168.3.1` |
| docker0 | `172.17.0.1/16` | Docker 默认桥（非本项目） |
| br-c26ca7f8741a | `172.18.0.1/16` | 本项目 simnet 桥 |
| lo | 127.0.0.1/8 | — |

DNS 走 systemd-resolved（127.0.0.53）。服务器**仅内网可达**（192.168.3.0/24），无公网映射。

### 4.2 容器网络（simnet，子网 172.18.0.0/16，网关 172.18.0.1）

| 容器 | simnet IP | 容器间互访 |
|---|---|---|
| dc-media | 172.18.0.2 | sim-core 推流目标（`MEDIA_HOST=media`） |
| dc-mqtt | 172.18.0.3 | 全体桥接总线（`MQTT_HOST=mqtt`） |
| dc-sim-core | 172.18.0.4 | 渲染/推流/ROS |
| dc-gateway | 172.18.0.5 | 对外 REST/WS 入口 |

容器间用服务名互访（compose 网络 DNS），宿主机端口经 docker-proxy 发布。

### 4.3 端口矩阵（`ss -tlnp` 实测）

**本项目发布端口（宿主机 0.0.0.0，经 docker-proxy）**：

| 宿主端口 | 容器 | 协议/用途 | 访问入口 |
|---|---|---|---|
| 8000 | dc-gateway | REST + WebSocket | `http://192.168.3.189:8000/console`（调试台）· `http://192.168.3.189:8000/api/v1/health`（健康）· `ws://192.168.3.189:8000/ws/telemetry`（遥测 WS） |
| 1883 | dc-mqtt | MQTT（平台对接） | `mqtt://192.168.3.189:1883`，主题前缀 `pt/`（见 docs/interface-spec.md） |
| 6080 | dc-sim-core | noVNC Web | `http://192.168.3.189:6080/vnc.html?autoconnect=true&resize=scale`（Gazebo 原生界面，按需拉起） |
| 8554 | dc-media | RTSP | `rtsp://192.168.3.189:8554/cam_visible`（另 `cam_thermal`） |
| 8889 | dc-media | WebRTC/WHEP | `http://192.168.3.189:8889/cam_visible/whep` |
| 8888 | dc-media | HLS | `http://192.168.3.189:8888/cam_visible/index.m3u8` |

**仅容器内部（宿主 ss 不可见）**：5900（x11vnc，websockify 桥到 6080）、ROS 2 DDS（DOMAIN_ID=42，仅 simnet 内）、sim-core 快照/事件内部通道。

**非本项目端口（保留，红线：不碰、不占用、不重启其宿主进程）**：

| 端口 | 归属 | 证据 |
|---|---|---|
| 22 | 宿主 sshd | 本机管理入口 |
| 631 | 宿主 cupsd（打印） | 仅监听 127.0.0.1/[::1] |
| 555、10007 | easydarwin **宿主进程**（pid 常驻） | `*:555` / `*:10007` users:(easydarwin) |
| 10008、5554 | easy_darwin **容器**（v5，5554→容器 554 RTSP） | docker-proxy + `docker ps` |

（设计基线：docs/design.md §4 端口规划自始避开 22/555/10007/631，实测持续无冲突。）

## 5. 部署目录与运维入口

```
/opt/inspection-sim/
├── deploy/            docker-compose.yml、env.example、sim-core/gateway Dockerfile、
│                      setup.sh（nvidia runtime 注册）、mosquitto/mediamtx 配置、诊断脚本（server/probe*.sh）
├── sim/               仿真源（world/模型/ROS2 包）——bind mount 进容器 /ros_ws/sim，热改直通
├── gateway/           网关源——bind mount 进容器 /app，热改直通
├── docs/              服务器侧文档副本
└── build*.log         镜像构建日志
```

- **重启单容器**（热更后）：`docker compose -p inspection-sim -f /opt/inspection-sim/deploy/docker-compose.yml restart sim-core`（或 gateway）
- **健康总览**：`docker ps` + `curl http://127.0.0.1:8000/api/v1/health`
- **凭据**：SSH root 密码仅存于本地 `deploy/deploy.ps1` 与 `agent.md`（文档正文不落密码）；建议切换 SSH 密钥（待用户同意）
- **部署纪律**：版本化镜像 tag（当前 0.1）、compose 项目名固定 `inspection-sim`、宿主红线见 rules.md A 组

## 6. 运维注意事项（实测发现）

1. **/mnt/data 已用 86%**（36T/44T，easydarwin 录像等共享数据）——非本项目目录，但同一块盘，建议运维侧清理策略。
2. **17GB 可回收镜像**（3 个 sim-core 悬空镜像）——确认无需回滚后可 `docker image prune -f`。
3. **GPU 是消费级 RTX 3070**（8GB 显存）——Gazebo 渲染足够，但显存被其他进程占用时相机成像可能掉帧；NVIDIA_VISIBLE_DEVICES=all 下与宿主其他 GPU 任务共享。
4. **容器可写层 11.4GB**——sim-core 长期运行的累积（快照/日志），定期 `docker compose restart` 不清写层，彻底释放需重建容器（会复位场景与快照，操作前告知用户）。
5. 服务器**非专机**：easy_darwin、历史实验容器（monkey_* 已退出）共存，任何操作仅限本项目容器与端口。

## 7. 复核方式

```bash
# 在本地 PowerShell（或任何可 SSH 的终端）重跑采集：
pscp deploy/server/probe91.sh root@192.168.3.189:/tmp/
plink root@192.168.3.189 "tr -d '\r' </tmp/probe91.sh >/tmp/p91.sh; bash /tmp/p91.sh"
# probe92.sh 同理（CPU 明细/物理盘/docker 占用）
```

数据如与本页不符，以实测为准并更新本页 + status.md。
