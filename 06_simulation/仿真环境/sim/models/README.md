# sim/models — 仿真模型与场景说明

> 项目：巡检机器人仿真环境（数字孪生）· 方案 A：Gazebo Classic 11 + ROS 2 Humble
> 本目录随 `sim/` 挂载进 **sim-core 容器** 的 `/ros_ws/sim/`，本机（Windows 开发机）**不安装 Gazebo**，一切仿真在容器内运行。

## 1. 文件清单

| 文件 | 用途 | 被谁加载 |
|---|---|---|
| `sim/world/datacenter.world` | 机房场景 SDF 世界（地面/墙/10 机柜/表计面板/光照/物理） | `sim_core.launch.py` 传给 gzserver（Gazebo 启动参数 `world`） |
| `sim/models/robot/robot.xacro` | 巡检机器人 URDF/Xacro 模型 | `robot_state_publisher` → `/robot_description` → `spawn_entity` 在世界中生成机器人 |
| `sim/models/README.md` | 本说明文档 | — |

> 注：机器人是唯一用 URDF 建模的实体；场景（地面/墙/机柜）直接写在 `.world` 里，未使用 Gazebo model 目录 include，因此 `sim/models` 目前无需 `model.config`/`model.sdf`（entrypoint 已把 `/ros_ws/sim/models` 加入 `GAZEBO_MODEL_PATH`，二期若拆分 model 目录可直接生效）。

## 2. 场景布局（datacenter.world）

### 2.1 坐标系
- **世界坐标系**：原点 = 房间几何中心地面（z=0），x 轴指向东墙（+x），y 轴指向北墙（+y），z 轴向上（Gazebo/ROS 右手系，符合 REP-103）。
- 房间 **12 m × 8 m**：x ∈ [-6, 6]，y ∈ [-4, 4]；墙厚 0.2 m，高 3 m。

### 2.2 墙体
| 名称 | 位置（墙中心线） | 说明 |
|---|---|---|
| wall_north | y = +4.1 | 长 12.4 m（含护角） |
| wall_south | y = −4.1 | 长 12.4 m |
| wall_west | x = −6.1 | 长 8 m |
| wall_east_south / wall_east_north | x = +6.1 | 东墙留有**装饰性门洞**：y ∈ [−0.6, 0.6]、高 2.2 m |
| wall_east_lintel | x = +6.1, z = 2.6 | 门洞上方过梁（z ∈ [2.2, 3.0]） |

### 2.3 机柜（10 台）
- 单柜尺寸 **1.2(x) × 0.8(y) × 2.2(z) m**，静态模型。
- **北排**（y = +2，面朝 −y）：`rack_n1..rack_n5`，x ∈ {−4, −2, 0, 2, 4}。
- **南排**（y = −2，面朝 +y）：`rack_s1..rack_s5`，x ∈ {−4, −2, 0, 2, 4}。
- 每柜正面 **1.5 m 高处**贴一块表计面板 box（0.3 × 0.05 × 0.4 m，凸出柜面 5 cm）：
  - 柜体深灰（diffuse ≈ 0.2/0.2/0.23），面板浅色（diffuse ≈ 0.85/0.87/0.9），相机可分辨。
- 走廊：两排柜面（y = ±1.6）之间形成约 **3.2 m** 中央走廊；两侧 x = ±(4.6~6) 为侧通道；柜间 x = {−3, −1, 1, 3} 处有 0.8 m 横向过道。
- 机器人推荐出生点：**(0, 0, 0.02)**，朝向 +x（走廊中央，激光与相机视野均无遮挡）。

### 2.4 光照与物理
- 太阳光（directional `sun`）+ 环境光（`<scene><ambient>` 0.45/0.45/0.5），无顶棚（保证光照并便于俯视调试）。
- `physics`：`real_time_factor 1.0`、`max_step_size 0.001`、`real_time_update_rate 1000`。
- **世界文件为纯 SDF，不含任何 ROS 插件**；ROS 集成（机器人生成、插件加载）全部在 `sim_core.launch.py` 中完成。

## 3. 机器人模型（robot.xacro）

### 3.1 结构与尺寸
| 部件 | 参数 |
|---|---|
| 差速底盘 | 底盘 0.5 × 0.36 × 0.18 m，底盘底距地 0.06 m；总质量 ≈ 7 kg |
| 驱动轮 ×2 | 直径 **0.16 m**、宽 0.05 m、**轮距 0.44 m**（continuous 关节，位于 x=+0.05） |
| 后万向球 ×1 | 半径 0.05 m（fixed 关节，Gazebo 中 mu=0 无摩擦） |
| 2D 激光 | 前部底盘顶（扫描面 z = 0.25 m），**180 线 / 180° FOV / 8 m** 量程 |
| 2DOF 云台 | yaw 关节（z=0.24 m，轴 +z）+ pitch 关节（z=0.34 m，轴 +y） |
| 可见光相机 | 装在云台 pitch 关节前端，镜头中心 **z ≈ 0.35 m**，640×480 @ 15 fps |

