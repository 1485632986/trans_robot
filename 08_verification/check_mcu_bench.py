"""ESP32-S3 bench HIL. Refuse to transmit until the board identifies itself."""

import argparse
import math
from pathlib import Path
import sys
import time

import serial

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "04_robot_ws/src/bot_driver"))
from bot_driver.serial_protocol import BoundedLineParser, encode_frame


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def hello(seq=0):
    return encode_frame(seq, "hello", {"protocol_version": "0.1", "firmware_version": "hil"})


def heartbeat(seq):
    return encode_frame(seq, "heartbeat", {})


def cmd(seq, v=0.2, w=0.0):
    return encode_frame(seq, "cmd_vel", {"linear_mps": v, "angular_rps": w})


def stop(seq=0):
    return encode_frame(seq, "stop", {"reason": "bench_stop"})


class Bench:
    def __init__(self, port):
        self.port = port
        self.parser = BoundedLineParser()
        self.status_count = 0
        self.acks = 0
        self.last_seq = None
        self.last_status = None
        self.identified = False

    def wait(self, kind, predicate, timeout=1.5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self.port.read_until(b"\n", size=512)
            if not line:
                continue
            if b"SHA-256 comparison failed" in line or b"Guru Meditation" in line:
                raise RuntimeError("boot or panic warning")
            frames = self.parser.feed(line)
            if not frames:
                continue
            frame = frames[0]
            p = frame.payload
            if self.last_seq is not None:
                check(frame.seq == (self.last_seq + 1) % 2**32, "TX gap or unexpected reset")
            self.last_seq = frame.seq
            if frame.msg_type == "status":
                check(p.get("mode") == "bench" and p.get("enabled") is False and
                      p.get("firmware_version") == "0.1.1-bench" and
                      p.get("feedback_valid") is False and "left_rpm" not in p and
                      "right_rpm" not in p, "Not the expected disabled bench firmware")
                check(p["tx_dropped"] == 0, "TX drops")
                if p["state"] != "preview":
                    check(p["left_target_rpm"] == p["right_target_rpm"] == 0, p)
                self.identified = True
                self.status_count += 1
                self.last_status = p
            elif frame.msg_type == "ack":
                self.acks += 1
            if frame.msg_type == kind and predicate(p):
                return p
        raise TimeoutError(f"{kind} timeout, last status {self.last_status}")

    def status(self, state=None):
        return self.wait("status", lambda p: not state or p["state"] == state)

    def send(self, data):
        check(self.identified, "No confirmed bench identification")
        check(self.port.write(data) == len(data), "short write")

    def ack(self, seq, reason, accepted=True):
        p = self.wait("ack", lambda p: True)
        check(p == {"ack_seq": seq, "result": "accepted" if accepted else "rejected",
                    "reason": reason}, (seq, reason, p))

    def session(self):
        self.send(hello() + heartbeat(1))
        self.ack(0, "hello_ok")
        self.ack(1, "heartbeat_ok")

    def reset(self):
        check(self.identified, "Not a bench board")
        self.port.rts = True
        time.sleep(0.15)
        self.port.reset_input_buffer()
        self.port.rts = False
        self.parser.reset()
        self.last_seq = None
        self.identified = False
        p = self.status("disabled")
        check(self.last_seq == 0 and p["previews"] == 0 and p["uptime_ms"] < 1000, p)


def exercise(b):
    b.reset()
    b.send(cmd(1))
    b.ack(1, "handshake_required", False)
    b.send(hello(2**32 - 2)[:15])
    time.sleep(0.025)
    b.send(hello(2**32 - 2)[15:] + cmd(2**32 - 1) + heartbeat(0))
    b.ack(2**32 - 2, "hello_ok")
    b.ack(2**32 - 1, "heartbeat_required", False)
    b.ack(0, "heartbeat_ok")
    b.send(cmd(1) + cmd(1, -0.2) + cmd(0, -0.2))
    b.ack(1, "preview_only")
    b.ack(1, "duplicate_ignored", False)
    b.ack(0, "out_of_order", False)
    p = b.status("preview")
    check(p["previews"] == p["duplicate"] == p["stale"] == 1, p)
    check(abs(p["left_target_rpm"] - 0.2 * 60 / (math.pi * 0.13)) < 0.001, p)
    check(p["right_target_rpm"] == p["left_target_rpm"], p)
    print("PASS handshake / fragmentation / concatenation / wrap / replay / straight")

    b.session()
    b.send(cmd(2, 0, 1))
    b.ack(2, "preview_only")
    p = b.status("preview")
    check(p["left_target_rpm"] == -p["right_target_rpm"] and
          abs(p["right_target_rpm"] - 0.175 * 60 / (math.pi * 0.13)) < 0.001, p)
    b.send(stop(1) + cmd(3))
    b.ack(1, "stopped")
    b.ack(3, "handshake_required", False)
    b.status("stopped")
    b.session()
    b.status("idle")
    b.send(cmd(2, 0.81))
    b.ack(2, "velocity_out_of_bounds", False)
    check(b.status("fault")["fault_code"] == "velocity_out_of_bounds", "fault missing")
    print("PASS rotation / stop priority / restart at zero / bounds")

    b.session()
    b.send(cmd(2))
    b.ack(2, "preview_only")
    b.status("preview")
    for seq in range(3, 7):
        b.send(heartbeat(seq))
        b.ack(seq, "heartbeat_ok")
        p = b.status()
    check(p["state"] == "idle" and 300000 <= p["command_expired_us"] <= 330000, p)
    print("PASS command expiry (us)", p["command_expired_us"])
    b.send(cmd(7))
    b.ack(7, "preview_only")
    b.status("preview")
    p = b.status("fault")
    check(p["fault_code"] == "watchdog_timeout" and 500000 <= p["timeout_us"] <= 530000, p)
    b.send(heartbeat(8) + cmd(9))
    b.ack(8, "handshake_required", False)
    b.ack(9, "handshake_required", False)
    print("PASS heartbeat timeout (us)", p["timeout_us"])
    b.session()
    b.send(cmd(2))
    b.ack(2, "preview_only")
    b.status("preview")
    b.reset()
    b.send(cmd(3))
    b.ack(3, "handshake_required", False)
    print("PASS reset during preview / no auto-resume")


def malformed(b):
    exact = hello().rstrip(b"\n").ljust(511) + b"\n"
    b.send(exact)
    b.ack(0, "hello_ok")
    invalid = [
        b"{bad}\n", heartbeat(2).replace(b"0.1", b"9.9"), b"\xff\n",
        heartbeat(2)[:-1] + b"\r\n", cmd(2).replace(b"0.2", b"NaN"),
        cmd(2).replace(b"0.2", b"1e999"), cmd(2).replace(b"0.2", b"true"),
        cmd(2).replace(b"0.2", b"0.2,\"other\":3"), cmd(2)[:-1] + b"\0\n",
        cmd(2).replace(b"cmd_vel", b"cmd_vel\\u0000suffix"), b"[" * 220 + b"]" * 220 + b"\n",
        cmd(2).replace(b'"seq":2', b'"seq":4294967296'), cmd(2).replace(b'"seq":2', b'"seq":2.5'),
        cmd(2).replace(b'"seq":2', b'"seq":2.0'), cmd(2).replace(b'"seq":2', b'"seq":02'),
        cmd(2).replace(b'"seq":2', b'"seq":2e0'), cmd(2).replace(b"0.2", b"00.2"),
        cmd(2).replace(b"0.2", b"0."), cmd(2).replace(b"0.2", b"1e-"),
        cmd(2).replace(b"0.2", b'0.2,"linear_mps":0.4'),
        stop().replace(b"bench_stop", b"\xc0\x80"),
    ]
    start = b.status()
    b.send(exact[:-1] + b" \n" + b"".join(invalid) + heartbeat(3))
    b.ack(3, "handshake_required", False)
    p = b.status("fault")
    check(p["invalid"] - start["invalid"] == len(invalid) and
          p["oversize"] - start["oversize"] == 1, p)
    b.session()
    b.status("idle")
    print("PASS 512/513-byte limits / malformed inputs / resync", len(invalid))
    b.send(cmd(2)[:15])
    p = b.status("fault")
    check(p["fault_code"] == "frame_timeout", p)
    b.send(cmd(2)[15:] + heartbeat(3))
    b.ack(3, "handshake_required", False)
    b.session()
    b.send(cmd(2, -1e-5, 1.5))
    b.ack(2, "preview_only")
    b.send(encode_frame(3, "stop", {"reason": "台架测试"}))
    b.ack(3, "stopped")
    b.status("stopped")
    print("PASS partial timeout / valid exponent / UTF-8 stop")


def timeout_trials(b, rounds):
    """Repeat independent sessions; a duplicate heartbeat must not renew the lease."""
    b.reset()
    commands, heartbeats = [], []
    for i in range(1, rounds + 1):
        b.session()
        b.send(cmd(2) + heartbeat(3))
        b.ack(2, "preview_only")
        b.ack(3, "heartbeat_ok")
        b.status("preview")
        b.status("preview")
        b.send(heartbeat(3))
        b.ack(3, "duplicate_ignored", False)
        idle = b.status("idle")
        fault = b.status("fault")
        check(fault["fault_code"] == "watchdog_timeout" and
              fault["duplicate"] == fault["previews"] == i, fault)
        check(300000 <= idle["command_expired_us"] <= 330000, idle)
        check(500000 <= fault["timeout_us"] <= 530000, fault)
        commands.append(idle["command_expired_us"])
        heartbeats.append(fault["timeout_us"])
    print(f"PASS {rounds} sessions, command {min(commands)}..{max(commands)} us, "
          f"heartbeat {min(heartbeats)}..{max(heartbeats)} us, "
          f"duplicates {fault['duplicate']}, tx_dropped {fault['tx_dropped']}")


def soak(b, seconds):
    b.session()
    start = time.monotonic()
    before = b.status("idle")
    seq = 2
    while time.monotonic() - start < seconds:
        b.send(heartbeat(seq) + cmd(seq + 1, -0.15, 0.3))
        b.ack(seq, "heartbeat_ok")
        b.ack(seq + 1, "preview_only")
        p = b.status("preview")
        check(p["left_target_rpm"] < p["right_target_rpm"] < 0, p)
        seq += 2
    b.send(stop(seq))
    b.ack(seq, "stopped")
    after = b.status("stopped")
    check(after["previews"] - before["previews"] == (seq - 2) // 2, after)
    print("PASS sustained exchange", seconds, "s,", (seq - 2) // 2, "commands")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--seconds", type=int, default=10, choices=range(1, 3601), metavar="1..3600")
    parser.add_argument("--test", action="store_true", help="reset and exercise bench firmware only")
    parser.add_argument("--timeout-rounds", type=int, choices=range(1, 101), metavar="1..100",
                        help="additional timeout and duplicate heartbeat trials (requires --test)")
    args = parser.parse_args()
    if args.timeout_rounds and not args.test:
        parser.error("--timeout-rounds requires --test")
    port = serial.Serial(None, 115200, timeout=0.2, write_timeout=1)
    port.port = args.port
    port.dtr = port.rts = False
    with port:
        b = Bench(port)
        print("Detected", b.status())
        if not args.test:
            return
        try:
            exercise(b)
            malformed(b)
            soak(b, args.seconds)
            if args.timeout_rounds:
                timeout_trials(b, args.timeout_rounds)
        finally:
            if b.identified:
                b.reset()
        print(f"PASS {b.status_count} status, {b.acks} ACK, final disabled")


if __name__ == "__main__":
    main()
