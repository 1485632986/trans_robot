---
name: rk3588-hardware-bench
description: >-
  Runbook for RK3588 (192.168.3.177) real-hardware bench development and
  verification: USB HUB dual-device concurrency (CH340 lidar + ESP32-S3 MCU),
  udev persistent aliases, offline ARM64 ROS 2 Jazzy container builds, H1~H4
  launch/safety/anti-forged-odometry checks, and host cleanup guardrails.
  Use when deploying or verifying bot_driver/bot_bringup on RK3588, testing
  lidar+MCU concurrency, validating MCU stop-latch/timeout/odom guards, or
  checking USB HUB stability, or handing off the J57/S57 single-motor bench.
---

# RK3588 双设备台架开发与实机验证指南

用于 `trans_robot` 在 RK3588（`192.168.3.177`）上执行雷达 + ESP32-S3 双设备实机构建、联调与长稳验收。

## 0. 先确认板上应用（2026-12-31）

**本板最近一次记录为 Windows 已烧录 S57 `1.0-speed` 并通过四项空板自检。** 见 [S57 烧录与空板报告](../../../08_verification/10_motor57_speed_flash_report.md)，收尾 IDLE/NONE/HZ=0/TGT=0、COM5 已释放；S57 接回 RK3588、动态急停与带载提速尚未验证。此前 J57 已通过 [RK3588 M0～M2](../../../08_verification/09_rk3588_motor57_m0_report.md)。57 电机调试从 [RK3588 单机交接](../../../00_docs/07_motor57_rk3588_handoff.md) 开始，换主机后重新核对设备和占用，等现场确认动力关闭再做空闲握手。不要凭 CH343 设备名判断固件。

下文涉及 MCU 的 ROS 启动、H1～H4、心跳和恢复规则仅适用于 `0.1.1-bench` 无电机配置。**J57、S57 或未知固件不得运行这些实板用例、启动串口桥或自动刷板**。当前 R3 的 S1 只切动力，MCU 不知道急停已按下。没有实测反馈仍禁止发布里程计。

## 1. 硬件拓扑、设备别名与操作边界

- **USB HUB 历史映射**（已在 RK3588 安装 `07_deploy/udev/99-inspection-robot.rules`）：
  - 雷达：`/dev/inspection_lidar -> /dev/ttyUSB0`（CH340 `1a86:7523`，物理口 `KERNELS=="5-1.4.1"`，230400 8N1）；
  - MCU：`/dev/inspection_mcu -> /dev/ttyACM0`（ESP32-S3，历史 H1～H4 使用 `0.1.1-bench`，CH343 `1a86:55d3`，序列号 `5D68165643`，115200 8N1）。
- **宿主机安全红线**：
  - 严禁触碰宿主机无关业务容器（如 `charming_clarke`、`wukong-single-dwk-v1.3-nginxfix-entry`）；
  - 每次实机测试**前后**必须核对 `ls -l /dev/inspection_lidar /dev/inspection_mcu`、按当前别名解析出的真实路径执行 `fuser -v`，核对测试期间新增的 USB 断连、复位、过流或重枚举日志。设备缺失或权限不足须记录，不能写成端口空闲；
  - 测试容器一律使用 `--rm --network none`，结束后仅清理本次创建的临时文件，保留测试报告；
  - SSH 凭据仅通过私密渠道在临时进程内存中传递，**绝不写入任何仓库文件、脚本、日志或 Git 提交**。

## 2. 离线 ARM64 容器构建与三项标准实机验证

无设备构建先按 [底盘集成与离线回归](../../../00_docs/08_rk3588_integration.md) 在容器内完成。下方流程会打开串口，只用于现场确认已恢复 `0.1.1-bench`、断开电机和控制排针且设备空闲的 H1～H4 复测。J57/S57 单机验证始终走 M0～M6。主机从仓库根目录执行，以下用例在同一个容器内逐项运行，先停止上一项再启动下一项。