### 3.2 TF 树与话题
```
odom (diff_drive 插件, publish_odom_tf=true)
 └─ base_footprint ─ base_link ─┬─ left_wheel / right_wheel
                                ├─ caster_ball
                                ├─ laser_link          (/scan, sensor_msgs/LaserScan)
                                └─ gimbal_yaw_link ─ gimbal_pitch_link ─ camera_link ─ camera_optical_frame
                                                          (/cam_visible/image_raw + /cam_visible/camera_info)
```
| 话题 | 类型 | 方向 | 说明 |
|---|---|---|---|
| `/cmd_vel` | geometry_msgs/Twist | 订阅 | 差速底盘速度指令（`libgazebo_ros_diff_drive.so`） |
| `/odom` | nav_msgs/Odometry | 发布 | 里程计（odometry_source=world） |
| `/scan` | sensor_msgs/LaserScan | 发布 | 2D 激光（`libgazebo_ros_ray_sensor.so`，frame=laser_link，10 Hz） |
| `/cam_visible/image_raw` | sensor_msgs/Image | 发布 | 可见光相机（`libgazebo_ros_camera.so`，15 fps，frame=camera_optical_frame） |
| `/cam_visible/camera_info` | sensor_msgs/CameraInfo | 发布 | 相机内参 |

> **热成像不走 Gazebo 相机**：俯视热力图由专门的合成节点（另一 Agent 负责）基于机柜点位生成，与 `/cam_visible` 双流并行。

### 3.3 云台（MVP 现状与二期）
- MVP **不装云台控制器**：`gimbal_yaw_joint` / `gimbal_pitch_joint` 已按 revolute 关节定义（yaw ±180°，pitch ±90°），但 launch 中无 controller，云台保持 **0 位**（俯视前方）。
- 稳定性处理：云台各连杆质心均布置在关节轴线上（相机质心回移至 pitch 轴），并带关节阻尼/摩擦，静止与行驶中均不会自行漂移。
- **二期**：接入云台控制器（如 `ros2_control` joint trajectory / gazebo 关节控制器或直接用 `gazebo_ros` 服务的 SetJointPosition），平台点动/巡检时按表计方位转动云台对准面板抓拍。

## 4. 如何本地预览

本机（Windows 开发机）**没有 Gazebo，也无需安装**；所有运行时预览都在 sim-core 容器内完成：

1. **启动仿真**（由 deploy 侧 compose 编排；容器内即执行 entrypoint.sh）：
   ```bash
   # 服务器上（compose 栈）：
   docker compose up -d sim-core
   # 或本地手动构建/运行（构建上下文必须是仓库根目录）：
   docker build -f deploy/sim-core/Dockerfile -t sim-core:latest .
   ```
2. **无头验证（推荐第一步）**：进容器看话题是否齐全
   ```bash
   docker exec -it sim-core bash
   ros2 topic list          # 应看到 /scan /cmd_vel /odom /cam_visible/image_raw /cam_visible/camera_info
   ros2 topic hz /scan
   ros2 topic echo /odom --once
   ```
3. **图像预览**：容器内用 `ffmpeg` 抓一帧转存即可（无需 GUI）：
   ```bash
   ros2 run image_view image_saver --ros-args -r image:=/cam_visible/image_raw
   # 或: ros2 topic echo /cam_visible/camera_info --once 确认分辨率 640x480
   ```
4. **3D 可视化**（可选加分项，见 docs/design.md §4）：
   - gzweb（HTTP 8080）或 noVNC 转发 gzclient 画面，由 deploy 侧统一排入期末里程碑；
   - 开发机若装了 ROS 2 + RViz2，也可在 `ROS_DOMAIN_ID=42` 直连容器话题：`ros2 launch sim_core rviz_view.launch.py`（此 launch 由 sim-core 包侧提供时）。
5. **静态校验（本机可做）**：
   ```bash
   python - <<'EOF'
   from xml.dom import minidom
   minidom.parse('sim/world/datacenter.world')
   minidom.parse('sim/models/robot/robot.xacro')
   print('XML well-formed: OK')
   EOF
   ```
   xacro 展开与加载验证在容器内进行：`xacro /ros_ws/sim/models/robot/robot.xacro`。

## 5. 与约定的对应关系

- 服务名约定（mqtt 1883 / media 8554,8889,8888 / gateway 8000）由 deploy 侧 compose 定义，本目录文件不引用网络服务名，仅通过 ROS 话题与外界交互；容器 `ROS_DOMAIN_ID=42` 已在 Dockerfile 固化，**联调时 gateway/mqtt/注入节点须使用同一 DOMAIN_ID**。
- 若需要改动房间/机柜布局，直接编辑 `datacenter.world` 中的模型 `pose`（坐标含义见 §2）。
