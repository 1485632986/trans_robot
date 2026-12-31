#!/usr/bin/env python3
"""RK3588 57-motor bench Web debugger (zero third-party web dependencies).

Supports:
- Read-only USB serial port enumeration (/api/ports, never opens serial).
- Safe explicit connect (/api/connect) requiring power_off_confirmed=true.
- Automatic firmware detection: J57 (1.0-jog, fixed 100 Hz) vs S57 (1.0-speed, variable Hz).
- Offline mock backends (mock_j57 / mock_s57) for UI preview and automated testing.
- Independent frontend heartbeat watchdog (auto-stops S57 if browser disconnects).
"""

from __future__ import annotations

import argparse
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, Optional

try:
    import serial  # type: ignore
    from serial.tools import list_ports  # type: ignore
except ImportError:
    serial = None
    list_ports = None

ROOT_DIR = Path(__file__).resolve().parent
INDEX_HTML = ROOT_DIR / "index.html"
J57_IDLE_RE = re.compile(rb"J57 ([0-9a-f]{8}) IDLE\r?\n?")
TARGET_VID = 0x1A86
TARGET_PID = 0x55D3
TARGET_SERIAL = "5D68165643"
HARD_MAX_HZ = 20000
HARD_MAX_ACCEL = 30000


def compute_kinematics(
    hz: float,
    pulses_per_motor_rev: float,
    gear_ratio: float,
    wheel_radius_m: float,
) -> Dict[str, float]:
    """Compute motor RPM, wheel RPM, and nominal linear speed from pulse frequency."""
    ppr = max(1.0, float(pulses_per_motor_rev))
    ratio = max(0.01, float(gear_ratio))
    radius = max(0.001, float(wheel_radius_m))
    motor_rpm = (float(hz) * 60.0) / ppr
    wheel_rpm = motor_rpm / ratio
    linear_mps = (wheel_rpm / 60.0) * (2.0 * math.pi * radius)
    return {
        "hz": round(float(hz), 2),
        "motor_rpm": round(motor_rpm, 3),
        "wheel_rpm": round(wheel_rpm, 3),
        "linear_mps": round(linear_mps, 4),
    }


def list_serial_ports_readonly() -> List[Dict[str, Any]]:
    """Read-only enumeration via pyserial; never opens any serial device."""
    if list_ports is None:
        return []
    result: List[Dict[str, Any]] = []
    for info in list_ports.comports():
        ser_num = (info.serial_number or "").upper()
        is_target = (
            info.vid == TARGET_VID
            and info.pid == TARGET_PID
            and ser_num == TARGET_SERIAL
        )
        result.append(
            {
                "device": info.device,
                "description": info.description or "",
                "hwid": info.hwid or "",
                "vid": f"{info.vid:04X}" if info.vid is not None else "",
                "pid": f"{info.pid:04X}" if info.pid is not None else "",
                "serial_number": ser_num,
                "is_target_mcu": is_target,
            }
        )
    result.sort(key=lambda item: (not item["is_target_mcu"], item["device"]))
    return result


