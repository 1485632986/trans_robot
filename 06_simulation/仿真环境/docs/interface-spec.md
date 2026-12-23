# 巡检机器人仿真环境 · 平台对接规范 v0.1

> 状态：**正式 v0.1（MVP 基线）**
> 日期：2026-12-22 · 编写：gateway-dev
> 适用范围：本地巡检平台 ↔ 仿真服务器（192.168.3.189）全部对接通道：MQTT、REST、WebSocket、视频流、抓拍。
> 上游依据：`docs/design.md` v0.1、`deploy/docker-compose.yml` v0.1。
> 变更规则：接口字段新增向后兼容；字段删除或语义变更必须升版本号（v0.2+）并记录在 §10。

---

## 1. 概述与端口总览

平台（浏览器/Web 服务）通过局域网直连服务器 192.168.3.189。仿真栈由 Docker Compose 编排，
`gateway` 为平台唯一 REST/WS 入口（MVP 阶段平台**不直接**连 MQTT；需要旁路调试时可连 1883，见 §7）。

| 通道 | 地址（宿主） | 协议/说明 |
|---|---|---|
| REST API | `http://192.168.3.189:8000/api/v1/...` | HTTP/1.1，UTF-8 JSON |
| WebSocket 遥测 | `ws://192.168.3.189:8000/ws/telemetry` | REST 与 WS **共用 8000**（v0.1 设计为 8001，落地改为 8000，见 §10） |
| MQTT 总线 | `mqtt://192.168.3.189:1883` | 仅内部服务与调试使用，MVP 无鉴权 |
| 视频流（可见光/热成像） | 8554 / 8889 / 8888 | RTSP / WebRTC(WHEP) / HLS，见 §5 |
| 抓拍图 | `http://192.168.3.189:8000/api/v1/snapshot?cam=...` | 见 §6 |

机器人编号固定为 `r1`（MQTT 主题前缀 `pt/robot/r1/`）。巡检点固定 10 个：P01–P05 在走廊 +y 侧
（x = -4/-2/0/2/4 m，y = 1.3 m，yaw = 1.5708 rad），P06–P10 在 -y 侧（y = -1.3 m，yaw = -1.5708 rad），
以服务器上 `scene.yaml`（gateway `GET /api/v1/scene`）为准。

---

## 2. MQTT 接口（内部总线 / 平台旁路调试）

### 2.1 连接信息

| 项 | 值 |
|---|---|
| Broker | mosquitto（compose 服务 `mqtt`），宿主端口 `1883` |
| 客户端 ID | 平台/调试客户端自取，**必须全局唯一**（建议 `platform-<随机串>`；gateway 使用 `gateway-<随机串>`） |
| Clean session | `true` |
| 遥测订阅 QoS | 1；指令发布 QoS 1 |

### 2.2 主题总表

前缀 `pt/robot/r1/`（多机器人二期扩展为 `pt/robot/{robot_id}/`）：

| 主题 | 方向 | QoS | 内容 |
|---|---|---|---|
| `pt/robot/r1/status` | 机器人→平台 | 1 | 心跳/电量/位姿/状态机 |
| `pt/robot/r1/env`（或 `env/{point}`） | 机器人→平台 | 1 | 巡检点环境量（温湿度/烟感/水浸）；点位在 payload 内 |
| `pt/robot/r1/event` | 机器人→平台 | 1 | 告警事件 |
| `pt/robot/r1/task/{task_id}/progress` | 机器人→平台 | 1 | 任务进度 |
| `pt/robot/r1/cmd` | 平台→机器人 | 1 | 任务下发/取消/点动/云台 |
| `pt/sim/inject` | 平台→注入器 | 1 | 异常注入指令 |

平台调试订阅建议：`pt/robot/r1/#`。

### 2.3 消息格式

所有 payload 均为 UTF-8 JSON 对象；`ts` 为 Unix 秒（float）。非 JSON payload 会被 gateway
按纯文本透传到 WS（MVP 容错，不依赖该行为）。

**status**（建议 ≥1 Hz）：

