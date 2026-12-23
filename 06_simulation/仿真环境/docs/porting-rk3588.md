# porting-rk3588.md — 真机移植分析 · 三层架构梳理 + 项目分级 + 关键代码注释

> 版本 v1.0 · 2026-12-22 · 结论先行：当前部署 = 「ROS2 应用层 + 协议层」（真机原样复用）
> +「仿真替代层」（真机换驱动）+「硬件抽象层」（真机新增开发）。
> RK3588 移植不是"重新开发"，而是**换传感器与执行器的来源，大脑原封不动**。

---

## 1. 三层架构总图

```
┌─────────────────────────────────────────────────────────────────────────┐
│  L1 业务/协议层（真机直接复用 ≈70%）                                       │
│                                                                          │
│  waypoint_controller   任务状态机 / 停障三道门 / jog / 遥测               │
│  mqtt_bridge           MQTT(平台协议) <-> ROS 话题 双向桥 + 断连抑制      │
│  gateway (FastAPI)     REST 任务/注入/快照 + WS 遥测 + console 调试台     │
│  camera_streamer       话题图像 -> ffmpeg -> RTSP/快照                    │
│  common.py             scene.yaml 单一事实源加载器                        │
│  docker-compose 编排    mqtt / gateway / media 三容器（业务部分）          │
├─────────────────────────────────────────────────────────────────────────┤
│  L2 仿真替代层（真机换成真驱动，节点接口不变）                              │
│                                                                          │
│  gazebo diff_drive 插件  ->  D级·chassis_driver（串口/CAN + 编码器）       │
│  gazebo ray 激光传感器    ->  D级·lidar_driver（真实雷达 -> /scan）        │
│  gazebo camera 传感器     ->  D级·camera_driver（v4l2/MIPI -> 话题）       │
│  env_injector 随机数      ->  D级·真传感器（温湿度/烟感/红外/电量 BMS）     │
│  gazebo_ros_state 真值    ->  D级·定位栈（EKF 融合 / SLAM+AMCL）          │
│  datacenter.world 机房     ->  D级·SLAM 地图（slam_toolbox 入库）          │
│  robot.xacro 物理模型      ->  B级·仅保留 URDF 作 TF 描述                  │
├─────────────────────────────────────────────────────────────────────────┤
│  L3 硬件抽象层（真机新增开发，当前为空白）                                  │
│                                                                          │
│  chassis_driver / lidar_driver / camera_driver / sensor pack /           │
│  localization stack / robot.launch.py / robot 版 compose                  │
│  —— 接口契约已在 L1/L2 定死（/cmd_vel /scan /odom /cam_visible/*），        │
│     驱动只负责"填数据"，业务代码零改动                                      │
└─────────────────────────────────────────────────────────────────────────┘
```

**分层判定口诀**：问一个问题——"这个文件在真机上还吃 Gazebo 的饭吗？"
不吃 → L1（复用）；吃着 → L2（换源）；该有但没有 → L3（新写）。

---

## 2. 项目分级总表

**分级口径**：
- **A** 真机直接复用（零改动或仅改配置/参数）
- **B** 复用但需适配（换输入源/小改）
- **C** 仿真专属（真机删除）
- **D** 真机新增（待开发，给出接口规格）

