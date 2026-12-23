"""Thread-safe in-memory task table.

The table is the gateway's view of inspection tasks. Entries are created by
POST /api/v1/tasks and updated by MQTT progress messages
(pt/robot/{id}/task/{task_id}/progress).
"""

import threading
import time
from typing import Any, Dict, List, Optional

# Lifecycle states carried by progress messages. "pending" is the state set
# locally when a task is created and before any progress arrives.
VALID_STATES = ("running", "done", "failed")


class TaskStore:
    """Dict of task records guarded by an RLock; safe for multi-thread use."""

    def __init__(self, max_tasks: int = 1000, max_cancelled: int = 5000):
        self._lock = threading.RLock()
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._max_tasks = max_tasks
        # Cancelled ids are remembered so late progress messages cannot
        # resurrect a task the platform deleted via DELETE /api/v1/tasks/{id}.
        self._cancelled: List[str] = []
        self._max_cancelled = max_cancelled

    # -- creation / removal ---------------------------------------------------

    def create(self, task_id: str, points: List[str]) -> Dict[str, Any]:
        """Register a new task in "pending" state and return a copy."""
        now = time.time()
        record = {
            "task_id": task_id,
            "points": list(points),
            "status": "pending",
            "created_at": now,
            "updated_at": now,
            "progress": 0.0,
            "current_point": None,
        }
        with self._lock:
            self._evict_if_full()
            self._tasks[task_id] = record
        return dict(record)

    def delete(self, task_id: str) -> bool:
        """Remove a task and remember it as cancelled. True if it existed."""
        with self._lock:
            existed = self._tasks.pop(task_id, None) is not None
            if existed:
                self._cancelled.append(task_id)
                if len(self._cancelled) > self._max_cancelled:
                    del self._cancelled[: len(self._cancelled) - self._max_cancelled]
            return existed

    # -- queries ----------------------------------------------------------------

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            task = self._tasks.get(task_id)
            return dict(task) if task is not None else None

    def list(self) -> List[Dict[str, Any]]:
        """All tasks ordered by creation time (oldest first)."""
        with self._lock:
            tasks = sorted(self._tasks.values(), key=lambda t: t.get("created_at", 0))
            return [dict(t) for t in tasks]

    def count(self) -> int:
        with self._lock:
            return len(self._tasks)

    # -- updates from MQTT --------------------------------------------------------

    def apply_progress(
        self,
        task_id: Optional[str],
        state: Optional[str],
        current_point: Any = None,
        progress: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Apply one progress message; return the updated record (or None).

        Unknown task ids are auto-created as stubs so the table stays truthful
        after a gateway restart while a task still runs on the robot. Ids that
        were cancelled locally are ignored (no resurrection).
        """
        if not task_id or state not in VALID_STATES:
            return None
        with self._lock:
            if task_id in self._cancelled:
                return None
            task = self._tasks.get(task_id)
            if task is None:
                task = {
                    "task_id": task_id,
                    "points": [],
                    "status": "pending",
                    "created_at": time.time(),
                    "updated_at": time.time(),
                    "progress": 0.0,
                    "current_point": None,
                }
                self._evict_if_full()
                self._tasks[task_id] = task
            task["status"] = state
            task["current_point"] = current_point if isinstance(current_point, str) else None
            if isinstance(progress, (int, float)) and not isinstance(progress, bool):
                task["progress"] = float(progress)
            task["updated_at"] = time.time()
            return dict(task)

    # -- internal -----------------------------------------------------------------

    def _evict_if_full(self) -> None:
        """Drop the oldest finished tasks when the table hits its cap."""
        if len(self._tasks) < self._max_tasks:
            return
        finished = [
            (t.get("created_at", 0), tid)
            for tid, t in self._tasks.items()
            if t.get("status") in ("done", "failed")
        ]
        for _, tid in sorted(finished):
            self._tasks.pop(tid, None)
            if len(self._tasks) < self._max_tasks:
                break
