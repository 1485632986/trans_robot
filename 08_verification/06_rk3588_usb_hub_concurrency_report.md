# RK3588 USB HUB 雷达与 ESP32-S3 并发实测及交接

日期：2026-12-24。测试代码基线：`6f7c03b`。本记录整理本会话已经完成的实机测试；交接提交未更改驱动、固件或部署配置。

结论：当前 USB 供电下两个设备可持续并发通信，测试期间没有观察到 USB 断连、重新枚举或内核过流日志。MCU 在独立进程下达到约 10 Hz 并通过 5 轮软件超时保护。雷达有包边界处理引起的丢圈，严格零丢圈门槛未通过；C2 串口桥、真实反馈与整车验收仍待完成。

## 实测环境与设备身份

| 项目 | 本次记录 |
| --- | --- |
| 主机 | RK3588 `192.168.3.177`，Ubuntu 22.04 ARM64 |
| 执行环境 | 已有镜像 `trans-robot-lidar:slam-20261223`，镜像 ID 前缀 `7d1a3bbcd25d`，容器内 ROS 2 Jazzy 与 pyserial；宿主机未安装 pyserial |
| HUB | 外接 Genesys Logic `05e3:0610`，两级四口芯片级联，上行 480 Mbps；由 RK3588 USB 供电，DC 5V 留空 |
| 雷达 | CH340 `1a86:7523`，`/dev/ttyUSB0`，230400 8N1；USB 路径 `5-1.4.1` |
| MCU | CH343 `1a86:55d3`，内核 `cdc_acm`，`/dev/ttyACM0`，115200 8N1；USB 路径 `5-1.2`，唯一序列号 `5D68165643` |
| 固件 | `0.1.1-bench`，无电机后端，始终 `enabled=false`、`feedback_valid=false` |
| 接线 | HUB HOST IN 使用已验证的数据线；两设备同时接 HUB，ESP32 开发板端为 COM 口；电机与其他排针未接 |
| 变更范围 | 临时容器和内存中的诊断脚本，无固件重刷、无持久服务变更；仿真主机 `192.168.3.189` 本轮未变更 |

此前黑色 HUB 上行线未能枚举，换已验证的数据线后正常。先前单设备对照：ESP32 直连 30 秒 300 组指令正常；雷达单独经 HUB 90 秒 630 圈，7.0032 Hz、CRC=0、丢圈=0。这些是本轮双设备测试之前的对照记录，不应并入并发时长。

## 两轮并发结果

第一轮使用同一 Python 进程的两个线程，第二轮使用两个独立容器，接线、串口参数与固件保持一致。雷达 ROS 节点与扫描订阅者在同一测试容器；MCU 通过 Python 台架工具进行串口协议测试，尚非 MCU ROS 节点。容器网络隔离，未验证两个容器的 ROS 发现或跨节点业务联动。

| 指标 | 第一轮：同进程双线程 | 第二轮：独立进程 |
| --- | ---: | ---: |
| MCU 测试时间 | 600.178 s | 600.086 s |
| MCU 指令组（每组心跳 + 速度预览） | 4,273 | 6,001 |
| MCU ACK（持续收发阶段） | 8,546 | 12,002 |
| MCU 状态帧（持续收发阶段） | 5,876 | 6,001 |
| 双 ACK 耗时中位数 / P99 / 最大 | 65.16 / 132.58 / 146.06 ms | 37.26 / 40.78 / 53.07 ms |
| MCU 最大状态间隔 | 主机观察间隔 220 ms | 设备 uptime 差值 100 ms |
| MCU 两次发送间隔中位数 / P99 / 最大 | 未汇总 | 100.00 / 101.60 / 108.40 ms |
| 雷达测试时间 | 600.721 s | 620.001 s |
| 雷达有效测量包 | 216,906 | 223,485 |
| ROS 发布 / 订阅 | 4,214 / 4,214 | 4,338 / 4,338 |
| 扫描频率 | 7.0034 Hz | 6.9997 Hz |
| CRC 错误 | 0 | 0 |
| 驱动丢弃扫描圈 | 1 | 3 |
| 最大扫描时间戳间隔 | 284.62 ms | 286.63 ms |
| 有效格中位数 | 574 / 600 | 575 / 600 |