| 组件 | 路径 | 层 | 级别 | 真机处置 |
|---|---|---|---|---|
| 任务控制器（业务核心） | `sim/src/sim_core/sim_core/waypoint_controller.py` | L1 | **A** | 原样上板；`pose_source:=odom` 即切换真机模式 |
| MQTT↔ROS 桥 | `sim/src/sim_core/sim_core/mqtt_bridge.py` | L1 | **A** | 原样上板（协议即平台契约） |
| 场景/工具库 | `sim/src/sim_core/sim_core/common.py` | L1 | **A** | 原样上板 |
| 网关 REST+WS | `gateway/app/main.py` `store.py` `config.py` `mqtt_client.py` | L1 | **A** | 原样上板 |
| 调试台/对接范本 | `gateway/app/static/console.html` | L1 | **A** | 原样上板 |
| 流媒体推流 | `sim/src/sim_core/sim_core/camera_streamer.py` | L1 | **B** | 输入话题不变；ffmpeg `libx264` 软编 → RK3588 `rkmpp` 硬编 |
| 环境量/故障注入 | `sim/src/sim_core/sim_core/env_injector.py` | L2 | **B** | 随机数 → 真传感器驱动；inject 语义保留作测试口 |
| 机器人模型 | `sim/models/robot/robot.xacro` | L2 | **B** | 物理/传感器段删除；URDF 保留给 robot_state_publisher（TF） |
| 场景世界 | `sim/world/datacenter.world` | L2 | **C** | SLAM 地图（yaml+pgm）替代 |
| 机器人物理仿真 | xacro gazebo 段 + gazebo_ros 插件 | L2 | **C** | 删除 |
| 障碍物模型库 | `sim/models/{crate_box,barrel,pillar,pallet_low}` | L2 | **C** | 删除（真机障碍即现实） |
| Gazebo 编排段 | `launch/sim_core.launch.py` 的 gzserver/spawn/GUI 三进程 | L2 | **C** | 删除（真机无 GUI/Gazebo） |
| 世界真值服务 | world 的 `gazebo_ros_state` 插件 | L2 | **C** | 删除（真机没有上帝视角） |
| 仿真调试节点 | `sim_core/sim_debug.py`（teleport/spawn/清障） | L2 | **C** | 真机不启动（`/sim/debug` 通道保留给控制器参数/急停） |
| 仿真 compose/entrypoint 的 Gazebo 部分 | `deploy/` sim-core 服务 | L2 | **C** | 换 robot-core 轻量容器 |
| **底盘驱动** | 无 → 新建 `ros2_ws/chassis_driver` | L3 | **D** | 订 `/cmd_vel`，串口/CAN 发电机指令；编码器积分发 `/odom` |
| **雷达驱动** | 无 → 新建 `ros2_ws/lidar_driver` | L3 | **D** | 真实 2D 雷达 → `/scan`（同名话题，停障即插即用） |
| **相机驱动** | 无 → 新建 `ros2_ws/camera_driver` | L3 | **D** | v4l2/MIPI → `/cam_visible/image_raw` |
| **传感器包** | 无 → 温湿度/烟感/红外/电量节点 | L3 | **D** | I2C/ADC → `/sim/env` 同格式 JSON |
| **定位栈** | 无 → robot_localization + slam_toolbox + AMCL | L3 | **D** | EKF 融合 odom+IMU；建图入库；重定位 |
| **云台实控** | 无 → gimbal_driver | L3 | **D** | 现 MVP 仅 record（`_handle_ptz`），真机补串口控制 |
| 真机编排 | 无 → `robot.launch.py` + robot 版 compose | L3 | **D** | L1 节点 + L3 驱动一页编排 |

工作量直觉：**A+B 的代码一行都不用改（除 ffmpeg 编码器名），D 全是独立驱动包**——这正是 ROS 话题契约设计的价值。

---

## 3. 关键代码注释（真机移植视角）

### 3.1 业务核心：任务状态机的行驶相位 + 三道停障门（waypoint_controller.py）

```python
# 【L1·业务核心】drive 相位 = 巡航执行。真机上这段原样运行，
# 它只依赖三个 ROS 输入：/odom(或真值位姿)、/scan、/sim/cmd。
elif self.phase == 'drive':
    # 门①：0.25m 前向保护停障（自由轨迹任务+jog；命名巡检点豁免，
    #       因为巡检站位 0.3m 看柜面是设计行为——rules.md B12）
    if self.task_free and self._front_blocked():
        self._publish_zero_twist()
        ...log 'held: obstacle within 0.25 m ahead'...
        return
    # 门②：fresh-scan 门——雷达数据超过 0.5s 没更新就禁止行驶。
    #       教训：原实现 fail-open（没数据就放行），雷达挂掉=盲走。
    if not self._scan_fresh():
        self._publish_zero_twist()
        ...log 'held: no fresh lidar data'...
        return
    ... # 门③在 rotate_to_point/rotate_to_yaw 相位：任意波束 <0.15m
        #    即暂停原地旋转（防扫角把车角蹭进机柜）
    dist = math.hypot(tx - x, ty - y)
    if dist <= self.arrival_radius:
        self._arrive_at_point(name); return
    # 控制律：朝目标点的 P 控（线速固定 0.3，角速按航向误差）
    heading = math.atan2(ty - y, tx - x)
    err = normalize_angle(heading - yaw)
    self._publish_twist(self.v_drive, clamp(1.5 * err, -self.w_drive_cap, self.w_drive_cap))
```

