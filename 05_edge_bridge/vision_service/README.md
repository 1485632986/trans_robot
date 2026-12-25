# 边缘视觉采集服务

已实现可运行的定点抓拍核心 [capture_service.py](capture_service.py) 与 ROS 2 节点入口 [vision_node.py](vision_node.py)。

## 模块能力与安全约束

- **双模式采集**：
  - `mode="v4l2"`（默认）：优先通过 OpenCV，退化通过 `ffmpeg` 从指定 `/dev/videoX` 读取真实单帧 JPEG。设备缺失或抓帧失败时显式返回 `capture_ok=False`，**严禁伪造成功图片**。
  - `mode="synthetic_test"`：仅用于无摄像头环境下的离线/台架联调，强制标记 `is_simulated=True`。
- **防串图与可追溯**：每次采集生成唯一 `media_id`（`{task_id}_{run_id}_{point_id}_{seq}_{rand}`），落盘独立 `.jpg` 与 `.json` 元数据（包含 `sha256`、`jpeg_bytes`、`capture_ts`、`is_simulated`）。
- **ROS 2 对接**：订阅 `/vision/capture_request`，发布 `/vision/capture_result` 与 `/mission/event`（兼容 `bot_mission` 节点）。

## 验证命令

```sh
PYTHONPATH=04_robot_ws/src/bot_mission:05_edge_bridge .venv/bin/python -m unittest -v 06_simulation/tests/test_vision_service.py
```

待办：实车配备 USB 摄像头后，在 RK3588 USB HUB 上完成“雷达 + ESP32-S3 + USB 摄像头”三设备并发与供电裕量验证；后续按客户需求接入 RKNN 检测模型（权重不入 Git）。
