/*
 * =====================================================================
 *  lidar_debug.ino  ——  激光雷达"一条数据都收不到"时的诊断固件
 *
 *  当你接好线但上位机显示 0 帧时，先烧这个固件。
 *  它不碰协议，只回答一个最基础的问题：
 *      那条信号线上，到底有没有电平变化？
 *
 *  结论怎么看（串口监视器 921600）：
 *
 *    #PINS GPIO21 up=1 dn=0  -> 悬空或弱上拉
 *        正常雷达 TX 应该是推挽输出，读数和 edges 一起看。
 *
 *    #PINS GPIO21 up=0 dn=0  -> ★被外部低阻拉死到 0V（短路）
 *        edges 也是 0 的话，就是线束里有根地线碰到了信号线，
 *        或者接插件错位。这是最常见的故障，先查这个。
 *
 *    #SNIFF edges > 0  -> 线上有信号。此时若上位机还收不到帧，
 *        说明是波特率/协议/解析的问题，不是硬件。
 *
 *    #SNIFF edges = 0  -> 物理层没有信号。
 *        与波特率、协议、CRC 全都无关，不要再去试波特率了。
 *        查：雷达有没有转？5V 有没有到雷达？GND 共了没？
 *
 *  另外它还会每 3 秒尝试收一次数据，收到就报字节数和帧头。
 * =====================================================================
 */

#include <Arduino.h>
#include "soc/gpio_reg.h"
#include "driver/gpio.h"

#define LIDAR_BAUD   230400
#define USB_BAUD     921600
#define PIN_LIDAR_RX 21
#define PIN_LIDAR_TX 23
#define PIN_TIME     17

static const uint8_t START_CMD[8] = {0x54, 0xA0, 0x04, 0x00, 0x00, 0x00, 0x00, 0x5E};
static HardwareSerial LidarSerial(2);

static uint32_t g_bytes = 0, g_n54 = 0;
static uint8_t  g_head[32];
static uint8_t  g_headN = 0;

/* ---------- 引脚静态电平：判断线上是被驱动、悬空还是短路 ---------- */
static void probePin(int pin) {
  pinMode(pin, INPUT_PULLUP);
  delay(3);
  int up = digitalRead(pin);
  pinMode(pin, INPUT_PULLDOWN);
  delay(3);
  int dn = digitalRead(pin);
  pinMode(pin, INPUT);

  const char *verdict;
  if (up && dn)        verdict = "外部强驱动-高";
  else if (!up && !dn) verdict = "★外部低阻-低 (短路/被钳位)";
  else if (up && !dn)  verdict = "悬空或弱上拉";
  else                 verdict = "弱下拉";

  Serial.printf("#PINS GPIO%-2d up=%d dn=%d -> %s\n", pin, up, dn, verdict);
}

/* ---------- 裸寄存器采样：约 9 MS/s，判断线上有没有跳变 ---------- */
static void rawSniff(int pin, uint32_t ms) {
  uint32_t mask = 1u << pin;
  uint32_t edges = 0, high = 0, samples = 0;
  int last = (REG_READ(GPIO_IN_REG) & mask) ? 1 : 0;
  uint32_t t0 = micros();
  const uint32_t span = ms * 1000u;

  while ((micros() - t0) < span) {
    for (int k = 0; k < 64; k++) {
      int b = (REG_READ(GPIO_IN_REG) & mask) ? 1 : 0;
      if (b != last) { edges++; last = b; }
      if (b) high++;
      samples++;
    }
  }
  Serial.printf("#SNIFF GPIO%d: edges=%lu high=%lu/%lu (%.1f%%)\n",
                pin,
                (unsigned long)edges,
                (unsigned long)high,
                (unsigned long)samples,
                samples ? 100.0 * high / samples : 0.0);
  if (edges == 0) {
    Serial.println("       ^ 线上没有任何跳变 -> 物理层无信号，与波特率无关");
  }
}

void setup() {
  Serial.begin(USB_BAUD);
  delay(400);
  Serial.println("\n#DEBUG 激光雷达链路诊断");
  Serial.printf("#CFG RX=GPIO%d TX=GPIO%d TIME=GPIO%d lidar=%d\n",
                PIN_LIDAR_RX, PIN_LIDAR_TX, PIN_TIME, LIDAR_BAUD);

  probePin(PIN_LIDAR_RX);
  probePin(PIN_LIDAR_TX);
  probePin(PIN_TIME);

  pinMode(PIN_LIDAR_RX, INPUT);
  Serial.println("#SNIFF 发命令之前（基线）:");
  rawSniff(PIN_LIDAR_RX, 300);

  LidarSerial.setRxBufferSize(8192);
  LidarSerial.begin(LIDAR_BAUD, SERIAL_8N1, PIN_LIDAR_RX, PIN_LIDAR_TX);
  delay(50);
  // 雷达 TX 若是 open-drain 输出，没有上拉就永远读不到低电平的有效跳变
  gpio_set_pull_mode((gpio_num_t)PIN_LIDAR_RX, GPIO_PULLUP_ONLY);

  Serial.println("#CMD 发送启动命令 54 A0 04 00 00 00 00 5E x3（雷达这时应该开始转）");
  for (int i = 0; i < 3; i++) {
    LidarSerial.write(START_CMD, sizeof(START_CMD));
    LidarSerial.flush();
    delay(250);
  }
  Serial.println("#LIVE 开始监测（每 3 秒一次）");
}

void loop() {
  static uint32_t t0 = 0;
  if (millis() - t0 < 3000) {
    // 期间照常收字节
    while (LidarSerial.available()) {
      uint8_t b = (uint8_t)LidarSerial.read();
      g_bytes++;
      if (b == 0x54) g_n54++;
      if (g_headN < sizeof(g_head)) g_head[g_headN++] = b;
    }
    return;
  }
  t0 = millis();

  uint32_t bytes = g_bytes, n54 = g_n54;
  g_bytes = 0; g_n54 = 0;

  Serial.printf("#UART 3s: bytes=%lu n54=%lu\n",
                (unsigned long)bytes, (unsigned long)n54);

  if (g_headN) {
    Serial.print("#HEAD ");
    for (uint8_t i = 0; i < g_headN && i < 24; i++) Serial.printf("%02X ", g_head[i]);
    Serial.println();
    bool ok = false;
    for (uint8_t i = 0; i + 1 < g_headN; i++)
      if (g_head[i] == 0x54 && g_head[i + 1] == 0x2C) ok = true;
    Serial.println(ok ? "#VERDICT 检测到 54 2C 帧头 -> 链路正常，去用上位机"
                      : "#VERDICT 有字节但没帧头 -> 波特率不对或线路误码");
    g_headN = 0;
  } else {
    Serial.println("#VERDICT 0 字节。做裸采样定位：");
    LidarSerial.end();
    pinMode(PIN_LIDAR_RX, INPUT);
    rawSniff(PIN_LIDAR_RX, 1000);
    LidarSerial.begin(LIDAR_BAUD, SERIAL_8N1, PIN_LIDAR_RX, PIN_LIDAR_TX);
    gpio_set_pull_mode((gpio_num_t)PIN_LIDAR_RX, GPIO_PULLUP_ONLY);
    LidarSerial.write(START_CMD, sizeof(START_CMD));
    LidarSerial.flush();
  }
}
