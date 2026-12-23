#!/usr/bin/env python3
# Copyright 2026 sim_core maintainers
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Visible-light camera pipeline: /cam_visible/image_raw -> RTSP + JPEG.

- Accepts rgb8 / bgr8 / mono8 sensor_msgs/Image (numpy conversion, no
  cv_bridge dependency); unsupported encodings are warned once and dropped.
- Frames are piped to an ffmpeg subprocess that publishes
  rtsp://media:8554/cam_visible with H.264 (libx264 ultrafast + zerolatency,
  800 kbit/s, GOP 15). Frame writes are throttled to 15 fps and resized to
  the fixed 640x480 rawvideo input format.
- If ffmpeg is not available (or dies at runtime) the node degrades to
  JPEG-only mode with a single warning.
- Writes <snapshots_dir>/latest_visible.jpg at most 1 Hz (overwrite).
- On /sim/snapshot_request ({"point","task_id"}) writes {point}_{ts}.jpg and
  publishes /sim/snapshot_saved {"path","point","task_id"}.
"""

import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import rclpy
from PIL import Image as PilImage
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import String

from .common import decode_msg, encode_msg, load_scene, now_ms, ros_topic

STREAM_WIDTH = 640
STREAM_HEIGHT = 480
STREAM_FPS = 30              # matches the camera sensor update_rate in the xacro
MIN_JPG_INTERVAL_S = 0.5     # 2 Hz overwrite of latest_visible.jpg
JPG_QUALITY = 90
SUPPORTED_ENCODINGS = ('bgr8', 'rgb8', 'mono8')


class CameraStreamer(Node):
    """Gazebo camera -> ffmpeg/RTSP publisher + snapshot writer."""

    def __init__(self) -> None:
        super().__init__('camera_streamer')
        scene = load_scene()
        self.snapshots_dir = Path(str(scene.get('snapshots_dir', '/ros_ws/snapshots')))
        self.rtsp_url = str(scene.get('video_rtsp', 'rtsp://media:8554/cam_visible'))

        self.pub_saved = self.create_publisher(
            String, ros_topic(scene, 'snapshot_saved', '/sim/snapshot_saved'), 10)
        self.create_subscription(
            Image, ros_topic(scene, 'camera_image', '/cam_visible/image_raw'),
            self._on_image, qos_profile_sensor_data)
        self.create_subscription(
            String, ros_topic(scene, 'snapshot_request', '/sim/snapshot_request'),
            self._on_snapshot_request, 10)

        self.last_frame = None            # latest BGR uint8 ndarray (h, w, 3)
        self.last_stream_write = 0.0
        self.last_jpg_write = 0.0
        self.ffmpeg_proc = None
        self.ffmpeg_failed = False        # set once, streaming disabled for good
        self.warned_encoding = False
        self.jpg_error_warned = False

        self._start_ffmpeg()
        self.get_logger().info(
            f'camera_streamer ready: rtsp={self.rtsp_url} dir={self.snapshots_dir}')

    # ------------------------------------------------------------------ #
    # ffmpeg RTSP publisher                                              #
    # ------------------------------------------------------------------ #
    def _start_ffmpeg(self) -> None:
        if shutil.which('ffmpeg') is None:
            self.ffmpeg_failed = True
            self.get_logger().warn(
                'ffmpeg not found on PATH: RTSP streaming disabled, '
                'falling back to JPEG-only snapshots')
            return
        command = [
            'ffmpeg', '-hide_banner', '-loglevel', 'error',
            '-f', 'rawvideo', '-pix_fmt', 'bgr24',
            '-s', f'{STREAM_WIDTH}x{STREAM_HEIGHT}',
            '-r', str(STREAM_FPS), '-i', '-',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-tune', 'zerolatency',
            '-b:v', '1200k', '-g', str(STREAM_FPS), '-pix_fmt', 'yuv420p',
            '-rtsp_transport', 'tcp', '-f', 'rtsp', self.rtsp_url,
        ]
        try:
            self.ffmpeg_proc = subprocess.Popen(
                command, stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.get_logger().info(f'ffmpeg started -> {self.rtsp_url}')
        except OSError as exc:
            self.ffmpeg_failed = True
            self.get_logger().warn(f'ffmpeg failed to start ({exc}); JPEG-only mode')

    def _mark_ffmpeg_dead(self) -> None:
        """Disable streaming after a broken pipe; keep the JPEG path alive."""
        if self.ffmpeg_failed:
            return
        self.ffmpeg_failed = True
        try:
            if self.ffmpeg_proc is not None:
                self.ffmpeg_proc.terminate()
        except OSError:
            pass
        self.ffmpeg_proc = None
        self.get_logger().warn(
            'ffmpeg pipe broken: RTSP streaming disabled, JPEG-only mode')

    # ------------------------------------------------------------------ #
    # Frame ingestion                                                    #
    # ------------------------------------------------------------------ #
    def _on_image(self, img: Image) -> None:
        bgr = self._image_to_bgr(img)
        if bgr is None:
            return
        self.last_frame = bgr
        now = time.monotonic()

        # RTSP stream: throttle frame writes to the 15 fps rawvideo rate.
        if (not self.ffmpeg_failed and self.ffmpeg_proc is not None
                and now - self.last_stream_write >= 1.0 / STREAM_FPS):
            try:
                self.ffmpeg_proc.stdin.write(self._resize_for_stream(bgr).tobytes())
                self.last_stream_write = now
            except (BrokenPipeError, OSError, ValueError):
                self._mark_ffmpeg_dead()

        # Latest visible-light JPEG, at most 1 Hz.
        if now - self.last_jpg_write >= MIN_JPG_INTERVAL_S:
            self._save_jpg(self.snapshots_dir / 'latest_visible.jpg', bgr)
            self.last_jpg_write = now

    def _image_to_bgr(self, img: Image):
        """Convert sensor_msgs/Image (rgb8/bgr8/mono8) to a BGR ndarray."""
        encoding = img.encoding
        if encoding not in SUPPORTED_ENCODINGS:
            if not self.warned_encoding:
                self.warned_encoding = True
                self.get_logger().warn(f'unsupported image encoding {encoding!r}: dropped')
            return None
        channels = 1 if encoding == 'mono8' else 3
        try:
            raw = np.frombuffer(memoryview(img.data), dtype=np.uint8)
        except TypeError:  # very old rclpy: copy instead
            raw = np.frombuffer(bytes(img.data), dtype=np.uint8)
        row_bytes = img.width * channels
        if img.step == row_bytes:
            frame = raw[:img.height * row_bytes].reshape(img.height, img.width, channels)
        else:  # row padding: slice each row explicitly
            rows = [raw[row * img.step: row * img.step + row_bytes]
                    for row in range(img.height)]
            frame = np.vstack(rows).reshape(img.height, img.width, channels)
        if encoding == 'rgb8':
            frame = frame[:, :, ::-1]
        elif encoding == 'mono8':
            frame = np.repeat(frame, 3, axis=2)
        return np.ascontiguousarray(frame, dtype=np.uint8)

    def _resize_for_stream(self, bgr: np.ndarray) -> np.ndarray:
        """Resize any frame to the fixed 640x480 rawvideo input size."""
        if bgr.shape == (STREAM_HEIGHT, STREAM_WIDTH, 3):
            return bgr
        rgb = np.ascontiguousarray(bgr[:, :, ::-1])
        resized = PilImage.fromarray(rgb).resize(
            (STREAM_WIDTH, STREAM_HEIGHT), PilImage.BILINEAR)
        return np.ascontiguousarray(np.asarray(resized)[:, :, ::-1])

    # ------------------------------------------------------------------ #
    # JPEG writing                                                       #
    # ------------------------------------------------------------------ #
    def _save_jpg(self, path: Path, bgr: np.ndarray) -> bool:
        rgb = np.ascontiguousarray(bgr[:, :, ::-1])
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            PilImage.fromarray(rgb).save(path, 'JPEG', quality=JPG_QUALITY)
            self.jpg_error_warned = False
            return True
        except OSError as exc:
            if not self.jpg_error_warned:
                self.jpg_error_warned = True
                self.get_logger().warn(f'cannot write snapshot {path}: {exc}')
            return False

    def _on_snapshot_request(self, msg: String) -> None:
        request = decode_msg(msg.data) or {}
        if self.last_frame is None:
            self.get_logger().warn('snapshot request before first camera frame: dropped')
            return
        point = str(request.get('point') or 'unknown')
        path = self.snapshots_dir / f'{point}_{now_ms()}.jpg'
        if not self._save_jpg(path, self.last_frame):
            return
        payload = {
            'path': str(path),
            'point': point,
            'task_id': request.get('task_id'),
        }
        out = String()
        out.data = encode_msg(payload)
        self.pub_saved.publish(out)
        self.get_logger().info(f'snapshot saved: {path}')

    def destroy_node(self) -> bool:
        if self.ffmpeg_proc is not None:
            try:
                self.ffmpeg_proc.stdin.close()
                self.ffmpeg_proc.terminate()
            except OSError:
                pass
            self.ffmpeg_proc = None
        return super().destroy_node()


def main(args=None) -> None:
    rclpy.init(args=args)
    node = CameraStreamer()
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
