# 巡检机器人仿真环境 · README

> 数字孪生仿真栈：Gazebo 11 + ROS2 Humble（仿真核心）+ FastAPI 网关 + mosquitto MQTT + mediamtx 视频流。
> 状态：已部署上线（2026-12-22），自测 16 项全绿（见 docs/mvp-checklist.md）。

## 1. 架构一览

```
本地巡检平台 ──REST/WS/MQTT/WebRTC──► 服务器 192.168.3.189
                                        ├─ dc-gateway   :8000 REST+WS
                                        ├─ dc-mqtt      :1883 消息总线
                                        ├─ dc-media     :8554/:8889/:8888 视频
                                        └─ dc-sim-core  Gazebo+ROS2+节点
```

- 任务流：平台 `POST /api/v1/tasks` → 网关 → MQTT `pt/robot/r1/cmd` → 航点控制器 → 差速底盘 → 遥测/进度/抓拍回传
- 视频流：Gazebo 相机 → ffmpeg → RTSP(mediamtx) → 平台 WebRTC/HLS 拉流
- 异常注入：`POST /api/v1/sim/inject` → 事件/遥测联动（thermal/smoke/meter/intrusion/comm_loss）

## 2. 快速开始（全新部署）

### 前置条件
- 服务器：192.168.3.189（root），Ubuntu 20.04，Docker ≥ 24，11TB 磁盘，RTX 3070
- 本机：Windows + PuTTY（plink/pscp），项目目录 `D:\GoogleCloudSync\仿真环境`
- 网络：apt/pypi 走 TUNA；Docker 镜像走 `docker.1panel.live`（deploy/server/setup.sh 已内置）

### 一键部署
```powershell
pwsh -File deploy\deploy.ps1
```
（首次构建 ros 镜像约 5-15 分钟；幂等可重复执行）

### 手动分步（等价）
```powershell
# 1. 上传
pscp -r sim gateway deploy docs root@192.168.3.189:/opt/inspection-sim/
# 2. 服务器准备（compose 插件 + registry 镜像源 + nvidia runtime，幂等）
plink -batch -pw <pwd> root@192.168.3.189 "bash /opt/inspection-sim/deploy/server/setup.sh"
# 3. 构建并启动
plink -batch -pw <pwd> root@192.168.3.189 "cd /opt/inspection-sim/deploy && docker compose -p inspection-sim up -d --build"
```

### 部署后验证
```bash
curl http://192.168.3.189:8000/api/v1/health        # {"status":"ok","mqtt":true,...}
curl -o snap.jpg "http://192.168.3.189:8000/api/v1/snapshot?cam=visible"
curl -X POST -H "Content-Type: application/json" \
  -d '{"route":"full"}' http://192.168.3.189:8000/api/v1/tasks   # 下发全路线任务
```

## 3. 平台接入地址

| 能力 | 地址 | 说明 |
|---|---|---|
| MQTT 遥测/指令 | `mqtt://192.168.3.189:1883` | 主题前缀 `pt/robot/r1/`，详见 docs/interface-spec.md |
| REST 任务/控制 | `http://192.168.3.189:8000/api/v1/...` | 任务/点动/云台/注入/快照 |
| WebSocket 遥测 | `ws://192.168.3.189:8000/ws/telemetry` | 接入即回放最近 50 条 |
| **Gazebo 原生 GUI（noVNC）** | `http://192.168.3.189:6080/vnc.html?autoconnect=true&resize=scale` | 全功能 gzclient（1920×1080 最大化）：Insert 面板插入障碍物/拖拽/环视/遥移；改动在重启后复位 |
| WebRTC 视频 | `http://192.168.3.189:8889/cam_visible/whep` | 浏览器 WHEP |
| HLS 兜底 | `http://192.168.3.189:8888/cam_visible/index.m3u8` | |
| RTSP | `rtsp://192.168.3.189:8554/cam_visible` | VLC 验证 |

## 4. 常用运维

```bash
cd /opt/inspection-sim/deploy
docker compose -p inspection-sim ps              # 状态
docker compose -p inspection-sim logs -f sim-core # 仿真核心日志
docker compose -p inspection-sim restart sim-core # 重启仿真（场景代码热更新后）
docker compose -p inspection-sim down             # 停止（保数据卷）
docker exec -it dc-sim-core bash -c "source /opt/ros/humble/setup.bash; source /ros_ws/install/setup.bash; ros2 topic list"
```
仿真代码（sim/）为 bind mount：改完本地文件 → `pscp` 上传 → `docker compose restart sim-core` 即生效（无需重建镜像）。

## 5. 故障排查（部署实战踩坑记录）

| 症状 | 原因 | 处理 |
|---|---|---|
| 相机无帧、日志有 `Can't open display: :99` | 容器重启后 Xvfb 陈旧锁 `/tmp/.X99-lock` 未清 | entrypoint 已内置清锁；若手工调试先 `rm -f /tmp/.X99-lock /tmp/.X11-unix/X99` |
| 镜像拉取超时 | Docker Hub 不可达 | daemon.json registry-mirrors 指向 `https://docker.1panel.live`（setup.sh 自动） |
| 机器人位置错乱 | diff-drive odom 退化为编码器模式（`odometry_source` 参数在 URDF→SDF 转换中被污染） | 已按"出生点=世界原点"方案固定；勿把 spawn 点改到别处 |
| 快照 404 但热成像正常 | 相机 remap 未生效或 PIL 命名冲突 | remap 用绝对路径 `/front_camera/*:=/cam_visible/*`；PIL 用 `as PilImage` 导入 |
| 网关快照 404 | 卷挂载点与 SNAP_DIR 不一致 | compose 中网关卷挂 `/data/snapshots` |
| sim-core 日志全无输出 | Python 缓冲 | entrypoint 已设 PYTHONUNBUFFERED=1 |
| noVNC 连不上 / 5900 无监听 | x11vnc 缺 `-nopw`（后台 stdin EOF 即退）或监督死锁 | 已由 ros2 launch respawn 监督 + `-nopw`；勿把监督移回 entrypoint bash 循环 |

## 6. 目录结构

```
agent.md            协作章程（Agent 团队规则/凭据/红线）
status.md           状态单一事实源（探测/决策/风险/部署日志）
docs/design.md      方案设计（已评审定稿）
docs/interface-spec.md  平台对接规范 v0.1（MQTT/REST/WS/视频）
docs/server-info.md     服务器环境盘点（硬件/软件/网络/IP/端口矩阵，probe91 实测）
docs/mvp-checklist.md   MVP 验收清单（16 项自测证据）
deploy/             部署编排（compose/setup.sh/deploy.ps1/诊断脚本）
sim/                仿真核心（world/机器人模型/ROS2 节点包 sim_core）
gateway/            FastAPI 网关
logs/               探测与日志存档
```

## 7. 安全与后续

- 服务器密码仅存于 agent.md/deploy.ps1（内网专用）；**建议尽快切换 SSH 密钥登录**，切换后从两处删除密码。
- 宿主机上有一个与本项目无关的 `easy_darwin` 容器长期崩溃循环（占 555/10007 端口），请资产所有者自行处理。
- 路线图（二期）：nav2 自主导航 / Gazebo 真实红外渲染 / AI 数据闭环 / 多机器人 / gzweb 3D 预览。
