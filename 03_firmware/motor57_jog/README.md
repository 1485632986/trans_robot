# J57 单轴点动程序

这是 [2026-12-31 单台裸轴记录](../../00_docs/datasheets/57电机/R3/ISS1-57-R3-test-20261231.md) 使用的独立工程。来源为电机台架交付包，原样收录固件、主机逻辑测试、交互客户端和受限刷写工具。没有改变 [mcu_base](../mcu_base/README.md) 的构建目标。**两套固件使用同一个应用分区，以最后一次实际烧录为准。**

[RK3588 接手与逐次操作](../../00_docs/07_motor57_rk3588_handoff.md) · [分路调试与整机实测](../../08_verification/08_motor57_bench_report.md)

## 离线复现

在本目录可执行 `sha256sum -c SHA256SUMS.txt` 核对 J57 源码与原始交付包是否一致。

在仓库根目录运行 `python3 08_verification/check_motor57_offline.py`。只需要 Python 3 和宿主 C11 编译器。若已加载 ESP-IDF 5.5.7，另可在 `03_firmware/motor57_jog/firmware` 执行 `idf.py -DIDF_TARGET=esp32s3 build`。构建不需要连接板卡。

| 入口 | 能力和边界 |
| --- | --- |
| [firmware/main/main.c](firmware/main/main.c) | UART0 115200 8N1，IO4 PU、IO5 DR。接收 `READY?` 后回复 `J57 <8位十六进制数> IDLE`，本次前缀约 1.5 秒内有效。没有 ROS JSON 帧 |
| [firmware/main/jog.c](firmware/main/jog.c) | `a40/b40/a400/b400` 有限脉冲，方向前后各留约 50 ms，半周期 5 ms。总时长达到 6 秒、约 150 ms 无心跳、脉冲边沿调度落后超过 3 ms 或收到停止请求会中断。无 EN、AM、急停反馈或测速输入 |
| [firmware/test_jog.c](firmware/test_jog.c) | 纯逻辑测试计数、方向、停机、超时、迟到与不补发。不会验证真实脉宽和惯性 |
| [jog.py](jog.py) | 交互客户端，依赖 pyserial 3.5。仅匹配 CH343 `1a86:55d3`、序列号 `5D68165643`，不写死 COM5。同一时刻只能有一个串口所有者 |
| [flash.py](flash.py) | 原板专用刷写与恢复工具，依赖原始镜像、已知引导程序和分区摘要。离线测试与一般接手均不运行此脚本 |

## 现场复测条件

只在已获准的现场测试中由操作者按 [R3 图和测点](../../01_hardware/electrical/r3_motor_bench.md) 组织。先核实固定、裸轴净空、限流、断电开关、无残压与固件归属。关闭串口桥和监视器。运行或退出客户端时保持电机动力断开。

- `python3 jog.py test` 对应 E03，整个电机插头必须已拔离电机。`pu`、`dr` 是约 5 秒的静态测点，只用于测电平。
- `python3 jog.py jog` 对应 E01 单台空载。同一会话短动作先于长动作，逐个输入并确认。CLI 的 `OFF`、`GO` 和短动作检查依赖操作者，固件不检测急停触点，也不会判断现场是否断电。
- 正常回包为 `RUNNING` 后接 `DONE n`。出现 `STOPPED`、超时、灯态异常、异响或持续转动，现场先切动力并保持锁定，退出客户端后排查。禁止自动补发和自动复位。A/B 方向只适用于上次观察的那一台和当时拨码。
- 结束时记录最后指令与回包、操作者观察、动力状态、串口释放和板上程序。退出客户端不会恢复 bench。

## 恢复边界

仓库不含 Flash 备份或 `.bin`。原交付工具同时依赖以下两份本地应用镜像，重新编译的文件可能与原件不同。没有原件或设备身份不明时保留当前板，继续离线工作。不得为了通过检查而修改摘要、擦除整片或直接写入。

| 原始文件 | 原交付包 SHA-256 |
| --- | --- |
| `bench-011.bin` | `2abfa6765f7c7a1d25ac0a16b0378058bfc3eff88c79ecd2dbee29c809b2b3a7` |
| `motor57_jog.bin` | `2ddef10e0897845ae6881f3db2cbe7e9fd685d4a45ee9260bacc9e1ee4bcd380` |

如另行安排切回 bench，先由现场人员断开动力、外设和排针，只留原板 USB。原工具双读前 `0x110000` 字节并在本机备份，范围含应用分区，未覆盖整片 16 MiB。恢复后重新被动识别 `0.1.1-bench`，再决定是否执行无电机联调。
