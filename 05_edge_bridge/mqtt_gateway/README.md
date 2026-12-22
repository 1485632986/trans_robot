# MQTT 网关占位

负责将 ROS / 视觉事件映射到 `02_interfaces/cloud_mqtt_schema.json`，并校验平台任务指令、去重、有效期、回执和断网恢复。

本目录没有可运行服务。Broker、凭证、证书和客户端标识由本地配置提供；提交中不得包含真实凭证。先实现离线 Schema 验证，再进行测试 Broker 联调和现场链路验收。
