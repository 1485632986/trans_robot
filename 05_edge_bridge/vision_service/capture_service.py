"""边缘视觉定点抓拍服务（防串图、元数据追溯、无设备显式失败）。

设计约束：
1. mode="v4l2"：调用 OpenCV 或 ffmpeg 读取真实 USB 摄像头单帧 JPEG；
   设备缺失或抓帧失败时返回 capture_ok=False 与明确 error，绝不伪造图片；
2. mode="synthetic_test"：仅用于离线/台架联调，显式标记 is_simulated=True，
   输出合法 JPEG 与独立 JSON 元数据；
3. 每次采集生成唯一 media_id（包含 task_id/run_id/point_id/序号/随机后缀），
   落盘独立 .jpg 与 .json 元数据（含 SHA-256、字节数、时间戳），彻底避免多点覆盖与串图。
"""

import base64
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import threading
from typing import Any, Dict, Optional, Tuple
import uuid

# 1x1 合法基线 JPEG（用于在无 Pillow 环境下仍生成合法可解码的测试 JPEG）
_TINY_JPEG_B64 = (
    "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP/////////////////////////////////////////"
    "/////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA="
)


def is_valid_jpeg(data: bytes, min_bytes: int = 128) -> bool:
    """校验 JPEG 魔数与最小长度。"""
    return (
        isinstance(data, (bytes, bytearray))
        and len(data) >= min_bytes
        and data[:2] == b"\xff\xd8"
        and data[-2:] == b"\xff\xd9"
    )


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _build_synthetic_jpeg(label: str) -> bytes:
    """生成带点位标注的合法测试 JPEG（优先 Pillow，缺省时用内嵌合法 JPEG + COM 注释段）。"""
    try:
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (640, 360), color=(32, 48, 64))
        draw = ImageDraw.Draw(img)
        draw.rectangle([16, 16, 624, 344], outline=(100, 190, 255), width=3)
        draw.text((32, 36), f"SIMULATED CAPTURE: {label}", fill=(240, 248, 255))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    except ImportError:
        base = base64.b64decode(_TINY_JPEG_B64)
        if base[-2:] != b"\xff\xd9":
            base = base + b"\xff\xd9"
        # 插入 JPEG COM (FF FE) 段记录标识并确保字节数 > 256，保持严格合法结构
        note = f"SIMULATED:{label}".ljust(256, " ").encode("utf-8")[:1024]
        length = len(note) + 2
        com_segment = b"\xff\xfe" + length.to_bytes(2, "big") + note
        return base[:2] + com_segment + base[2:]


@dataclass(frozen=True)
class CaptureResult:
    """单次定点采集结果与防串图追溯字段。"""

    task_id: str
    run_id: str
    point_id: str
    capture_ok: bool
    capture_ts: str
    media_id: Optional[str] = None
    image_uri: Optional[str] = None
    metadata_path: Optional[str] = None
    jpeg_bytes: int = 0
    sha256: str = ""
    is_simulated: bool = False
    error: str = ""

    def to_mission_event(self) -> Dict[str, Any]:
        """转换为 bot_mission 节点 /mission/event 与 /vision/capture_result 兼容载荷。"""
        data = asdict(self)
        data["event"] = "capture_result"
        return data


