"""STL-50B2 compatible measurements. Pure Python, no ROS or serial dependency."""

from dataclasses import dataclass
import math
import struct

START = bytes.fromhex("54 a0 04 00 00 00 00 5e")
HEADER = b"\x54\x2c"
PACKET_SIZE = 47
# 相邻包首尾允许的最大角度重叠（度）：覆盖实测 0.02°~0.05° 抖动，远小于单射线间隔 ~0.50°
MAX_PACKET_OVERLAP_DEG = 0.10


def crc8(data):
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ (0x4D if crc & 0x80 else 0)) & 0xFF
    return crc


@dataclass
class Scan:
    ranges: list
    intensities: list
    period: float
    # Age of ranges[0] relative to the last device timestamp in this read.
    age: float


class Lidar:
    """Parse arbitrary serial chunks and emit only continuous, complete turns."""

    def __init__(self, bins=600, range_min=0.05, range_max=8.0, clockwise=True):
        if not 36 <= bins <= 4096:
            raise ValueError("bins must be in [36, 4096]")
        if not 0 < range_min < range_max <= 65.535:
            raise ValueError("invalid range limits in metres")
        self.bins = bins
        self.range_min = range_min
        self.range_max = range_max
        self.clockwise = clockwise
        self.increment = math.tau / bins
        self.angle_min = -math.pi + self.increment / 2
        self.packets = self.crc_errors = self.dropped = self.boundary_overlaps = 0
        self.reset()

    def reset(self):
        self.buffer = bytearray()
        self._last_tick = None
        self._elapsed = 0.0
        self._last_phase = None
        self._start = None

    def _discard(self):
        if self._start is not None:
            self.dropped += 1
        self._last_phase = None
        self._start = None

    def feed(self, data):
        """Resynchronise after partial reads, auxiliary messages and CRC errors."""
        self.buffer.extend(data)
        scans = []
        while True:
            offset = self.buffer.find(HEADER)
            if offset == -1:
                # A split header can straddle reads.
                self.buffer[:] = b"\x54" if self.buffer.endswith(b"\x54") else b""
                break
            del self.buffer[:offset]
            if len(self.buffer) < PACKET_SIZE:
                break
            if crc8(self.buffer[:46]) != self.buffer[46]:
                self.crc_errors += 1
                self._discard()
                del self.buffer[:1]
                continue
            packet = self.buffer[:PACKET_SIZE]
            del self.buffer[:PACKET_SIZE]
            self.packets += 1
            self._decode(packet, scans)
        return [Scan(ranges, intensities, period, max(0.0, self._elapsed - first))
                for ranges, intensities, period, first in scans]

    def _decode(self, packet, scans):
        speed, start = struct.unpack_from("<HH", packet, 2)
        end, tick = struct.unpack_from("<HH", packet, 42)
        span = (end - start) % 36000
        if not speed or max(start, end) >= 36000 or not 0 < span < 1800:
            self._discard()
            return

        # 16-bit device milliseconds wrap every 65.536 s. Do not map these
        # to UNIX time. They measure turn length and latency within a read.
        dt = None
        if self._last_tick is not None:
            dt = (tick - self._last_tick) & 0xFFFF
            if dt > 30:
                self._discard()
            self._elapsed += dt / 1000.0
        self._last_tick = tick
        end_phase = (end / 100.0 + 180.0) % 360.0

        for k, (mm, confidence) in enumerate(struct.iter_unpack("<HB", packet[6:42])):
            # Cut at the rear, so ROS angles are ordered from -pi to +pi.
            phase = ((start + span * k / 11) / 100.0 + 180.0) % 360.0
            if self._last_phase is not None:
                step = (phase - self._last_phase) % 360.0
                overlap = (self._last_phase - phase) % 360.0
                end_advance = (end_phase - self._last_phase) % 360.0
                # 相邻包边界四重有界守卫：仅包首射线、回退 <= 0.10°、设备时间正常推进 (0 < dt <= 30ms)、
                # 且本包尾角明显前进 (0.10° < end_advance < 18.0°)，防止整包重放、零时间重放与大幅回退。
                if (
                    k == 0
                    and 0.0 < overlap <= MAX_PACKET_OVERLAP_DEG + 1e-6
                    and dt is not None
                    and 0 < dt <= 30
                    and 0.10 < end_advance < 18.0
                ):
                    phase = self._last_phase
                    self.boundary_overlaps += 1
                elif step > 3.0:  # packet loss, backwards jump, replay, or stale data
                    self._discard()
                elif phase < self._last_phase:
                    # Estimate when the ray crossed the rear boundary.
                    degrees_left = span / 100.0 * (11 - k) / 11
                    boundary = self._elapsed - (degrees_left + phase) / speed
                    if self._start is not None:
                        self._finish(boundary, scans)
                    self._start = boundary
                    self._ranges = [math.nan] * self.bins
                    self._intensities = [0.0] * self.bins
            self._last_phase = phase
            distance = mm / 1000.0
            if self._start is None or not self.range_min <= distance <= self.range_max:
                continue
            index = int(phase * self.bins / 360.0)
            if self.clockwise:
                index = self.bins - 1 - index
            old = self._ranges[index]
            if math.isnan(old) or distance < old:
                self._ranges[index] = distance
                self._intensities[index] = float(confidence)

    def _finish(self, boundary, scans):
        period = boundary - self._start
        if not 0.04 <= period <= 0.4 or not any(map(math.isfinite, self._ranges)):
            self.dropped += 1
            return
        # ranges[0] is the last acquired bin for a clockwise scanner.
        half_bin = period / (2 * self.bins)
        first = boundary - half_bin if self.clockwise else self._start + half_bin
        scans.append((self._ranges, self._intensities, period, first))
