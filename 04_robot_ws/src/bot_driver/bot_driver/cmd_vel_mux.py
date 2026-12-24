"""多源速度指令优先级仲裁与平滑限幅核心（零 ROS 依赖，借鉴 twist_mux + nav2_velocity_smoother）。

设计要点：
- 控制权唯一：同一时刻仅允许优先级最高且未超时的输入源生效；
- 优先级顺序默认：estop_lock (100) > teleop (50, timeout=0.4s) > nav (10, timeout=0.5s)；
- 切源保护：从高优先级切回低优先级时输出至少 1 帧零速度缓冲，防止速度跳变；
- 加减速斜坡：一阶加速度/减速度限幅，保护 57 步进电机防丢步。
"""

from dataclasses import dataclass
import math
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class SourceConfig:
    """单个速度输入源的配置。"""

    name: str
    priority: int
    timeout_s: float


@dataclass
class _SourceSample:
    linear_x: float = 0.0
    angular_z: float = 0.0
    stamp_mono: float = -1e9


@dataclass(frozen=True)
class MuxOutput:
    """仲裁与平滑后的输出快照。"""

    linear_x: float
    angular_z: float
    active_source: str
    estop_locked: bool


class CmdVelMux:
    """多源速度仲裁器与一阶斜坡平滑器。"""

    def __init__(
        self,
        *,
        sources: Optional[Tuple[SourceConfig, ...]] = None,
        max_linear_mps: float = 0.50,
        max_angular_rps: float = 1.00,
        max_acc_x: float = 0.50,
        max_dec_x: float = 0.80,
        max_acc_w: float = 1.20,
        max_dec_w: float = 1.80,
    ) -> None:
        if sources is None:
            sources = (
                SourceConfig(name="teleop", priority=50, timeout_s=0.40),
                SourceConfig(name="nav", priority=10, timeout_s=0.50),
            )
        self._configs: Dict[str, SourceConfig] = {cfg.name: cfg for cfg in sources}
        self._ordered = sorted(sources, key=lambda c: c.priority, reverse=True)
        self._samples: Dict[str, _SourceSample] = {cfg.name: _SourceSample() for cfg in sources}

        self.max_linear_mps = abs(float(max_linear_mps))
        self.max_angular_rps = abs(float(max_angular_rps))
        self.max_acc_x = abs(float(max_acc_x))
        self.max_dec_x = abs(float(max_dec_x))
        self.max_acc_w = abs(float(max_acc_w))
        self.max_dec_w = abs(float(max_dec_w))

        self.estop_locked: bool = False
        self._last_source: str = "idle"
        self._cur_v: float = 0.0
        self._cur_w: float = 0.0
        self._last_step_mono: Optional[float] = None

    def set_estop_lock(self, locked: bool) -> None:
        """设置最高优先级急停锁存；锁存瞬间立即清零内部平滑速度。"""
        self.estop_locked = bool(locked)
        if self.estop_locked:
            self._cur_v = 0.0
            self._cur_w = 0.0
            self._last_source = "estop_lock"

    def update_source(
        self,
        source_name: str,
        linear_x: float,
        angular_z: float,
        now_mono: float,
    ) -> None:
        """写入指定源的最新期望速度；非法 NaN/Inf 自动丢弃。"""
        if source_name not in self._configs:
            raise KeyError(f"未知速度输入源: {source_name}")
        if not (math.isfinite(linear_x) and math.isfinite(angular_z)):
            return
        v = max(-self.max_linear_mps, min(self.max_linear_mps, float(linear_x)))
        w = max(-self.max_angular_rps, min(self.max_angular_rps, float(angular_z)))
        self._samples[source_name] = _SourceSample(linear_x=v, angular_z=w, stamp_mono=float(now_mono))

    def _select_active(self, now_mono: float) -> Tuple[str, float, float]:
        if self.estop_locked:
            return "estop_lock", 0.0, 0.0
        for cfg in self._ordered:
            sample = self._samples[cfg.name]
            if now_mono - sample.stamp_mono <= cfg.timeout_s:
                return cfg.name, sample.linear_x, sample.angular_z
        return "idle", 0.0, 0.0

    @staticmethod
    def _ramp(current: float, target: float, max_acc: float, max_dec: float, dt: float) -> float:
        delta = target - current
        if abs(delta) <= 1e-9:
            return target
        # 同向增速按 max_acc，减速或反向按 max_dec
        increasing = (current * target >= 0.0) and (abs(target) > abs(current))
        rate = max_acc if increasing else max_dec
        step = max(0.0, rate * dt)
        if abs(delta) <= step:
            return target
        return current + math.copysign(step, delta)

    def step(self, now_mono: float) -> MuxOutput:
        """按当前时刻执行一次优先级仲裁与斜坡平滑。"""
        now = float(now_mono)
        dt = 0.05 if self._last_step_mono is None else max(0.0, min(0.25, now - self._last_step_mono))
        self._last_step_mono = now

        if self.estop_locked:
            self._cur_v = 0.0
            self._cur_w = 0.0
            self._last_source = "estop_lock"
            return MuxOutput(0.0, 0.0, "estop_lock", True)

        active, target_v, target_w = self._select_active(now)

        # 高优先级源切换到更低优先级源（如 teleop -> nav）时，先插 1 帧零速缓冲防止跳变
        prev_prio = self._configs[self._last_source].priority if self._last_source in self._configs else -1
        curr_prio = self._configs[active].priority if active in self._configs else -1
        if prev_prio > curr_prio and curr_prio >= 0:
            self._cur_v = 0.0
            self._cur_w = 0.0
            self._last_source = active
            return MuxOutput(0.0, 0.0, f"handoff->{active}", False)

        self._cur_v = self._ramp(self._cur_v, target_v, self.max_acc_x, self.max_dec_x, dt)
        self._cur_w = self._ramp(self._cur_w, target_w, self.max_acc_w, self.max_dec_w, dt)
        self._last_source = active
        return MuxOutput(
            linear_x=round(self._cur_v, 4),
            angular_z=round(self._cur_w, 4),
            active_source=active,
            estop_locked=False,
        )
