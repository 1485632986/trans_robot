# rules.md — 硬性规则 · 服务器红线与仿真铁律

> 版本 v1.0 · 2026-12-22 · 违反规则的代价在「原因」列（全部为本项目实测教训）。
> Agent 与用户均须遵守；新增规则必须同步登记 status.md「决策记录」。

## A. 服务器红线（192.168.3.189）
| # | 规则 | 原因 |
|---|---|---|
| A1 | **不重启宿主机** | 已连续运行 1 年+，存在隐性长跑业务 |
| A2 | **不触碰现有服务**：端口 22/555/10007/631 与宿主机上 easy_darwin 容器 | 他人资产（其自身崩溃循环，勿“帮忙”处理） |
| A3 | 新服务一律 Docker 容器化；部署以 `deploy/` 版本化编排为准，禁止散装手工配置 | 可复现、可回滚 |
| A4 | 破坏性操作（装系统包/改防火墙/删数据）必须先在任务或 status.md 声明 | 留痕审计 |
| A5 | 凭据 `root/********`（已脱敏，不入库）仅内网使用；不进任何公网仓库；建议尽快换 SSH 密钥 | 安全 |

## B. 仿真铁律（违反即复现实战事故）
| # | 规则 | 原因（教训） |
|---|---|---|
| B1 | **机器人出生点固定世界原点 (0,0,0)**，勿改 spawn 坐标 | `<odometry_source>` 参数无论 world/WORLD 大小写、无论 URDF topic 还是 gz sdf -p 文件 spawn，都会被 Param 拒绝（Param.cc:449），实际恒为 encoder 模式；出生点=odom 原点。导航真值由控制器订阅 `/gazebo/model_states` 世界位姿（遥移即时跟随），/odom 仅作兼容保留 |
| B2 | **控制器 idle 零速心跳（20Hz）不可移除** | gazebo_ros diff drive 锁存最后一条 cmd_vel；无零速 → 机器人滑行甚至挤穿墙（实测发生） |
| B3 | 任何手动 `ros2 topic pub /cmd_vel` 诊断后，**立即发零速或重启 sim-core** | 同 B2（实测 6 分钟倒车穿墙） |
| B4 | 相机话题 remap 用**绝对路径** `/front_camera/*:=/cam_visible/*`；PIL 导入必须 `as PilImage` | `~/` 私有名 remap 不生效；`Image` 与 sensor_msgs 冲突曾使 camera_streamer 崩溃 |
| B5 | GUI 进程分工：**x11vnc/websockify 监督必须留在 ros2 launch 的 ExecuteProcess(respawn)**，勿移回 entrypoint bash 循环；**gzclient 由 sim_debug 节点按需启停**（默认不自启：有 VNC 观看者自动拉起、无人观看 5 分钟自动关闭、控制台按钮手动控制），同样勿移回 entrypoint bash | 原教训：entrypoint 子 shell 上下文 SIGCHLD 阻塞 → bash 死锁 do_wait、僵尸永不回收（实测）。2026-12-23 升级：gzclient 常驻渲染白烧 ~19 核，改 sim_debug 托管（Popen 句柄轮询 reap 防僵尸 + /proc 扫描过滤 Z 状态防误判） |
| B6 | x11vnc 必须带 `-nopw` | 无密码横幅在后台 stdin EOF 即自杀，5900 不监听（实测） |
| B7 | **GUI 内场景改动重启后复位**；要持久化必须改 `datacenter.world`/`scene.yaml` 并经 lead 入库 | 可复现测试原则 |
| B8 | Gazebo 相关节点 `use_sim_time=true`，业务节点 `=false`（时间戳走墙钟） | sim 时钟可暂停/变速，会污染 MQTT 时戳与任务计时 |
| B9 | **并发 task_start 会被忽略**（网关 202、机器人 WARN 后丢）；换任务先 `DELETE` 再下发 | 控制器单任务语义（日志铁证） |
| B10 | `jog.duration` 必须透传（网关已修），限 0.05–30s | 曾丢失致只走默认 1s |
| B11 | **GUI 遥移/拖动机器人/重置位姿是安全的，无需重启 sim-core**（2026-12-22 修复后语义反转） | 控制器位姿源已改为 `/gazebo/model_states` 世界真值：遥移下一拍即被采纳，运行中任务从真实位姿继续（实测 tpt_test：任务中遥移 → 位姿三方吻合 → 任务继续 → 停障正常接住）。旧规则"遥移后必须重启"源于对轮轴镜像 bug 的误诊，见 status.md §6.2-10 |
| B12 | 激光防护三道门：① **0.25m 前向保护停障**（自由轨迹任务 + jog 前进；命名巡检点豁免——站位 0.3m 看柜面是设计）② **fresh-scan 门**（一切移动命令要求 scan ≤0.5s 新鲜，雷达死=保持而非盲走，堵 fail-open）③ **0.15m 旋转暂停**（仅自由轨迹 `task_free` 生效，原地旋转相位任意波束 <0.15m 即暂停防扫角碰柜；命名巡检点 P01–P10 豁免，因其站位距柜面 0.3m、雷达前伸实测仅 ~0.13–0.14m） | 2026-12-22 复盘发现：原停障 scan 停更 0.5s 即放行（fail-open）、旋转相位完全无防护；2026-12-23 回归发现命名点未豁免导致 P01 `rotate_to_yaw` 永久 `hold=rotate` 死锁，已对齐 ① 补齐 `task_free` 豁免 |
| B13 | **驱动轮关节必须 `rpy="${-pi/2} 0 0"` + axis (0,0,1)**（robot.xacro drive_wheel 宏）；勿"顺手"改回 +pi/2 | rpy=+pi/2 时子系 z 轴映射父系 **-y** → 车身相对 cmd_vel 镜像行驶（cmd 东行车身西行、encoder odom 却自洽"正确"），对称场景完美掩盖两天，一天三撞（2026-12-22 根因） |
| B14 | **运行中放障必须走"新鲜真值 + 预测点 + 安全间距"协议**（sim_debug spawn_obstacle）：①位姿用 `/gazebo/get_entity_state` 服务瞬时真值（**禁止用 /sim/status 2Hz 缓存或 /gazebo/model_states ~1Hz 流做决策**——实测放障决策 1.4s 滞后 = 柱子叠在车身上）；②ahead 相对放置的瞄准点是 **障碍实体化时刻的预测车位**（真实位置 + 速度×SPAWN_LATENCY_S=2.0s，gz CLI 孵化有 1~3s 延迟）；③安全间距 = 模型 xy 半宽 + ROBOT_CLEAR 0.35m + 1.2×车速：不够则 ahead 自动外推 / 绝对坐标直接拒绝（force:true 可强制）；④新落点与已有调试障碍做**重叠互检**（叠罗汉同样爆炸）；⑤生成 z 用 MODEL_ORIGIN_Z（模型原点在几何中心）+0.005，禁止 -z 0 | 2026-12-23 用户事故：行驶中放 60kg 柱 → 深度穿插 → ODE 冲量把车炸飞。修复矩阵实测全绿：行驶中绝对近点拒绝（投影距 0.25<1.59）、ahead 自动外推（0.5→外推 2.6m）、到站放行完好、同点叠放拒绝、rescue 清场复位 |