class VisionCaptureService:
    """边缘视觉抓拍服务（线程安全、防串图、显式失败语义）。"""

    def __init__(
        self,
        output_dir: Path,
        *,
        mode: str = "v4l2",
        device: str = "/dev/video0",
    ) -> None:
        if mode not in ("v4l2", "synthetic_test"):
            raise ValueError(f"不支持的采集模式: {mode}")
        self.output_dir = Path(output_dir)
        self.mode = mode
        self.device = str(device)
        self._lock = threading.Lock()
        self._seq = 0
        self._issued_media_ids = set()

    def _next_media_id(self, task_id: str, run_id: str, point_id: str) -> str:
        with self._lock:
            self._seq += 1
            seq = self._seq
            while True:
                mid = f"{task_id}_{run_id}_{point_id}_{seq:03d}_{uuid.uuid4().hex[:6]}"
                if mid not in self._issued_media_ids:
                    self._issued_media_ids.add(mid)
                    return mid

    def _capture_v4l2_bytes(self) -> Tuple[bool, bytes, str]:
        dev_path = Path(self.device)
        if not dev_path.exists():
            return False, b"", f"camera_device_missing:{self.device}"

        # 优先使用 OpenCV 采集单帧
        try:
            import cv2  # type: ignore

            cap = cv2.VideoCapture(self.device)
            try:
                if not cap.isOpened():
                    return False, b"", f"camera_open_failed:{self.device}"
                ok, frame = cap.read()
                if not ok or frame is None:
                    return False, b"", f"camera_read_failed:{self.device}"
                enc_ok, buf = cv2.imencode(".jpg", frame)
                if not enc_ok:
                    return False, b"", "jpeg_encode_failed"
                return True, bytes(buf.tobytes()), ""
            finally:
                cap.release()
        except ImportError:
            pass

        # 退化使用 ffmpeg 单帧抓取
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            return False, b"", "camera_backend_unavailable:need_opencv_or_ffmpeg"
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "v4l2",
                "-i",
                self.device,
                "-frames:v",
                "1",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-",
            ],
            capture_output=True,
            timeout=5.0,
        )
        if proc.returncode != 0 or not is_valid_jpeg(proc.stdout):
            return False, b"", f"ffmpeg_capture_failed:rc={proc.returncode}"
        return True, proc.stdout, ""

    def capture_for_point(self, task_id: str, run_id: str, point_id: str) -> CaptureResult:
        """执行单点抓拍并写入独立 JPEG 与 JSON 元数据文件。"""
        tid = str(task_id).strip()
        rid = str(run_id).strip()
        pid = str(point_id).strip()
        ts = _utc_now_iso()
        if not tid or not rid or not pid:
            return CaptureResult(
                task_id=tid,
                run_id=rid,
                point_id=pid,
                capture_ok=False,
                capture_ts=ts,
                is_simulated=(self.mode == "synthetic_test"),
                error="invalid_trace_identifiers",
            )

        is_sim = self.mode == "synthetic_test"
        if is_sim:
            jpeg = _build_synthetic_jpeg(f"{tid}/{rid}/{pid}/{ts}")
            err = ""
            ok = is_valid_jpeg(jpeg)
        else:
            ok, jpeg, err = self._capture_v4l2_bytes()

        if not ok or not is_valid_jpeg(jpeg):
            return CaptureResult(
                task_id=tid,
                run_id=rid,
                point_id=pid,
                capture_ok=False,
                capture_ts=ts,
                is_simulated=is_sim,
                error=err or "invalid_jpeg_output",
            )

        self.output_dir.mkdir(parents=True, exist_ok=True)
        media_id = self._next_media_id(tid, rid, pid)
        jpg_path = self.output_dir / f"{media_id}.jpg"
        meta_path = self.output_dir / f"{media_id}.json"
        digest = hashlib.sha256(jpeg).hexdigest()
        jpg_path.write_bytes(jpeg)

        meta = {
            "task_id": tid,
            "run_id": rid,
            "point_id": pid,
            "capture_ts": ts,
            "media_id": media_id,
            "image_uri": f"file://{jpg_path.resolve()}",
            "jpeg_bytes": len(jpeg),
            "sha256": digest,
            "is_simulated": is_sim,
            "mode": self.mode,
            "device": self.device if not is_sim else "synthetic",
        }
        meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        return CaptureResult(
            task_id=tid,
            run_id=rid,
            point_id=pid,
            capture_ok=True,
            capture_ts=ts,
            media_id=media_id,
            image_uri=f"file://{jpg_path.resolve()}",
            metadata_path=str(meta_path.resolve()),
            jpeg_bytes=len(jpeg),
            sha256=digest,
            is_simulated=is_sim,
            error="",
        )
