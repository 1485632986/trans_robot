#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
LD19 / STL-19P / D300 单线激光雷达 —— 启动 + 解析 + 点云显示

硬件: ESP32 GPIO23(TX)->雷达RX, GPIO21(RX)<-雷达TX, 5V, 共地
      雷达 TIME 引脚可接 GPIO17 做同步测量(可选)
波特率: 230400   启动命令: 54 A0 04 00 00 00 00 5E

用法:
    python ld19_viewer.py --list
    python ld19_viewer.py --port COM7                 # 实时极坐标窗口
    python ld19_viewer.py --port COM7 --no-plot       # 只打印统计
    python ld19_viewer.py --port COM7 --csv scan.csv  # 存点云
    python ld19_viewer.py --port COM7 --probe         # 不发启动命令,只看原始流
    python ld19_viewer.py --port COM7 --baud 921600   # 走 ESP32 桥模式时

退出: Ctrl+C
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
import threading
import time

BAUD = 230400
START_CMD = bytes([0x54, 0xA0, 0x04, 0x00, 0x00, 0x00, 0x00, 0x5E])
FRAME_LEN = 47
POINTS_PER_FRAME = 12
HEADER_BYTE = 0x54
VERLEN = 0x2C

_HEAD = bytes([HEADER_BYTE])

# CRC8 poly=0x4D, init=0x00, 无反射, 无末异或 —— LD19 手册表
CRC_TABLE = [
    0x00, 0x4d, 0x9a, 0xd7, 0x79, 0x34, 0xe3, 0xae, 0xf2, 0xbf, 0x68, 0x25, 0x8b, 0xc6, 0x11, 0x5c,
    0xa9, 0xe4, 0x33, 0x7e, 0xd0, 0x9d, 0x4a, 0x07, 0x5b, 0x16, 0xc1, 0x8c, 0x22, 0x6f, 0xb8, 0xf5,
    0x1f, 0x52, 0x85, 0xc8, 0x66, 0x2b, 0xfc, 0xb1, 0xed, 0xa0, 0x77, 0x3a, 0x94, 0xd9, 0x0e, 0x43,
    0xb6, 0xfb, 0x2c, 0x61, 0xcf, 0x82, 0x55, 0x18, 0x44, 0x09, 0xde, 0x93, 0x3d, 0x70, 0xa7, 0xea,
    0x3e, 0x73, 0xa4, 0xe9, 0x47, 0x0a, 0xdd, 0x90, 0xcc, 0x81, 0x56, 0x1b, 0xb5, 0xf8, 0x2f, 0x62,
    0x97, 0xda, 0x0d, 0x40, 0xee, 0xa3, 0x74, 0x39, 0x65, 0x28, 0xff, 0xb2, 0x1c, 0x51, 0x86, 0xcb,
    0x21, 0x6c, 0xbb, 0xf6, 0x58, 0x15, 0xc2, 0x8f, 0xd3, 0x9e, 0x49, 0x04, 0xaa, 0xe7, 0x30, 0x7d,
    0x88, 0xc5, 0x12, 0x5f, 0xf1, 0xbc, 0x6b, 0x26, 0x7a, 0x37, 0xe0, 0xad, 0x03, 0x4e, 0x99, 0xd4,
    0x7c, 0x31, 0xe6, 0xab, 0x05, 0x48, 0x9f, 0xd2, 0x8e, 0xc3, 0x14, 0x59, 0xf7, 0xba, 0x6d, 0x20,
    0xd5, 0x98, 0x4f, 0x02, 0xac, 0xe1, 0x36, 0x7b, 0x27, 0x6a, 0xbd, 0xf0, 0x5e, 0x13, 0xc4, 0x89,
    0x63, 0x2e, 0xf9, 0xb4, 0x1a, 0x57, 0x80, 0xcd, 0x91, 0xdc, 0x0b, 0x46, 0xe8, 0xa5, 0x72, 0x3f,
    0xca, 0x87, 0x50, 0x1d, 0xb3, 0xfe, 0x29, 0x64, 0x38, 0x75, 0xa2, 0xef, 0x41, 0x0c, 0xdb, 0x96,
    0x42, 0x0f, 0xd8, 0x95, 0x3b, 0x76, 0xa1, 0xec, 0xb0, 0xfd, 0x2a, 0x67, 0xc9, 0x84, 0x53, 0x1e,
    0xeb, 0xa6, 0x71, 0x3c, 0x92, 0xdf, 0x08, 0x45, 0x19, 0x54, 0x83, 0xce, 0x60, 0x2d, 0xfa, 0xb7,
    0x5d, 0x10, 0xc7, 0x8a, 0x24, 0x69, 0xbe, 0xf3, 0xaf, 0xe2, 0x35, 0x78, 0xd6, 0x9b, 0x4c, 0x01,
    0xf4, 0xb9, 0x6e, 0x23, 0x8d, 0xc0, 0x17, 0x5a, 0x06, 0x4b, 0x9c, 0xd1, 0x7f, 0x32, 0xe5, 0xa8,
]