> 移植要点：三道门全部工作在 **/scan 话题**上，与雷达品牌无关——真机雷达驱动只要发标准 `sensor_msgs/LaserScan`（含 angle_min/increment/ranges），停障自动生效。

### 3.2 位姿源双模开关（pose_source，仿真/真机同一套代码）

```python
# 【L1/L2 边界】仿真吃 Gazebo 世界真值（遥移下一拍跟随，任务不受传送影响）；
# 真机没有上帝视角，切 'odom' 吃轮式里程计（建议上游先做 EKF 融合）。
# 真机移植 = launch 参数 -pose_source odom，不是代码分叉。
self.pose_source = str(
    self.declare_parameter('pose_source', 'ground_truth').value)
if self.pose_source == 'odom':
    self.create_subscription(
        Odometry, ros_topic(scene, 'odom', '/odom'), self._on_odom, 10)
else:
    self.create_subscription(
        ModelStates,
        ros_topic(scene, 'model_states', '/gazebo/model_states'),
        self._on_model_states, 10)
```

> 2026-12-22 的轮轴镜像事故（rules.md B13）也在这里留了注脚：`_on_odom` 的注释写明 odom 漂移与遥移不跟的特性，真机必须 EKF/SLAM 兜底。

### 3.3 零速心跳（diff-drive 锁存的保命设计）

```python
if self.task_id is None or self.phase is None:
    # Idle 也持续发零速（20Hz）。gazebo_ros diff drive 会锁存最后一条
    # cmd_vel——没有心跳，任何一次发布静默都会让小车按末速度滑行
    # （实测：0.3m/s 倒车 6 分钟挤穿墙）。真机底盘驱动应实现同样语义：
    # cmd_vel 超时看门狗（如 >0.5s 无新指令即停车）。
    self._publish_zero_twist()
    return
```

> 移植要点：真机底盘驱动**必须**实现"cmd_vel 看门狗"，把这条铁律下沉到硬件层（rules.md B2/B3 的真机形态）。

### 3.4 协议层核心：MQTT↔ROS 方向图（mqtt_bridge.py）

```python
# 【L1·协议层】整个"平台对接"浓缩在这张方向表里——真机协议不变：
#   MQTT pt/robot/r1/cmd      -> ROS /sim/cmd       (JSON 透传)
#   MQTT pt/sim/inject        -> ROS /sim/inject    (JSON 透传)
#   ROS /sim/status           -> MQTT pt/robot/r1/status   (retain，仅此保留)
#   ROS /sim/env|/sim/event   -> MQTT 对应话题
#   ROS /sim/progress         -> MQTT pt/robot/r1/task/{task_id}/progress
def _on_mqtt_message(self, client, userdata, msg):
    publisher = self.ros_map.get(msg.topic)      # cmd/inject 白名单直通
    out = String(); out.data = msg.payload.decode('utf-8', 'replace')
    publisher.publish(out)                       # 平台 JSON 原样进 ROS

def _publish_mqtt(self, topic, payload, retain=False):
    if time.monotonic() < self.hold_until:       # 断连注入：只停发布
        ...drop...                               # 下行命令仍转发（规格如此）
    self.client.publish(topic, payload, qos=self.mqtt_qos, retain=retain)
```

### 3.5 协议入口：三种任务口味（gateway/app/main.py create_task）

```python
# 【L1·协议层】平台下发任务的唯一入口，三种口味（waypoints 优先）：
#   {"route": "full"}                 -> P01..P10 全线巡检
#   {"points": ["P01", ...]}          -> 命名巡检点（停障豁免，B12）
#   {"waypoints": [{x,y,...}]}        -> 自由坐标轨迹（三道门全开）
if body.waypoints:
    points, wps = _validate_waypoints(body.waypoints)   # 限幅 |x|<=5.5 |y|<=3.5
    cmd = {"action": "task_start", ..., "waypoints": wps, "loop": bool(body.loop)}
else:
    ...route/points 分支...
task_id = _new_task_id()
store.create(task_id, points)                 # 任务表（202=受理语义）
mqttgw.publish(config.TOPIC_CMD, cmd)         # 经 MQTT 桥进 ROS
return {"task_id": task_id, ...}
```