第二轮补充：主机扫描到达最大间隔 290.27 ms；超过 200 ms 的扫描时间戳间隔 3 次；有效格最少/中位/最多为 565/575/585。两轮发布与订阅数量相同，已发布的扫描没有在本测试订阅端丢失。

第一轮预设门槛为 MCU 持续阶段超过 5,700 组且雷达零 CRC、零丢圈。第一轮未通过，后续超时测试因断言失败跳过；最终已复位禁能。单进程 CPU 约 106%。第二轮 MCU 达标，雷达最终仍因 `dropped=3` 触发零丢圈断言并以退出码 1 结束；这是验证失败，不能记为 USB 断连。独立进程分别约占 CPU 74% 与 27%，后期观察约 72.8% 与 27.3%。同硬件分进程后 MCU 恢复约 10 Hz，支持进一步排查进程内执行竞争，尚未进行性能剖析以确认具体耗时来源。

第二轮雷达启动于 06:14:01 UTC，MCU 启动于 06:14:03 UTC，雷达结束于约 06:24:21 UTC。MCU 的 600 秒持续收发及追加的 5 轮超时保护均在雷达持续运行期间完成。

## MCU 软件超时与结束状态

持续收发后 `stop` 应答正常，左右目标归零；`invalid/duplicate/stale/oversize/tx_dropped` 在持续收发阶段没有新增异常。第二轮持续阶段结束后执行 5 次独立会话，故意重复已接受的心跳并停止发送，验证重复心跳不延长有效期。

| 项目 | 实测结果 |
| --- | --- |
| 指令过期 | 301,455～309,887 µs |
| 心跳超时 | 509,966～509,976 µs |
| 重复心跳 | 5/5 正确拒绝 |
| 发送丢弃 | 0 |
| 最终复位状态 | `disabled`、`fault_code=none`、`enabled=false`、左右目标 0、`feedback_valid=false` |

上述时间来自 MCU 软件状态字段。预览指令没有驱动物理电机，不能据此给出制动时间、停止距离或急停验收结论。固件、协议和复测入口分别为 `03_firmware/mcu_base/`、`02_interfaces/mcu_serial_protocol.md`、`08_verification/check_mcu_bench.py`。

## 雷达丢圈定位与复现边界

第二轮临时诊断包装了 `Lidar._decode`，记录触发丢圈前后的包边界。三次均为 CRC 正常的有效包：

| 包序号 | 前包结束 | 后包开始 | 回退 | 设备毫秒时间差 |
| --- | ---: | ---: | ---: | ---: |
| 26,485 | 94.41° | 94.36° | 0.05° | 3 ms |
| 68,473 | 94.46° | 94.43° | 0.03° | 2 ms |
| 89,469 | 93.98° | 93.95° | 0.03° | 3 ms |

`04_robot_ws/src/bot_driver/bot_driver/lidar.py` 的包首处理仅在 `k == 0 and round(step * 100) >= 35998` 时接受轻微重叠，即允许约 0.02°。更大的回退在取模后变成接近 360° 的步长，被 `step > 3.0` 分支丢弃当前残圈。现有 `test/test_lidar.py::test_adjacent_packet_overlap_is_bounded` 明确期望 0.03° 时丢圈。

Windows 上使用观测到的角度、设备时间和转速字段构造合成数据包，得到以下离线结果：同角度或回退 0.02° 时 `discarded=0`，`94.41→94.36` 与 `94.46→94.43` 时 `discarded=1`，CRC 均为 0 错误。该实验复现了解析器触发机制，未回放完整原始录包。

因此第二轮三个丢圈有明确的包边界触发证据；没有观察到 USB 异常来支持把这些丢圈归因于供电或传输断连。第一轮未采集同等包级诊断，其单次丢圈原因不作同因确认。驱动尚未修复；下一步须保持对整包重放、大幅回退、过期数据的拒绝能力，并为实测边界和跨圈情形增加回归，再以真实录包和实时采集验收。

## 稳定设备名与再次运行的检查入口

本次实际路径如下；雷达 by-id 字符串不包含唯一序列号，不能靠它区分多块同型号 CH340：

```text
雷达 by-id:   /dev/serial/by-id/usb-1a86_USB_Serial-if00-port0
雷达 by-path: /dev/serial/by-path/platform-xhci-hcd.9.auto-usb-0:1.4.1:1.0-port0
MCU by-id:    /dev/serial/by-id/usb-1a86_USB_Single_Serial_5D68165643-if00
MCU by-path:  /dev/serial/by-path/platform-xhci-hcd.9.auto-usb-0:1.2:1.0
```