```json
{
  "ts": 1766370000.123,
  "robot_id": "r1",
  "state": "idle",
  "battery": 87.5,
  "pose": {"x": 0.0, "y": 1.3, "yaw": 1.5708},
  "current_point": "P03",
  "task_id": "a1b2c3d4"
}
```

字段：`state` ∈ `idle | moving | inspecting | error`；`battery` 百分比 0–100；`pose` 世界坐标（m/rad）；
`current_point` 当前/最近巡检点 id（可为 `null`）；`task_id` 当前执行任务（可 `null`）。

**env**：

```json
{
  "ts": 1766370000.45,
  "point": "P03",
  "temp": 24.6,
  "humidity": 46.2,
  "smoke": false,
  "water": false
}
```

字段：`temp` ℃；`humidity` %RH；`smoke`/`water` 布尔。注入后 smoke/water 可翻转为 true 并伴随 event。

**event**：

```json
{
  "ts": 1766370001.0,
  "type": "thermal",
  "level": "warn",
  "point": "P03",
  "detail": {"temp": 61.2, "threshold": 50.0},
  "snapshot": null
}
```

字段：`type` ∈ `thermal | smoke | meter | intrusion | comm_loss`；`level` ∈ `info | warn | critical`；
`detail` 任意 JSON 对象；`snapshot` MVP 固定 `null`（抓拍统一走 §6 快照接口）。

**task/{task_id}/progress**（task_id 与 URL 段一致）：

```json
{
  "ts": 1766370002.0,
  "task_id": "a1b2c3d4",
  "state": "running",
  "current_point": "P02",
  "progress": 20.0
}
```

字段：`state` ∈ `running | done | failed`；`progress` 完成度百分比 0–100（建议值，平台只做展示）。

**cmd**（平台→机器人，gateway 转发/原生下发；七个键固定全部出现，未用为 `null`）：

```json
{"action": "task_start", "task_id": "a1b2c3d4", "points": ["P01", "P02", "P03"], "waypoints": null, "loop": false, "jog": null, "ptz": null}
{"action": "task_cancel", "task_id": "a1b2c3d4", "points": null, "waypoints": null, "loop": false, "jog": null, "ptz": null}
{"action": "task_start", "task_id": "b2c3d4e5", "points": null, "waypoints": [{"x": 4, "y": 0.8}, {"x": -4, "y": 0.8, "yaw": 3.14, "dwell": 1.0}], "loop": true, "jog": null, "ptz": null}
{"action": "jog", "task_id": null, "points": null, "waypoints": null, "loop": false, "jog": {"linear": 0.2, "angular": 0.3, "duration": 4.0}, "ptz": null}
{"action": "ptz", "task_id": null, "points": null, "waypoints": null, "loop": false, "jog": null, "ptz": {"yaw": 0.5, "pitch": -0.2, "zoom": 1.0}}
```

字段：`points` 为有序巡检点列表（按列表顺序巡检）；**`waypoints` 自由坐标轨迹**
（`[{x, y[, yaw][, dwell][, name]}]`，1..50 点，|x|≤5.5 / |y|≤3.5；`yaw` 缺省=保持行进方向；
`dwell` 缺省 2s；`loop=true` 循环直到取消）；`loop` 仅对 task_start 有效；`jog.linear` m/s
（限 ±0.5）、`jog.angular` rad/s（限 ±1.5）、`jog.duration` 可选秒数（限 0.05–30；**缺省按
1.0s 处理**，行驶后自动停止，立即停车发 `{"linear":0,"angular":0,"duration":0.05}`）；
`ptz.yaw/pitch` rad、`ptz.zoom` 可选倍率（MVP 记录级）。`waypoints` 与 `points` 同时出现时
**以 `waypoints` 为准**。

**并发语义**：已有任务运行中再下发 `task_start` 会被**机器人忽略**（网关仍返回 202，机器人
侧日志 WARN「task_start ignored」且原任务继续）。平台换任务的标准做法：先
`DELETE /tasks/{当前id}`（取消并移除），再下发新任务。

**inject**（平台→注入器）：

