"""巡检任务执行后端：支持仿真 REST API（sim_rest）与 Nav2 NavigateToPose Action（nav2）。

设计原则：
1. SimRestBackend 强制使用无代理 opener 访问内网仿真网关（避开失效本地代理）；
2. 抓拍 JPEG 严格校验 SOI（\\xff\\xd8）、EOI（\\xff\\xd9）及最小字节数，防止空文件/错误 HTML 伪装成图片；
3. Nav2ActionBackend 支持注入真实 rclpy ActionClient 或测试 Mock Client，
   对未知点位、目标被拒、超时、失败和取消全部显式返回 (ok=False, reason=...)。
"""

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any, Callable, Dict, Optional, Tuple
import urllib.error
import urllib.request
import uuid


def is_valid_jpeg(data: bytes, min_bytes: int = 1024) -> bool:
    """校验 JPEG 魔数与最小字节数。"""
    return (
        isinstance(data, (bytes, bytearray))
        and len(data) >= min_bytes
        and data[:2] == b"\xff\xd8"
        and data[-2:] == b"\xff\xd9"
    )


@dataclass(frozen=True)
class PointExecutionResult:
    """单点执行与抓拍结果。"""

    arrived: bool
    capture_ok: bool
    remote_task_id: Optional[str] = None
    media_id: Optional[str] = None
    image_uri: Optional[str] = None
    jpeg_bytes: int = 0
    sha256: str = ""
    is_simulated: bool = True
    error: str = ""
    elapsed_s: float = 0.0


