"""Protocol regression tests that also run without ROS or a serial adapter."""

import math
import struct
import unittest

from bot_driver.lidar import Lidar, START, crc8


def packet(i, distance=1000):
    # 12 rays per 6 degrees, 60 packets per turn; start near the rear cut.
    # 179.75, 180.25, ... forces both the cut and 360 wrap inside packets.
    start = (17975 + i * 600) % 36000
    end = (start + 550) % 36000
    tick = (65400 + round(i * 2.4)) % 65536
    buf = bytearray(struct.pack("<BBHH", 0x54, 0x2C, 2500, start))
    for j in range(12):
        mm = distance
        if distance == 1000:
            mm = {0: 0, 1: 20, 2: 9000, 3: 450}.get(j, distance)
        buf.extend(struct.pack("<HB", mm, j + 1))
    buf.extend(struct.pack("<HH", end, tick))
    return bytes(buf) + bytes([crc8(buf)])


def stream(n):
    return b"".join(packet(i) for i in range(n))


class TestLidar(unittest.TestCase):
    def test_real_packet_and_resync(self):
        raw = bytes.fromhex(
            "542cb6096322c70363c60340bb0317b70328b9033bbb034fbb0363bb036cbd03"
            "6cbf0367c70365cb0362cc2433d611")
        self.assertEqual(crc8(START[:-1]), START[-1])
        self.assertEqual(crc8(raw[:-1]), raw[-1])
        decoder = Lidar()
        for byte in b"junk\x54\x1f\x00\x00\x00\x41" + raw[:-1] + b"\x00" + raw:
            self.assertEqual(decoder.feed(bytes([byte])), [])
        self.assertEqual((decoder.packets, decoder.crc_errors), (1, 1))
        decoder.feed(b"x" * 10000 + b"\x54")
        self.assertEqual(decoder.buffer, b"\x54")

    def test_wrap_grid_and_range_filter(self):
        decoder = Lidar(bins=720)
        self.assertEqual(decoder.feed(stream(60)), [])
        scan, = decoder.feed(packet(60))
        self.assertAlmostEqual(scan.period, 0.144)
        self.assertTrue(0 < scan.age < 0.003)
        self.assertEqual(len(scan.ranges), 720)
        self.assertTrue(all(math.isnan(scan.ranges[i]) for i in (-1, -2, 0)))
        self.assertEqual((scan.ranges[-3], scan.intensities[-3]), (0.45, 4))
        ccw, = Lidar(bins=720, clockwise=False).feed(stream(61))
        self.assertAlmostEqual(ccw.age - scan.age, scan.period * 719 / 720)
        self.assertEqual(ccw.ranges[2], scan.ranges[-3])

    def test_nearest_collision_and_read_chunking(self):
        data = stream(121)
        decoder = Lidar(bins=180)
        first, second = decoder.feed(data)
        self.assertEqual(first.ranges[-1], 0.45)
        self.assertEqual(first.intensities[-1], 4)
        self.assertAlmostEqual(first.age - second.age, 0.144)
        chunked = Lidar(bins=180)
        scans = [s for i in range(0, len(data), 19) for s in chunked.feed(data[i:i+19])]
        self.assertEqual([s.ranges for s in scans], [first.ranges, second.ranges])

    def test_missing_packet_and_crc_do_not_bridge_partial_turns(self):
        for broken in (b"", packet(35)[:-1] + bytes([packet(35)[-1] ^ 1])):
            decoder = Lidar()
            data = stream(35) + broken + b"".join(packet(i) for i in range(36, 121))
            self.assertEqual(len(decoder.feed(data)), 1)
            self.assertEqual(decoder.dropped, 1)
            self.assertEqual(decoder.crc_errors, int(bool(broken)))

    def test_adjacent_packet_overlap_is_bounded(self):
        for overlap, expected in ((2, 2), (3, 1), (550, 1)):
            # Previous packet ends 0.50 degrees before the nominal start.
            buf = bytearray(packet(35))
            start = struct.unpack_from("<H", buf, 4)[0]
            struct.pack_into("<H", buf, 4, start - 50 - overlap)
            buf[-1] = crc8(buf[:-1])
            decoder = Lidar()
            data = stream(35) + buf + b"".join(packet(i) for i in range(36, 121))
            self.assertEqual(len(decoder.feed(data)), expected)
            self.assertEqual(decoder.dropped, 2 - expected)

    def test_no_returns_and_reset(self):
        decoder = Lidar()
        self.assertEqual(decoder.feed(b"".join(packet(i, 0) for i in range(61))), [])
        decoder.reset()
        self.assertEqual(decoder.feed(stream(50)), [])
        decoder.reset()
        self.assertEqual(decoder.feed(b"".join(packet(i) for i in range(50, 90))), [])

    def test_bad_parameters(self):
        for settings in ({"bins": 0}, {"range_min": -1.0}, {"range_max": math.inf}):
            with self.assertRaises(ValueError):
                Lidar(**settings)