```json
{
  "type": "thermal",
  "point": "P03",
  "params": {"temp": 65.0},
  "duration": 30
}
```

字段：`type` ∈ `thermal | smoke | meter | intrusion | comm_loss`；`point` 巡检点 id，`intrusion`/`comm_loss`
可为 `null`；`params` 自定义参数对象（可为 `{}`）；`duration` 持续秒数（到期自动解除）。

---

## 3. REST 接口

### 3.1 通用约定

- Base URL：`http://192.168.3.189:8000`，全部业务端点在 `/api/v1` 下。
- 请求/响应编码 UTF-8，`Content-Type: application/json`（快照接口返回图片字节）。
- 时间字段均为 Unix 秒 float。
- **任务/指令类写操作返回 `202 Accepted`**：表示 gateway 已受理并已（或已排队）经 MQTT 转发；
  MVP 不回传 MQTT 投递回执，业务结果以 WS 遥测（progress/status/event）为准。
- 错误响应统一 `{"detail": "<人类可读说明>"}`，HTTP 状态码见 §7。
- MVP **无鉴权**（§8）；CORS 全开放 `Access-Control-Allow-Origin: *`。

### 3.2 端点明细

#### POST /api/v1/tasks — 下发巡检任务

请求体三种方式（**waypoints 优先**，可用于自定义轨迹）：
`route: "full"`（全部 10 点按 P01→P10）· `points`（命名点位，按序校验去重）·
`waypoints`（**自由坐标轨迹**，1..50 个点，|x|≤5.5、|y|≤3.5，可选 `yaw` rad / `dwell` s / `name`）。
`loop: true` = 轨迹循环执行直到取消（progress 每圈归零重计）。

```bash
# 全任务线（10 点按序）
curl -X POST http://192.168.3.189:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -d '{"route":"full"}'
# → 202 {"task_id":"a1b2c3d4","points":["P01","P02",...,"P10"],"loop":false}

# 指定点位（按给定顺序巡检）
curl -X POST http://192.168.3.189:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -d '{"points":["P03","P07","P08"]}'
# → 202 {"task_id":"e5f6a7b8","points":["P03","P07","P08"],"loop":false}

# 自定义轨迹（自由坐标 + 循环）：走廊内矩形绕圈
curl -X POST http://192.168.3.189:8000/api/v1/tasks \
  -H "Content-Type: application/json" \
  -d '{"waypoints":[{"x":4,"y":0.8},{"x":-4,"y":0.8},{"x":-4,"y":-0.8},{"x":4,"y":-0.8}],"loop":true}'
# → 202 {"task_id":"cced972c","points":["WP01","WP02","WP03","WP04"],"loop":true}
#    连续巡航：机器人反复走该多边形，直到 DELETE 取消
#    每点可选 yaw（到点转向角，缺省保持行进方向）与 dwell（停留秒，缺省 2）
```

内部动作：登记任务表（状态 `pending`）→ 发布 `cmd` `task_start`。任务被 robot 接受后进度经
`task/{task_id}/progress` 回流并在 WS 可见。

#### GET /api/v1/tasks — 任务列表

```bash
curl http://192.168.3.189:8000/api/v1/tasks
# → 200 {"count":1,"tasks":[{"task_id":"a1b2c3d4","points":["P01","P02","P03"],
#      "status":"running","created_at":1766370000.1,"updated_at":1766370002.0,
#      "progress":20.0,"current_point":"P02"}]}
```

#### GET /api/v1/tasks/{task_id} — 任务详情

```bash
curl http://192.168.3.189:8000/api/v1/tasks/a1b2c3d4
# → 200 <单条任务对象>；404 {"detail":"task '...' not found"}
```

#### DELETE /api/v1/tasks/{task_id} — 取消并移除任务

```bash
curl -X DELETE http://192.168.3.189:8000/api/v1/tasks/a1b2c3d4
# → 204 No Content（发布 cmd task_cancel；已取消任务的迟到 progress 不再入表）
```