class SimRestBackend:
    """对接 192.168.3.189 仿真网关 HTTP API 的执行后端。"""

    def __init__(
        self,
        base_url: str = "http://192.168.3.189:8000",
        timeout_s: float = 8.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = float(timeout_s)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _request(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, bytes]:
        url = f"{self.base_url}{path}"
        headers = {}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self.timeout_s) as resp:
                return int(resp.status), resp.read()
        except urllib.error.HTTPError as exc:
            err_body = exc.read() if exc.fp is not None else b""
            return int(exc.code), err_body

    def _json_request(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, Any]:
        code, raw = self._request(method, path, body=body)
        if not raw:
            return code, None
        try:
            return code, json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return code, raw.decode("utf-8", errors="replace")

    def health(self) -> Dict[str, Any]:
        code, data = self._json_request("GET", "/api/v1/health")
        if code != 200 or not isinstance(data, dict):
            raise RuntimeError(f"health 请求失败: HTTP {code} {data}")
        return data

    def list_tasks(self) -> list:
        code, data = self._json_request("GET", "/api/v1/tasks")
        if code != 200:
            raise RuntimeError(f"list_tasks 失败: HTTP {code} {data}")
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return list(data.get("tasks") or data.get("items") or [])
        return []

    def start_points(self, points: list, *, loop: bool = False) -> str:
        code, data = self._json_request(
            "POST",
            "/api/v1/tasks",
            body={"points": [str(p) for p in points], "loop": bool(loop)},
        )
        if code not in (200, 201, 202) or not isinstance(data, dict):
            raise RuntimeError(f"创建仿真任务失败: HTTP {code} {data}")
        task_id = data.get("task_id") or data.get("id")
        if not task_id:
            raise RuntimeError(f"仿真响应缺少 task_id: {data}")
        return str(task_id)

    def get_task(self, remote_task_id: str) -> Tuple[int, Any]:
        return self._json_request("GET", f"/api/v1/tasks/{remote_task_id}")

    def cancel_task(self, remote_task_id: str) -> int:
        code, _ = self._request("DELETE", f"/api/v1/tasks/{remote_task_id}")
        return code

    def debug_action(self, action: str, **kwargs: Any) -> Tuple[int, Any]:
        payload: Dict[str, Any] = {"action": str(action)}
        payload.update(kwargs)
        return self._json_request("POST", "/api/v1/debug", body=payload)

    def fetch_visible_jpeg(
        self,
        *,
        point_id: Optional[str] = None,
        min_bytes: int = 1024,
    ) -> bytes:
        path = "/api/v1/snapshot?cam=visible"
        if point_id:
            path = f"{path}&point={str(point_id).strip().upper()}"
        code, raw = self._request("GET", path)
        if code != 200:
            raise RuntimeError(f"抓拍失败: HTTP {code}")
        if not is_valid_jpeg(raw, min_bytes=min_bytes):
            raise RuntimeError(f"抓拍内容非有效 JPEG（len={len(raw)}）")
        return raw

    def execute_point(
        self,
        point_id: str,
        *,
        task_id: str,
        run_id: str,
        capture_dir: Path,
        cancel_check: Optional[Callable[[], bool]] = None,
        poll_interval_s: float = 0.5,
        max_wait_s: float = 90.0,
        min_jpeg_bytes: int = 1024,
    ) -> PointExecutionResult:
        """驱动仿真车抵达单个命名点，并抓拍保存带唯一标识的可见光 JPEG。"""
        t0 = time.monotonic()
        remote_id: Optional[str] = None
        try:
            remote_id = self.start_points([point_id], loop=False)
        except Exception as exc:
            return PointExecutionResult(
                arrived=False,
                capture_ok=False,
                is_simulated=True,
                error=f"start_failed:{exc}",
                elapsed_s=round(time.monotonic() - t0, 3),
            )

        deadline = t0 + float(max_wait_s)
        while time.monotonic() < deadline:
            if cancel_check is not None and cancel_check():
                try:
                    self.cancel_task(remote_id)
                except Exception:
                    pass
                return PointExecutionResult(
                    arrived=False,
                    capture_ok=False,
                    remote_task_id=remote_id,
                    is_simulated=True,
                    error="cancelled",
                    elapsed_s=round(time.monotonic() - t0, 3),
                )

            try:
                code, info = self.get_task(remote_id)
            except Exception as exc:
                return PointExecutionResult(
                    arrived=False,
                    capture_ok=False,
                    remote_task_id=remote_id,
                    is_simulated=True,
                    error=f"poll_error:{exc}",
                    elapsed_s=round(time.monotonic() - t0, 3),
                )

            if code == 404:
                return PointExecutionResult(
                    arrived=False,
                    capture_ok=False,
                    remote_task_id=remote_id,
                    is_simulated=True,
                    error="remote_task_not_found",
                    elapsed_s=round(time.monotonic() - t0, 3),
                )
            if code != 200 or not isinstance(info, dict):
                return PointExecutionResult(
                    arrived=False,
                    capture_ok=False,
                    remote_task_id=remote_id,
                    is_simulated=True,
                    error=f"poll_http_{code}",
                    elapsed_s=round(time.monotonic() - t0, 3),
                )

            status = str(info.get("status") or info.get("state") or "").lower()
            if status in ("done", "completed"):
                break
            if status in ("failed", "error", "cancelled", "canceled", "aborted"):
                return PointExecutionResult(
                    arrived=False,
                    capture_ok=False,
                    remote_task_id=remote_id,
                    is_simulated=True,
                    error=f"remote_status_{status}",
                    elapsed_s=round(time.monotonic() - t0, 3),
                )
            time.sleep(max(0.05, float(poll_interval_s)))
        else:
            try:
                self.cancel_task(remote_id)
            except Exception:
                pass
            return PointExecutionResult(
                arrived=False,
                capture_ok=False,
                remote_task_id=remote_id,
                is_simulated=True,
                error="point_timeout",
                elapsed_s=round(time.monotonic() - t0, 3),
            )

        # 已确认到达 -> 抓拍并落盘校验 JPEG
        try:
            jpeg = self.fetch_visible_jpeg(point_id=point_id, min_bytes=min_jpeg_bytes)
        except Exception as exc:
            return PointExecutionResult(
                arrived=True,
                capture_ok=False,
                remote_task_id=remote_id,
                is_simulated=True,
                error=f"capture_failed:{exc}",
                elapsed_s=round(time.monotonic() - t0, 3),
            )

        capture_dir = Path(capture_dir)
        capture_dir.mkdir(parents=True, exist_ok=True)
        media_id = f"{task_id}_{run_id}_{point_id}_{uuid.uuid4().hex[:6]}"
        jpg_path = capture_dir / f"{media_id}.jpg"
        jpg_path.write_bytes(jpeg)
        digest = hashlib.sha256(jpeg).hexdigest()
        return PointExecutionResult(
            arrived=True,
            capture_ok=True,
            remote_task_id=remote_id,
            media_id=media_id,
            image_uri=f"file://{jpg_path.resolve()}",
            jpeg_bytes=len(jpeg),
            sha256=digest,
            is_simulated=True,
            error="",
            elapsed_s=round(time.monotonic() - t0, 3),
        )


