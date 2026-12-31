# RK3588 / Gemini 交接：57 电机单台点动 → 底盘联调

更新：2026-12-31。**换主机后先重新做 M0 枚举与占用检查。** 此前 Windows 与 RK3588 已完成 J57 单台裸轴双向低速点动，RK3588 M0～M2 见[既有报告](../08_verification/09_rk3588_motor57_m0_report.md)。最新记录为同一 ESP32-S3 在 Windows 烧录 S57 `1.0-speed`，通过[编译、独立 verify 与四项空板自检](../08_verification/10_motor57_speed_flash_report.md)，收尾 `IDLE/NONE/HZ=0/TGT=0`、COM5 已释放。S57 接回 RK3588、动态急停、带载提速、第二台、双轮与真实轮速均待验；恢复接线前保持 OUTPUT 关、S1 锁住并确认无残压。

> 给 Gemini 的首轮任务：先读本页、[最新 S57 空板报告](../08_verification/10_motor57_speed_flash_report.md)、[S57 说明](../03_firmware/motor57_speed/README.md)和 [Web 调试台](../07_deploy/motor_bench_web/README.md)。只完成 M0 的离线检查与设备枚举，报告版本、端口、占用和阻塞项。先不打开串口、不刷板、不启动 ROS、不下发动作。现场确认断电后再单独做 S57 空闲握手，然后按 M3 验证失联与急停。后续一次只做一个获准动作，记录程序应答和操作者观察，更新[共享进度板](05_progress_board.md#motor57-handoff)。

M0 完成后，未接设备时可继续做 [M5、M6 离线开发与参数回归](08_rk3588_integration.md)。传动布置、设备位置与板料采购见 [R02 机架评审](../01_hardware/mechanical/frame_r02/README.md)。

## 1. 先区分三套固件

| 固件 | 已有证据 | 接手规则 |
| --- | --- | --- |
| **S57 `1.0-speed`**，最新烧录记录 | [源码与协议](../03_firmware/motor57_speed/README.md)；[Windows 空板 4/4](../08_verification/10_motor57_speed_flash_report.md)；`READY?` 返回 `S57 1.0-speed STATE=IDLE FAULT=NONE HZ=0 TGT=0 MAX=12000`；可实际输出变频脉冲 | 使用 Web 调试台或 S57 行协议重新握手。接回 RK3588 和电机动态安全仍待验，不能用 `jog.py` 的 J57 点动命令控制。 |
| **J57 `1.0-jog`**，此前裸轴实测 | [源码与交互客户端](../03_firmware/motor57_jog/)；握手 `J57 xxxxxxxx IDLE`；[RK3588 M0～M2 通过](../08_verification/09_rk3588_motor57_m0_report.md) | 仅识别为 J57 时使用 `jog.py`。握手不证明固件镜像的哈希或接线正确。 |
| [mcu_base](../03_firmware/mcu_base/README.md) `0.1.1-bench` | [旧 RK3588 双设备报告](../08_verification/06_rk3588_usb_hub_concurrency_report.md)，只计算目标 | H1～H4 中涉及 MCU 的 launch、并发、超时与 ROS 安全用例不能在 J57/S57 上复用。旧结果不能证明实体电机能停。 |

同一块 CH343 可以搭载不同固件。**无法识别时保持断电，先查板卡和最近一次烧录记录**；不要切换固件试错。ESP32 的 USB 数据线从 Windows 移到 RK3588，电机自身的 USB 留空。RK3588 使用独立的原配 12 V 电源，不能直接接入电机的 24 V 电源。

## 2. R3 接线与图纸

[电气网络与独立测点](../01_hardware/electrical/r3_motor_bench.md) · [五页打印版 PDF](datasheets/57电机/R3/pdf/ISS1-57-bench-wiring-R3.pdf) · [S1 实物与接法](datasheets/57电机/R3/pdf/ISS1-57-R3-S1.png) · [10 针实装](datasheets/57电机/R3/ISS1-57-R3-motor-review.png) · [断电测点](datasheets/57电机/R3/ISS1-57-R3-offline-check.png) · [拨码](datasheets/57电机/R3/iss1-57-7200.jpg)

PDF 第 1、2、5 页是单机装配；**第 3 页光耦单测、第 4 页 5 V 线束单测是两套独立拆线电路**，不能叠加到 24 V 总图。第 4 页没有接电机或降压板，结束后拆掉测试线再恢复总图。旧通用 12 针 PDF 不适用于这台 10 针电机。

![R3 单台台架接线总图](datasheets/57电机/R3/pdf/ISS1-57-R3-overview.png)

| 起点 | 终点及核对依据 |
| --- | --- |
| SPPS-C3010 正极 | 分两路：一支直达降压板 U1（015815）IN+；另一支接蘑菇头 S1 的 11。**只有 12 接电机 10 号 V+**（红），不得另接正极旁路。 |
| SPPS-C3010 负极 | 分至 U1 IN− 和电机 9 号 V−（蓝）。S1 的 23、24 不接。 |
| U1 OUT+（实测约 5 V） | 通过可靠绝缘的分线点 J1 分至 HD-6N137-8N 输出侧电源 +、电机 1 号 PU+ 和 3 号 DR+。不在 OUT+ 下硬压三根线。 |
| U1 OUT− | 接光耦输出侧电源 −。不要跨接到输入侧 GND，也不要把 5 V 送进 ESP32 的 GPIO。 |
| ESP32-S3 USB 供电，GPIO4 / GPIO5 | 分别接光耦**输入侧** 1+ / 2+，板上 GND 接输入 1−、2−。 |
| 光耦**输出侧** 1− / 2− | 分别接电机 2 号 PU− / 4 号 DR−。与输入侧同号端子不是同一节点。 |
| 电机 5、6、7、8 | EN+、EN−、AM+、AM− 各自悬空绝缘。无使能控制、报警回读或测速回路。 |

S1 的 11/12 弹起导通、按下锁住断开。操作者转述厂家确认该触点可通断**本台** 24 V 直流驱动器及上电浪涌；仅凭 `Ith 10A` 不能推广到双机或电池负载。本台架没有独立支路保险、复位防重启联锁或急停反馈，不能作为[整车供电设计](../01_hardware/electrical/c0_electrical_prefreeze.md)的验收依据。

## 3. 在 RK3588 上逐步复现

### M0 · 不打开串口

在 RK3588 的本仓库根目录核对分支与本地修改。未同步时先保留改动，只在工作区干净且目标为 main 时执行 `git pull --ff-only origin main`。从根目录依次执行下列命令。前五条可无板运行，需要 Python 3、C11 编译器和 `sha256sum`；枚举与后续握手另需 `pyserial==3.5`。

```sh
git status --short --branch
git rev-parse HEAD
(cd 03_firmware/motor57_jog && sha256sum -c SHA256SUMS.txt)
python3 08_verification/check_motor57_offline.py
(cd 00_docs/datasheets/57电机/R3 && sha256sum -c SHA256SUMS.txt)
python3 -m serial.tools.list_ports -v
ls -l /dev/inspection_mcu /dev/inspection_lidar
udevadm info -q property -n /dev/inspection_mcu
fuser -v /dev/inspection_mcu
dmesg | tail -n 30
```

- [离线脚本](../08_verification/check_motor57_offline.py)应通过 J57、motion_core、chassis_runtime 三组 C 断言及 Python 驱动测试。摘要不符、测试失败时先记录版本差异并排查，不进入实机步骤。
- 对照 [udev 规则](../07_deploy/udev/99-inspection-robot.rules)：MCU 必须唯一匹配 `1a86:55d3`、`5D68165643`，实际路径可能随插拔变动。`1a86:7523` 是雷达，单机测试无需雷达在场。客户端用 pyserial 枚举，不接受强制指定端口。
- 核实当前用户有串口读写权限、设备没有占用者。`fuser` 无输出要区分空闲、设备不存在和权限不足。若 ROS、串口助手或其他服务在用，先报告进程和归属，不抢占或终止无关业务。内核日志不可读时记录限制。无板可先做离线开发，但保留实机项为待验。

### M1 · 只做空闲握手，按固件选择客户端

1. 现场确认 OUTPUT 关闭、S1 锁住，电源和 10/9 号间均接近 0 V。改线、插拔或测通断前还要断开市电及 USB，用直流电压档确认无残压，才可换蜂鸣档。按[实测表](../08_verification/08_motor57_bench_report.md)核线，移走表笔，保持锁住。
2. **当前 S57 路径**：只接回 ESP32 板上 COM 的 USB 数据线，现场同意后按 [Web 调试台说明](../07_deploy/motor_bench_web/README.md)访问 `http://192.168.3.177:8090`，选真实串口、完成安全确认后连接并握手。确认识别 `S57 1.0-speed` 且 `STATE=IDLE FAULT=NONE HZ=0 TGT=0 MAX=12000`。本项只验证握手；结束时断开连接，记录实际设备并复查 `fuser`。Windows COM5 的空闲结论不能代替 RK3588 检查。
3. **此前 J57 路径**：仅在已确认板上为 J57 时，从仓库根目录运行 `python3 03_firmware/motor57_jog/jog.py jog`，确认断电才输入 `OFF`。看到“已连接”和动作菜单说明客户端已收到 J57 空闲回复。只做握手时输入 `q`、`OFF` 退出，不输入动作或 GO。记录实际端口，复查 `fuser`。不要为复测历史用例自动切回 J57。
4. 若接线变更、读数异常，先完全断电。需要单独重测光耦时只按 R3 第 3 页拆开电机后用 J57 `test` 模式；当前 S57 不支持该模式，不得直接复用 `pu/dr` 指令。

### M2 · J57 单机复测流程（RK3588 已通过）

以下 `a40/b40/a400/b400` 流程适用于 J57 原版。当前 S57 在 RK3588 完成上节空闲握手后，按 M3 单独安排失联与动态急停验证；J57 的通过结果不替代 S57 验收。

1. 确认只有一台电机，机身固定、裸轴有可见标记、手和线离开轴、急停触手可及。核对[电源预设](datasheets/57电机/R3/ISS1-57-R3-check-PS1.png)为 **24.00 V、限流 2.00 A、OFF**。按 M1 进入点动菜单保持空闲。S1 锁住时短开 OUTPUT，光耦亮、电机灯灭且轴不动；关回 OFF。
2. 确认无残压、无命令执行后才复位 S1。短时开启 OUTPUT 观察 2～3 秒，[电机绿灯](datasheets/57电机/R3/ISS1-57-R3-lamp.png)稳定、轴不持续动、无异响，再关回 OFF。静态检查不合格则停止。
3. **每次单独确认**：操作员开 OUTPUT，绿灯稳定且轴静止，明确回复“已就位，执行一次 ××”后才输入对应小写命令及 `GO`。同一会话依次 `a40 → b40 → a400 → b400`，不得批量输入。每次动作结束关 OUTPUT，记录应答、轴向、灯态、电流；下次重新确认。短动作理论 2°，不易看清；400 脉冲理论 20°，从轴端看 A 顺、B 逆。
4. 正常结束：关 OUTPUT、按下 S1 锁住，灯灭后 `q`、`OFF` 释放串口。记录 `fuser`、测试期间新增的 USB 日志和最终断电状态。没有现场确认就停在当前步骤。

**异常处理**：出现报警、抖动、异响、掉压、持续限流、运动不符、`STOPPED` 或应答超时，先拍下 S1、关 OUTPUT 并保持锁住，停止客户端（必要时 Ctrl+C），确认轴停、断开 USB、确认电源和电机端无残压。S1 只切动力，光耦和 MCU 可能仍在工作，固件可能继续发完余下脉冲。禁止带电复位、补发或自动恢复。原因查清后从断电核线开始。

## 4. 剩余开发与验收顺序

离线代码和测试可并行准备。涉及运动、改线、刷板的实机项按顺序单独安排；缺前置条件就记录阻塞，不能沿用别台设备的结果。

| 阶段 | 任务与通过条件 |
| --- | --- |
| M3 急停与失联 | 先在电机脱开的独立台架验证主机断开、串口异常、重连不补发。评审断电、联锁及防重启方案后，在固定单机低速下由现场人员安排单独的动态急停试验。记录断电到停轴的时间、转角、输入脉冲及复位行为；未验证前不升速、不带载。停脉冲不等于撤销力矩。 |
| M4 第二台与标定 | 逐台断电更换，独立记录铭牌、SW1～6、接线、静态电流、A/B 方向与 M1～M3 结果。分别测实际角度和回差，不默认两台拨码相同。[S57](../03_firmware/motor57_speed/README.md) 已提供限频、加减速、换向过零、看门狗与 STOP 锁存，Windows 空板验证已通过；实际波形、分档速度和带载仍待验，且当前协议无定步数运动命令。原版 J57 100 Hz 一圈需 72 秒，超过 6 秒硬限时，保留原版 9 文件不变。 |
| M5 双通道与故障输入 | 先冻结 [C0](../01_hardware/electrical/c0_electrical_prefreeze.md) 的保护、供电与 [GPIO 表](../01_hardware/electrical/pinout_map.csv)，验证 EN 极性、独立急停反馈、AM 隔离与安全启动。GPIO4/5 只验过单机，未分配实车左右。实现 [stepper_hal.h](../03_firmware/mcu_base/main/stepper_hal.h) 对应的硬件驱动，接入 [chassis_runtime.c](../03_firmware/mcu_base/main/chassis_runtime.c) 和 [app_main.c](../03_firmware/mcu_base/main/app_main.c)，保留 stub 与无电机回归。先悬空验证两轮方向、单路故障双路停、失联锁停、显式恢复零速。 |
| M6 真实里程与移动测试 | 10 针端子没有编码器 A/B 输出；先验证实际测速来源、单位、符号、时间戳与失效判定。无有效实测轮速就保持 `feedback_valid=false`，不得以发脉冲数或目标 RPM 产生 `/odom` 或动态 `odom → base_link`。再回归 ROS 桥与安全测试、校准轮径轮距、按 [L1～L4](05_progress_board.md#lidar-handoff) 推进移动 SLAM、导航。 |

## 5. 回填格式

在 `08_verification/` 新增带日期的 RK 实测记录，链接到[共享进度板](05_progress_board.md#motor57-handoff)。保留 Windows 原始记录。每个动作独立一行；无人观察、未测或无法访问的值写“未确认”，不要用计算值代填。

```text
日期/操作者/主机/Git SHA/固件与握手/USB ID/实际设备/占用情况：
电机编号/拨码照片/R3 变更/供电与限流/S1 状态/轴端观察方向：
阶段 | 命令 | MCU 应答 | 现场方向与停止情况 | 电压/电流/灯态 | 证据 | 结论
异常与处置/内核 USB 增量/串口是否释放/OUTPUT、S1、灯态/下一项与阻塞：
```
