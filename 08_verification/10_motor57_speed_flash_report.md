# S57 Windows 编译、烧录与空板串口自检报告

记录：2026-12-31 16:38（Asia/Shanghai），Windows 台式机，Codex。

## 1. 结果与范围

已从 `cef888e` 执行 `git pull --ff-only origin main`，快进到 `bdbd851ee814eb9181547a46185914a5c5452d52`。该提交的 `motor57_speed` 源码无需修复，通过主机 C11 测试和 ESP-IDF 构建后，已烧录至指定 ESP32-S3，并通过独立 Flash 校验及四项空板自检。

收尾为 `S57 1.0-speed STATE=IDLE FAULT=NONE HZ=0 TGT=0 MAX=12000`，COM5 已关闭释放。原有未跟踪目录 `01_hardware/mechanical/frame_r01/` 保留；[J57 原版摘要](../03_firmware/motor57_jog/SHA256SUMS.txt)保护的 9 个文件在操作前后均校验通过。

本轮依据用户提供的现场条件操作：24V 电源 OUTPUT 关闭、S1 锁住、光耦及所有排针拔除，仅连接电脑至 ESP32-S3 板上 COM 的 USB 数据线。软件不能独立确认这些物理状态。

本轮没有执行 RK3588 重新接线、Web 真实串口连接、电机运动、硬件 S1 停轴、波形测量或带载提速。[RK3588 J57 M0～M2 记录](09_rk3588_motor57_m0_report.md)是此前独立完成的验证，不能代替 S57 装回后的验收。

## 2. 主机测试与目标构建

| 项目 | 实测环境与结果 |
| --- | --- |
| 源码 | `03_firmware/motor57_speed/firmware`，基于 `bdbd851` |
| 已阅读 | `README.md`、`main/speed_core.[ch]`、`main/main.c`、`test_speed_core.c` |
| 主机 C11 | MSVC 19.44，`/TC /std:c11 /utf-8 /W4 /WX /UNDEBUG`；编译并运行 `test_speed_core.c` 与 `main/speed_core.c`，输出 `test_speed_core: ALL PASSED` |
| ESP-IDF | 本机 `D:\esp\trans-s3\esp-idf-v5.5.7`；实际版本输出 `ESP-IDF v5.5.7-dirty`，沿用已有 SDK，未修改 SDK |
| 构建工具 | Python 3.12.14、Xtensa GCC 14.4.0、esptool 4.14.0 |
| 目标命令 | 在 firmware 目录执行 `idf.py -DIDF_TARGET=esp32s3 build`，退出码 0 |
| 应用镜像 | `build/motor57_speed.bin`，228,560 字节（`0x37cd0`），小于 1 MiB 应用分区 |
| 源码修复 | 无；本轮后续提交仅归档验证结果并更新交接说明 |

本次实际烧录镜像 SHA-256：

```text
4d1eff5bcfde490ee2da76e4b1c654a1e4412b0a452788edea2d49755c9b7e75
```

该摘要标识本次构建产物，不能据此声称另一台主机或另一个 SDK 工作区能生成逐字节相同的镜像。

## 3. 设备身份、备份与写入校验

每次设备操作前重新枚举，仅接受唯一匹配的 CH343：VID:PID `1A86:55D3`、序列号 `5D68165643`，本机对应 COM5。esptool 实测芯片为 ESP32-S3 QFN56 revision v0.2，内置 8 MB PSRAM，MAC `dc:0a:69:d6:7b:18`。

烧录前两次独立回读地址 `0`、长度 `0x110000`（1,114,112 字节），逐字节一致。备份 SHA-256：

```text
501be5c13dd8fa19451cf35b68adb56ef47c0be00061a294c625dca40562d8dc
```

回读中原引导程序前 18,736 字节摘要为 `12e4172ed569e4d47322a814a1bbd45ae7f58ac5d2cca63a35bc75ac4f8566e8`，与 J57 原版记录一致。分区表摘要为 `7f00b6c042a89b15b0cac534f82ed988caf29278ff5700b0c511eb1b5bb7c820`，与本次构建分区表逐字节一致；factory 应用位于 `0x10000`，容量 `0x100000`。

仅写入 `0x10000` 应用镜像，保留原引导程序、分区表及其他分区。以下为本次执行的命令记录；再次操作仍需重新确认现场和设备身份：

```text
python -m esptool --chip esp32s3 --port COM5 --baud 460800 --after hard_reset write_flash --flash_mode keep --flash_freq keep --flash_size keep 0x10000 flashed_motor57_speed.bin
python -m esptool --chip esp32s3 --port COM5 --baud 460800 --after hard_reset verify_flash 0x10000 flashed_motor57_speed.bin
```

写入校验原始结果为 `Hash of data verified.`；独立 verify 原始结果为 `-- verify OK (digest matched)`。之后另回读前 `0x10000` 字节，与烧录前备份逐字节一致。

## 4. 四项空板串口自检

