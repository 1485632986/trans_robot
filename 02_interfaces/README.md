# 接口草案使用说明

串口协议和 MQTT Schema 均为 v0.1 设计草案，实际驱动、网关和平台尚未实现。

MQTT topic 为 `robots/{robot_id}/{kind}`，消息内的 `robot_id`、`kind` 必须与 topic 一致。遥测、告警、命令和回执采用 QoS 1；命令与回执禁止 retain，网关按 `message_id` 去重并在执行前检查 `expires_at`。这些跨消息/时间规则需要业务实现，JSON Schema 本身不能保证。旧命令、断网重连和过期任务须进入 SIL。

Broker 地址、证书和账号通过本地配置注入，不写入仓库。图片仅传受控 URI，不把图像或模型二进制塞入 JSON。网络命令不能代替硬件急停。

`examples/telemetry.json` 是离线校验样例，时间戳为固定示例。用 `python3 08_verification/check_repository.py` 校验 Schema、自带样例和错误类型拒绝行为。
