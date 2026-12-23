# MVP 验收清单 · 端到端演示（目标 2026-12-29）

> 依据 design.md §7 里程碑与 Q9（1 周端到端演示跑通）制定。
> 每项通过后在「结果」列记录证据（命令/截图/日志文件名），失败项记 issue。

## A. 基础设施
| # | 验收项 | 方法 | 结果 |
|---|---|---|---|
| A1 | 4 容器全部运行且 restart=unless-stopped | `docker ps` | ✅ dc-mqtt/media/sim-core/gateway 全部 Up；mqtt/gateway/sim-core 已加 healthcheck 且 healthy |
| A2 | 网关健康：`GET /api/v1/health` 返回 status=ok 且 mqtt=true | curl | ✅ {"status":"ok","mqtt":true} |
| A3 | MQTT 总线可用（gateway 已连接 broker） | health.mqtt | ✅ status/env/event 三类消息实测 |
| A4 | 宿主机重启后容器自启（验证一次 reboot 前需用户同意，可选） | 重启观察 | ⏸ 已配置 unless-stopped + docker 开机自启，实测待用户授权 |

## B. 仿真核心
| # | 验收项 | 方法 | 结果 |
|---|---|---|---|
| B1 | Gazebo 无头启动成功，world 加载 10 机柜场景 | dc-sim-core 日志 | ✅ Loading world file + spawn 成功 |
| B2 | 机器人模型加载、/odom /scan /cam_visible/image_raw 有数据 | 日志/话题 | ✅ odom 起点(0,0,0)、scan 180 线、camera 14.97fps |
| B3 | 遥测心跳：MQTT `pt/robot/r1/status` 每 0.5s 有消息（state/battery/pose） | mosquitto_sub 或 WS | ✅ 2Hz 实测（retain + 逐帧） |
| B4 | 环境遥测：`pt/robot/r1/env` 10 点位温湿度滚动 | MQTT | ✅ P01-P10 温湿度实测 |

## C. 任务与运动
| # | 验收项 | 方法 | 结果 |
|---|---|---|---|
| C1 | 下发 full route 任务返回 202 + task_id | `POST /api/v1/tasks {"route":"full"}` | ✅ df2815f5 等 |
| C2 | 机器人按 P01→P10 顺序行走（状态 moving→inspecting→idle） | WS/MQTT 观察 | ✅ 状态机+位姿实测（P01→P10 全程） |
| C3 | 任务进度回传：progress 0→100，state done | `GET /api/v1/tasks/{id}` | ✅ done / 100.0 / P10 |
| C4 | 取消任务生效（state failed，机器人停止） | DELETE + 观察 | ✅ DELETE 204 → GET 404，机器人停 |
| C5 | 手动点动 jog 生效（机器人位移后停止） | POST /robot/cmd jog | ✅ duration 透传修复后 4s→~1.2m，自动停止；控制器日志 4.00s 确认 |
| C6 | 云台指令受理（MVP 记录级） | POST /robot/cmd ptz | ✅ 202 |

## D. 视频与抓拍
| # | 验收项 | 方法 | 结果 |
|---|---|---|---|
| D1 | 可见光流可拉：WHEP `:8889/cam_visible/whep` 或 HLS `:8888` 或 RTSP | 浏览器/VLC | ✅ 真实浏览器（headless Chromium）实测：WHEP 握手成功 + WS 已连接 + 可见光/热成像快照渲染出机房场景（logs/console_test.png）；视频动态播放待用户真浏览器目视确认 |
| D2 | 抓拍接口返回 JPEG（`GET /api/v1/snapshot?cam=visible`） | curl -o | ✅ JPEG 640x480 |
| D3 | 热成像快照返回 PNG（`cam=thermal`，俯视热力图） | curl -o | ✅ PNG 960x640；**视觉验收通过**（logs/thermal_qa.png：P05 红色 88.0°C 热点 + 全点位标注） |
| D4 | 巡检到点自动抓拍：snapshots 目录出现 P01_xxx.jpg | `docker exec ls` | ✅ P01/P02/P03_xxx.jpg 实测 |

## E. 异常注入与告警
| # | 验收项 | 方法 | 结果 |
|---|---|---|---|
| E1 | thermal 注入 → env temp 升至 75-95 + 事件 warn/critical + 恢复 info | `POST /sim/inject` + WS | ✅ critical(88°C) → 20s 后 info 恢复(23.1°C) |
| E2 | smoke 注入 → smoke=true + warn 事件，到时复位 | 同上 | ✅ warn → 15s 后 info 恢复 |
| E3 | meter 注入 → 表计读数异常 warn 事件 | 同上 | ✅ warn「电压 181.2V 低于下限 200.0V」 |
| E4 | intrusion 注入 → critical 事件 | 同上 | ✅ critical「检测到人员闯入: P03 区域」 |
| E5 | comm_loss 注入 → MQTT 静默 duration 秒后恢复 | 观察心跳中断 | ✅ 精确 8.5s 空洞后恢复（时间戳证据） |

## F. 文档与交付
| # | 验收项 | 方法 | 结果 |
|---|---|---|---|
| F1 | interface-spec.md 与实际行为一致（抽测 ≥5 端点） | 对照 | ⏳ 平台联调时对照（已抽测 8 端点行为正常） |
| F2 | README 快速开始可复现部署 | 按文档走一遍 | ⏳ T8 交付 |

**通过标准**：B/C/D 组全绿 + E 组 ≥3 项绿即 MVP 达成；A1/A2 必须绿。