> 真机注意：waypoints 的房间限幅 (5.5, 3.5) 是仿真机房边界，真机部署要改成实际场地边界（一处常量）。

### 3.6 媒体管线：话题图像 → RTSP（camera_streamer.py，B 级唯一热点）

```python
# 【L1·媒体层】真机唯一要改的行：编码器名。RK3588 有 H.264 硬编：
command = ['ffmpeg', ..., '-c:v', 'libx264', ...]      # 仿真（软编）
#      真机改为 '-c:v', 'h264_rkmpp'（rkmpi/mpp 硬编，CPU 占用骤降）
# 输入侧不用动：真机 camera_driver 把 /cam_visible/image_raw 发出来即可
self.ffmpeg_proc.stdin.write(self._resize_for_stream(bgr).tobytes())
```

### 3.7 仿真环境量：随机游走（env_injector.py，L2 换源点）

```python
# 【L2·仿真替代】这些随机数在真机换成真实传感器驱动（接口不变）：
self.temp[name] = clamp(self.temp[name] + random.uniform(-step, step), *range)
self.humidity[name] = clamp(...同...)
# 真机对应物：I2C 温湿度(SHT30/DHT22)、烟感(GPIO/ADC)、红外测温(MLX90614)、
# 电量(BMS/INA219)。发布格式保持 /sim/env 的 JSON schema（ts/point/temp/...），
# 平台协议零改动。inject 命令保留：真机上=测试口（强制注入告警）。
```

### 3.8 单一事实源：scene.yaml（common.py，全项目对齐机制）

```python
# 【L1·机制】场景/协议/调参的唯一入口，业务节点全部经由它取值——
# 真机部署时改一份 scene.yaml（points 换成真实巡检位、rooms 换成实际边界），
# 全部节点自动对齐。这是"同一套代码跑仿真和真机"的锚点。
scene = load_scene()          # $SIM_SCENE > 安装目录 > 源码目录
self.points = point_map(scene)
self.v_drive = float(control.get('linear_speed', 0.3))
```

---

## 4. RK3588 适配清单

| 项 | 说明 | 工作量 |
|---|---|---|
| arm64 镜像 | gateway/mqtt/media 有官方 arm64；sim-core → **robot-core 轻量镜像**（无 Gazebo/Xvfb，预计 <400MB） | 小 |
| ROS2 Humble | 官方支持 Ubuntu 22.04 arm64，RK3588 板（ITX-3588J/Toybrick 等）自带 22.04 | 零 |
| 视频硬编 | ffmpeg `h264_rkmpp`（RK3588 硬编 1080p@60），CPU 大降 | 小 |
| 串口/CAN | `--device /dev/ttyS*` 穿透容器 + udev 规则 | 小 |
| NPU 6TOPS | 留给后续 AI（缺陷检测等），当前栈不依赖 | — |
| 性能 | 业务节点为纯 Python，8 核 A76+A55 富余（sim-core 现 3 核/500MB，大头是 Gazebo） | — |

## 5. 四阶段移植路线

1. **已就绪**：`pose_source` 双模参数（本仓库已实现，真机=改 launch 参数）；
   chassis_driver 可先在仿真里按接口规格写好（订 /cmd_vel 发 /odom，内部走串口协议桩）。
2. **点亮**：RK3588 + 底盘 + 真雷达 + 真相机，三个 D 级驱动节点发标准话题；
   waypoint_controller/gateway/mqtt_bridge 原样上板——停障/任务/遥测全链路真机首测。
3. **定位升级**：robot_localization（odom+IMU EKF）→ slam_toolbox 建图入库 → AMCL 重定位；
   `pose_source:=odom` 挂到融合后的输出。
4. **编排固化**：robot.launch.py + robot 版 compose；scene.yaml 换真实场地；
   demo.sh/soak.sh 回归脚本复跑（注入源换真传感器模拟口）。

## 6. pose_source 用法（今天已上线）

```bash
# 仿真（默认，遥移安全）：
ros2 launch sim_core sim_core.launch.py
# 真机（轮式里程计）：
ros2 launch sim_core sim_core.launch.py pose_source:=odom
```
启动日志校验位：`waypoint_controller ready: ... pose_source=odom`。
