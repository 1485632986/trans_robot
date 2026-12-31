"""Run host-only R3 / chassis regression tests. Never opens a device or sends commands."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
JOG = ROOT / "03_firmware/motor57_jog/firmware"
BASE = ROOT / "03_firmware/mcu_base"
DRIVER = ROOT / "04_robot_ws/src/bot_driver"


def run_c_tests():
    compiler = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("cl")
    if not compiler:
        raise SystemExit("A host C11 compiler is required. Set CC or use a VS developer shell.")
    msvc = Path(compiler).stem.lower() == "cl"
    cases = {
        "test_jog": [JOG / "test_jog.c", JOG / "main/jog.c"],
        "test_motion_core": [BASE / "host_test/test_motion_core.c", BASE / "main/motion_core.c"],
        "test_chassis_runtime": [
            BASE / "host_test/test_chassis_runtime.c",
            BASE / "main/motion_core.c",
            BASE / "main/chassis_runtime.c",
            BASE / "main/stepper_hal_stub.c",
        ],
    }
    with tempfile.TemporaryDirectory(prefix="motor57-host-") as tmp:
        for name, sources in cases.items():
            exe = Path(tmp) / (name + (".exe" if os.name == "nt" else ""))
            if msvc:
                args = ["/nologo", "/std:c11", "/utf-8", "/UNDEBUG", *sources, "/Fe:" + str(exe)]
            else:
                args = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-UNDEBUG", *sources, "-lm", "-o", exe]
            subprocess.run([compiler, *args], cwd=tmp, check=True)
            subprocess.run([exe], cwd=tmp, check=True, timeout=30)


def run_driver_tests():
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(DRIVER), env.get("PYTHONPATH")]))
    # Explicit allowlist keeps ROS/PTY, hardware and network integration out of this run.
    tests = ["test_lidar", "test_l1_calibration", "test_l2_odom_sync",
             "test_cmd_vel_mux", "test_safety_supervisor"]
    subprocess.run([sys.executable, "-B", "-m", "unittest", *tests],
                   cwd=DRIVER / "test", env=env, check=True, timeout=60)


if __name__ == "__main__":
    run_c_tests()
    run_driver_tests()
    print("PASS: host logic only. No serial, GPIO, motor or ROS hardware exercised.")