def _yaw_to_quat(yaw: float) -> Tuple[float, float, float, float]:
    half = float(yaw) * 0.5
    return (0.0, 0.0, math.sin(half), math.cos(half))


class Nav2ActionBackend:
    """Nav2 NavigateToPose Action 客户端封装（兼容注入 Mock ActionClient 单测）。"""

    def __init__(
        self,
        waypoints: Dict[str, Tuple[float, float, float]],
        *,
        action_client: Any = None,
        default_frame_id: str = "map",
    ) -> None:
        self.waypoints = {str(k): (float(v[0]), float(v[1]), float(v[2])) for k, v in waypoints.items()}
        self.action_client = action_client
        self.default_frame_id = str(default_frame_id)
        self._active_goal_handle: Any = None

    def build_goal_dict(self, point_id: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        if point_id not in self.waypoints:
            return False, f"unknown_waypoint:{point_id}", None
        x, y, yaw = self.waypoints[point_id]
        qx, qy, qz, qw = _yaw_to_quat(yaw)
        return True, "ok", {
            "frame_id": self.default_frame_id,
            "x": x,
            "y": y,
            "yaw": yaw,
            "qx": qx,
            "qy": qy,
            "qz": qz,
            "qw": qw,
        }

    def navigate_to_point(
        self,
        point_id: str,
        *,
        timeout_s: float = 60.0,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, str]:
        """向 Nav2 发送单点目标并阻塞等待终态；异常与取消均显式返回 False。"""
        ok, reason, goal_spec = self.build_goal_dict(point_id)
        if not ok or goal_spec is None:
            return False, reason
        if self.action_client is None:
            return False, "nav2_action_client_unavailable"

        # 若为自定义 Mock 客户端（提供 navigate(goal_spec, timeout_s=..., cancel_check=...)）
        if hasattr(self.action_client, "navigate"):
            return self.action_client.navigate(goal_spec, timeout_s=timeout_s, cancel_check=cancel_check)

        # 标准 rclpy ActionClient 路径
        if not self.action_client.wait_for_server(timeout_sec=min(5.0, float(timeout_s))):
            return False, "nav2_server_unavailable"

        try:
            from nav2_msgs.action import NavigateToPose
        except ImportError:
            return False, "nav2_msgs_not_installed"

        goal_msg = NavigateToPose.Goal()
        goal_msg.pose.header.frame_id = goal_spec["frame_id"]
        goal_msg.pose.pose.position.x = goal_spec["x"]
        goal_msg.pose.pose.position.y = goal_spec["y"]
        goal_msg.pose.pose.orientation.x = goal_spec["qx"]
        goal_msg.pose.pose.orientation.y = goal_spec["qy"]
        goal_msg.pose.pose.orientation.z = goal_spec["qz"]
        goal_msg.pose.pose.orientation.w = goal_spec["qw"]

        deadline = time.monotonic() + float(timeout_s)
        send_future = self.action_client.send_goal_async(goal_msg)
        while not send_future.done():
            if cancel_check is not None and cancel_check():
                return False, "cancelled_before_accept"
            if time.monotonic() >= deadline:
                return False, "send_goal_timeout"
            time.sleep(0.05)

        goal_handle = send_future.result()
        if goal_handle is None or not goal_handle.accepted:
            return False, "goal_rejected"

        self._active_goal_handle = goal_handle
        try:
            result_future = goal_handle.get_result_async()
            while not result_future.done():
                if cancel_check is not None and cancel_check():
                    self.cancel_active()
                    return False, "cancelled"
                if time.monotonic() >= deadline:
                    self.cancel_active()
                    return False, "nav_timeout"
                time.sleep(0.05)
            wrapped = result_future.result()
            status = getattr(wrapped, "status", None)
            # action_msgs.msg.GoalStatus.STATUS_SUCCEEDED == 4
            if status == 4:
                return True, "succeeded"
            return False, f"nav_status_{status}"
        finally:
            self._active_goal_handle = None

    def cancel_active(self) -> bool:
        handle = self._active_goal_handle
        if handle is not None and hasattr(handle, "cancel_goal_async"):
            handle.cancel_goal_async()
            return True
        if self.action_client is not None and hasattr(self.action_client, "cancel_active"):
            return bool(self.action_client.cancel_active())
        return False
