# RK3588 一体化机器人 Web 控制台（端口 `8091`）

零第三方 Web 依赖（Python 标准库 + 可选 `rclpy` + `pyserial 3.5`），将原 `8090` 端口的 **57 电机台架调试台（J57 / S57）** 与 **ROS 2 `/cmd_vel` 双轮遥控与避障面板** 统一整合至 **`http://192.168.3.177:8091`**：

- **Tab 1（ROS 2 `/cmd_vel` 双轮遥控与避障）**：
  - `W/A/S/D` 键盘与屏幕按住行驶（Deadman 松手即归零 + 600 ms 看门狗）；
  - R02（`7200 × 3:1 = 21,600 脉冲/轮圈`）实时左右轮频率预览；
  - Mock 模式内置虚拟前障滑块，可直接验证 `< 0.35 m` 阻断前进、放行后退脱困；切至 `--mode ros` 后接入 `safety_control.launch.py` 实车控制链。
- **Tab 2（57 电机单轴台架调试 · 完整集成原 8090）**：
  - 默认**不打开串口**，支持 `ttyACM*` 热插拔只读枚举、安全勾选握手、自动识别 `J57` / `S57`、离线 `mock_s57` / `mock_j57` 模拟预览、7200/3:1 三联换算、100~7200 Hz 预设档位、高速减速 `PING` 续命与实时串口日志。
- **顶部常驻全局急停**：一键同时触发 `/mcu/stop` 与台架串口急停。

## RK3588 启动命令

```sh
# 一体化控制台（默认 Mock 遥控 + 台架串口未连接且支持 ttyACM* 热插拔）
docker run -d --restart unless-stopped --name teleop_web --network host \
  -v /root/trans_robot:/repo:ro \
  -v /sys:/sys:ro \
  -v /dev:/dev \
  --device-cgroup-rule='c 166:* rmw' \
  trans-robot-lidar:slam-20261223 \
  python3 -u /repo/07_deploy/teleop_web/server.py --host 0.0.0.0 --port 8091 --mode mock
```

## 离线自动化测试

```sh
python3 07_deploy/teleop_web/test_teleop_web.py
```
