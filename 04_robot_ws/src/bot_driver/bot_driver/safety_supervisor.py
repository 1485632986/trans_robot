"""运行期激光近障与链路健康安全监督核心（零 ROS 依赖，借鉴 nav2_collision_monitor）。

安全设计原则：
1. 直接消费原始 /scan 极坐标，绕过 Nav2 代价地图延迟，对前向扇区（默认 ±35°）执行：
   - 停障区（<= stop_dist_m，默认 0.35 m）：阻断前进分量（linear_x > 0 -> 0.0），
     保留后退与受控原地转向脱困能力（可通过 allow_rotate_on_stop 控制）；
   - 减速区（stop_dist_m ~ slowdown_dist_m，默认 0.35 ~ 0.70 m）：线性缩放前进速度，
     最低限幅比例为 min_slowdown_ratio（默认 0.30）；
2. 链路健康监控：当 /scan 超时、MCU 未连接或 MCU 状态报 fault/estop 时，
   强制输出零速度并触发一次性 stop_latch（需显式 resume 才能恢复，绝不自动恢复运动）。
"""

from dataclasses import dataclass
import math
from typing import Iterable, Optional


@dataclass(frozen=True)
class SafetyDecision:
    """安全监督器单步输出。"""

    linear_x: float
    angular_z: float
    zone: str  # clear / slowdown / stop_obstacle / latched_fault
    front_min_m: Optional[float]
    trigger_mcu_stop: bool
    reason: str
    latched: bool


