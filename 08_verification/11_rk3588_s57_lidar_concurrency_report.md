# 11 · RK3588 S57 逐档提速、M3 安全保护与 2D 雷达 60 秒真机并发验收报告

- **日期**：2026-12-31
- **操作者**：现场操作者 + Gemini
- **基线提交**：`78370cb25b1d312a7ce01cef20e0a56be8b0921d`（分支 `main`）
- **主机环境**：RK3588（`192.168.3.177`，`aarch64 Ubuntu 22.04.4 LTS`），无源 USB HUB 同时挂接 CH340 2D 雷达与 CH343 ESP32-S3
- **固件与前序依据**：
  - ESP32-S3 固件：`S57 1.0-speed`（[10_motor57_speed_flash_report.md](10_motor57_speed_flash_report.md)，镜像 SHA-256 `4d1eff5bcfde490ee2da76e4b1c654a1e4412b0a452788edea2d49755c9b7e75`）
  - Web 调试台：[07_deploy/motor_bench_web/](../07_deploy/motor_bench_web/README.md)（运行于 RK3588 容器 `motor_bench_web`，端口 `8090`）
  - 前序 M0～M2 记录：[09_rk3588_motor57_m0_report.md](09_rk3588_motor57_m0_report.md)

---

## 1. 分层结论摘要（严格区分验收范围）

| 验收层级 | 状态 | 实测结论 | 尚不能据此判断 |
| --- | --- | --- | --- |
| **Web 调试台加固与模拟冒烟（离线）** | ✅ 通过 | 修复 [server.py](../07_deploy/motor_bench_web/server.py) 高速平滑减速期停发 `PING` 导致误触发 500 ms 看门狗隐患；升级 RK3588 容器为 `--device-cgroup-rule='c 166:* rmw' -v /dev:/dev` 支持 `ttyACM*` 热插拔；本机 `test_web_server.py` 4/4 OK、RK3588 在线 `mock_s57` 7 步冒烟全过 | 实板硬件脉冲与电机动力学表现 |
| **S57 逐档提速与 M3 安全保护（单台 57 电机 + 3:1 同步带轮）** | ✅ 通过 | RK3588 真实串口握手识别 `S57 1.0-speed`；依次实测 **`500 / 1800 / 3600 / 7200 Hz`**（对应 3:1 轮端最高 **20 RPM**），稳压电源 **`24.0 V / ~0.1 A`** 运行平稳；**松手即停、网页红色急停 `STOP`（`LATCHED/STOP`）、`CLEAR` 零速复位、物理蘑菇头急停 `S1`、断开重连被动握手 `IDLE/0 Hz`（不恢复旧速度）**均正常通过 | 第二台电机拨码与方向（M4）、双轮整车满载制动距离与带载电流 |
| **RK3588 无源 USB HUB「2D 雷达 + 真电机」60 秒实机并发** | ✅ 通过 | 60.049 s 并发期间（`09:21:50 ~ 09:22:54`），2D 雷达采集 **420 帧 / `6.9943 Hz` / `21,643` 包 / `CRC=0` / `dropped=0` / `boundary_overlaps=0` / `max_gap_ms=195.61 ms` / 中位有效格 `575/600`**；同期 57 电机执行 **`+7200 Hz ↔ -7200 Hz` 过零换向、急停、重连及 `±3600 Hz` 换向**，全程 `0` 串口报错；内核 `dmesg` 新增 **`0` 行**（`1332 → 1332`） | 电池供电整车带载余量、带相机/导航满载并发、真实轮速反馈与移动 SLAM/Nav2（M5/M6） |
| **装车与真实里程（M5～M6）** | ⏸ 待后续开发与硬件 | 本轮仅单台电机台架与雷达并发；未生成或伪造 `/odom` | `feedback_valid=false` 时严禁以发脉冲或目标频率生成里程计 |

---

## 2. 本轮发现与现场排查记录（真实工程闭环）

1. **高速平滑减速 `PING` 续命修复（`server.py`）**：
   - 从 `7200 Hz` 以 `8000 Hz/s` 平滑减速至 `0 Hz` 约需 `900 ms`，超过固件 `500 ms` 看门狗；原逻辑在下发 `SET 0` 后立即停发 `PING`，会误触发 `WDG` 锁存。
   - 修复后在减速期内持续以 `100 ms` 间隔发送 `PING` 直至 MCU 回报 `STATE=IDLE` 且 `HZ=0`；本次实机 `±7200 Hz → 0 Hz` 与 `±3600 Hz → 0 Hz` 全程平滑减速零误锁存。
2. **首次 S57 运行轴未动根因定位**：
   - 串口日志确认 `SET 500` 已正常加速至 `500 Hz`，现场核线发现刷板重插时一根 GPIO 线脱落；重新插紧后电机立即正常运转。
