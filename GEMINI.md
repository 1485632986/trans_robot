# RK3588 开发接手

先读 [07 单机调试与测试步骤](00_docs/07_motor57_rk3588_handoff.md) 和 [实测报告](08_verification/08_motor57_bench_report.md)。底盘开发见 [08 整车集成与离线回归](00_docs/08_rk3588_integration.md)。进度回写到 [共享任务板](00_docs/05_progress_board.md#motor57-handoff)。

1. 在仓库根目录记录 `git status -sb` 和 `git rev-parse HEAD`，保留本地改动。第一轮按 M0 校验源码与图纸摘要，运行 `python3 08_verification/check_motor57_offline.py`，枚举设备并报告占用与阻塞项。
2. **先区分板上程序。** 2026-12-31 最后一次有记录的是 J57 单轴点动。早期 RK3588 用的是 `0.1.1-bench` 无电机串口固件。同一 CH343 设备名不能证明当前固件。现场未确认前不打开串口，不启动 MCU 桥，不自动刷写或点动。
3. M0 后可独立进行无设备容器回归和软件开发。现场人员负责核线、断电、急停、确认测试范围和观察实物。无现场条件时继续做参数换算、模拟输入和故障回归。不得用发出的脉冲或目标转速生成里程计。
4. 分别报告离线、实板、裸轴、装车的结论。注明日期、提交、环境、实测值、证据路径、失败项和下一步。不要提交密钥、整片 Flash、固件镜像或原始录包。

[R3 台架接线图](01_hardware/electrical/r3_motor_bench.md) · [R02 机架与装车图](01_hardware/mechanical/frame_r02/README.md) · [J57 源码](03_firmware/motor57_jog/README.md) · [无电机台架技能](.agents/skills/rk3588-hardware-bench/SKILL.md)
