# RK3588 57 电机台架 Web 调试界面

零第三方 Web 依赖（仅 Python 标准库 + 容器内置 `pyserial 3.5`），支持局域网浏览器访问 `http://192.168.3.177:8090`：

- **默认不打开串口**：服务启动后保持空闲不占用 `/dev/ttyACM0`，只有勾选安全确认并点击「连接并握手」后才会打开串口并自动识别当前固件。
- **双固件自动兼容**：
  - 当前板卡若为 **J57 `1.0-jog`**（固定 100 Hz），自动激活 `a40/b40/a400/b400` 顺序联锁点动面板；
  - 刷入 [03_firmware/motor57_speed](../../03_firmware/motor57_speed/README.md)（**S57 `1.0-speed`**）后，自动激活可调速面板（频率 Hz / 电机 RPM / 3:1 轮端 RPM 三联换算、加减速斜坡、按住运行松手即停、500~800 ms 心跳看门狗、一键软件急停与锁存清除）。
- **离线模拟预览**：支持直接选择 `mock_s57` / `mock_j57`，无需连接真机即可在浏览器里完整预览与联调。

## RK3588 容器部署与管理

```sh
# 启动（使用 RK3588 既有离线镜像，支持 ESP32-S3 热插拔 ttyACM*，默认未连接串口）
docker run -d --restart unless-stopped --name motor_bench_web --network host \
  -v /root/trans_robot:/repo:ro \
  -v /sys:/sys:ro \
  -v /dev:/dev \
  --device-cgroup-rule='c 166:* rmw' \
  trans-robot-lidar:slam-20261223 \
  python3 -u /repo/07_deploy/motor_bench_web/server.py --host 0.0.0.0 --port 8090

# 查看日志
docker logs --tail 50 motor_bench_web

# 停止并移除
docker rm -f motor_bench_web
```

## 离线自动化测试

```sh
python3 07_deploy/motor_bench_web/test_web_server.py
```
