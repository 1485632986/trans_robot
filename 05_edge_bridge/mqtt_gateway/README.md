# MQTT 边缘网关服务

已实现可运行的弱网网关核心 [gateway_core.py](gateway_core.py) 与独立守护进程入口 [gateway_service.py](gateway_service.py)。

## 核心能力

- 严格遵守 `02_interfaces/cloud_mqtt_schema.json` Draft 2020-12 校验；
- 入站 `{topic_prefix}/command` 校验版本、`robot_id`、`expires_at`（过期拒绝）及 `message_id` 幂等去重；
- 断网期间出站 `telemetry`、`alarm`、`ack` 持久化写入本地 JSONL `spool`，重连回调自动按 FIFO 顺序补传；
- 无任何硬编码凭据，全部连接信息由 CLI 参数或环境变量（`MQTT_HOST`/`MQTT_PORT`/`MQTT_USERNAME`/`MQTT_AUTH_SECRET`）传入。

## 启动与验证

```sh
# 独立启动（默认监听本机 Broker）
python3 -m mqtt_gateway.gateway_service --broker-host 127.0.0.1 --robot-id r1

# 真实 Broker 回环测试（使用隔离测试主题前缀）
.venv/bin/python -m unittest -v 06_simulation/tests/test_mqtt_gateway_service.py
```