class MotorBenchController:
    """Thread-safe controller for J57/S57 real hardware or mock simulation."""

    def __init__(self, frontend_watchdog_s: float = 0.8) -> None:
        self._lock = threading.RLock()
        self._frontend_watchdog_s = max(0.15, float(frontend_watchdog_s))
        self._connected = False
        self._backend = "disconnected"  # disconnected | j57 | s57 | mock_j57 | mock_s57
        self._firmware_banner = ""
        self._port = ""
        self._ser: Any = None

        self._state = "IDLE"  # IDLE | RUNNING | LATCHED
        self._fault = "NONE"  # NONE | STOP | WDG
        self._target_hz = 0
        self._current_hz = 0
        self._accel_hz_s = 4000
        self._max_hz = 12000

        self._j57_short_done: set[str] = set()
        self._j57_busy = False
        self._stop_event = threading.Event()
        self._last_frontend_beat = 0.0
        self._s57_active = False
        self._s57_decel_until = 0.0

        self._config = {
            "pulses_per_motor_rev": 7200,
            "gear_ratio": 3.0,
            "wheel_radius_m": 0.0625,
            "psu_current_limit_a": 2.0,
        }
        self._logs: deque[Dict[str, str]] = deque(maxlen=120)
        self._shutdown = threading.Event()
        self._watchdog_thread = threading.Thread(
            target=self._watchdog_loop, name="motor-web-watchdog", daemon=True
        )
        self._watchdog_thread.start()
        self._log("SYS", "服务已启动（默认未连接串口，不占用硬件设备）")

    def close(self) -> None:
        self._shutdown.set()
        self.disconnect()

    def _log(self, tag: str, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self._logs.append({"ts": ts, "tag": tag, "msg": msg})

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            kin = compute_kinematics(
                self._current_hz,
                self._config["pulses_per_motor_rev"],
                self._config["gear_ratio"],
                self._config["wheel_radius_m"],
            )
            tgt_kin = compute_kinematics(
                self._target_hz,
                self._config["pulses_per_motor_rev"],
                self._config["gear_ratio"],
                self._config["wheel_radius_m"],
            )
            return {
                "connected": self._connected,
                "backend": self._backend,
                "firmware_banner": self._firmware_banner,
                "port": self._port,
                "state": self._state,
                "fault": self._fault,
                "j57_busy": self._j57_busy,
                "j57_short_done": sorted(self._j57_short_done),
                "j57_400_unlocked": self._j57_short_done == {"a40", "b40"},
                "current_hz": self._current_hz,
                "target_hz": self._target_hz,
                "accel_hz_s": self._accel_hz_s,
                "max_hz": self._max_hz,
                "kinematics": kin,
                "target_kinematics": tgt_kin,
                "config": dict(self._config),
                "pyserial_available": serial is not None,
                "logs": list(self._logs),
            }

    def clear_logs(self) -> None:
        with self._lock:
            self._logs.clear()
            self._log("SYS", "日志已清空")

    def update_config(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            if "pulses_per_motor_rev" in payload:
                val = int(payload["pulses_per_motor_rev"])
                if not 200 <= val <= 100000:
                    raise ValueError("电机细分脉冲数需在 200 ~ 100000 之间")
                self._config["pulses_per_motor_rev"] = val
            if "gear_ratio" in payload:
                val_f = float(payload["gear_ratio"])
                if not 0.1 <= val_f <= 100.0:
                    raise ValueError("传动比需在 0.1 ~ 100.0 之间")
                self._config["gear_ratio"] = round(val_f, 4)
            if "wheel_radius_m" in payload:
                val_r = float(payload["wheel_radius_m"])
                if not 0.01 <= val_r <= 1.0:
                    raise ValueError("轮径半径需在 0.01 ~ 1.0 m 之间")
                self._config["wheel_radius_m"] = round(val_r, 5)
            if "psu_current_limit_a" in payload:
                val_a = float(payload["psu_current_limit_a"])
                if not 0.1 <= val_a <= 30.0:
                    raise ValueError("稳压电源限流参考值需在 0.1 ~ 30.0 A 之间")
                self._config["psu_current_limit_a"] = round(val_a, 2)
            self._log("CFG", f"参数更新: {self._config}")
            return dict(self._config)

    def connect(
        self,
        backend: str = "auto",
        port: str = "",
        power_off_confirmed: bool = False,
    ) -> Dict[str, Any]:
        if not power_off_confirmed:
            raise ValueError("必须先勾选确认现场断电/安全条件（power_off_confirmed=true）后才允许连接")

        with self._lock:
            if self._connected:
                self.disconnect()

            self._stop_event.clear()
            self._j57_short_done.clear()
            self._j57_busy = False
            self._s57_active = False
            self._s57_decel_until = 0.0
            self._current_hz = 0
            self._target_hz = 0
            self._state = "IDLE"
            self._fault = "NONE"

            if backend == "mock_j57":
                self._connected = True
                self._backend = "mock_j57"
                self._port = "MOCK://J57"
                self._firmware_banner = "J57 0000cafe IDLE (模拟)"
                self._log("CONN", "已连接离线模拟后端: J57 1.0-jog（不操作硬件）")
                return self.get_status()

            if backend == "mock_s57":
                self._connected = True
                self._backend = "mock_s57"
                self._port = "MOCK://S57"
                self._firmware_banner = "S57 1.0-speed STATE=IDLE FAULT=NONE (模拟)"
                self._log("CONN", "已连接离线模拟后端: S57 1.0-speed（不操作硬件）")
                return self.get_status()

            if backend != "auto":
                raise ValueError(f"不支持的连接模式: {backend}")

            if serial is None:
                raise RuntimeError("当前运行环境缺少 pyserial，无法连接真实串口")

            chosen_port = port.strip()
            if not chosen_port:
                ports = list_serial_ports_readonly()
                matches = [p["device"] for p in ports if p["is_target_mcu"]]
                if len(matches) != 1:
                    raise RuntimeError(
                        "未找到唯一匹配的 CH343 (1A86:55D3, SER=5D68165643)，请核对 USB 线"
                    )
                chosen_port = matches[0]

            ser = serial.Serial(port=None, baudrate=115200, timeout=0.05, write_timeout=0.2)
            ser.dtr = False
            ser.rts = False
            ser.port = chosen_port
            ser.open()
            try:
                self._log("CONN", f"已打开串口 {chosen_port}，等待 1.6s 进行被动握手...")
                time.sleep(1.6)
                ser.reset_input_buffer()
                ser.write(b"\nREADY?\n")
                end = time.monotonic() + 0.9
                detected = None
                banner = ""
                while time.monotonic() < end:
                    raw = ser.readline()
                    if not raw:
                        continue
                    if J57_IDLE_RE.fullmatch(raw):
                        detected = "j57"
                        banner = raw.decode("ascii", "replace").strip()
                        break
                    text = raw.decode("ascii", "replace").strip()
                    if text.startswith("S57 "):
                        detected = "s57"
                        banner = text
                        break
                if detected is None:
                    raise RuntimeError(
                        f"串口 {chosen_port} 未收到 J57 或 S57 握手回复，已自动断开（禁止盲发脉冲）"
                    )
                self._ser = ser
                self._connected = True
                self._backend = detected
                self._port = chosen_port
                self._firmware_banner = banner
                if detected == "s57":
                    self._parse_s57_status(banner)
                self._log("CONN", f"握手成功 [{detected.upper()}]: {banner}")
                return self.get_status()
            except Exception:
                try:
                    ser.close()
                except Exception:
                    pass
                raise

    def disconnect(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            self._s57_active = False
            self._s57_decel_until = 0.0
            if self._ser is not None:
                try:
                    if self._backend == "s57":
                        self._ser.write(b"STOP\n")
                    elif self._backend == "j57":
                        self._ser.write(b"!\n")
                    self._ser.flush()
                except Exception:
                    pass
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None
            was_port = self._port
            self._connected = False
            self._backend = "disconnected"
            self._firmware_banner = ""
            self._port = ""
            self._state = "IDLE"
            self._fault = "NONE"
            self._current_hz = 0
            self._target_hz = 0
            self._j57_busy = False
            self._j57_short_done.clear()
            if was_port:
                self._log("DISC", f"已断开并释放串口: {was_port}")
            return self.get_status()

    def _parse_s57_status(self, line: str) -> None:
        for tok in line.split():
            if tok.startswith("STATE="):
                self._state = tok.split("=", 1)[1]
            elif tok.startswith("FAULT="):
                self._fault = tok.split("=", 1)[1]
            elif tok.startswith("HZ="):
                try:
                    self._current_hz = int(tok.split("=", 1)[1])
                except ValueError:
                    pass
            elif tok.startswith("TGT="):
                try:
                    self._target_hz = int(tok.split("=", 1)[1])
                except ValueError:
                    pass
            elif tok.startswith("MAX="):
                try:
                    self._max_hz = int(tok.split("=", 1)[1])
                except ValueError:
                    pass

    def estop(self, reason: str = "用户触发软件急停") -> Dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            self._s57_active = False
            self._s57_decel_until = 0.0
            self._target_hz = 0
            self._current_hz = 0
            if self._connected:
                if self._backend == "j57" and self._ser is not None:
                    try:
                        self._ser.write(b"!\n")
                    except Exception:
                        pass
                elif self._backend == "s57" and self._ser is not None:
                    try:
                        self._ser.write(b"!\n")
                        self._ser.readline()
                    except Exception:
                        pass
                self._state = "LATCHED"
                self._fault = "STOP"
            self._log("ESTOP", f"{reason} -> 输出已归零并锁存")
            return self.get_status()

    def clear_fault(self) -> Dict[str, Any]:
        with self._lock:
            if not self._connected:
                raise RuntimeError("尚未连接设备")
            self._stop_event.clear()
            self._s57_active = False
            self._s57_decel_until = 0.0
            self._target_hz = 0
            self._current_hz = 0
            if self._backend == "s57" and self._ser is not None:
                self._ser.reset_input_buffer()
                self._ser.write(b"CLEAR\n")
                resp = self._ser.readline().decode("ascii", "replace").strip()
                self._log("RX", resp or "(empty)")
            self._state = "IDLE"
            self._fault = "NONE"
            self._log("CLEAR", "故障锁存已清除，当前目标保持 0 Hz")
            return self.get_status()

    def j57_jog(self, cmd: str, wait: bool = False) -> Dict[str, Any]:
        if cmd not in ("a40", "b40", "a400", "b400"):
            raise ValueError("J57 仅支持 a40 / b40 / a400 / b400")
        with self._lock:
            if not self._connected or self._backend not in ("j57", "mock_j57"):
                raise RuntimeError("当前未处于 J57 连接模式")
            if self._state == "LATCHED":
                raise RuntimeError("当前处于急停锁存态，请先核实安全并点击 CLEAR 复位")
            if self._j57_busy:
                raise RuntimeError("上一条 J57 点动仍在执行中，禁止并发发送")
            if cmd.endswith("400") and self._j57_short_done != {"a40", "b40"}:
                raise ValueError("安全联锁：请先在本次会话中依次完成 a40 和 b40，再执行 400 档")
            self._j57_busy = True
            self._stop_event.clear()
            self._state = "RUNNING"
            self._current_hz = 100 if cmd.startswith("a") else -100
            self._target_hz = self._current_hz
            self._log("TX", f"J57 执行点动: {cmd}")

        result_box: Dict[str, Any] = {}

        def _worker() -> None:
            try:
                if self._backend == "mock_j57":
                    dur = 0.25 if cmd.endswith("40") else 0.6
                    end = time.monotonic() + dur
                    while time.monotonic() < end:
                        if self._stop_event.is_set():
                            raise RuntimeError("STOPPED (急停中断)")
                        time.sleep(0.03)
                    done_n = cmd[1:]
                    with self._lock:
                        if cmd.endswith("40"):
                            self._j57_short_done.add(cmd)
                        self._log("RX", f"DONE {done_n} (模拟)")
                        result_box["reply"] = f"DONE {done_n}"
                else:
                    ser = self._ser
                    assert ser is not None
                    ser.reset_input_buffer()
                    ser.write(b"\nREADY?\n")
                    token = None
                    end_idle = time.monotonic() + 0.7
                    while time.monotonic() < end_idle:
                        m = J57_IDLE_RE.fullmatch(ser.readline())
                        if m:
                            token = m.group(1)
                            break
                    if token is None:
                        raise RuntimeError("J57 未返回 IDLE 令牌")
                    ser.write(b"J57 " + token + b" " + cmd.encode("ascii") + b"\n")
                    if ser.readline().strip() != b"RUNNING":
                        raise RuntimeError("J57 未返回 RUNNING")
                    start = time.monotonic()
                    expected = b"DONE " + cmd[1:].encode("ascii")
                    completed = False
                    try:
                        while time.monotonic() - start < 6.2:
                            if self._stop_event.is_set():
                                ser.write(b"!\n")
                                raise RuntimeError("用户急停中断")
                            ser.write(b"k")
                            line = ser.readline().strip()
                            if line:
                                text = line.decode("ascii", "replace")
                                self._log("RX", text)
                                if line == expected:
                                    completed = True
                                    result_box["reply"] = text
                                    break
                                raise RuntimeError(f"动作中断或异常回包: {text}")
                        if not completed:
                            raise RuntimeError("等待 J57 结束超时")
                    finally:
                        try:
                            ser.write(b"!\n")
                        except Exception:
                            pass
                    with self._lock:
                        if cmd.endswith("40"):
                            self._j57_short_done.add(cmd)
            except Exception as exc:
                with self._lock:
                    self._log("ERR", f"J57 {cmd} 失败: {exc}")
                    result_box["error"] = str(exc)
            finally:
                with self._lock:
                    self._j57_busy = False
                    self._current_hz = 0
                    self._target_hz = 0
                    if self._state != "LATCHED":
                        self._state = "IDLE"

        t = threading.Thread(target=_worker, name=f"j57-{cmd}", daemon=True)
        t.start()
        if wait:
            t.join(timeout=8.0)
            if "error" in result_box:
                raise RuntimeError(result_box["error"])
        return self.get_status()

    def s57_set_speed(
        self,
        signed_hz: int,
        accel_hz_s: Optional[int] = None,
        max_hz: Optional[int] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            if not self._connected or self._backend not in ("s57", "mock_s57"):
                raise RuntimeError(
                    "当前连接的是 J57 固定 100 Hz 固件（或未连接）。如需连续调速，请先烧录 03_firmware/motor57_speed 固件，或切换 Mock S57 模拟预览。"
                )
            if self._state == "LATCHED":
                raise RuntimeError("设备处于安全锁存态，请先点击 CLEAR 清除锁存")

            eff_max = self._max_hz if max_hz is None else int(max_hz)
            if not 10 <= eff_max <= HARD_MAX_HZ:
                raise ValueError(f"max_hz 必须在 10 ~ {HARD_MAX_HZ} 之间")
            eff_accel = self._accel_hz_s if accel_hz_s is None else int(accel_hz_s)
            if not 100 <= eff_accel <= HARD_MAX_ACCEL:
                raise ValueError(f"accel_hz_s 必须在 100 ~ {HARD_MAX_ACCEL} 之间")
            clamped_hz = max(-eff_max, min(eff_max, int(signed_hz)))

            was_moving = (self._current_hz != 0) or (self._state in ("RUN", "DIR_WAIT"))
            self._max_hz = eff_max
            self._accel_hz_s = eff_accel
            self._target_hz = clamped_hz
            self._last_frontend_beat = time.monotonic()
            self._s57_active = clamped_hz != 0
            if clamped_hz == 0 and was_moving and self._backend == "s57":
                # 平滑减速至 0 Hz 期间持续发 PING，避免减速耗时超过 500 ms 误触发固件 WDG
                self._s57_decel_until = time.monotonic() + 3.0
            else:
                self._s57_decel_until = 0.0

            if self._backend == "mock_s57":
                self._current_hz = clamped_hz
                self._state = "RUN" if clamped_hz != 0 else "IDLE"
                self._log("TX", f"SET {clamped_hz} {eff_accel} {eff_max} (模拟)")
                return self.get_status()

            assert self._ser is not None
            cmd_line = f"SET {clamped_hz} {eff_accel} {eff_max}\n"
            self._ser.reset_input_buffer()
            self._ser.write(cmd_line.encode("ascii"))
            resp = self._ser.readline().decode("ascii", "replace").strip()
            self._log("TX", cmd_line.strip())
            if resp:
                self._log("RX", resp)
                self._parse_s57_status(resp)
                if resp.startswith("ERR"):
                    raise RuntimeError(f"MCU 拒绝指令: {resp}")
            return self.get_status()

    def s57_heartbeat(self) -> Dict[str, Any]:
        with self._lock:
            if self._connected and self._backend in ("s57", "mock_s57"):
                self._last_frontend_beat = time.monotonic()
            return self.get_status()

    def _watchdog_loop(self) -> None:
        while not self._shutdown.is_set():
            time.sleep(0.1)
            with self._lock:
                if not self._connected or self._backend not in ("s57", "mock_s57"):
                    continue
                if self._state == "LATCHED":
                    continue
                if not self._s57_active:
                    if self._s57_decel_until > 0.0 and self._backend == "s57" and self._ser is not None:
                        if time.monotonic() > self._s57_decel_until:
                            self._s57_decel_until = 0.0
                            continue
                        try:
                            self._ser.write(b"PING\n")
                            resp = self._ser.readline().decode("ascii", "replace").strip()
                            if resp:
                                self._parse_s57_status(resp)
                            if self._state == "IDLE" and self._current_hz == 0:
                                self._s57_decel_until = 0.0
                        except Exception as exc:
                            self._log("ERR", f"减速期 PING 异常: {exc}")
                            self._s57_decel_until = 0.0
                    continue
                elapsed = time.monotonic() - self._last_frontend_beat
                if elapsed > self._frontend_watchdog_s:
                    self._s57_active = False
                    self._target_hz = 0
                    self._current_hz = 0
                    self._state = "LATCHED"
                    self._fault = "WDG"
                    if self._backend == "s57" and self._ser is not None:
                        try:
                            self._ser.write(b"STOP\n")
                            self._ser.readline()
                        except Exception:
                            pass
                    self._log(
                        "WDG",
                        f"前端心跳超时 ({elapsed:.2f}s > {self._frontend_watchdog_s:.2f}s)，已自动归零锁停",
                    )
                    continue
                if self._backend == "s57" and self._ser is not None:
                    try:
                        self._ser.write(b"PING\n")
                        resp = self._ser.readline().decode("ascii", "replace").strip()
                        if resp:
                            self._parse_s57_status(resp)
                    except Exception as exc:
                        self._log("ERR", f"PING 通信异常: {exc}")
                        self._s57_active = False
                        self._state = "LATCHED"
                        self._fault = "WDG"


def make_handler(controller: MotorBenchController):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(min(length, 65536))
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                html = INDEX_HTML.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return
            if self.path == "/api/status":
                self._send_json(HTTPStatus.OK, {"ok": True, "status": controller.get_status()})
                return
            if self.path == "/api/ports":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "ports": list_serial_ports_readonly(),
                        "pyserial_available": serial is not None,
                    },
                )
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            try:
                data = self._read_json()
                if self.path == "/api/connect":
                    st = controller.connect(
                        backend=str(data.get("backend", "auto")),
                        port=str(data.get("port", "")),
                        power_off_confirmed=bool(data.get("power_off_confirmed", False)),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/disconnect":
                    st = controller.disconnect()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/config":
                    cfg = controller.update_config(data)
                    self._send_json(HTTPStatus.OK, {"ok": True, "config": cfg, "status": controller.get_status()})
                elif self.path == "/api/j57/jog":
                    st = controller.j57_jog(
                        cmd=str(data.get("cmd", "")),
                        wait=bool(data.get("wait", False)),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/s57/speed":
                    st = controller.s57_set_speed(
                        signed_hz=int(data.get("signed_hz", 0)),
                        accel_hz_s=data.get("accel_hz_s"),
                        max_hz=data.get("max_hz"),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/s57/heartbeat":
                    st = controller.s57_heartbeat()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/stop":
                    st = controller.estop(str(data.get("reason", "网页触发一键急停")))
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/clear":
                    st = controller.clear_fault()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": st})
                elif self.path == "/api/logs/clear":
                    controller.clear_logs()
                    self._send_json(HTTPStatus.OK, {"ok": True, "status": controller.get_status()})
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown API"})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            except Exception as exc:
                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": str(exc)})

    return Handler


def create_server(
    host: str = "0.0.0.0",
    port: int = 8090,
    frontend_watchdog_s: float = 0.8,
) -> tuple[ThreadingHTTPServer, MotorBenchController]:
    controller = MotorBenchController(frontend_watchdog_s=frontend_watchdog_s)
    httpd = ThreadingHTTPServer((host, port), make_handler(controller))
    return httpd, controller


def main() -> None:
    parser = argparse.ArgumentParser(description="RK3588 57 电机台架 Web 调试服务")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8090, help="监听端口（默认 8090）")
    parser.add_argument(
        "--watchdog-s",
        type=float,
        default=0.8,
        help="S57 前端心跳看门狗超时秒数（默认 0.8）",
    )
    args = parser.parse_args()

    httpd, controller = create_server(args.host, args.port, args.watchdog_s)
    print(f"[motor_bench_web] Listening on http://{args.host}:{args.port} (serial disconnected by default)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        controller.close()
        httpd.server_close()


if __name__ == "__main__":
    main()