`07_deploy/udev/99-inspection-robot.rules` 当前仅为注释模板，尚未配置持久化别名。再次运行前先读 `lsusb -t`、`udevadm info -q property -n <设备>`、`/dev/serial/by-id/` 和 `/dev/serial/by-path/`，核对身份及占用。热插拔后不要直接沿用 `ttyUSB0/ttyACM0` 的历史归属。

本次专用并发与诊断脚本只在会话/容器内运行，未整理进仓库；此报告可用于核对指标，不能当作一键复测工具已交付。现有 MCU 单设备复测工具需在含依赖的容器内使用，默认仅接收；添加 `--test` 后会复位并发送台架测试命令。后续将并发逻辑整理为仓库工具，记录原始流、进程/ROS 边界和清理结果，再执行联合长稳测试。

## 收尾与验收范围

2026-12-24 06:24:35 UTC 已检查：临时容器 `rk-hub-hil-6f7c03b`、`rk-hub-scan-6f7c03b`、`rk-hub-mcu-6f7c03b` 均已退出并自动清理；`/dev/ttyUSB0` 与 `/dev/ttyACM0` 无打开它们的进程。USB 设备号在两轮测试期间保持不变，连接时间持续递增，测试起点后内核没有新增 USB/串口/过流等异常日志；SSH 已正常退出。雷达仍接 USB，可能继续转动，需要停用时由现场断开 CH340 供电。

