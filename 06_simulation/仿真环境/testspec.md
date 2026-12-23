# testspec.md — 测试规格 · 巡检机器人 Gazebo 仿真环境

> 版本 v1.0 · 2026-12-22 · 执行入口：workflow.yaml「test-execution」
> 通过标准：**PASS = 实际行为与预期一致且留证据**（截图/命令输出，存 logs/ 或 uat-report.md）
> 服务器侧 FT/IC/ST/GT 已于 2026-12-22 全部执行通过（证据见 docs/uat-report.md §2）；PT 待平台接入。

## 0. 环境基线（每轮测试前置）
| # | 检查 | 预期 |
|---|---|---|
| E0.1 | `docker ps` | 4 容器 Up，mqtt/gateway/sim-core (healthy) |
| E0.2 | `GET /api/v1/health` | `{"status":"ok","mqtt":true}` |
| E0.3 | `GET /api/v1/snapshot?cam=visible` | 200 image/jpeg |

## 1. FT 功能测试（已执行 ✅）
| ID | 用例 | 步骤 | 预期 | 状态 |
|---|---|---|---|---|
| FT-01 | 全路线巡检 | POST /tasks {"route":"full"} → 等 ~4min | done / 100.0 / P10；沿途 moving→inspecting 状态机 | ❌（2026-12-23 回归失败：P01 rotate_to_yaw 触发 hold=rotate 死锁） |
| FT-02 | 指定点位任务 | POST {"points":["P01","P02"]} | done/100，机器人停 P02 | ❌（2026-12-23 回归失败：P01 rotate_to_yaw 触发 hold=rotate 死锁） |
| FT-03 | 取消运行中任务 | DELETE /tasks/{id} | 204 → GET 404，机器人停止 | ✅ |
| FT-04 | 手动点动 | POST /robot/cmd jog {linear:-0.3, duration:4} | 位移≈1.2m 后自动停（控制器日志 for 4.00s） | ✅ |
| FT-05 | 停车指令 | jog {0,0,0.05} | 立即停 | ✅ |
| FT-06 | 云台指令 | POST /robot/cmd ptz | 202 受理（MVP 记录级） | ✅ |
| FT-07 | 遥测心跳 | 订阅 pt/robot/r1/status | 2Hz，含 state/battery/pose；retain | ✅ |
| FT-08 | 环境遥测 | 订阅 pt/robot/r1/env | 10 点位温湿度滚动 | ✅ |
| FT-09 | 到点自动抓拍 | 任务运行后列 snapshots | {point}_{ts}.jpg 逐点出现 | ✅ |
| FT-10 | 自定义轨迹（waypoints） | POST {"waypoints":[{x,y},...]} | 机器人依次到达自由坐标（实测 (4,0.8) 位移 4.03m） | ✅ |
| FT-11 | 循环模式（loop:true） | 短环路 2 点 + loop | 控制器日志「task loop: wrapping to lap start」+ 持续巡航，DELETE 可停 | ✅ |
| FT-12 | 轨迹边界校验 | waypoints 超 \|x\|>5.5/\|y\|>3.5、>50 点 | 400 与明确 detail | ✅（2026-12-23 实测通过） |

## 2. IC 接口符合性（对照 docs/interface-spec.md，抽测 ≥5）
| ID | 用例 | 预期 | 状态 |
|---|---|---|---|
| IC-01 | 消息 Schema 一致性（status/env/event/progress/cmd） | 与规范 §MQTT 完全一致 | ✅ |
| IC-02 | REST 错误码（缺 body/非法点位/非法 type） | 400 与 detail 信息 | ✅ |
| IC-03 | WS 回放语义 | 接入回放最近 50 条再实时 | ✅ |
| IC-04 | 并发 task_start 语义 | 机器人忽略 + WARN（规范「并发语义」） | ✅ |
| IC-05 | 注入类型校验 | 非法 type/point/duration≤0 → 400 | ✅ |

## 3. ST 稳定性（已执行 ✅）
| ID | 用例 | 预期 | 状态 |
|---|---|---|---|
| ST-01 | 浸泡：连续 3×全路线任务 | 全部 done/100；内存平稳（±1%）；重启计数 0 | ✅ |
| ST-02 | 全栈重启演练 | 4 容器自动恢复，快照/WS/视频秒级可用 | ✅ |
| ST-03 | 幂等复验 | setup.sh 与 up -d 重复执行无副作用 | ✅ |

## 4. GT 场景与 GUI 测试（Gazebo 原生界面）
| ID | 用例 | 步骤 | 预期 | 状态 |
|---|---|---|---|---|
| GT-01 | noVNC 连接 | 打开 :6080/vnc.html?autoconnect=true&resize=scale | 自动连接，1920×1080 满幅 | ✅ |
| GT-02 | 初始视角 | 观察首屏 | 机房+10 机柜俯瞰（<gui><camera> 生效） | ✅ |
| GT-03 | 插入障碍物 | Insert 面板双击模型 → 场景放置 | 物理生效（机器人会碰撞） | ⬜ 待用户 GUI 实测 |
| GT-04 | 拖拽模型 | 选中 → 拖彩色轴 | 模型位移、物理反馈 | ⬜ |
| GT-05 | 遥移机器人 | 任务运行中平移 robot（set_entity_state 或 GUI 拖拽） | 遥测 pose 即时变化、任务从真实位姿继续执行至 done/100（2026-12-22 已实测 ✅） | ✅ |
| GT-06 | 物理暂停 | 点 ⏸ | Sim Time 停，业务遥测仍以墙钟运行 | ⬜ |
| GT-07 | 场景复位 | restart sim-core | 场景回初始，机器人回原点 | ✅（restart 已多次验证） |

## 5. PT 平台对接测试（待平台接入）
| ID | 用例 | 预期 |
|---|---|---|
| PT-01 | 平台订阅 MQTT 遥测 | 主题/Schema/频率与规范一致 |
| PT-02 | 平台 WS 接入 | 回放+实时正常 |
| PT-03 | 平台下发任务→全流程展示 | 界面显示状态/进度/抓拍 |
| PT-04 | 平台视频拉流（WebRTC/HLS） | 浏览器播放（console.html 为范本） |
| PT-05 | 平台告警联动 | 注入 → 平台告警呈现 |
| PT-06 | 规范一致性抽查 | ≥5 端点行为与 interface-spec 一致 |

## 6. 回归口径
任何 sim/、gateway/、deploy/ 改动合入后：**至少执行 E0 全部 + FT-01/03 + IC-02 + GT-07**；
涉及控制器/桥接改动加测 FT-04（jog duration）与 ST-01（浸泡一轮）。