语义：**取消 + 从任务表删除**。此后 `GET /api/v1/tasks/{id}` 返回 404；若 robot 侧已结束该任务，
取消指令为无害空操作。

#### POST /api/v1/robot/cmd — 点动 / 云台

```bash
# 点动：线速度 0.2 m/s，角速度 0.3 rad/s，持续 4 秒后自动停止
curl -X POST http://192.168.3.189:8000/api/v1/robot/cmd \
  -H "Content-Type: application/json" \
  -d '{"action":"jog","jog":{"linear":0.2,"angular":0.3,"duration":4.0}}'
# → 202 {"status":"forwarded","cmd":{"action":"jog","task_id":null,"points":null,
#      "jog":{"linear":0.2,"angular":0.3,"duration":4.0},"ptz":null}}

# 云台：yaw 0.5 rad，pitch -0.2 rad，zoom 可选
curl -X POST http://192.168.3.189:8000/api/v1/robot/cmd \
  -H "Content-Type: application/json" \
  -d '{"action":"ptz","ptz":{"yaw":0.5,"pitch":-0.2,"zoom":1.0}}'
# → 202 {"status":"forwarded","cmd":{...}}
```

校验：`action` 仅 `jog | ptz`；`jog.linear/angular`、`ptz.yaw/pitch` 必须为数值（`zoom`、
`jog.duration` 可选数值，duration 限 0.05–30），缺失/非数值返回 400。立即停车：
下发 `{"action":"jog","jog":{"linear":0,"angular":0,"duration":0.05}}`。

#### POST /api/v1/sim/inject — 异常注入

```bash
# P03 机柜过热 65℃ 持续 30s
curl -X POST http://192.168.3.189:8000/api/v1/sim/inject \
  -H "Content-Type: application/json" \
  -d '{"type":"thermal","point":"P03","params":{"temp":65.0},"duration":30}'

# 全局通信中断 10s（可省略 point）
curl -X POST http://192.168.3.189:8000/api/v1/sim/inject \
  -H "Content-Type: application/json" \
  -d '{"type":"comm_loss","duration":10}'

# 烟雾：省略 params 默认 {}
curl -X POST http://192.168.3.189:8000/api/v1/sim/inject \
  -H "Content-Type: application/json" \
  -d '{"type":"smoke","point":"P05","duration":15}'
# → 202 {"status":"forwarded","inject":{"type":"smoke","point":"P05","params":{},"duration":15.0}}
```

校验：`type` 必须为 §2.3 五类之一；`point` 若给出须形如 `P01`；`duration` 正数，缺省 10 s。
注入生效的可见结果：env 数值变化 + `event` 消息（WS 可见）。

#### GET /api/v1/snapshot?cam=visible|thermal — 最新抓拍

```bash
curl -o snap.jpg "http://192.168.3.189:8000/api/v1/snapshot?cam=visible"
curl -o thermal.png "http://192.168.3.189:8000/api/v1/snapshot?cam=thermal"
# → 200 image/jpeg（visible）/ image/png（thermal）
# → 400 cam 参数非法；404 尚无抓拍文件 {"detail":"snapshot not available: latest_visible.jpg"}
```

#### GET /api/v1/scene — 巡检点列表

```bash
curl http://192.168.3.189:8000/api/v1/scene
# → 200 {"count":10,"points":[{"id":"P01","x":-4.0,"y":1.3,"yaw":1.5708}, ...]}
# → 503 {"detail":"scene file unavailable: /app/config/scene.yaml"}（场景文件未挂载/损坏）
```

平台应在下发任务前以本端点获取合法点位集合（网关按其校验 `points`）。

#### GET /api/v1/health — 健康检查

```bash
curl http://192.168.3.189:8000/api/v1/health
# → 200 {"status":"ok","mqtt":true,"tasks":3}
```

`mqtt=false` 表示 gateway 与 broker 断连（自动重连中），此时任务/指令类接口仍受理（排队），
遥测与任务进度会滞后直至恢复。

---

## 4. WebSocket 遥测通道 `/ws/telemetry`