def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc = CRC_TABLE[(crc ^ b) & 0xFF]
    return crc


class Frame:
    __slots__ = ("speed_dps", "start_deg", "end_deg", "timestamp_ms", "points")

    def __init__(self, speed_dps, start_deg, end_deg, timestamp_ms, points):
        self.speed_dps = speed_dps
        self.start_deg = start_deg
        self.end_deg = end_deg
        self.timestamp_ms = timestamp_ms
        self.points = points  # [(angle_deg, dist_mm, confidence), ...]

    @property
    def rpm(self) -> float:
        return self.speed_dps / 6.0


def decode_frame(raw: bytes) -> Frame:
    speed = raw[2] | (raw[3] << 8)
    start = (raw[4] | (raw[5] << 8)) / 100.0
    end = (raw[42] | (raw[43] << 8)) / 100.0
    ts = raw[44] | (raw[45] << 8)

    span = end - start
    if span < 0:
        span += 360.0
    step = span / (POINTS_PER_FRAME - 1)

    pts = []
    for k in range(POINTS_PER_FRAME):
        o = 6 + k * 3
        dist = raw[o] | (raw[o + 1] << 8)
        conf = raw[o + 2]
        ang = (start + step * k) % 360.0
        pts.append((ang, dist, conf))
    return Frame(speed, start, end, ts, pts)


def parse_frames(buf: bytearray):
    """从 buf 中抠出所有完整帧，就地丢弃已消费字节。"""
    out = []
    while True:
        i = buf.find(_HEAD)
        if i < 0:
            del buf[:]
            return out
        if i:
            del buf[:i]
        if len(buf) < FRAME_LEN:
            return out
        if buf[1] != VERLEN:
            del buf[:1]
            continue
        if crc8(bytes(buf[:FRAME_LEN - 1])) != buf[FRAME_LEN - 1]:
            del buf[:1]
            continue
        out.append(decode_frame(bytes(buf[:FRAME_LEN])))
        del buf[:FRAME_LEN]


class LidarReader(threading.Thread):
    """后台线程：开口->发启动命令->收字节->解析成 Frame。"""

    def __init__(self, port, baud=BAUD, send_start=True, echo_raw=False):
        super().__init__(daemon=True)
        self.port = port
        self.baud = baud
        self.send_start = send_start
        self.echo_raw = echo_raw
        self.running = True
        self.error = None

        self._lock = threading.Lock()
        self._frames: list[Frame] = []
        self.frame_count = 0
        self.crc_errors = 0
        self.byte_count = 0
        self.cmd_sent = 0
        self._last_frame_at = 0.0

    # ---- 供主线程取数 ----
    def take_frames(self):
        with self._lock:
            got = self._frames
            self._frames = []
        return got

    @property
    def silent_seconds(self) -> float:
        return time.monotonic() - self._last_frame_at if self._last_frame_at else 1e9

    def stop(self):
        self.running = False

    def _send_cmd(self, ser):
        ser.write(START_CMD)
        ser.flush()
        self.cmd_sent += 1
        print(f"[cmd] 已发送启动命令 ({self.cmd_sent}): "
              + " ".join(f"{b:02X}" for b in START_CMD), flush=True)

    def run(self):
        import serial

        try:
            ser = serial.Serial(self.port, self.baud, timeout=0.05)
        except Exception as exc:  # noqa: BLE001
            self.error = f"打开 {self.port} 失败: {exc}"
            print("[err]", self.error, flush=True)
            self.running = False
            return

        # 关键：ESP32 DevKit 上 RTS->EN、DTR->GPIO0。pyserial 打开即拉高
        # 等于按住复位，板子不跑 -> 读到 0 字节。必须显式释放。
        try:
            ser.setDTR(False)
            ser.setRTS(False)
        except Exception:  # noqa: BLE001
            pass
        # 加宽驱动 RX 缓冲：雷达 19 kB/s，默认 4 KB 缓冲 0.2 s 就溢出丢帧
        try:
            ser.set_buffer_size(rx_size=262144, tx_size=4096)
        except Exception:  # noqa: BLE001
            pass

        buf = bytearray()
        last_cmd = 0.0
        try:
            time.sleep(0.2)
            ser.reset_input_buffer()
            if self.send_start:
                self._send_cmd(ser)
                last_cmd = time.monotonic()

            while self.running:
                chunk = ser.read(4096)
                if chunk:
                    self.byte_count += len(chunk)
                    if self.echo_raw:
                        sys.stdout.write(" ".join(f"{b:02X}" for b in chunk) + "\n")
                        sys.stdout.flush()
                    buf.extend(chunk)
                    frames = parse_frames(buf)
                    if len(buf) > FRAME_LEN * 8:      # 长时间对不上帧头就清掉
                        del buf[:-FRAME_LEN]
                    if frames:
                        now = time.monotonic()
                        self._last_frame_at = now
                        with self._lock:
                            self._frames.extend(frames)
                        self.frame_count += len(frames)

                # 3 秒没帧就重发启动命令，最多 6 次
                if self.send_start and self.cmd_sent < 6:
                    if time.monotonic() - last_cmd > 3.0 and self.silent_seconds > 3.0:
                        self._send_cmd(ser)
                        last_cmd = time.monotonic()
        except Exception as exc:  # noqa: BLE001
            self.error = f"读串口异常: {exc}"
            print("[err]", self.error, flush=True)
        finally:
            try:
                ser.close()
            except Exception:  # noqa: BLE001
                pass
            self.running = False


