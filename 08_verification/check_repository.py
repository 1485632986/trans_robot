"""Read-only pre-stage gate; no compiler, container runtime or hardware required."""

import ast
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
ERRORS = []
WARNINGS = []
VENDOR = "00_docs/datasheets/"
DENIED_SUFFIXES = {
    ".exe", ".bin", ".bin_rep", ".elf", ".o", ".a", ".so", ".dll",
    ".bag", ".db3", ".mcap", ".pt", ".pth", ".onnx", ".engine", ".rknn",
    ".mp4", ".key", ".pem", ".p12", ".pfx", ".pyc",
}
DENIED_PARTS = {"build", "install", "log", "logs", "dl_temp", ".pio", ".venv", "__pycache__", "managed_components"}
PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    "GitHub token": re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})"),
    "AWS access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "credential assignment": re.compile(
        r'''(?i)\b(?:password|passwd|token|api_key|secret|wifi_password)\b\s*[:=]\s*["']([^"'\r\n]{4,})["']'''
    ),
    "literal network login": re.compile(
        r'''(?i)\.connect\s*\(\s*["'][^"'\r\n]+["']\s*,\s*["'][^"'\r\n]+["']'''
    ),
}


def fail(message):
    ERRORS.append(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def check_candidates():
    paths = sorted(set(
        value.decode("utf-8") for value in
        git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0")
        if value
    ))
    sizes = []
    for relative in paths:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            fail(f"Not a regular file: {relative}")
            continue
        size = path.stat().st_size
        sizes.append(size)
        if size > 50_000_000:
            fail(f"File exceeds conservative 50 MB limit: {relative}")
        if (path.suffix.lower() in DENIED_SUFFIXES
                or any(part in DENIED_PARTS for part in path.parts)
                or path.name.lower() in {".env", "id_rsa", "id_ed25519", "thumbs.db", "credentials.json"}
                or (path.name.startswith(".env.") and path.name != ".env.example")
                or (relative.startswith("07_deploy/") and ".local." in path.name)
                or (relative.startswith(VENDOR) and path.suffix.lower() in {".rar", ".zip"})):
            fail(f"Forbidden artifact or credential filename: {relative}")
        raw = path.read_bytes()
        if not relative.startswith(VENDOR):
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                fail(f"New file is not UTF-8: {relative}")
                continue
            if raw.startswith(b"\xef\xbb\xbf") or b"\r" in raw:
                fail(f"New file has BOM or CR/CRLF: {relative}")
            if raw and not raw.endswith(b"\n"):
                fail(f"New text missing final LF: {relative}")
            if path.suffix == ".py":
                try:
                    ast.parse(text, filename=relative)
                except SyntaxError:
                    fail(f"Python syntax error: {relative}")
        if b"\0" not in raw and path.suffix.lower() not in {".pdf", ".png", ".jpg", ".jpeg"}:
            text = raw.decode("utf-8", errors="replace")
            for label, pattern in PATTERNS.items():
                for match in pattern.finditer(text):
                    line = text[:match.start()].count("\n") + 1
                    fail(f"Potential {label}: {relative}:{line} (value hidden)")
    print(f"Candidates: {len(paths)} files; largest {max(sizes, default=0):,} bytes")
    print("Encoding, filenames, file size and secret patterns scanned.")
    return paths


def check_migration(paths):
    manifest = json.loads((ROOT / "00_docs/04_migration_manifest.json").read_text(encoding="utf-8"))
    present = local_only = 0
    for entry in manifest["files"]:
        path = ROOT / entry["new_path"]
        if entry["git_policy"] == "local_only":
            local_only += 1
            if entry["new_path"] in paths:
                fail(f"Local-only original is a candidate: {entry['new_path']}")
        elif entry["new_path"] not in paths:
            fail(f"Required original missing from candidates: {entry['new_path']}")
        if path.is_file():
            present += 1
            if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
                fail(f"Original file changed: {entry['new_path']}")
        elif entry["git_policy"] != "local_only":
            fail(f"Original file absent: {entry['new_path']}")
    print(f"Originals: {present}/{len(manifest['files'])} locally present, hashes checked; {local_only} local-only")


def check_make():
    source = (ROOT / "Makefile").read_bytes()
    required = {"help", "sim-up", "sim-down", "sim-logs", "robot-up", "robot-down", "build-ros", "build-fw", "flash-fw", "clean"}
    text = source.decode("utf-8")
    targets = set(re.findall(r"^([a-z][a-z-]*):", text, re.M))
    if not required.issubset(targets) or b"\r" in source:
        fail("Makefile missing required targets or contains CR")
    for index, line in enumerate(text.splitlines(), 1):
        if line.startswith(" "):
            fail(f"Makefile space indentation at line {index}")
    if not any(line.startswith("\t") for line in text.splitlines()):
        fail("Makefile has no Tab recipes")
    make = shutil.which("make")
    if make and Path("/bin/sh").is_file():
        result = subprocess.run([make, "help"], cwd=ROOT, capture_output=True, text=True)
        if result.returncode:
            fail("make help failed")
        else:
            print("make help: PASS")
    else:
        WARNINGS.append("GNU Make / POSIX shell unavailable; make help not executed; static Tab/LF/target checks performed")
    print("Makefile: required targets, Tab indentation and LF checked.")


def check_contracts():
    initial_errors = len(ERRORS)
    try:
        import jsonschema
        import yaml
    except ImportError:
        fail("Install 08_verification/requirements.txt for full Schema and YAML validation")
        return
    schema = json.loads((ROOT / "02_interfaces/cloud_mqtt_schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    example = json.loads((ROOT / "02_interfaces/examples/telemetry.json").read_text(encoding="utf-8"))
    fixtures = {
        "telemetry": example["payload"],
        "alarm": {"alarm_id": "test-001", "severity": "warning", "code": "TEST", "description": "Offline example"},
        "command": {"action": "start_task", "task_id": "test-task", "expires_at": "2099-01-01T00:00:00Z"},
        "ack": {"command_id": "test-command", "result": "accepted"},
    }
    for kind, payload in fixtures.items():
        message = {**example, "kind": kind, "payload": payload}
        validator.validate(message)
        invalid = deepcopy(message)
        invalid["payload"] = {"unexpected": True}
        if validator.is_valid(invalid):
            fail(f"Schema accepted invalid {kind} payload")
    for field, value in (("kind", "unknown"), ("timestamp", "not-a-date"), ("robot_id", "invalid/robot")):
        invalid = {**example, field: value}
        if validator.is_valid(invalid):
            fail(f"Schema accepted invalid {field}")
    for path in (ROOT / "07_deploy").glob("docker-compose.*.yml"):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document.get("services"), dict):
            fail(f"Compose has no services: {path.name}")
        for service in document["services"].values():
            dockerfile = ROOT / service["build"]["dockerfile"]
            if not dockerfile.is_file():
                fail(f"Missing Dockerfile: {dockerfile}")
    print(f"JSON Schema: meta-schema valid; 4 positive and 7 negative cases {'passed' if len(ERRORS) == initial_errors else 'FAILED'}.")
    print("Compose YAML syntax and Dockerfile paths checked (not container execution).")


def check_structure():
    directories = (
        "00_docs", "01_hardware/mechanical", "01_hardware/pcb", "01_hardware/electrical",
        "02_interfaces", "03_firmware/mcu_base", "05_edge_bridge/vision_service",
        "05_edge_bridge/mqtt_gateway", "06_simulation/worlds", "06_simulation/launch",
        "06_simulation/tests", "07_deploy/udev", "07_deploy/systemd", "08_verification",
    )
    for relative in directories:
        if not (ROOT / relative).is_dir():
            fail(f"Missing required directory: {relative}")
    packages = ROOT / "04_robot_ws/src"
    for name in ("bot_description", "bot_driver", "bot_nav", "bot_bringup"):
        element = ET.parse(packages / name / "package.xml").getroot()
        if element.findtext("name") != name or element.findtext("export/build_type") != "ament_cmake":
            fail(f"Invalid package manifest: {name}")
    for path in (ROOT / "01_hardware").rglob("*.csv"):
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        if not rows or any(len(row) != len(rows[0]) for row in rows):
            fail(f"CSV column count mismatch: {path.name}")
    for pattern in ("04_robot_ws/**/*.urdf", "06_simulation/**/*.sdf"):
        for path in ROOT.glob(pattern):
            ET.parse(path)
    print("Directory skeleton, 4 ROS manifests, 3 CSV tables and URDF/SDF XML checked.")


def main():
    try:
        paths = check_candidates()
        check_migration(paths)
        check_make()
        check_contracts()
        check_structure()
    except (OSError, ValueError, KeyError, ET.ParseError, subprocess.CalledProcessError) as error:
        fail(f"Gate could not complete: {type(error).__name__}")
    for warning in WARNINGS:
        print(f"WARN: {warning}")
    for error in ERRORS:
        print(f"FAIL: {error}")
    print(f"Repository gate: {'FAIL' if ERRORS else 'PASS'}")
    return 1 if ERRORS else 0


if __name__ == "__main__":
    sys.exit(main())
