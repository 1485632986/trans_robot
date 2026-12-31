# ESP32-S3 巡检底盘无电机台架固件

> 2026-12-31：这块板上次实测使用的是独立 [J57 点动程序](../motor57_jog/README.md)，能输出真实脉冲。先看 [RK3588 交接](../../00_docs/07_motor57_rk3588_handoff.md)，确认已切回无电机配置后才按本页操作。

本工程发布的 `0.1.1-bench` 已在 ESP32-S3 v0.2、16 MiB Flash、8 MiB 内嵌 PSRAM、CH343 开发板上运行。开发板厂家及修订未由芯片信息确认。ESP-IDF v5.5.7，DIO 40 MHz，未启用外部 RAM 分配。上电仅运行 UART0 和无电机测试逻辑，未实现电机 GPIO、驱动使能、编码器输入、急停接线及真实制动。

## 直接查看已烧录的开发板

1. 一根可传数据的 USB 线接板上 `COM`，另一端接电脑。排针悬空，断开电机及外设。原有 RGB Demo 已更换，不再轮流亮灯属于预期。
2. 在仓库根目录或交付包根目录用独立 Python 运行下方命令。依赖为 Python 3.10+、pyserial 3.5。Windows 在本次测试中分配 COM5，重新插拔后用硬件 ID 和端口增减核对，避免误开雷达 CH340。

```powershell
python -m pip install pyserial==3.5  # 首次使用且尚未安装时执行
python -m serial.tools.list_ports -v
python 08_verification/check_mcu_bench.py --port COM5
```

默认只接收状态，不发送指令。预期 `mode=bench`、`enabled=false`、`feedback_valid=false`，空闲时目标转速均为零。串口监视器需先关闭。新固件自动上报，串口为 115200 8N1。

## 复测

```powershell
python 08_verification/check_mcu_bench.py --port COM5 --test --seconds 120
python 08_verification/check_mcu_bench.py --port COM5 --test --seconds 3 --timeout-rounds 20
```

第一条做 120 秒持续收发，第二条做短回归并追加 20 轮独立会话，检查重复心跳不续期。脚本先被动核对指定版本的台架标识，再通过 RTS 复位、发送合法及异常测试帧。仅用于这版无电机固件。完成时恢复禁能并关闭串口。变更固件版本需同步更新脚本的版本校验。协议与状态说明见 [串口协议](../../02_interfaces/mcu_serial_protocol.md)，板端记录见 [台架报告](../../08_verification/05_mcu_bench_report.md)。

## 重新编译

本机 PowerShell 7 从仓库或交付包根目录运行。脚本默认使用本次安装的独立环境，仅影响本次调用，不下载依赖，不写入设备。构建目录属于对应源码目录，切换工作树时应新建构建目录。

```powershell
& ./03_firmware/mcu_base/build_windows.ps1
```

也可先加载 ESP-IDF v5.5.7 环境再从仓库根目录运行：

```sh
# 在已加载 ESP-IDF 环境的仓库根目录
make build-fw
```

## 手动重新部署已验证的固件

仅用于确认过的同一块板。先备份并复读比对原 Flash，确认目标端口，关闭其他串口工具。已有固件运行正常时无需重刷。进入交付包的 `images` 目录，按清单逐项核对文件 SHA-256 后执行以下命令。本机独立 esptool 5.7 使用连字符参数名。此操作覆盖引导程序、分区表和应用所在扇区。

```powershell
esptool --chip esp32s3 --port COM5 --baud 460800 write-flash 0x0 bootloader.bin 0x8000 partition-table.bin 0x10000 inspection_robot_mcu.bin
if ($LASTEXITCODE -ne 0) { throw 'Flash failed' }
esptool --chip esp32s3 --port COM5 --baud 460800 verify-flash 0x0 bootloader.bin 0x8000 partition-table.bin 0x10000 inspection_robot_mcu.bin
```

验证后从包根目录运行状态检查。原程序回退使用独立备份中的 RESTORE.md，原始数据不随交付包分发。后续 RK3588 直连时先识别 CH343 的稳定设备路径，确认串口无占用，再使用同一测试脚本。暂不发布真实轮速或里程计。

## M5 双轮实车模式（`chassis_active` 编译开关）

默认构建保持 `CONFIG_CHASSIS_ACTIVE_CONTROL=n`（即 `0.1.1-bench` 安全禁能模式，绝不驱动 GPIO）。当完成 M4 第二台电机核对与双路光耦接线后，可在 ESP-IDF 5.5.x 中启用双轮硬件脉冲驱动（左轮 `GPIO4/5`、右轮 `GPIO7/15`，R02 7200×3=21,600 脉冲/轮圈，双路独立 1 MHz GPTimer）：

```sh
cd 03_firmware/mcu_base
idf.py -DIDF_TARGET=esp32s3 menuconfig   # 开启 Inspection Robot Chassis Control -> CONFIG_CHASSIS_ACTIVE_CONTROL
idf.py -DIDF_TARGET=esp32s3 build
```

实车模式状态帧上报 `mode="chassis_active"`，在 M6 接入实测轮速（如 3.3V 光电/霍尔传感器）前强制保持 `feedback_valid=false`，严禁伪造里程计。ROS 2 侧需显式传入 `require_bench_mode:=false forward_cmd_vel:=true` 才允许对接实车模式。