def cmd_list():
    try:
        from serial.tools import list_ports
    except ImportError:
        print("缺少 pyserial：pip install pyserial")
        return
    ports = list(list_ports.comports())
    if not ports:
        print("没有发现任何串口。检查 USB 线、驱动（CP210x / CH340 / FT232）。")
        return
    for p in ports:
        print(f"{p.device:10s} {p.description}   [{p.hwid}]")


def cmd_probe(args):
    """不发启动命令，纯看链路上有什么。"""
    import serial

    print(f"[probe] 打开 {args.port} @ {args.baud}，监听 {args.seconds}s，不发送任何命令…")
    ser = serial.Serial(args.port, args.baud, timeout=0.05)
    ser.reset_input_buffer()
    raw = bytearray()
    t0 = time.monotonic()
    try:
        while time.monotonic() - t0 < args.seconds:
            c = ser.read(4096)
            if c:
                raw.extend(c)
    finally:
        ser.close()

    total = len(raw)
    print(f"[probe] 收到 {total} 字节 ({total / max(args.seconds, 1e-9):.0f} B/s)")
    if total == 0:
        print("[probe] 一个字节都没有。按顺序查：")
        print("  1) 雷达转不转？不转 = 没收到启动命令 / 供电不足")
        print("  2) TX/RX 有没有交叉？21 接雷达 TX，23 接雷达 RX")
        print("  3) GND 共了没")
        print("  4) 用 --probe 换几个波特率试: 230400 / 115200 / 460800 / 921600")
        return

    head = raw.count(HEADER_BYTE)
    good = raw.count(bytes([HEADER_BYTE, VERLEN]))
    print(f"[probe] 0x54 出现 {head} 次，0x54 0x2C 组合 {good} 次")
    print("[probe] 前 64 字节:", " ".join(f"{b:02X}" for b in raw[:64]))
    if good:
        print("[probe] 流里已有合法帧头 —— 波特率正确，雷达在出数。")
    else:
        print("[probe] 有数据但没帧头 —— 波特率不对或线路误码（杜邦线太长/接触不良）。")


