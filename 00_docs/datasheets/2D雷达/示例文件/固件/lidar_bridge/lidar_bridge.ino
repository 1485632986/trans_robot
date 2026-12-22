/*
 * =====================================================================
 *  lidar_bridge.ino  ——  360° ToF 激光雷达 → USB 串口 透传桥
 *
 *  适用雷达：LDROBOT LD06 / LD19 / STL-19P / STL-50B2 / D300
 *            特征：5 芯（5V / GND / TX / RX / PWM·TIME）
 *                  波特率 230400，8N1
 *                  启动命令 54 A0 04 00 00 00 00 5E（固定 8 字节）
 *                  数据帧 47 字节，0x54 0x2C 开头，12 点/帧，CRC8(poly 0x4D)
 *
 *  为什么必须"透传"而不能在单片机里解析后打印：
 *    雷达满速约 400 帧/s × 47 字节 = 18.8 kB/s。
 *    若每条数据点用 Serial.printf 打成文本（"P,ts,angle,dist,conf"），
 *    输出量约 107 kB/s，超过 921600 的 92 kB/s 上限，
 *    Serial 阻塞会导致 UART 接收缓冲溢出，实测丢点 99%。
 *    所以单片机只做字节搬运，解析全部交给电脑端。
 *
 *  接线（按雷达引脚定义 23TX / 21RX）：
 *      雷达 TX    ──►  ESP32 GPIO21    (单片机接收)
 *      雷达 RX    ──►  ESP32 GPIO23    (单片机发送启动命令)
 *      雷达 TIME  ──►  不用接（单机使用不需要；接了也只有调速/同步作用）
 *      雷达 5V    ──►  ESP32 5V / VIN  (峰值约 300 mA)
 *      雷达 GND   ──►  ESP32 GND       ★必须共地，不接等于白搞
 *
 *  ★ TX / RX 必须交叉：雷达的"发"接单片机的"收"，反之亦然。
 *
 *  烧录：Arduino IDE → 开发板选 "ESP32 Dev Module"
 *        上传后串口监视器设 921600，正常会看到一行 #BRIDGE 提示
 *
 *  电脑端：打开同目录的「上位机.html」，
 *          端口选这块板子的 COM 口，波特率选 921600，点连接。
 * =====================================================================
 */

#include <Arduino.h>

/* ------------------------- 可修改的配置 ------------------------- */
#define LIDAR_BAUD   230400     // 雷达波特率，这个型号固定 230400
#define USB_BAUD     921600     // 单片机→电脑的波特率，必须 >= 460800
#define PIN_LIDAR_RX 21         // 单片机接收 ← 雷达 TX
#define PIN_LIDAR_TX 23         // 单片机发送 → 雷达 RX
/* ---------------------------------------------------------------- */

static const uint8_t START_CMD[8] = {0x54, 0xA0, 0x04, 0x00, 0x00, 0x00, 0x00, 0x5E};

static HardwareSerial LidarSerial(2);   // 用 UART2，引脚由 begin() 指定
static uint8_t xfer[1024];

void setup() {
  Serial.begin(USB_BAUD);               // USB 串口（板载 CH340/CP2102 → COM 口）
  delay(150);

  LidarSerial.setRxBufferSize(4096);
  LidarSerial.begin(LIDAR_BAUD, SERIAL_8N1, PIN_LIDAR_RX, PIN_LIDAR_TX);
  delay(30);

  // 雷达上电不会自己转，必须收到启动命令。
  // 连发三次，确保雷达初始化期间也能收到。
  for (int i = 0; i < 3; i++) {
    LidarSerial.write(START_CMD, sizeof(START_CMD));
    LidarSerial.flush();
    delay(200);
  }

  Serial.printf("#BRIDGE  RX=GPIO%d  TX=GPIO%d  lidar=%d  usb=%d\n",
                PIN_LIDAR_RX, PIN_LIDAR_TX, LIDAR_BAUD, USB_BAUD);
  Serial.println("#START 启动命令已发送 x3，请在电脑端解析");
}

void loop() {
  // ---- 数据转发 ----
  // 只在 USB 端确实有空位时才去读雷达，永不阻塞 UART 接收。
  int avail = LidarSerial.available();
  if (avail > 0) {
    int room = Serial.availableForWrite();
    if (room > 0) {
      int n = avail;
      if (n > room) n = room;
      if (n > (int)sizeof(xfer)) n = (int)sizeof(xfer);
      n = LidarSerial.read(xfer, n);
      if (n > 0) Serial.write(xfer, n);
    }
  }

  // ---- 命令保活 ----
  // 雷达若因掉电/复位丢了启动命令，每秒补发一次。
  // 这 8 字节不会污染数据流（电脑端按 0x54 0x2C 帧头同步）。
  static uint32_t lastCmd = 0;
  if (millis() - lastCmd > 1000) {
    lastCmd = millis();
    LidarSerial.write(START_CMD, sizeof(START_CMD));
    LidarSerial.flush();
  }
}
