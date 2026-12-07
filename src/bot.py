"""FiveM Stardew-style fishing bot with an always-on-top control window.

Run:   python src/bot.py   (or double-click start.bat)
Keys:  F8 = start/stop, F9 = quit (both global, work while the game has focus)
Test:  python src/bot.py --video "media/<clip>.mkv"   (no keys are sent)
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk

from controller import Controller
from vision import Vision, load_config
import winio

HERE = os.path.dirname(os.path.abspath(__file__))


class VideoSource:
    """Plays a recorded clip as if it were the screen (dry-run / testing)."""

    def __init__(self, path: str, cfg: dict, start_s: float = 0.0):
        import cv2
        self.cv2 = cv2
        self.cap = cv2.VideoCapture(path)
        self.cp = cfg["capture"]
        self.origin = (self.cp["left"], self.cp["top"])
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.start_frame = int(start_s * self.fps)
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, self.start_frame)
        self._t0 = time.perf_counter()
        self._n = 0

    def grab(self):
        # pace to real time so the GUI/controller see realistic timing
        due = self._t0 + self._n / self.fps
        d = due - time.perf_counter()
        if d > 0:
            time.sleep(d)
        ok, f = self.cap.read()
        if not ok:
            self.cap.set(self.cv2.CAP_PROP_POS_FRAMES, self.start_frame)
            self._t0, self._n = time.perf_counter(), 0
            ok, f = self.cap.read()
        self._n += 1
        c = self.cp
        return f[c["top"]:c["top"] + c["height"], c["left"]:c["left"] + c["width"]]

    def close(self):
        self.cap.release()


class Worker(threading.Thread):
    def __init__(self, cfg: dict, video: str | None = None, send_keys: bool = True,
                 video_start: float = 0.0):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.vision = Vision(cfg)
        cc = cfg["controller"]
        self.ctrl = Controller(kd=cc["kd"], lag_s=cc["lag_s"], hold_on=cc["deadband"],
                               hold_off=cc["deadband"], bias=cc.get("bias", 0.0))
        self.keys = winio.KeyHolder(cfg["hold_key"], enabled=send_keys and video is None)
        self.send_keys = send_keys and video is None
        if video:
            self.src = VideoSource(video, cfg, video_start)
        else:
            c = cfg["capture"]
            self.src = winio.ScreenCapture(c["left"], c["top"], c["width"], c["height"])
        self.origin = self.src.origin
        self.hk_toggle = winio.Hotkey(cfg["hotkey_toggle"])
        self.hk_quit = winio.Hotkey(cfg["hotkey_quit"])
        self.running = False        # bot enabled
        self.quit = False
        self.require_title = cfg.get("require_window_title", "")
        # status shared with GUI
        self.status = "IDLE"
        self.fish_y = None
        self.frame_c = None
        self.progress = 0.0
        self.hold = False
        self.fps = 0.0
        self.catches = 0
        self.fails = 0
        self.note = ""
        self.started_at = 0.0
        self._max_prog = 0.0
        self._episode = False
        self._inactive_since = None
        self._lost_since = None
        self._last_active_t = time.perf_counter()

    # -- control from GUI/hotkey -------------------------------------------
    def toggle(self):
        self.running = not self.running
        if self.running:
            self.started_at = time.perf_counter()
            self._last_active_t = time.perf_counter()
            self.ctrl.reset()
            self.note = "เริ่มทำงาน"
        else:
            self.keys.release()
            self.status = "IDLE"
            self.note = "หยุดแล้ว"

    def stop_all(self):
        self.quit = True

    # -- main loop ----------------------------------------------------------
    def run(self):
        period = 1.0 / self.cfg.get("fps", 60)
        t_fps = time.perf_counter()
        n = 0
        try:
            while not self.quit:
                t0 = time.perf_counter()
                if self.hk_toggle.pressed():
                    self.toggle()
                if self.hk_quit.pressed():
                    self.quit = True
                    break
                if self.running:
                    self._step(t0)
                else:
                    self.keys.release()
                    time.sleep(0.02)
                n += 1
                if t0 - t_fps >= 1.0:
                    self.fps = n / (t0 - t_fps)
                    n, t_fps = 0, t0
                if isinstance(self.src, winio.ScreenCapture):
                    left = period - (time.perf_counter() - t0)
                    if left > 0:
                        time.sleep(left)
        finally:
            self.keys.release()
            self.src.close()

    def _foreground_ok(self) -> bool:
        if not self.require_title or not self.send_keys:
            return True
        return self.require_title.lower() in winio.foreground_title().lower()

    def _step(self, now: float):
        img = self.src.grab()
        st = self.vision.analyze(img, self.origin)
        self.progress = st.progress
        self.fish_y, self.frame_c = st.fish_y, st.frame_center

        if st.active:
            self._last_active_t = now
            self._inactive_since = None
            if not self._episode:
                self._episode = True
                self._max_prog = 0.0
                self.ctrl.reset()
            self._max_prog = max(self._max_prog, st.progress)
            have = st.fish_y is not None and st.frame_center is not None
            if have:
                self._lost_since = None
                want = self.ctrl.update(now, st.fish_y, st.frame_center)
            else:
                if self._lost_since is None:
                    self._lost_since = now
                want = self.ctrl.hold if now - self._lost_since < 0.25 else False
            if not self._foreground_ok():
                want = False
                self.note = "เกมไม่ได้อยู่หน้าจอ"
            self.hold = want
            self.keys.set(want, now)
            self.status = "REELING"
        else:
            self.keys.set(False, now)
            self.hold = False
            if self._episode:
                if self._inactive_since is None:
                    self._inactive_since = now
                elif now - self._inactive_since > 0.5:
                    self._episode = False
                    if self._max_prog >= 0.85:
                        self.catches += 1
                        self.note = "จับได้ +1"
                    else:
                        self.fails += 1
                        self.note = "หลุด (progress %.0f%%)" % (self._max_prog * 100)
            self.status = "WAITING"
            idle = now - self._last_active_t
            if idle > self.cfg.get("lost_timeout_s", 60):
                self.running = False
                self.keys.release()
                self.status = "IDLE"
                self.note = "ไม่เจอมินิเกมนาน -> หยุดอัตโนมัติ"


class App:
    COLORS = {"IDLE": "#7a7f8a", "WAITING": "#e0b24a", "REELING": "#4be08c"}

    def __init__(self, worker: Worker, selftest: float = 0.0):
        self.w = worker
        self.root = tk.Tk()
        r = self.root
        r.title("Fishing Bot")
        r.attributes("-topmost", True)
        r.configure(bg="#10141c")
        r.geometry("+20+60")
        r.resizable(False, False)
        r.protocol("WM_DELETE_WINDOW", self.quit)

        bg, fg = "#10141c", "#dfe6f2"
        f = ("Segoe UI", 10)
        self.lbl_status = tk.Label(r, text="IDLE", font=("Segoe UI", 20, "bold"), fg="#7a7f8a",
                                   bg=bg, width=12)
        self.lbl_status.pack(pady=(10, 0))
        self.lbl_note = tk.Label(r, text="กด F8 เพื่อเริ่ม", font=f, fg="#9aa5b8", bg=bg)
        self.lbl_note.pack()

        self.hold_canvas = tk.Canvas(r, width=260, height=26, bg=bg, highlightthickness=0)
        self.hold_canvas.pack(pady=(8, 0))
        self.hold_rect = self.hold_canvas.create_rectangle(0, 0, 260, 26, fill="#252b38", outline="")
        self.hold_text = self.hold_canvas.create_text(130, 13, text="SPACE", fill=fg,
                                                      font=("Segoe UI", 10, "bold"))

        style = ttk.Style(r)
        style.theme_use("clam")
        style.configure("g.Horizontal.TProgressbar", troughcolor="#252b38", background="#4be08c",
                        bordercolor=bg, lightcolor="#4be08c", darkcolor="#4be08c")
        self.prog = ttk.Progressbar(r, length=260, maximum=100, style="g.Horizontal.TProgressbar")
        self.prog.pack(pady=8)

        self.lbl_pos = tk.Label(r, text="", font=("Consolas", 9), fg=fg, bg=bg)
        self.lbl_pos.pack()
        self.lbl_stat = tk.Label(r, text="", font=f, fg=fg, bg=bg)
        self.lbl_stat.pack(pady=(4, 0))

        row = tk.Frame(r, bg=bg)
        row.pack(pady=10)
        self.btn = tk.Button(row, text="เริ่ม / หยุด (F8)", command=self.w.toggle, width=16,
                             bg="#2c6df0", fg="white", relief="flat", font=f)
        self.btn.pack(side="left", padx=4)
        tk.Button(row, text="ออก (F9)", command=self.quit, width=9, bg="#3a2230", fg="white",
                  relief="flat", font=f).pack(side="left", padx=4)

        mode = "ส่งปุ่มจริง" if self.w.send_keys else "ทดสอบ (ไม่ส่งปุ่ม)"
        tk.Label(r, text=mode, font=("Segoe UI", 8), fg="#6b7486", bg=bg).pack(pady=(0, 8))

        sw, sh = winio.user32.GetSystemMetrics(0), winio.user32.GetSystemMetrics(1)
        if (sw, sh) != (1920, 1080):
            tk.Label(r, text="จอ %dx%d ไม่ใช่ 1920x1080\nบอทอาจหาแถบมินิเกมไม่เจอ" % (sw, sh),
                     font=f, fg="#ff6b6b", bg=bg).pack(pady=(0, 8))

        r.update_idletasks()
        try:
            winio.make_noactivate(int(r.frame()[2:], 16) if r.frame().startswith("0x") else r.winfo_id())
        except Exception:
            pass
        self.selftest = selftest
        self._t_start = time.time()
        self.tick()

    def tick(self):
        w = self.w
        if w.quit:
            self.root.destroy()
            return
        s = w.status
        self.lbl_status.config(text=s, fg=self.COLORS.get(s, "#dfe6f2"))
        self.lbl_note.config(text=w.note or " ")
        self.hold_canvas.itemconfig(self.hold_rect, fill="#2c6df0" if w.hold else "#252b38")
        self.prog["value"] = w.progress * 100
        fy = "-" if w.fish_y is None else "%d" % w.fish_y
        fc = "-" if w.frame_c is None else "%d" % w.frame_c
        self.lbl_pos.config(text="fish y=%s   frame y=%s   %.0f fps" % (fy, fc, w.fps))
        up = ""
        if w.running:
            m = int((time.perf_counter() - w.started_at) // 60)
            up = "   เวลา %d นาที" % m
        self.lbl_stat.config(text="จับได้ %d   หลุด %d%s" % (w.catches, w.fails, up))
        if self.selftest and time.time() - self._t_start > self.selftest:
            w.quit = True
        self.root.after(80, self.tick)

    def quit(self):
        self.w.quit = True

    def mainloop(self):
        self.root.mainloop()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", help="play a recorded clip instead of the screen (no keys sent)")
    ap.add_argument("--no-keys", action="store_true", help="watch only, never press keys")
    ap.add_argument("--selftest", type=float, default=0.0, metavar="SECS", help="auto-run SECS seconds then exit")
    ap.add_argument("--video-start", type=float, default=0.0, help="start the clip at this second")
    ap.add_argument("--config", default=None)
    args = ap.parse_args()

    cfg = load_config(args.config)
    worker = Worker(cfg, video=args.video, send_keys=not args.no_keys, video_start=args.video_start)
    if args.video or args.selftest:
        worker.toggle()  # start enabled in test modes
    worker.start()
    app = App(worker, selftest=args.selftest)
    try:
        app.mainloop()
    finally:
        worker.quit = True
        worker.join(timeout=2)
        if sys.stdout:  # None in the windowed .exe
            print("catches=%d fails=%d fps=%.0f" % (worker.catches, worker.fails, worker.fps))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if not getattr(sys, "frozen", False):
            raise
        from tkinter import messagebox
        messagebox.showerror("Fishing Bot", traceback.format_exc())
        sys.exit(1)
