# S57 单轴可调速脉冲固件（`motor57_speed`）

这是独立于原版 [motor57_jog](../motor57_jog/README.md)（固定 100 Hz）与 [mcu_base](../mcu_base/README.md)（`0.1.1-bench`）的单轴 57 电机可调速脉冲工程，面向 RK3588 Web 台架调试界面（[07_deploy/motor_bench_web](../../07_deploy/motor_bench_web/README.md)）和带 3:1 同步带轮的提速联调。

- **硬件接线**：完全沿用 R3 单台台架接线（UART0 `115200 8N1`，`GPIO4 = PU`，`GPIO5 = DR`）。
- **不破坏现有验收**：未改动 `03_firmware/motor57_jog/` 受 `SHA256SUMS.txt` 保护的原版文件，也未修改 `0.1.1-bench`。
- **2026-12-31 实测**：[Windows 编译、烧录与空板自检报告](../../08_verification/10_motor57_speed_flash_report.md)：主机 C11、ESP-IDF 5.5.7 构建、Flash 双读备份、应用写入与独立 verify、四项协议自检全部通过，收尾 `IDLE/NONE/HZ=0/TGT=0`、COM5 已释放。接回 RK3588、GPIO 波形、电机动态急停与带载提速仍待验。

## 1. 为什么需要本固件（7200 脉冲/圈 + 3:1 同步带轮换算）

实测 57 电机拨码为 **7200 脉冲/电机圈**，装上 R02 **20T:60T（3:1）同步带轮**后，轮端一圈需 **21,600 脉冲**（轮端 1 RPM = 360 Hz）：

| 脉冲频率 (Hz) | 电机轴转速 (RPM) | 3:1 轮端转速 (RPM) | 名义线速度 (m/s, R=0.0625m) | 说明 |
| --- | --- | --- | --- | --- |
| `100` | `0.83` | `0.28` | `0.002` | 原版 J57 固定频率（轮端一圈需 3.6 分钟） |
| `500` | `4.17` | `1.39` | `0.009` | 低速带轮起动观察 |
| `1,800` | `15.00` | `5.00` | `0.033` | 低速带载测试 |
| `3,600` | `30.00` | `10.00` | `0.065` | 常规巡检低速 |
| `7,200` | `60.00` | `20.00` | `0.131` | 中速巡检 |
| `12,000` | `100.00` | `33.33` | `0.218` | 固件默认软件上限（硬上限 `20,000 Hz`） |

> 注：**电机电流/功率上限无法通过 PU/DR 脉冲线调节**，由一体化闭环驱动器随负载自动调节并受外部稳压电源面板物理限流值约束。

## 2. 串口行协议（115200 8N1，`\n` 结尾）

| 上位机指令 | MCU 应答 | 行为 |
| --- | --- | --- |
| `READY?` | `S57 1.0-speed STATE=<IDLE\|DIR_WAIT\|RUN\|LATCHED> FAULT=<NONE\|STOP\|WDG> HZ=<cur> TGT=<tgt> MAX=<max>` | 被动身份识别（与 `J57 <hex> IDLE` 严格区分） |
| `SET <signed_hz> [accel_hz_s] [max_hz]` | `OK STATE=...` 或 `ERR STATE=LATCHED ...` | 设定目标频率并刷新 500 ms 看门狗；换向必先减速到 0 并留 10 ms DIR 建立缓冲 |
| `PING` | `OK STATE=...` 或 `ERR ...` | 仅刷新 500 ms 看门狗并回报实时状态 |
| `STOP` 或单字节 `!` | `STOPPED` | 零延迟停脉冲并进入 `LATCHED(STOP)`，需 `CLEAR` 后才允许重新运行 |
| `CLEAR` | `CLEARED` | 清除 `STOP`/`WDG` 锁存故障，保持 `0 Hz` 空闲，绝不自动恢复旧速度 |

## 3. 主机逻辑单测与 ESP-IDF 5.5.x 构建烧录

1. **主机 C11 单元测试（无需板卡与 ESP-IDF）**：
   ```sh
   gcc -std=c11 -Wall -Wextra -Werror -UNDEBUG \
     03_firmware/motor57_speed/firmware/test_speed_core.c \
     03_firmware/motor57_speed/firmware/main/speed_core.c -lm -o /tmp/test_speed_core
   /tmp/test_speed_core
   ```
2. **ESP-IDF 5.5.x 目标编译（在装有 ESP-IDF 的主机上）**：
   ```sh
   cd 03_firmware/motor57_speed/firmware
   idf.py -DIDF_TARGET=esp32s3 build
   ```
3. **安全烧录边界**：
   - 刷板前必须**关闭稳压电源 OUTPUT、按下急停 S1、拔除光耦/电机排针**，仅保留 USB 数据线。
   - 烧录命令：`idf.py -p <PORT> flash`（或拷贝 `build/motor57_speed.bin` 后用 `esptool >= 4.x` 写入 `0x10000`）。
   - 刷写后先按 M3 规程在低速空载下验证 `STOP` 急停锁存与 500 ms 断线停机，再逐步升速带载。