class SafetySupervisor:
    """运行期激光避障与链路安全监督器。"""

    def __init__(
        self,
        *,
        front_half_angle_deg: float = 35.0,
        stop_dist_m: float = 0.35,
        slowdown_dist_m: float = 0.70,
        min_slowdown_ratio: float = 0.30,
        scan_timeout_s: float = 0.60,
        mcu_timeout_s: float = 1.00,
        allow_rotate_on_stop: bool = True,
        min_valid_range_m: float = 0.08,
    ) -> None:
        if stop_dist_m <= 0.0 or slowdown_dist_m <= stop_dist_m:
            raise ValueError("必须满足 0 < stop_dist_m < slowdown_dist_m")
        self.front_half_angle_rad = math.radians(abs(float(front_half_angle_deg)))
        self.stop_dist_m = float(stop_dist_m)
        self.slowdown_dist_m = float(slowdown_dist_m)
        self.min_slowdown_ratio = max(0.05, min(1.0, float(min_slowdown_ratio)))
        self.scan_timeout_s = float(scan_timeout_s)
        self.mcu_timeout_s = float(mcu_timeout_s)
        self.allow_rotate_on_stop = bool(allow_rotate_on_stop)
        self.min_valid_range_m = float(min_valid_range_m)

        self.last_scan_mono: Optional[float] = None
        self.front_min_m: Optional[float] = None
        self.last_mcu_mono: Optional[float] = None
        self.mcu_connected: bool = False
        self.mcu_state: str = "unknown"
        self.mcu_fault_code: str = "none"

        self.latched: bool = False
        self.latch_reason: str = ""
        self._stop_sent_for_latch: bool = False
        # 启动防死锁：在首次同时收到 /scan 与 /mcu/connected=true 之前保持 arming 零速，
        # 不提前发送 /mcu/stop 毒化 mcu_bridge_node 初始握手。
        self._armed: bool = False

    def update_scan(
        self,
        ranges: Iterable[float],
        angle_min: float,
        angle_increment: float,
        range_min: float,
        range_max: float,
        now_mono: float,
    ) -> Optional[float]:
        """更新一帧极坐标扫描，计算前向扇区最小有效障碍距离。"""
        self.last_scan_mono = float(now_mono)
        min_r: Optional[float] = None
        lo = max(float(range_min), self.min_valid_range_m)
        hi = float(range_max)
        for idx, r in enumerate(ranges):
            if not math.isfinite(r) or r < lo or r > hi:
                continue
            ang = angle_min + idx * angle_increment
            # 归一化到 [-pi, pi]
            ang = math.atan2(math.sin(ang), math.cos(ang))
            if abs(ang) <= self.front_half_angle_rad:
                if min_r is None or r < min_r:
                    min_r = float(r)
        self.front_min_m = min_r
        return min_r

    def update_mcu_connected(self, connected: bool, now_mono: float) -> None:
        self.mcu_connected = bool(connected)
        self.last_mcu_mono = float(now_mono)

    def update_mcu_status(self, payload: dict, now_mono: float) -> None:
        self.last_mcu_mono = float(now_mono)
        self.mcu_state = str(payload.get("state", "unknown"))
        self.mcu_fault_code = str(payload.get("fault_code", "none"))
        if self.mcu_state in ("fault", "estop") or self.mcu_fault_code not in ("none", "", "software_stop"):
            self._enter_latch(f"mcu_fault:{self.mcu_state}/{self.mcu_fault_code}")

    def _enter_latch(self, reason: str) -> None:
        if not self.latched:
            self.latched = True
            self.latch_reason = reason
            self._stop_sent_for_latch = False

    def clear_latch(self) -> None:
        """仅在人工显式恢复时调用：解除锁存并重新进入 arming 待命期（等待雷达与 MCU 重新就绪，期间恒零速）。"""
        self.latched = False
        self.latch_reason = ""
        self._stop_sent_for_latch = False
        self._armed = False

    def evaluate(self, linear_x: float, angular_z: float, now_mono: float) -> SafetyDecision:
        """结合链路健康与前向障碍距离，输出安全限幅后的速度与急停触发标志。"""
        now = float(now_mono)
        v = float(linear_x) if math.isfinite(linear_x) else 0.0
        w = float(angular_z) if math.isfinite(angular_z) else 0.0

        # 0) 启动待命期：未首次就绪前恒输出零速且不提前触发 /mcu/stop
        if not self._armed:
            if self.last_scan_mono is not None and self.mcu_connected and not self.latched:
                self._armed = True
            elif not self.latched:
                reason = "waiting_scan" if self.last_scan_mono is None else "waiting_mcu_handshake"
                return SafetyDecision(
                    linear_x=0.0,
                    angular_z=0.0,
                    zone="arming",
                    front_min_m=self.front_min_m,
                    trigger_mcu_stop=False,
                    reason=reason,
                    latched=False,
                )

        # 1) 链路超时或 MCU 失联守卫：触发锁存并请求发送 /mcu/stop
        if self.last_scan_mono is None or (now - self.last_scan_mono) > self.scan_timeout_s:
            self._enter_latch("scan_timeout")
        elif self.last_mcu_mono is None or (now - self.last_mcu_mono) > self.mcu_timeout_s:
            self._enter_latch("mcu_timeout")
        elif not self.mcu_connected:
            self._enter_latch("mcu_disconnected")

        if self.latched:
            trigger = not self._stop_sent_for_latch
            self._stop_sent_for_latch = True
            return SafetyDecision(
                linear_x=0.0,
                angular_z=0.0,
                zone="latched_fault",
                front_min_m=self.front_min_m,
                trigger_mcu_stop=trigger,
                reason=self.latch_reason,
                latched=True,
            )

        # 2) 前向近障区域判定
        d = self.front_min_m
        if d is not None and d <= self.stop_dist_m:
            out_v = min(0.0, v)  # 严禁继续前进，允许后退脱困
            out_w = w if self.allow_rotate_on_stop else 0.0
            return SafetyDecision(
                linear_x=round(out_v, 4),
                angular_z=round(out_w, 4),
                zone="stop_obstacle",
                front_min_m=round(d, 4),
                trigger_mcu_stop=False,
                reason=f"front_obstacle_{d:.2f}m",
                latched=False,
            )

        if d is not None and d < self.slowdown_dist_m and v > 0.0:
            ratio = (d - self.stop_dist_m) / (self.slowdown_dist_m - self.stop_dist_m)
            scale = self.min_slowdown_ratio + (1.0 - self.min_slowdown_ratio) * ratio
            return SafetyDecision(
                linear_x=round(v * scale, 4),
                angular_z=round(w, 4),
                zone="slowdown",
                front_min_m=round(d, 4),
                trigger_mcu_stop=False,
                reason=f"slowdown_scale_{scale:.2f}",
                latched=False,
            )

        return SafetyDecision(
            linear_x=round(v, 4),
            angular_z=round(w, 4),
            zone="clear",
            front_min_m=round(d, 4) if d is not None else None,
            trigger_mcu_stop=False,
            reason="ok",
            latched=False,
        )