def cmd_run(args):
    reader = LidarReader(args.port, args.baud,
                         send_start=not args.no_send_start,
                         echo_raw=args.echo_raw)
    reader.start()

    csv_file = csv_writer = None
    if args.csv:
        csv_file = open(args.csv, "w", newline="", encoding="utf-8")
        csv_writer = csv.writer(csv_file)
        csv_writer.writerow(["host_time_s", "lidar_ts_ms", "rpm",
                             "angle_deg", "distance_mm", "confidence"])

    t0 = time.monotonic()
    last_stat = 0.0
    written = 0
    last_rpm = 0.0
    try:
        if args.no_plot:
            while reader.running and (time.monotonic() - t0) < (args.seconds or 1e9):
                time.sleep(0.1)
                now = time.monotonic()
                if now - last_stat >= 1.0:
                    last_stat = now
                    for f in reader.take_frames():
                        last_rpm = f.rpm
                        if csv_writer:
                            for ang, dist, conf in f.points:
                                csv_writer.writerow([f"{now - t0:.3f}", f.timestamp_ms,
                                                     f"{f.rpm:.1f}", f"{ang:.2f}",
                                                     dist, conf])
                                written += 1
                    print(f"[stat] 帧={reader.frame_count} 字节={reader.byte_count} "
                          f"转速≈{last_rpm:.1f}rpm 点名={written} "
                          f"静默={reader.silent_seconds:.1f}s", flush=True)
                    if reader.silent_seconds > 5:
                        print("[warn] 5 秒没收到合法帧。用 --probe 单独看链路。", flush=True)
            if reader.error:
                print("[err]", reader.error)
        else:
            run_plot(reader, args, csv_writer, t0)
    except KeyboardInterrupt:
        print("\n[exit] 用户中断")
    finally:
        reader.stop()
        time.sleep(0.1)
        if csv_file:
            csv_file.close()
            print(f"[csv] 已写入 {args.csv}")


def run_plot(reader, args, csv_writer, t0):
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation

    bins = 720                      # 0.5° 一格
    radius = [float("nan")] * bins
    theta = [2 * math.pi * i / bins for i in range(bins)]

    fig = plt.figure(figsize=(7.5, 7.5))
    ax = fig.add_subplot(111, projection="polar")
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1 if args.clockwise else 1)
    ax.set_ylim(0, args.range_mm)
    ax.grid(True, alpha=0.3)
    ax.set_title(f"LD19 @ {args.port}  rmax={args.range_mm}mm", fontsize=10)
    (line,) = ax.plot(theta, radius, ".", markersize=4, color="#00c8ff")

    stat = fig.text(0.02, 0.02, "", fontsize=8, family="monospace")

    def update(_):
        frames = reader.take_frames()
        for f in frames:
            for ang, dist, conf in f.points:
                if dist <= 0 or dist > args.range_mm or conf < args.min_confidence:
                    continue
                idx = int(ang * bins / 360.0) % bins
                radius[idx] = dist
                if csv_writer:
                    csv_writer.writerow([f"{time.monotonic() - t0:.3f}", f.timestamp_ms,
                                         f"{f.rpm:.1f}", f"{ang:.2f}", dist, conf])
        line.set_ydata(radius)
        if frames:
            f = frames[-1]
            stat.set_text(f"frames={reader.frame_count}  rpm={f.rpm:.1f}  "
                          f"bytes={reader.byte_count}  silent={reader.silent_seconds:.1f}s")
        if reader.silent_seconds > 5:
            stat.set_text(stat.get_text() + "   << NO DATA — run --probe")
        return line, stat

    anim = FuncAnimation(fig, update, interval=100, blit=False, cache_frame_data=False)
    _ = anim
    plt.show()


def main():
    ap = argparse.ArgumentParser(
        description="LD19/STL-19P/D300 单线激光雷达启动与解析工具",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("--port", default="COM7", help="串口名")
    ap.add_argument("--baud", type=int, default=BAUD,
                    help="波特率；直连雷达用 230400，走 ESP32 桥且固件 Serial 提速时用 921600")
    ap.add_argument("--list", action="store_true", help="列出串口后退出")
    ap.add_argument("--probe", action="store_true", help="只监听原始字节，不发启动命令")
    ap.add_argument("--seconds", type=float, default=0, help="运行多少秒后退出，0=一直跑")
    ap.add_argument("--no-plot", action="store_true", help="不开图形窗口，只打印统计")
    ap.add_argument("--csv", default=None, help="把点云写到 CSV")
    ap.add_argument("--range", dest="range_mm", type=float, default=12000.0, help="显示半径 mm")
    ap.add_argument("--min-confidence", type=float, default=1.0, help="最小置信度过滤")
    ap.add_argument("--clockwise", action="store_true", help="顺时针显示（雷达装反了就用这个）")
    ap.add_argument("--no-send-start", action="store_true", help="不发送启动命令")
    ap.add_argument("--echo-raw", action="store_true", help="把所有原始字节打到 stdout")
    args = ap.parse_args()

    if args.list:
        cmd_list()
        return
    if args.probe:
        cmd_probe(args)
        return
    cmd_run(args)


if __name__ == "__main__":
    main()
