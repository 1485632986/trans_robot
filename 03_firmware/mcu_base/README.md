# ESP32-S3 下位机骨架

基线：ATK-MWS3S，16 MB Flash / 8 MB PSRAM；使用 ESP-IDF 5.5 系列。当前程序仅循环打印日志，不配置电机引脚、不解析串口、不启动控制闭环。

```sh
# 在已加载 ESP-IDF 环境的仓库根目录
make build-fw
make flash-fw PORT=/dev/ttyACM0
```

`sdkconfig.defaults` 只设置芯片与 16 MB Flash。PSRAM 接口、模式和时钟必须核对板卡原理图后再配置；此模板未启用 PSRAM，不假设其模式。烧录前确认电机供电已按台架检查表处理。

后续实现顺序：引脚与复位态评审 → 有界串口解析 → 独立心跳/故障停止 → 双路脉冲方向驱动 → 速度与里程反馈 → 台架证据。不得把已有供应商示例直接当作 ATK 板卡配置。
