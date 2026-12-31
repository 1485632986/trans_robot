# 原厂资料索引

历史资料由原 `docs/` 整体迁移，未改写原始内容。完整旧路径、新路径、字节数和 SHA-256 见 `04_migration_manifest.json`。迁移后新增资料的来源及摘要单独记录于对应分类说明，不计入历史 70 份原件。

| 分类 | 位置 | 用途与待确认项 |
| --- | --- | --- |
| 2D 雷达 | [datasheets/2D雷达](datasheets/2D雷达/) | 图片、串口调试和示例固件；RK3588 已实机验证 230400 8N1 与 7Hz 输出 |
| ESP32-S3 | [datasheets/ESP32-S3](datasheets/ESP32-S3/) | 原理图、尺寸、示例代码；须与 ATK-MWS3S 实物比对 |
| CH340 | [datasheets/CH340刷机板模块](datasheets/CH340刷机板模块/) | 原压缩包仅在本地保留；解包审核后按需补充文本资料 |
| 电源降压模块 | [datasheets/DC-AC降压模块](datasheets/DC-AC降压模块/) | 实读图片确认为**开元电子 `CR-D4080P` DC-DC 降压稳压模块**（`DC 7–38V → DC 5V 6A MAX`，非 12V、非 AC）；目录名沿用历史命名 |
| 脉冲隔离 | [datasheets/高度光耦合隔离板PLC脉冲PWM6N137](datasheets/高度光耦合隔离板PLC脉冲PWM6N137/) | 实读图片确认为 **`HD-6N137-8N` 8 路高速光耦转换板**（NPN 低电平输出，3.3～24V 输入，输出电压=供电电压，推荐 ≤1MHz）；**共用输出电源，不可混接 5V 驱动与 3.3V ESP32 报警回传** |
| 57 一体化步进电机（新增） | [datasheets/57电机](datasheets/57电机/README.md) | 含旧 12 针 PDF、商品图及**2026-12-26 实到货 `DLW57-56 / ISS1-57` 两张实物照片**；**以实物 10 针背面丝印为准**（`9:V- / 10:V+`、`24～50Vdc`、[被测台拨码 7200 pul/rev](datasheets/57电机/R3/iss1-57-7200.jpg)），[R3 总图与复测](07_motor57_rk3588_handoff.md)；USB 用途与真实反馈待确认 |
| R02 机架与传动 | [机械器材](datasheets/机械器材/) · [采购进度及配件图例](datasheets/机械器材/outputs/01a2c65e-fd80-7db0-bc29-d4463013bbc2/R02-机架采购进度.xlsx) · [装配评审与 STEP](../01_hardware/mechanical/frame_r02/README.md) | 用户确认 20 齿、60 齿轮与 5M420-15 各两件。孔位、实装轮距和承载仍待复核 |
| RK3588 边缘盒（新增） | [datasheets/rk3588](datasheets/rk3588/README.md) | 实拍前后接口与原配航嘉 `12.0V 2.0A` 电源铭牌；**严格 `DC 12V` 供电，严禁直插 24V/25.6V 电池**，HW-011 降压模块已购，待空载测压、极性和带载验收 |
| 可控稳压电源（新增） | [datasheets/可控稳压电源](datasheets/可控稳压电源/README.md) | `KUAIQU SPPS-C3010`（`0~30V / 0~10A / 300W`），仅用于桌面/悬空台架限流上电测试 |
| 电池选型资料（新增） | [datasheets/电池](datasheets/电池/README.md) | 4 款候选电池与 `XT60`/`DC5.5×2.1` 线材截图；按 [BOM](../01_hardware/bom.csv) 的 HW-014 已下单 25.6 V 12 Ah 磷酸铁锂组，实物待验 |

仅本地保留的文件：安装程序、压缩包、预编译二进制、刷机临时文件和日志、系统缩略图缓存，以及含硬编码网络凭据的 ESP32 示例 `network.py`、`socket.py`。共 27 个原文件受 `.gitignore` 排除，克隆仓库不会取得这些文件；其余 43 个原文件纳入 Git。完整路径与 Git 收录策略记录在迁移清单中。纯本地资料目录中的 `.gitkeep` 只用于保留分类。

后续补录电池与 BMS 铭牌、12 V 降压实测、整车保护器件、USB 摄像头及最终装车尺寸。
