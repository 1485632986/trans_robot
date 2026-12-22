#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
串口体检：判断 COM7 上到底是「板子在跑什么」「雷达在不在出数」。

做两件事：
  1) 用一组常见波特率各读 1.5 秒，统计可打印 ASCII 比例、0x54 计数、54 2C 计数
     -> 可打印 ASCII 高 = 板上程序在打文本（说明 COM7 是开发板 USB 口）
     -> 54 2C 出现 = 雷达帧到达
     -> 什么都是随机字节 = RX 悬空噪声（板子没输出，或线没接）
  2) 在 230400 下发送启动命令，再读 3 秒，看雷达是否开始吐 54 2C

用法: python probe_all.py --port COM7
"""
from __future__ import annotations

import argparse
import time

from ld19_viewer import START_CMD

BAUDS = [921600, 460800, 230400, 115200, 57600, 38400, 19200, 9600]


def printable_ratio(b: bytes) -> float:
    if not b:
        return 0.0
    ok = sum(1 for x in b if 0x20 <= x <= 0x7E or x in (0x0A, 0x0D, 0x09))
    return ok / len(b)


def listen(ser, seconds: float) -> bytes:
    ser.reset_input_buffer()
    buf = bytearray()
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        c = ser.read(4096)
        if c:
            buf.extend(c)
    return bytes(buf)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM7")
    ap.add_argument("--seconds", type=float, default=1.5)
    args = ap.parse_args()

    import serial

    print(f"=== 1) 波特率扫描 @ {args.port}（不发任何命令）===")
    print(f"{'baud':>8} {'bytes':>7} {'B/s':>8} {'可打印%':>8} {'0x54':>6} "
          f"{'54 2C':>6}  前32字节")
    results = {}
    for baud in BAUDS:
        try:
            ser = serial.Serial(args.port, baud, timeout=0.05)
        except Exception as exc:  # noqa: BLE001
            print(f"{baud:>8} 打不开: {exc}")
            continue
        try:
            raw = listen(ser, args.seconds)
        finally:
            ser.close()
        head = " ".join(f"{b:02X}" for b in raw[:32])
        pr = printable_ratio(raw)
        n54 = raw.count(b"\x54")
        n542c = raw.count(b"\x54\x2C")
        results[baud] = (len(raw), pr, n54, n542c)
        print(f"{baud:>8} {len(raw):>7} {len(raw) / args.seconds:>8.0f} "
              f"{pr * 100:>7.0f}% {n54:>6} {n542c:>6}  {head}")

    # 判定
    print("\n=== 判决 ===")
    best_lidar = max(results.items(), key=lambda kv: kv[1][3], default=(None, (0, 0, 0, 0)))
    best_text = max(results.items(), key=lambda kv: kv[1][1], default=(None, (0, 0, 0, 0)))

    if best_lidar[1][3] > 0:
        print(f"雷达帧已在 {best_lidar[0]} 波特率到达（54 2C × {best_lidar[1][3]}）。")
        print(f"-> python ld19_viewer.py --port {args.port} --baud {best_lidar[0]}")
    elif any(v[0] > 0 and v[1] > 0.85 for v in results.values()):
        b = best_text[0]
        print(f"{b} 波特率下几乎全是可打印字符 -> COM7 是开发板的 USB 口，"
              f"板上程序在输出文本，但没有转发雷达数据。")
        print("-> 需要烧 esp32_ld19_bridge（MODE_BRIDGE），或把板子上的程序改成透传")
    else:
        print("所有波特率都只拿到少量随机字节 -> RX 悬空噪声：")
        print("   · 开发板上没有在输出的程序，或")
        print("   · 雷达 TX 没接到 ESP32 GPIO21，或")
        print("   · 雷达没上电 / 没收到启动命令（不会出数）")

    print(f"\n=== 2) 在 230400 发送启动命令后监听 3 秒 @ {args.port} ===")
    try:
        ser = serial.Serial(args.port, 230400, timeout=0.05)
    except Exception as exc:  # noqa: BLE001
        print("打不开:", exc)
        return
    try:
        ser.reset_input_buffer()
        ser.write(START_CMD)
        ser.flush()
        print("已发送:", " ".join(f"{b:02X}" for b in START_CMD))
        raw = listen(ser, 3.0)
    finally:
        ser.close()
    n54 = raw.count(bytes([0x54]))
    n542c = raw.count(bytes([0x54, 0x2C]))
    print(f"收到 {len(raw)} 字节，0x54 x {n54}，54 2C x {n542c}")
    print("前 48 字节:", " ".join(f"{b:02X}" for b in raw[:48]))
    if raw.count(bytes([0x54, 0x2C])) > 0:
        print("-> 雷达在出数，直接跑 ld19_viewer.py")
    else:
        print("-> 启动命令没有让雷达出数。若雷达已转，说明命令走不到雷达"
              "（GPIO23 没接到雷达 RX，或板上程序不转发 UART0->UART1）")


if __name__ == "__main__":
    main()
