#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ld19_viewer.py 自检：造一帧合法数据，验证 CRC 表、帧同步、角度插值。"""
import struct

from ld19_viewer import (CRC_TABLE, FRAME_LEN, POINTS_PER_FRAME, decode_frame,
                         crc8, parse_frames, START_CMD)


def build_frame(start_deg, end_deg, speed=4500, ts=1234, dists=None, conf=200):
    body = bytearray(FRAME_LEN - 1)
    body[0] = 0x54
    body[1] = 0x2C
    body[2:4] = struct.pack("<H", speed)
    body[4:6] = struct.pack("<H", int(round(start_deg * 100)))
    if dists is None:
        dists = [1000 + i * 50 for i in range(POINTS_PER_FRAME)]
    for k, d in enumerate(dists):
        o = 6 + k * 3
        body[o:o + 2] = struct.pack("<H", d)
        body[o + 2] = conf
    body[42:44] = struct.pack("<H", int(round(end_deg * 100)))
    body[44:46] = struct.pack("<H", ts)
    return bytes(body) + bytes([crc8(bytes(body))])


def main():
    ok = True

    # 1) CRC 表自检：对零字节串 crc 必须是 0，对启动命令前 7 字节给出稳定值
    assert crc8(b"\x00") == 0x00, "CRC 表在 0 处必须为 0"
    print(f"[1] crc8(zeros) = 0x{crc8(bytes(7)):02X}  (期望 0x00)")
    cmd_crc = crc8(START_CMD[:7])
    print(f"    启动命令前 7 字节的 CRC = 0x{cmd_crc:02X}，命令里的校验 = 0x{START_CMD[7]:02X}"
          f"  -> {'一致' if cmd_crc == START_CMD[7] else '不一致'}")
    assert cmd_crc == START_CMD[7], "启动命令末字节应等于同一套 CRC8 的结果"

    # 2) 单帧往返
    raw = build_frame(10.0, 18.0)
    assert len(raw) == FRAME_LEN, f"帧长 {len(raw)} != {FRAME_LEN}"
    f = decode_frame(raw)
    print(f"[2] 帧长 {len(raw)}  OK; speed={f.speed_dps}dps rpm={f.rpm:.1f} "
          f"start={f.start_deg} end={f.end_deg} ts={f.timestamp_ms}")
    print(f"    角度序列 {[round(p[0], 2) for p in f.points]}")
    print(f"    距离序列 {[p[1] for p in f.points]}")
    assert abs(f.points[0][0] - 10.0) < 1e-6
    assert abs(f.points[-1][0] - 18.0) < 1e-6
    assert [p[1] for p in f.points] == [1000 + i * 50 for i in range(12)]

    # 3) 跨 0 度
    f2 = decode_frame(build_frame(355.0, 3.0))
    angs = [p[0] for p in f2.points]
    print(f"[3] 跨 0° 角度序列 {[round(a, 2) for a in angs]}")
    assert angs[0] == 355.0 and all(0 <= a < 360 for a in angs), "跨 0° 回绕处理错误"

    # 4) 流式解析：前面塞垃圾 + 两帧 + 半帧
    stream = bytearray(b"\xde\xad\xbe\xef")
    stream += build_frame(0.0, 8.0)
    stream += build_frame(8.0, 16.0)
    stream += build_frame(16.0, 24.0)[:20]      # 尾巴截断
    frames = parse_frames(stream)
    print(f"[4] 噪声+2.5 帧 → 解析出 {len(frames)} 帧，剩余缓冲 {len(stream)} 字节")
    assert len(frames) == 2, f"应解析出 2 帧，实际 {len(frames)}"
    assert len(stream) == 20, "半帧应留在缓冲里等下一批字节"

    # 5) CRC 损坏的帧必须被跳过
    bad = bytearray(build_frame(30.0, 38.0))
    bad[-1] ^= 0xFF
    badbuf = bytearray(bytes(bad) + build_frame(38.0, 46.0))
    frames = parse_frames(badbuf)
    print(f"[5] CRC 坏帧 + 好帧 → 解析出 {len(frames)} 帧（应为 1）")
    assert len(frames) == 1
    ok = all([ok])

    print("\n全部通过" if ok else "\n有问题")


if __name__ == "__main__":
    main()