本结论限定于现有两个设备和当前接线下的台架通信，未测量电压、电流和供电余量，未进行整车负载或商业化电气验收。后续依赖与开发入口统一见 [共享工作板 H1～H5](../00_docs/05_progress_board.md#rk-hub-handoff)。

## 交接提交检查

本提交为测试记录与共享工作板更新，未重新执行硬件测试。

- 三个修改/新增文档的 UTF-8、无 BOM、LF 与末尾换行检查通过；20 个相对链接及跨文件显式锚点有效。
- `git diff --check` 通过；提交前仅显式暂存本报告、共享工作板和台式机报告的后续进展链接。
- `python 08_verification/check_repository.py` 实际退出码为 1，共 26 项失败：仿真子项目的 25 项凭据模式/制品目录/二进制编码检查，加上 `Schema accepted invalid timestamp`。后者的环境或依赖原因本轮未定位；不能继续沿用历史“只有 25 项”的口径。检查输出隐藏了疑似凭据值，本报告不复制这些值。
- 当前修改没有涉及上述失败路径、schema 或检查脚本。门禁另提示本机缺少 GNU Make/POSIX shell，未执行 `make help`；仅完成 Makefile 静态检查。驱动单测、容器构建和硬件回归没有因本次纯文档交接重复运行。

## H1～H4 修复与同域双 ROS 节点实机复测（2026-12-24 后续）

基于 `531bc41` 完成了 H1～H4 开发，并在同一 RK3588（`192.168.3.177`）与同一 USB HUB 接线上执行了实机验收：

1. **H1 雷达包边界有界守卫**：`bot_driver/lidar.py` 在包首重叠处理上增加四重守卫（仅 `k==0`、回退 `<=0.10°`、设备时间差 `0 < dt <= 30 ms`、包尾严格前进 `0.10°~18.0°`），并增加 `boundary_overlaps` 统计；`test_lidar.py` 扩展至 9 项（覆盖 0.02°/0.03°/0.05°/0.10° 重叠、0.11°/1°/5.5° 拒绝、跨 180° 后方切点、整包重放与 `dt=0` 拒绝）。
2. **H2 独立 MCU ROS 串口桥与防伪造守卫**：新增 `mcu_bridge.py`、`mcu_bridge_node.py` 及 `odom_node.py` 的 `feedback_valid==true` 强校验；PTY 集成测试（`test_mcu_bridge.py`）覆盖 ROM 噪声丢弃、被动识别、握手/心跳/ACK、预览、断线重连不恢复旧速度及伪造轮速拦截。
3. **H3 持久设备别名与安装启动**：在 RK3588 安装 `07_deploy/udev/99-inspection-robot.rules` 并触发规则后实测生成 `/dev/inspection_lidar -> ttyUSB0` 与 `/dev/inspection_mcu -> ttyACM0`；补齐 `bot_driver` 三个可执行入口、`package.xml` 缺失依赖、`dual_bench.launch.py` 与 `docker-compose.robot.yml` `dual-bench` profile。
4. **H4 同域双 ROS 2 节点 120 秒实机并发复测**（工具 `08_verification/check_dual_device_concurrency.py`，镜像 `trans-robot-lidar:slam-20261223`，容器内 3 包构建 `7.06s`、12 项容器测试全绿）：

| 指标 | H1～H4 120s 同域双 ROS 节点实测结果 |
| --- | --- |
| 雷达 ROS 节点（`lidar_node`） | 收到 **842 帧**（节点日志 900 圈 / 46,321 包）、**`7.0061 Hz`**、最大时间戳间隔 **`147.41 ms`**、有效格 `562/571/576`、**`crc_errors=0`**、**`dropped=0`**、`overlaps=0` |
| MCU ROS 节点（`mcu_bridge_node`） | 同域收到 **1,158 条 `/mcu/status`**、经 `/cmd_vel` 下发 **583 条受控预览指令**、**`1,725` 条 ACK 全部接受**（`ack_rejected=0`、`ack_timeouts=0`、`rx_seq_gaps=0`、`reconnects=0`）、最大 ACK RTT `70.08 ms` |
| 安全底线校验 | `forged_feedback_seen=false`，收尾状态 `idle`、`enabled=false`、`feedback_valid=false`、`fault_code=none`、左右目标 `0.0 / 0.0` |
| 内核与串口收尾 | `dmesg` 无新增 USB 断连/重枚举/过流日志；临时容器 `rk-h4-verify` 已自动清理；`/dev/ttyUSB0` 与 `/dev/ttyACM0` 均确认无占用（`BOTH_PORTS_FREE`） |

> 注：本轮 120 秒实测 `dropped=0`，但尚未达到前轮 620 秒长稳时长，且测试期间 `overlaps=0` 未触发偶发重叠边界；随后补齐急停锁存并执行了 600 秒长稳复测及 H2/H3 真机安全验收（见下节）。

## H2 急停锁存加固、H3 Launch 与 600 秒长稳并发实机复测（2026-12-24 追加）

针对前轮 120 秒测试留下的三项缺口（未验证 `stop` 后防自动重握手锁存、未在实板跑 launch/异常断联/防伪造里程计联测、未跑 600 秒长稳及真实进程树 CPU/RSS），完成以下改动与 RK3588（`192.168.3.177`，同一 USB HUB 接线，容器 `trans-robot-lidar:slam-20261223`）实机验证：

1. **H2 急停锁存与显式恢复加固**：
   - `bot_driver/mcu_bridge.py` 增加 `stopped_latched` 标志与 `resume_session()`：收到主动 `send_stop()` 后关闭会话并锁存停止态，`poll()` 期间禁止自动重新发起 `hello` 握手（仍持续读取并上报 MCU 状态帧）；只有显式调用 `resume_session()` 后才重新握手，且目标保持 `0.0`。
   - `bot_driver/mcu_bridge_node.py` 增加 `/mcu/resume`（`std_msgs/String`）订阅入口，并在 `/mcu/status` 的 `bridge` 统计中暴露 `stopped_latched`。
   - `test_mcu_bridge.py` 补充 `stop` 锁存 0.65s 期间持续拒收 `cmd_vel` 及 `resume_session()` 显式恢复断言；RK3588 容器内 3 包构建 `5.63s`、`pytest` **12/12 通过**（`1.94s`）。
2. **H3 Launch 实机启动验证**（每项独立观测 8s 并优雅 `SIGINT` 退出，`passed=true`）：
   - `ros2 launch bot_driver dual_bench.launch.py`：`/scan=49`、`/mcu/status=67`、`/mcu/connected=true`，退出码 `0`。
   - `ros2 launch bot_bringup robot.launch.py enable_lidar:=true enable_mcu:=true`：`/scan=50`、`/mcu/status=68`、`/mcu/connected=true`、`/tf_static=['base_link->laser_link']`，退出码 `0`。
3. **H2 实板异常、急停锁存与防伪造里程计验证**（新增可复用脚本 `08_verification/check_mcu_safety_and_odom_guard.py`，全部 `passed=true`）：
   - **Case A（防伪造里程计）**：并发运行 `mcu_bridge_node(forward_cmd_vel:=true)` 与 `odom_node`，连续下发 `/cmd_vel(0.2, 0.0)` 3s；MCU 28/28 帧进入 `preview`、`max_left_target_rpm=29.383`、`feedback_valid=false`、`enabled=false`、`forged_feedback_seen=false`，同期 `/odom` 收到 **0 帧**、`/tf(odom->base_link)` 收到 **0 帧**。
   - **Case B（急停锁存 + 显式恢复）**：发布 `/mcu/stop` 后 MCU 进入 `stopped` 且目标归零；随后 1.2s 内持续发 `/cmd_vel(0.2, 0.0)`，12/12 帧保持 `state=stopped`、`stopped_latched=true`、`session_active=false`、`target_rpm=0.0`；发布 `/mcu/resume` 后成功重建会话，回到 `state=idle` 且左右目标仍为 `0.0`。
   - **Case C（`SIGKILL` 强杀断联超时保护 + 重启不恢复旧速度）**：预览 `29.383 rpm` 下对 `mcu_bridge_node` 进程树直接发送 `SIGKILL`（绕过 `destroy_node` 的 `stop`），静默 0.9s（> 500ms 固件超时保护）后重启节点（不再发 `/cmd_vel`）；重连成功，首帧即归零（`disabled -> idle`），10/10 帧目标全为 `0.0` 且未恢复 `preview`，全程 `/odom=0`、`/tf=0`。
4. **H1/H4 600 秒（10 分钟）同域双 ROS 2 节点长稳并发验证**（`08_verification/check_dual_device_concurrency.py --duration 600 --preview-cmd --scan-ndjson-out ...`，`passed=true`）：

| 指标 | H1～H4 600s 长稳同域双 ROS 节点实测结果 |
| --- | --- |
| 运行时长 | 观测窗口 **`600.12 s`**（含预热与收尾总计 `616.98 s`） |
| 雷达 ROS 节点（`lidar_node`） | 收到 **`4,205` 帧**（`/scan` NDJSON 同步落盘 `4,205` 行 / `10.26 MiB`）、节点计数 **`221,244` 包**、**`7.0058 Hz`**、最大时间戳间隔 **`147.79 ms`**、有效格 `563 / 571 / 579`、**`crc_errors=0`**、**`dropped=0`**、**实测命中 `overlaps=3` 并全部平滑吸收无丢圈** |
| MCU ROS 节点（`mcu_bridge_node`） | 同域收到 **`5,768` 条 `/mcu/status`**、经 `/cmd_vel` 下发 **`2,913` 条受控预览指令**、**`8,575` 条 ACK 全部接受**（`ack_rejected=0`、`ack_timeouts=0`、`rx_seq_gaps=0`、`reconnects=0`、`dropped_oversize=0`、`dropped_invalid=9` 仅首连 ROM 文本行）、最大 ACK RTT **`71.43 ms`**（末次 `35.43 ms`） |
| 进程树资源占用（穿透 `ros2 run`） | `lidar_node`：`cpu_pct=72.12%`（单核口径，8 核 RK3588 约 9%）、`rss_max=90.66 MiB`；`mcu_bridge_node`：`cpu_pct=44.55%`（单核口径，8 核约 5.6%）、`rss_max=90.44 MiB` |
| 安全底线校验 | `forged_feedback_seen=false`，收尾 `/mcu/stop` 后 `final_state=stopped`、`stopped_latched=true`、`final_enabled=false`、`final_feedback_valid=false`、`final_fault_code=software_stop`、左右目标 `0.0 / 0.0` |
| 内核与串口收尾 | 测试前后 `dmesg` 行数均为 `1,220` 行（**新增 0 行**，无任何 USB 断连/复位/过流/重枚举日志）；临时容器与 `/tmp/rk_h4_long` 均已清理；`fuser` 确认 `/dev/ttyUSB0` 与 `/dev/ttyACM0` 均已释放（`BOTH_PORTS_FREE`） |

> 边界声明：以上结论证明无电机 `0.1.1-bench` 台架下 H1～H4（雷达边界守卫、MCU 独立 ROS 桥、急停锁存、防伪造里程计、持久设备别名、Launch 与 600s 长稳并发）已全部实机闭环；由于电机与电池尚未到货，真实编码器轮速、动态 `odom -> base_link` 积分、移动 SLAM 与物理急停制动仍归属 H5 待实物到货后验收。
