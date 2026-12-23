"""Desktop viewer for bot_driver.scan_stream. Needs only Python with Tk."""

import argparse
from collections import deque
import json
import math
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk


def points(frame):
    for i, mm in enumerate(frame["mm"]):
        if mm is not None and mm > 0:
            angle = frame["start"] + i * frame["step"]
            # ROS +X is up, +Y is left.
            yield -mm * math.sin(angle), -mm * math.cos(angle), mm, math.degrees(angle)


class Viewer:
    def __init__(self, root, stream, replay=False):
        self.root = root
        self.latest = deque(maxlen=1)
        self.ended = False
        self.frame = None
        self.radius = tk.DoubleVar(value=3.0)
        self.cursor = None
        self.hz = 0
        self.seq = 0
        root.title("二维雷达  /scan  ·  " + ("录制回放" if replay else "实时台架"))
        root.geometry("760x780")
        root.minsize(420, 420)
        self.status = ttk.Label(root, text="等待 /scan …", padding=10)
        self.status.pack(fill="x")
        bar = ttk.Frame(root, padding=(10, 0, 10, 8))
        bar.pack(fill="x")
        ttk.Label(bar, text="显示半径").pack(side="left")
        for r in (0.5, 1, 3, 5, 8):
            ttk.Radiobutton(bar, text=f"{r} m", value=r, variable=self.radius,
                            command=self.draw).pack(side="left", padx=3)
        self.canvas = tk.Canvas(root, bg="#0c1c2a", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.readout = ttk.Label(root, text="移动鼠标查看最近的扫描点", padding=10)
        self.readout.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Motion>", self.move)
        self.canvas.bind("<Leave>", lambda _: self.move(None))
        self.coords = []
        threading.Thread(target=self.read, args=(stream, replay), daemon=True).start()
        root.after(50, self.poll)

    def read(self, stream, replay):
        stamps = deque(maxlen=20)
        try:
            for line in stream:
                try:
                    f = json.loads(line)
                    stamp = int(f["stamp_ns"])
                    if not 1 <= len(f["mm"]) <= 4096 or not f["frame"]:
                        continue
                    samples = list(points(f))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if stamps and stamp <= stamps[-1]:
                    continue
                if replay and stamps:
                    time.sleep(min(1, (stamp - stamps[-1]) / 1e9))
                stamps.append(stamp)
                hz = (len(stamps) - 1) * 1e9 / (stamp - stamps[0]) if len(stamps) > 1 else 0
                self.latest.append((time.monotonic(), f, samples, hz))
        finally:
            self.ended = True

    def poll(self):
        if self.latest:
            self.last, self.frame, self.samples, self.hz = self.latest.pop()
            self.seq += 1
            self.draw()
        if self.ended or (self.frame and time.monotonic() - self.last > 1):
            self.status.configure(text="数据流结束 · 最后一帧" if self.ended else "数据已超时 · 最后一帧")
        self.root.after(50, self.poll)

    def draw(self):
        c = self.canvas
        c.delete("all")
        x, y = c.winfo_width() / 2, c.winfo_height() / 2
        size = min(x, y) - 28
        if size < 20:
            return
        limit = self.radius.get() * 1000
        scale = size / limit
        for i in range(1, 5):
            r = size * i / 4
            c.create_oval(x-r, y-r, x+r, y+r, outline="#305166")
            c.create_text(x+5, y+r-10, anchor="w", fill="#abc5d7", text=f"{limit*i/4000:g} m")
        c.create_line(x-size, y, x+size, y, fill="#305166")
        c.create_line(x, y+size, x, y-size, fill="#52778d", arrow="last")
        for dx, dy, label in [(0, -1, "X  0°"), (-1, 0, "+90°"), (1, 0, "−90°"), (0, 1, "180°")]:
            c.create_text(x+dx*(size+13), y+dy*(size+13), text=label, fill="#c7dcea")
        c.create_polygon(x, y-7, x-5, y+5, x+5, y+5, fill="#f4fafb")
        if not self.frame:
            return
        self.coords = []
        for dx, dy, mm, deg in self.samples:
            if mm > limit:
                continue
            u, v = x+dx*scale, y+dy*scale
            self.coords.append((u, v, mm, deg))
            c.create_oval(u-2, v-2, u+2, v+2, outline="", fill="#ffb566" if mm <= 250 else "#5be0ce")
        near = min((s[2] for s in self.samples), default=None)
        self.status.configure(text=f"{self.frame['frame']}   ·   #{self.seq}   ·   {self.hz:.2f} Hz   ·   "
                              f"{len(self.samples)}/{len(self.frame['mm'])} 有效   ·   最近 {near or '—'} mm")
        self.inspect()

    def move(self, event):
        self.cursor = (event.x, event.y) if event else None
        self.inspect()

    def inspect(self):
        self.canvas.delete("target")
        if self.cursor and self.coords:
            x, y = self.cursor
            u, v, mm, deg = min(self.coords, key=lambda p: (p[0]-x)**2 + (p[1]-y)**2)
            self.canvas.create_oval(u-6, v-6, u+6, v+6, outline="#ffffff", tags="target")
            self.readout.configure(text=f"选中点  {mm} mm    ·    {deg:+.1f}°    ·    相对雷达零位")
        else:
            self.readout.configure(text="鼠标指向扫描点查看距离和角度    ·    橙色 ≤ 250 mm")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=argparse.FileType("rb"), help="Recorded NDJSON file")
    args = parser.parse_args()
    window = tk.Tk()
    Viewer(window, args.replay or sys.stdin.buffer, bool(args.replay))
    window.mainloop()