- 地址：`ws://192.168.3.189:8000/ws/telemetry`（WSS 部署由反向代理负责，MVP 不涉及）。
- 连接建立后 gateway **立即回放最近 50 条**遥测信封，之后实时推送新消息；单条慢客户端不影响他人
  （每客户端缓冲 256 条，溢出丢弃最新）。
- 信封格式（gateway 包装，`payload` 为 MQTT 原始 JSON）：

```json
{
  "seq": 1284,
  "topic": "pt/robot/r1/status",
  "kind": "status",
  "payload": {"ts": 1766370000.123, "robot_id": "r1", "state": "moving", "battery": 87.5, "pose": {"x": 0.0, "y": 1.3, "yaw": 1.5708}, "current_point": "P03", "task_id": null}
}
```

- `seq` 全局单调递增，用于回放/实时去重排序；`kind` ∈ `status | env | event | task`（task 进度）。
- 服务端→客户端单向；客户端发来的文本当前被忽略（协议保留 ping/订阅过滤的扩展空间）。

**JS 接入示例**（浏览器/Node 通用）：

```js
const ws = new WebSocket("ws://192.168.3.189:8000/ws/telemetry");
ws.onopen = () => console.log("telemetry connected");
ws.onmessage = (ev) => {
  const envelope = JSON.parse(ev.data);   // {seq, topic, kind, payload}
  switch (envelope.kind) {
    case "status": updateRobotPanel(envelope.payload); break;   // 电量/位姿/状态
    case "env":    updateEnvPanel(envelope.payload); break;     // 温湿度/烟感/水浸
    case "event":  raiseAlarm(envelope.payload); break;         // 告警联动
    case "task":   updateTaskProgress(envelope.payload); break; // 任务进度
  }
};
ws.onclose = () => setTimeout(() => location.reload(), 3000); // MVP：简单重连（建议退避重试）
```

---

## 5. 视频流接入（mediamtx，双流：cam_visible / cam_thermal）

三协议 URL（`<IP>` = 192.168.3.189）：

| 协议 | 可见光 | 热成像 | 说明 |
|---|---|---|---|
| WebRTC (WHEP) | `http://<IP>:8889/cam_visible/whep` | `http://<IP>:8889/cam_thermal/whep` | **平台首选**，浏览器原生低延迟 |
| HLS | `http://<IP>:8888/cam_visible/index.m3u8` | `http://<IP>:8888/cam_thermal/index.m3u8` | 兼容回退，延迟 2–6 s |
| RTSP | `rtsp://<IP>:8554/cam_visible` | `rtsp://<IP>:8554/cam_thermal` | 服务端录制/二次分发用 |

> 注意：**MVP 阶段 `cam_thermal` 可能无持续推流**（热成像为合成热图，按需出图）。热图/温度数据
> 优先走：`GET /api/v1/snapshot?cam=thermal`（最新合成热图 PNG，见 §6）+ WS `env`/`event` 温度值。
> WHEP 返回 404/无流时即回退该组合。

**WebRTC WHEP JS 示例**（标准 WHEP 信令，POST SDP offer → 交换 answer）：

