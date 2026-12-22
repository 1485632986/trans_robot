# 给商家：固件烧录步骤

本目录有两个固件，都基于 **Arduino IDE**（不需要 PlatformIO）。

- `lidar_bridge/lidar_bridge.ino` —— **正常使用就烧这个**，雷达数据透传到 USB
- `lidar_debug/lidar_debug.ino` —— 客户报"收不到数据"时，让客户烧这个定位问题

---

## 一、准备环境（一次性）

1. 装 **Arduino IDE 2.x**：<https://www.arduino.cc/en/software>
2. 打开 IDE → 文件 → 首选项 → 「附加开发板管理器网址」填：
   ```
   https://espressif.github.io/arduino-esp32/package_esp32_index.json
   ```
3. 工具 → 开发板 → 开发板管理器 → 搜索 `esp32` → 安装 **esp32 by Espressif Systems**（3.x 或 2.x 都行）
4. 插上板子，设备管理器里会出现一个 COM 口（CH340 或 CP2102 驱动，Win10/11 一般自带；
   没有就装 `CH341SER.EXE` 或 `CP210x VCP Driver`）

---

## 二、烧录 lidar_bridge

1. Arduino IDE → 文件 → 打开 → 选 `lidar_bridge/lidar_bridge.ino`
2. 工具 → 开发板 → **ESP32 Dev Module**
3. 工具 → 端口 → 选那块板子的 COM 口
4. 点「上传」（→ 箭头图标）
5. 上传完成后，工具 → 串口监视器，波特率设 **921600**
   应看到：
   ```
   #BRIDGE  RX=GPIO21  TX=GPIO23  lidar=230400  usb=921600
   #START 启动命令已发送 x3，请在电脑端解析
   ```
   （之后不会再有输出 —— 这是正常的，数据是二进制，串口监视器显示为乱码）

> **注意**：烧录时如果报 `Failed to connect`，按住板子上的 BOOT 键再点上传，
> 或者把波特率降到 115200 重试。

---

## 三、接线（必须与固件一致）

| 雷达引脚 | 接到 ESP32 | 说明 |
|---|---|---|
| 5V / VCC | 5V / VIN | 峰值约 300 mA，不要接 3.3V |
| GND | GND | **必须共地** |
| TX | **GPIO21** | 雷达发 → 单片机收 |
| RX | **GPIO23** | 单片机发 → 雷达收 |
| PWM / TIME / SYNC | 不接 | 单机使用不需要 |

**TX/RX 必须交叉**，这是第一大坑。

如果客户的雷达引脚定义不同，改 `lidar_bridge.ino` 顶部这两行即可：

```cpp
#define PIN_LIDAR_RX 21         // 单片机接收 ← 雷达 TX
#define PIN_LIDAR_TX 23         // 单片机发送 → 雷达 RX
```

改完重新上传。

---

## 四、改波特率

```cpp
#define LIDAR_BAUD   230400     // 雷达波特率
#define USB_BAUD     921600     // 单片机→电脑，不能低于 460800
```

- 雷达如果是 115200 的型号，改 `LIDAR_BAUD`
- `USB_BAUD` 不要往下改。雷达满速约 18.8 kB/s，USB 端低于 460800 会丢数据
- 改了 `USB_BAUD` 的话，上位机里也要选同一个值

---

## 五、诊断固件怎么用

客户说"连上了但 0 帧"时，让他：

1. 烧 `lidar_debug`
2. 打开串口监视器 921600
3. 把输出整段发回来

判读对照：

| 输出 | 含义 | 让客户做什么 |
|---|---|---|
| `#PINS GPIO21 up=0 dn=0` | 信号脚被低阻拉死（短路） | 查线束：地线是不是碰到信号线了，接插件有没有错位 |
| `#SNIFF edges=0` | 线上完全没有电平跳变 | 雷达转不转？5V 到没到雷达？GND 共了没？ |
| `#SNIFF edges>0` 但 `#UART bytes=0` | 有信号但读不出 | 波特率不对，或 RX/TX 接反 |
| `#VERDICT 检测到 54 2C 帧头` | 链路正常 | 去用上位机 |

**关键判据**：`edges=0` 表示物理层没信号，这时候再怎么换波特率都没用。
反过来，有字节但没帧头，才是波特率问题。

---

## 六、批量生产建议

1. 固件烧好后，先用上位机确认能看到点云再出货
2. 线材建议 ≤ 20 cm。230400 下一位只有 4.34 µs，线太长会误码
3. 雷达 TX 如果是开漏输出，需要在 TX 与 3.3V 之间加 4.7 kΩ 上拉
4. 每台出货前记下 COM 口和测试截图，方便售后对照
