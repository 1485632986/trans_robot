"""巡检机器人任务编排有限状态机（零 ROS 依赖，借鉴 nav2_simple_commander 生命周期）。

核心业务与安全约束（对照 00_docs/06_commercialization_implementation_plan.md）：
1. 启动/重启默认 IDLE，绝不自动恢复历史未完成任务；
2. 重复 task_id 严格幂等去重，避免重复派单触发二次移动；
3. 到站成功与采集成功分开记录，每条结果强绑定 (task_id, run_id, point_id, capture_ts, media_id, is_simulated)，
   多点采集绝不覆盖或串图；
4. 取消任务（cancel）或急停/底盘故障（estop/fault）即时中断导航并输出 stop 请求，
   恢复后不自动续跑旧任务。
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional, Set
import uuid


class MissionState(str, Enum):
    IDLE = "idle"
    ACCEPTED = "accepted"
    NAVIGATING = "navigating"
    CAPTURING = "capturing"
    REPORTING = "reporting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ESTOPPED = "estopped"


@dataclass(frozen=True)
class PointCaptureRecord:
    """单点位巡检与采集证据记录（不可变，防止多点串图覆盖）。"""

    task_id: str
    run_id: str
    point_id: str
    arrived: bool
    capture_ok: bool
    capture_ts: str
    media_id: Optional[str] = None
    image_uri: Optional[str] = None
    is_simulated: bool = False
    error: str = ""


@dataclass
class MissionContext:
    """单次巡检任务运行上下文。"""

    task_id: str
    run_id: str
    points: List[str]
    current_index: int = 0
    state: MissionState = MissionState.ACCEPTED
    records: List[PointCaptureRecord] = field(default_factory=list)
    failure_reason: str = ""

    @property
    def current_point(self) -> Optional[str]:
        if 0 <= self.current_index < len(self.points):
            return self.points[self.current_index]
        return None

    @property
    def progress_pct(self) -> float:
        if not self.points:
            return 100.0
        done = sum(1 for r in self.records if r.arrived)
        return round(min(100.0, done * 100.0 / len(self.points)), 2)


@dataclass(frozen=True)
class TransitionResult:
    """状态机单次指令/事件响应结果。"""

    accepted: bool
    state: MissionState
    reason: str
    next_nav_point: Optional[str] = None
    cancel_nav: bool = False
    trigger_stop: bool = False


class MissionFSM:
    """单机器人巡检任务编排状态机。"""

    def __init__(self, robot_id: str = "r1") -> None:
        self.robot_id = str(robot_id)
        # 重启默认 IDLE，绝不恢复旧任务
        self.state: MissionState = MissionState.IDLE
        self.active: Optional[MissionContext] = None
        self.history: List[MissionContext] = []
        self._seen_task_ids: Set[str] = set()
        self._point_media_index: Dict[str, str] = {}

    @staticmethod
    def _utc_now_iso() -> str:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    def start_task(self, task_id: str, points: List[str]) -> TransitionResult:
        """受理新巡检任务；支持幂等去重与忙态拒绝。"""
        tid = str(task_id).strip()
        clean_pts = [str(p).strip() for p in points if str(p).strip()]
        if not tid or not clean_pts:
            return TransitionResult(False, self.state, "invalid_task_or_empty_points")
        if self.state == MissionState.ESTOPPED:
            return TransitionResult(False, self.state, "robot_estopped")
        if tid in self._seen_task_ids:
            return TransitionResult(False, self.state, "duplicate_task_id")
        if self.active is not None and self.state in (
            MissionState.ACCEPTED,
            MissionState.NAVIGATING,
            MissionState.CAPTURING,
            MissionState.REPORTING,
        ):
            return TransitionResult(False, self.state, f"busy_with:{self.active.task_id}")

        run_id = f"run-{uuid.uuid4().hex[:10]}"
        self._seen_task_ids.add(tid)
        self.active = MissionContext(task_id=tid, run_id=run_id, points=clean_pts, state=MissionState.NAVIGATING)
        self.state = MissionState.NAVIGATING
        return TransitionResult(
            accepted=True,
            state=self.state,
            reason="task_started",
            next_nav_point=self.active.current_point,
        )

    def on_nav_arrived(self, point_id: str) -> TransitionResult:
        """导航器报告到达当前目标点，转入定点采集阶段。"""
        if self.active is None or self.state != MissionState.NAVIGATING:
            return TransitionResult(False, self.state, "not_navigating")
        if point_id != self.active.current_point:
            return TransitionResult(False, self.state, f"point_mismatch:{point_id}!={self.active.current_point}")
        self.state = MissionState.CAPTURING
        self.active.state = self.state
        return TransitionResult(True, self.state, "arrived_start_capture")

    def on_nav_failed(self, point_id: str, reason: str) -> TransitionResult:
        """导航失败（如不可达/超时）：显式标记失败并停止，不伪装完成。"""
        if self.active is None or self.state != MissionState.NAVIGATING:
            return TransitionResult(False, self.state, "not_navigating")
        rec = PointCaptureRecord(
            task_id=self.active.task_id,
            run_id=self.active.run_id,
            point_id=point_id,
            arrived=False,
            capture_ok=False,
            capture_ts=self._utc_now_iso(),
            error=reason or "nav_failed",
        )
        self.active.records.append(rec)
        self.active.failure_reason = reason or "nav_failed"
        self.state = MissionState.FAILED
        self.active.state = self.state
        self.history.append(self.active)
        self.active = None
        return TransitionResult(True, self.state, f"nav_failed:{reason}", cancel_nav=True, trigger_stop=True)

    def on_capture_result(
        self,
        point_id: str,
        *,
        capture_ok: bool,
        media_id: Optional[str] = None,
        image_uri: Optional[str] = None,
        is_simulated: bool = False,
        error: str = "",
    ) -> TransitionResult:
        """记录单点采集结果（与到站分开记录，强校验防串图）并推进下一点或收尾。"""
        if self.active is None or self.state != MissionState.CAPTURING:
            return TransitionResult(False, self.state, "not_capturing")
        if point_id != self.active.current_point:
            return TransitionResult(False, self.state, f"capture_point_mismatch:{point_id}")
        if capture_ok and media_id:
            key = f"{self.active.run_id}:{media_id}"
            if key in self._point_media_index:
                return TransitionResult(False, self.state, f"duplicate_media_id_in_run:{media_id}")
            self._point_media_index[key] = point_id

        rec = PointCaptureRecord(
            task_id=self.active.task_id,
            run_id=self.active.run_id,
            point_id=point_id,
            arrived=True,
            capture_ok=bool(capture_ok),
            capture_ts=self._utc_now_iso(),
            media_id=media_id,
            image_uri=image_uri,
            is_simulated=bool(is_simulated),
            error="" if capture_ok else (error or "capture_failed"),
        )
        self.active.records.append(rec)
        self.active.current_index += 1

        if self.active.current_index < len(self.active.points):
            self.state = MissionState.NAVIGATING
            self.active.state = self.state
            return TransitionResult(
                True,
                self.state,
                "next_point",
                next_nav_point=self.active.current_point,
            )

        # 所有点位已走完：若存在采集失败则显式记录部分失败，不伪装 100% 采集成功
        any_cap_fail = any(not r.capture_ok for r in self.active.records)
        self.state = MissionState.FAILED if any_cap_fail else MissionState.COMPLETED
        self.active.state = self.state
        if any_cap_fail:
            self.active.failure_reason = "capture_failed_on_one_or_more_points"
        self.history.append(self.active)
        self.active = None
        return TransitionResult(True, self.state, "mission_finished")

    def cancel_task(self, task_id: Optional[str] = None, reason: str = "operator_cancel") -> TransitionResult:
        """业务取消：立即中断导航并请求停机，不与硬件急停混为一谈。"""
        if self.active is None:
            return TransitionResult(False, self.state, "no_active_task")
        if task_id and task_id != self.active.task_id:
            return TransitionResult(False, self.state, f"task_id_mismatch:{task_id}")
        self.active.failure_reason = reason
        self.state = MissionState.CANCELLED
        self.active.state = self.state
        self.history.append(self.active)
        self.active = None
        return TransitionResult(True, self.state, f"cancelled:{reason}", cancel_nav=True, trigger_stop=True)

    def on_estop_or_fault(self, reason: str = "estop") -> TransitionResult:
        """收到硬件/软件急停或底盘故障：立刻中止当前任务并锁存 ESTOPPED。"""
        if self.active is not None:
            self.active.failure_reason = f"estop:{reason}"
            self.active.state = MissionState.ESTOPPED
            self.history.append(self.active)
            self.active = None
        self.state = MissionState.ESTOPPED
        return TransitionResult(True, self.state, f"estopped:{reason}", cancel_nav=True, trigger_stop=True)

    def clear_estop_to_idle(self) -> TransitionResult:
        """人工确认现场安全后，从 ESTOPPED 回到 IDLE（绝不恢复已中止的旧任务）。"""
        if self.state != MissionState.ESTOPPED:
            return TransitionResult(False, self.state, "not_estopped")
        self.state = MissionState.IDLE
        return TransitionResult(True, self.state, "estop_cleared_idle")

    def telemetry_state_name(self) -> str:
        """映射为主仓 cloud_mqtt_schema.json 的 telemetry.state 枚举。"""
        if self.state in (MissionState.ACCEPTED, MissionState.NAVIGATING, MissionState.CAPTURING, MissionState.REPORTING):
            return "running"
        if self.state == MissionState.ESTOPPED:
            return "estop"
        if self.state == MissionState.FAILED:
            return "fault"
        return "idle"