```sh
report_dir=$(mktemp -d /tmp/rk-bench.XXXXXXXX) || exit 1
printf 'Report directory: %s\n' "$report_dir"
docker run --pull=never --rm --network none -it \
  --device /dev/inspection_lidar:/dev/inspection_lidar \
  --device /dev/inspection_mcu:/dev/inspection_mcu \
  -v "$PWD:/repo:ro" -v "$report_dir:/work" \
  trans-robot-lidar:slam-20261223 bash
```

进入容器后从只读源码构建。构建或识别失败即停止本轮实板流程。

```sh
source /opt/ros/jazzy/setup.bash
cd /tmp && colcon build --base-paths /repo/04_robot_ws/src \
  --packages-select bot_description bot_driver bot_bringup bot_nav bot_mission &&
  source /tmp/install/setup.bash &&
  python3 /repo/08_verification/check_mcu_bench.py --port /dev/inspection_mcu
```

1. **H3 Launch 实机验收**：
   - `ros2 launch bot_driver dual_bench.launch.py`：验证 `/scan`、`/mcu/status`、`/mcu/connected` 均有输出并优雅退出；
   - `ros2 launch bot_bringup robot.launch.py enable_lidar:=true enable_mcu:=true`：额外验证 `/tf_static` 发布 `base_link -> laser_link`。
2. **H2 实板异常、急停锁存与防伪造里程计验收**：
   - 执行 `python3 /repo/08_verification/check_mcu_safety_and_odom_guard.py --mcu-port /dev/inspection_mcu --report-out /work/h2_safety_report.json`；
   - 必须通过 Case A（`feedback_valid=false` 时 `odom_node` 输出 0 帧 `/odom` 与 0 帧动态 TF）、Case B（`/mcu/stop` 锁存 `stopped_latched=true` 拒收 `/cmd_vel` 直至 `/mcu/resume`）、Case C（`SIGKILL` 进程树触发 MCU 500ms 超时归零且重启不恢复旧速度）。
3. **H1/H4 双节点长稳并发验收**：
   - 执行 `python3 /repo/08_verification/check_dual_device_concurrency.py --lidar-port /dev/inspection_lidar --mcu-port /dev/inspection_mcu --duration 600 --preview-cmd --scan-ndjson-out /work/scan_600s.ndjson --report-out /work/h4_600s_report.json`；
   - 验收底线：`crc_errors=0`、`dropped=0`、`ack_rejected=0`、`ack_timeouts=0`、`forged_feedback_seen=false`、无新增 USB 异常日志。

## 3. 代码与门禁关键注意事项

- **穿透 `ros2 run` 包装进程**：采样 `/proc` CPU/RSS 或执行故障注入 `SIGKILL` 时，必须递归收集根 PID 的全部后代子进程，否则会导致 `cpu_pct=0.0` 或残留子进程独占串口。
- **严禁伪造轮速与里程计**：`feedback_valid != True` 或缺少实测 `left_rpm/right_rpm` 时，不得用 `left_target_rpm/right_target_rpm` 冒充真实轮速，也不得发布 `/odom` 或 `odom -> base_link` 动态 TF。
- **急停锁存语义**：主动 `send_stop()` 必须设置 `stopped_latched=True` 禁止 `poll()` 自动重发 `hello` 握手，仅在收到显式 `/mcu/resume` 时解除锁存并重新握手（目标保持 `0.0`）。
- **静态门禁 `docker-compose` 约束**：`08_verification/check_repository.py` 会检查 `07_deploy/docker-compose.*.yml` 中每个 service 的 `build.dockerfile` 字段，新增 profile/service 时务必包含有效 `build:` 块。
- **时钟偏移提示**：RK3588 系统时钟可能落后本机约 12–15 分钟，打包同步时 `tar` 报 `time stamp ... is in the future` 属正常现象，不影响构建与运行。
