# RK3588 开发接手

先读 [07 单机调试与测试步骤](00_docs/07_motor57_rk3588_handoff.md) 和 [最新 S57 烧录与空板自检报告](08_verification/10_motor57_speed_flash_report.md)。此前 J57 裸轴验证分别见 [Windows 记录](08_verification/08_motor57_bench_report.md)与 [RK3588 M0～M2 记录](08_verification/09_rk3588_motor57_m0_report.md)。底盘开发见 [08 整车集成与离线回归](00_docs/08_rk3588_integration.md)。进度回写到 [共享任务板](00_docs/05_progress_board.md#motor57-handoff)。

1. 在仓库根目录记录 `git status -sb` 和 `git rev-parse HEAD`，保留本地改动。第一轮按 M0 校验源码与图纸摘要，运行 `python3 08_verification/check_motor57_offline.py`，枚举设备并报告占用与阻塞项。
2. **先区分板上程序。** 2026-12-31 最近一次记录为 Windows 已烧录 S57 `1.0-speed` 并通过四项空板自检，收尾 IDLE/NONE/HZ=0/TGT=0、COM5 已释放；S57 接回 RK3588 尚未验证。此前 J57 已完成 RK3588 M0～M2，早期 `0.1.1-bench` 为无电机固件。同一 CH343 设备名不能证明当前固件。现场未确认前不打开串口，不启动 MCU 桥，不自动刷写或点动。S57 接回后使用 Web 调试台重新握手，按 M3 验证失联与急停后再逐档提速。
3. M0 后可独立进行无设备容器回归和软件开发。现场人员负责核线、断电、急停、确认测试范围和观察实物。无现场条件时继续做参数换算、模拟输入和故障回归。不得用发出的脉冲或目标转速生成里程计。
4. 分别报告离线、实板、裸轴、装车的结论。注明日期、提交、环境、实测值、证据路径、失败项和下一步。不要提交密钥、整片 Flash、固件镜像或原始录包。

[R3 台架接线图](01_hardware/electrical/r3_motor_bench.md) · [R02 机架与装车图](01_hardware/mechanical/frame_r02/README.md) · [S57 源码](03_firmware/motor57_speed/README.md) · [Web 调试台](07_deploy/motor_bench_web/README.md) · [J57 源码](03_firmware/motor57_jog/README.md) · [台架技能与固件边界](.agents/skills/rk3588-hardware-bench/SKILL.md)