参数：115200 8N1，DTR=False、RTS=False，无硬件流控。所有 TX 和 RX 原始行均以 `\n` 结束。

| 用例 | 条件与结果 |
| --- | --- |
| a 身份与空闲 | `READY?` 返回 S57 `1.0-speed`、IDLE/NONE、HZ=0、TGT=0、MAX=12000，PASS |
| b 通信看门狗 | `SET 500 4000 12000` 返回 OK；随后静默等待 0.75 秒，不发送心跳，再查询为 LATCHED/WDG、HZ=0、TGT=0，PASS |
| c 清除故障 | `CLEAR` 返回 CLEARED，再查询为 IDLE/NONE、HZ=0、TGT=0，PASS |
| d STOP 与复原 | `STOP` 返回 STOPPED，再查询为 LATCHED/STOP、HZ=0；`CLEAR` 后查询恢复 IDLE/NONE、HZ=0、TGT=0，PASS |

原始收发记录如下，时间为串口自检进程内的相对秒数：

```text
1.266000s TX: READY?
1.281000s RX: S57 1.0-speed STATE=IDLE FAULT=NONE HZ=0 TGT=0 MAX=12000
1.281000s TX: SET 500 4000 12000
1.297000s RX: OK STATE=DIR_WAIT FAULT=NONE HZ=0 TGT=500 MAX=12000
2.063000s TX: READY?
2.078000s RX: S57 1.0-speed STATE=LATCHED FAULT=WDG HZ=0 TGT=0 MAX=12000
2.078000s TX: CLEAR
2.094000s RX: CLEARED
2.094000s TX: READY?
2.110000s RX: S57 1.0-speed STATE=IDLE FAULT=NONE HZ=0 TGT=0 MAX=12000
2.110000s TX: STOP
2.125000s RX: STOPPED
2.141000s TX: READY?
2.156000s RX: S57 1.0-speed STATE=LATCHED FAULT=STOP HZ=0 TGT=0 MAX=12000
2.156000s TX: CLEAR
2.172000s RX: CLEARED
2.172000s TX: READY?
2.188000s RX: S57 1.0-speed STATE=IDLE FAULT=NONE HZ=0 TGT=0 MAX=12000
PORT_CLOSED: True
SELF-CHECK: 4/4 PASSED; final state IDLE/NONE/HZ=0
```

SET 应答至下一次 READY? 发送约 0.766 秒，验证的是超时后查询状态。未用示波器测量 500 ms 边界、实际 GPIO 波形、物理停轴时间或转角，不能将协议通过写成动态急停或带载验收通过。

## 5. 本机证据与后续顺序

原始文件留在 Git 仓库外的 `D:\trans_robot_local_backup\motor57_speed_20261231\`：

- `preflash_read1_0x110000.bin`、`preflash_read2_0x110000.bin`：两份烧录前备份。
- `flashed_motor57_speed.bin`：实际烧录镜像快照；`postflash_prefix_0x10000.bin`：写后前缀回读。
- `host_c11_test.log`、`idf_build_initial.log`：主机测试与目标构建日志。
- `backup_manifest.json`、`backup_read1.log`、`backup_read2.log`：双读结果。
- `flash_summary.json`、`flash_write.log`、`flash_verify.log`、`prefix_readback.log`：写入与校验证据。
- `serial_transcript.jsonl`、`serial_selfcheck.json`、`serial_selfcheck.log`：原始字节、时间戳和串口释放结果。
- `jog_original_hashes.json`、`final_checks.json`：原版 9 文件摘要和收尾检查。
- `backup_flash.py`、`flash_app.py`、`serial_selfcheck.py`：本次使用的本机操作脚本。

这些镜像、Flash 备份和本机操作输出不提交到 Git，原有 `backups/` 和原版 `.bin` 备份不删除。

后续按以下依赖顺序推进，并回写[共享进度板](../00_docs/05_progress_board.md#motor57-handoff)：

1. 现场保持 OUTPUT 关闭、S1 锁住，确认无残压后按 [R3 接线](../00_docs/07_motor57_rk3588_handoff.md#2-r3-接线与图纸)恢复外设并将 ESP32-S3 USB 接回 RK3588。
2. 在 RK3588 核对设备唯一身份、串口占用与 USB 日志，再通过 [Web 调试台](../07_deploy/motor_bench_web/README.md)完成真实串口握手。应识别 S57，保持 IDLE/NONE/HZ=0/TGT=0；换主机后重新确认，不能沿用 Windows 的 COM5 或空闲结论。
3. 按 M3 单独安排失联、重连不恢复旧速度、低速 STOP 和硬件 S1 动态试验；先记录程序应答与现场停轴行为，再决定带 3:1 同步带轮的逐档提速。
4. 第二台、双轮、真实轮速和移动 SLAM/导航继续待验；没有有效实测轮速时保持 `feedback_valid=false`，不以目标频率或脉冲数生成里程计。