## C. 对接协议规则
| # | 规则 | 说明 |
|---|---|---|
| C1 | 一切对接以 `docs/interface-spec.md` 为准，改协议先改文档再改码 | 单一事实源 |
| C2 | MQTT 遥测保留 retain 的仅 `status`；env/event/progress 不 retain | 防陈旧告警误导平台 |
| C3 | 网关 REST 指令类接口返回 202=受理，结果以 WS/MQTT 遥测为准 | 异步语义 |
| C4 | console.html 是**官方对接范本**：平台实现应与其行为对齐 | 等效可验证 |

## D. 安全与运维
| # | 规则 | 说明 |
|---|---|---|
| D1 | MVP 全部服务无鉴权（内网专用）；对外暴露前按 interface-spec §加固清单执行 | 已知边界 |
| D2 | 快照目录按任务累积（≈10 文件/任务）；长期高频运行需定期清理 | 无限增长风险 |
| D3 | 仿真代码热更新路径：改 `sim/` → pscp 上传 → `docker compose restart sim-core`（勿重建镜像） | bind mount 设计 |
| D4 | 部署脚本幂等可重复：`setup.sh` 与 `docker compose up -d` 重复执行无副作用 | 已实测 |

## E. 文档与协作
| # | 规则 |
|---|---|
| E1 | 状态与决策唯一写入 `status.md`（变更日志 + 决策记录表） |
| E2 | 工作按共享工作板流转：pending → claim → in_progress → completed |
| E3 | 发现新坑：修完必须写入 `status.md §6.2`，并把对应规则补进 `rules.md` |
| E4 | 文档语言中文，代码注释英文 |