```js
async function playWhep(streamName, videoEl) {
  const pc = new RTCPeerConnection();
  pc.addTransceiver("video", {direction: "recvonly"});
  pc.addTransceiver("audio", {direction: "recvonly"});
  pc.ontrack = (e) => { videoEl.srcObject = e.streams[0]; };
  const offer = await pc.createOffer();
  await pc.setLocalDescription(offer);
  const resp = await fetch(`http://192.168.3.189:8889/${streamName}/whep`, {
    method: "POST",
    headers: {"Content-Type": "application/sdp"},
    body: pc.localDescription.sdp,
  });
  await pc.setRemoteDescription({type: "answer", sdp: await resp.text()});
}
// playWhep("cam_visible", document.querySelector("#videoVisible"));
```

**HLS JS 示例**（原生支持时直接挂 src；否则引 hls.js）：

```js
function playHls(videoEl) {
  const url = "http://192.168.3.189:8888/cam_visible/index.m3u8";
  if (videoEl.canPlayType("application/vnd.apple.mpegurl")) {
    videoEl.src = url;                       // Safari 原生
  } else if (window.Hls && Hls.isSupported()) {
    const hls = new Hls(); hls.loadSource(url); hls.attachMedia(videoEl);
  }
}
```

---

## 6. 抓拍说明

- sim-core 周期性把最新帧写入共享卷 `SNAP_DIR=/data/snapshots`：
  `latest_visible.jpg`（JPEG）与 `latest_thermal.png`（合成红外伪彩热图，MVP）。
- 平台获取最新图：`GET /api/v1/snapshot?cam=visible|thermal`（§3.2）。返回当前最新文件字节，
  无新帧时返回的仍是最近一次内容（文件不更新即"最新"）。
- 抓拍与告警解耦：`event.snapshot` 在 v0.1 恒为 `null`；平台在收到 `event` 后按需拉取对应 cam 快照。
- 建议前端以随机 query 破缓存（如 `?cam=visible&t=Date.now()`），并按 `image/jpeg|image/png` 渲染。

---

## 7. 错误码约定

| HTTP 码 | 场景 | 说明 |
|---|---|---|
| 200 | 查询成功 | GET 类接口 |
| 202 | 指令已受理 | 任务/点动/云台/注入；结果以 WS 遥测为准 |
| 204 | 取消成功 | DELETE 任务，无响应体 |
| 400 | 参数错误 | JSON `{"detail":"..."}`：非法 action/type/point/duration/points 等 |
| 404 | 资源不存在 | 任务不存在、抓拍文件尚未生成 |
| 503 | 依赖未就绪 | 场景文件不可读（scene.yaml 未挂载或损坏） |
| 500 | 内部错误 | 未预期异常，平台应重试并上报 |

约定：平台对 4xx 做参数修正，对 5xx/网络错误做指数退避重试；`mqtt=false` 时任务仍可下发（排队），
遥测会滞后，UI 应展示"网关与总线重连中"。

---

## 8. MVP 无鉴权声明与上线加固建议

**声明（v0.1）**：MVP 面向内网演示，全链路**无鉴权、CORS 全开**，仅限隔离网段使用；
严禁将 1883/8000/8554/8889/8888 暴露到公网或与办公网混布。

**上线前加固清单（v0.2 前必须评估）**：

1. **mosquitto 账号 + ACL**：启用 `password_file` + `acl_file`，按身份收敛主题权限
   （robot 读写 `pt/robot/r1/#`、gateway 全部、平台只读遥测 + 只发 cmd），并关闭 1883 匿名监听。
2. **gateway token**：REST/WS 增加静态 Bearer token（或后续 JWT），WS 在握手 query/header 校验；
   CORS 收敛为平台域名白名单。
3. **传输加密**：反向代理（nginx/traefik）统一 TLS（HTTPS/WSS），MQTT 走 8883 TLS。
4. **网络隔离**：compose 网络与宿主防火墙白名单（仅平台网段可达 8000/视频端口）。
5. **视频端口**：mediamtx WHEP/RTSP 按需加播放鉴权或仅内网放行。

---

## 9. 平台联调自检清单（建议顺序）

1. `GET /api/v1/health` → `mqtt:true`；
2. `GET /api/v1/scene` 拿到 10 个点位；
3. WS `/ws/telemetry` 连接 → 收到 status/env 回放；
4. `POST /api/v1/tasks` `{"route":"full"}` → WS 看到 progress 依次推进 → `done`；
5. `POST /api/v1/sim/inject` thermal → WS 收到 env 变化 + event → 平台告警弹窗；
6. `GET /api/v1/snapshot?cam=visible|thermal` 出图；
7. WebRTC WHEP 出流（热流无推送时用快照回退，见 §5）。

---

## 10. 变更记录

| 版本 | 日期 | 变更 | 执行者 |
|---|---|---|---|
| v0.1 | 2026-12-22 | 初版：MQTT/REST/WS/视频/抓拍全通道定稿；REST 与 WS 共用 8000（相对 design.md v0.1 的 8001 调整，compose 已对齐） | gateway-dev |