3. **USB 热插拔节点变更根治（`ttyACM0 → ttyACM1`）**：
   - 重插 GPIO 线时 ESP32-S3 USB 闪断重枚举为 `/dev/ttyACM1`（`/dev/inspection_mcu -> ttyACM1`），旧静态 `--device /dev/ttyACM0` 容器无法感知。
   - 升级 `motor_bench_web` 容器启动参数为 `-v /dev:/dev --device-cgroup-rule='c 166:* rmw'`（仅放行 `cdc_acm` 字符设备，不放行雷达 `188:*`），容器立即可动态识别 `/dev/ttyACM1` 及后续任意 `ttyACM*` 热插拔。

---

## 3. 60 秒「2D 雷达 + 真电机」实机并发实测明细

按 [07 单机交接第 5 节](../00_docs/07_motor57_rk3588_handoff.md) 格式汇总：

```text
日期/操作者/主机/Git SHA/固件与握手/USB ID/实际设备/占用情况：
2026-12-31 / 现场操作者 + Gemini / RK3588 (192.168.3.177, aarch64) / 78370cb /
S57 1.0-speed（握手回包：S57 1.0-speed STATE=IDLE FAULT=NONE HZ=0 TGT=0 MAX=12000） /
MCU: 1a86:55d3 SER=5D68165643 (USB 5-1.3:1.0) -> /dev/inspection_mcu -> /dev/ttyACM1
Lidar: 1a86:7523 (USB 5-1.4.1) -> /dev/inspection_lidar -> /dev/ttyUSB0 /
并发由 motor_bench_web 容器独占 /dev/ttyACM1，独立只读雷达监控容器独占 /dev/ttyUSB0；测试结束 LIDAR_PORT_FREE

电机编号/拨码照片/R3 变更/供电与限流/S1 状态/轴端观察方向：
单台 ISS1-57（7200 脉冲/圈）+ 3:1 同步带轮（20T:60T）/ 24.00 V 限流 2.00 A /
运行电流各档位均约 0.1 A / 无源 USB HUB 同时接 2D 雷达与 ESP32-S3

阶段 | 命令 | MCU / 雷达应答 | 现场表现与保护情况 | 电压/电流 | 证据 | 结论
S57-提速 | 500 / 1800 / 3600 / 7200 Hz | OK STATE=RUN 到达目标频率 | 同步带轮平稳起转、提速与换向（轮端最高 20 RPM） | 24.0 V / ~0.1 A | motor_bench_web 实时日志 + 现场回报 | 通过
M3-急停 | 松手停 / 网页 STOP / CLEAR / 物理 S1 / 断开重连 | STOPPED(LATCHED/STOP)、CLEARED(IDLE)、重连 IDLE/0 Hz | 三重急停均可靠停机，清除与重连均不自启 | 24.0 V / 0.1 A -> 断电 | motor_bench_web 日志 + 现场回报 | 通过
并发-雷达 | 2D 雷达 START + 60.049 s 连续采流 | 420 帧 / 6.9943 Hz / 21,643 包 / CRC=0 / dropped=0 / overlaps=0 / max_gap=195.61 ms / valid=575/600 | 并发期间雷达连续 7 Hz 稳定无干扰 | 24.0 V / ~0.1 A（无源 USB HUB） | task-1318 原始 JSON 指标 | 通过
并发-电机 | +7200 Hz -> -7200 Hz 过零换向 -> STOP -> 重连 -> ±3600 Hz | 全程 0 串口错误，过零缓冲正常，重连 IDLE/0 Hz | 电机高频换向与急停对雷达零干扰 | 24.0 V / ~0.1 A | /api/status 09:21:50~09:23:11 日志 | 通过
并发-内核 | dmesg 并发前后行数对比 + fuser | PRE=1332, POST=1332, DELTA=0；LIDAR_PORT_FREE | 无 USB 断连、重枚举或过流日志；无关容器不受影响 | — | RK3588 dmesg & fuser 输出 | 通过

异常与处置/内核 USB 增量/串口是否释放/下一项与阻塞：
并发期间 0 异常、dmesg 新增 0 行；雷达串口已释放（LIDAR_PORT_FREE）；
下一步：
1) M4 现场更换第二台 57 电机核对铭牌、拨码（是否同为 7200）、接线与正反转标定；
2) M5 离线/实板扩展 03_firmware/mcu_base（motion_core 7200*3=21,600 脉冲/轮圈 + 双通道硬件脉冲 HAL + 故障输入）接入 ROS 2 mcu_bridge_node；
3) M6 确定真实轮速反馈源后再推进实车 L1~L4 移动 SLAM 与 Nav2。
```
