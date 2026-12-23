# MCU 串口协议 v0.1

已在 Windows ↔ CH343 ↔ ESP32-S3 UART0 验证无电机台架模式，使用 115200、8N1、无流控。RK3588 `bot_driver` 是目标上位机。雷达使用独立串口。电机控制仍需实物电气评审。

## 帧与字段

采用 UTF-8 JSON Lines，每帧以 LF 结束，不发送 CR。单帧上限提案 512 字节（含 LF），超长或无效帧丢弃并计数；解析器不允许无限增长缓冲区。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| version | string | 固定 `0.1`，不兼容版本拒绝执行 |
| seq | integer | 0..4294967295；发送端每条新消息递增，重发保持原值 |
| type | string | `hello`、`heartbeat`、`cmd_vel`、`stop`、`status`、`ack` |
| payload | object | 按消息类型解释，未知字段/类型不得转为运动输出 |

```json
{"version":"0.1","seq":1,"type":"cmd_vel","payload":{"linear_mps":0.0,"angular_rps":0.0}}
```

| 类型 | 方向 | payload 草案 |
| --- | --- | --- |
| hello | 双向 | `firmware_version`、`protocol_version`；完成版本确认才允许进入运行态 |
| heartbeat | 主机 → MCU | 空对象；不代表允许运动 |
| cmd_vel | 主机 → MCU | `linear_mps`、`angular_rps`，有限数值，限幅待需求冻结 |
| stop | 主机 → MCU | `reason`；优先于普通运动命令 |
| status | MCU → 主机 | `state`、`fault_code`、`left_rpm`、`right_rpm`；数据来源待确认 |
| ack | 接收端 → 发送端 | `ack_seq`、`result`、`reason`；确认接收/拒绝，不代表已物理完成 |

## 状态和异常要求

- 上电、复位、急停、故障、失联均保持禁能；重新连接不得自动恢复原速度。
- MCU 使用单调时钟检查心跳；500 ms 为待验证提案。超时、串口中断、非法值和驱动器报警必须有可测试的停止策略。
- 按 `seq` 识别重复帧；重复命令不重复触发，超时重发次数和会话重置规则须在实现前冻结。
- 序号回绕按无符号模 2^32 比较，重新 `hello` 时建立新会话；断电恢复后丢弃旧命令。
- 限速、加减速、轮径/轮距换算、脉冲频率、细分数和步进驱动器报警链路由联合台架验证确定。
- 独立硬件急停不依赖此协议。当前固件已实现串口解析、心跳监督和任务看门狗，未配置电机和硬件急停引脚。

## 已部署的台架模式 0.1.1-bench

开机约每 100 ms 发送 `status`。主机先检查 `mode=bench`、`enabled=false`、`feedback_valid=false` 和版本，再发测试指令。开机 ROM 的文本行应丢弃。程序仅计算差速轮目标，未连接编码器，省略实测字段 `left_rpm/right_rpm`。禁止将目标转速接入里程计。

| 输入 | 结果与状态 |
| --- | --- |
| `hello` | 载荷必须有 `protocol_version="0.1"`，可带非空 `firmware_version`。每次建立新会话并归零，状态为 `disabled` |
| `heartbeat` | 握手后收到首个有效心跳进入 `idle`，建议每 100 ms 发送。速度指令和重复心跳均不续期 |
| `cmd_vel` | 需先握手与心跳，线速度绝对值不超过 0.8 m/s，角速度绝对值不超过 1.5 rad/s。仅在 `preview` 返回目标，ACK 为 `accepted / preview_only`，超限则清零并关闭会话 |
| `stop` | 非空 `reason`，即使序号旧或未握手也清零、关闭会话并进入 `stopped`。重新握手和心跳后仍为零 |
| 其余方向、非法或超长输入 | 无效帧不回 ACK，计数并清零、关闭会话，状态为 `fault`。超长和超时行一直丢弃至下个 LF |

- 每帧最多 512 字节，含末尾 LF。首字节至 LF 限 150 ms。命令超时 300 ms，清零并回到 `idle`。最后一次心跳（首次心跳前为握手）后 500 ms 超时，归零并关闭会话。均使用 MCU 单调时钟，调度及串口上报有额外延迟。
- `seq` 使用十进制无符号整数。普通帧相对上次序号的无符号差为 0 时返回 `rejected / duplicate_ignored`，差大于等于 2³¹ 返回 `rejected / out_of_order`。台架脚本无自动重试。ACK 的 `payload.ack_seq` 指向输入序号，设备发出的 ACK 和状态共用递增序号。
- `status` 的 `left_target_rpm/right_target_rpm` 为计算值，轮半径暂取 0.065 m，轮距暂取 0.35 m。左右轮分别使用 `(v ∓ w × 0.35 / 2) × 60 / (2π × 0.065)`。尺寸和限速只用于软件验证。
- `uptime_ms` 为开机时长，`command_expired_us/timeout_us` 记录本次会话最后一次命令失效和心跳超时的间隔。`invalid/oversize/duplicate/stale/previews/tx_dropped` 是开机以来的累计计数。
- 与 Python SIL 模型共用帧格式。台架版始终禁能，停止优先、超时关闭会话、重复帧返回拒绝。Python 模型的 `reauthorize()` 仅限仿真，无对应台架指令。

## 验证记录

已完成的无电机项目见 [台架报告](../08_verification/05_mcu_bench_report.md)：禁能启动、分包/粘包、超长帧、重复/乱序、序号回绕、目标转速计算、命令及心跳超时、复位。真实方向与轮速、驱动器报警、硬件急停、示波器波形及实际停止时间仍待带电机台架验证。
