"""FiveM Stardew-style fishing bot with an always-on-top control window.

Run:   python src/bot.py   (or double-click start.bat)
Keys:  F8 = start/stop, F9 = quit by default; rebind them in the window (global hotkeys)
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
from vision import Vision, load_config, save_config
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
                 video_start: float = 0.0, config_path: str | None = None):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.config_path = config_path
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
        self.hotkeys = {}
        for key, default in (("hotkey_toggle", "f8"), ("hotkey_quit", "f9")):
            name = str(cfg.get(key, default)).lower()
            if name not in winio.VK:
                name = default
            self.hotkeys[key] = winio.Hotkey(name)
        self.capturing = None       # config key being rebound, else None
        self._capture = None
        self._capture_until = 0.0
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

    # -- hotkey rebinding -----------------------------------------------------
    def key_label(self, key: str) -> str:
        return self.hotkeys[key].name.upper()

    def begin_capture(self, key: str):
        if self.capturing == key:  # second click cancels
            self._end_capture("ยกเลิกการตั้งปุ่ม")
            return
        if self.running:
            self.toggle()
        self._capture = winio.KeyCapture()
        self._capture_until = time.perf_counter() + 10.0
        self.capturing = key
        self.note = "กดปุ่มที่ต้องการ (Esc ยกเลิก)"

    def _end_capture(self, note: str):
        self.capturing = None
        self.note = note

    def _poll_capture(self, now: float):
        key, capture = self.capturing, self._capture
        if key is None:
            return
        name = capture.poll()
        if name is None:
            if now > self._capture_until:
                self._end_capture("หมดเวลาตั้งปุ่ม")
            return
        if name == "esc":
            self._end_capture("ยกเลิกการตั้งปุ่ม")
            return
        if any(k != key and hk.name == name for k, hk in self.hotkeys.items()):
            self.note = "ปุ่ม %s ใช้อยู่แล้ว กดปุ่มอื่น" % name.upper()
            return
        if name == str(self.cfg.get("hold_key", "")).lower():
            self.note = "ปุ่ม %s บอทใช้เล่นเกม กดปุ่มอื่น" % name.upper()
            return
        self.hotkeys[key] = winio.Hotkey(name)
        self.cfg[key] = name
        try:
            save_config(self.cfg, self.config_path)
            self._end_capture("ตั้งปุ่ม %s แล้ว" % name.upper())
        except OSError:
            self._end_capture("ตั้งปุ่มแล้ว แต่บันทึกลง config ไม่ได้")

    # -- main loop ----------------------------------------------------------
    def run(self):
        period = 1.0 / self.cfg.get("fps", 60)
        t_fps = time.perf_counter()
        n = 0
        try:
            while not self.quit:
                t0 = time.perf_counter()
                if self.capturing:
                    self._poll_capture(t0)
                else:
                    if self.hotkeys["hotkey_toggle"].pressed():
                        self.toggle()
                    if self.hotkeys["hotkey_quit"].pressed():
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
        r.attributes("-topmost", bool(self.w.cfg.get("always_on_top", True)))
        r.configure(bg="#10141c")
        r.geometry("+20+60")
        r.resizable(False, False)
        r.protocol("WM_DELETE_WINDOW", self.quit)

        bg, fg = "#10141c", "#dfe6f2"
        f = ("Segoe UI", 10)
        self.lbl_status = tk.Label(r, text="IDLE", font=("Segoe UI", 20, "bold"), fg="#7a7f8a",
                                   bg=bg, width=12)
        self.lbl_status.pack(pady=(10, 0))
        self.settings = None
        self.bind_buttons = {}
        tk.Button(r, text="\u2699", command=self.toggle_settings, font=("Segoe UI Symbol", 13),
                  bg=bg, fg="#9aa5b8", activebackground="#252b38", activeforeground=fg,
                  relief="flat", bd=0, cursor="hand2").place(relx=1.0, x=-6, y=4, anchor="ne")
        self.lbl_note = tk.Label(r, text="", font=f, fg="#9aa5b8", bg=bg)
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
        self.btn = tk.Button(row, text="", command=self.w.toggle, width=16,
                             bg="#2c6df0", fg="white", relief="flat", font=f)
        self.btn.pack(side="left", padx=4)
        self.btn_quit = tk.Button(row, text="", command=self.quit, width=12, bg="#3a2230",
                                  fg="white", relief="flat", font=f)
        self.btn_quit.pack(side="left", padx=4)

        mode = "ส่งปุ่มจริง" if self.w.send_keys else "ทดสอบ (ไม่ส่งปุ่ม)"
        tk.Label(r, text=mode, font=("Segoe UI", 8), fg="#6b7486", bg=bg).pack(pady=(0, 8))

        sw, sh = winio.user32.GetSystemMetrics(0), winio.user32.GetSystemMetrics(1)
        if (sw, sh) != (1920, 1080):
            tk.Label(r, text="จอ %dx%d ไม่ใช่ 1920x1080\nบอทอาจหาแถบมินิเกมไม่เจอ" % (sw, sh),
                     font=f, fg="#ff6b6b", bg=bg).pack(pady=(0, 8))

        r.update_idletasks()
        try:
            winio.make_noactivate(self._hwnd(r), taskbar=True)
            r.withdraw()      # re-show so the taskbar picks up the new style
            r.deiconify()
        except Exception:
            pass
        self.selftest = selftest
        self._t_start = time.time()
        self.tick()

    @staticmethod
    def _hwnd(win) -> int:
        return int(win.frame(), 16)

    # -- settings window ------------------------------------------------------
    def toggle_settings(self):
        if self.settings is not None:
            self.close_settings()
            return
        bg, fg, f = "#10141c", "#dfe6f2", ("Segoe UI", 10)
        r = self.root
        s = tk.Toplevel(r)
        self.settings = s
        s.title("ตั้งค่า")
        s.configure(bg=bg)
        s.resizable(False, False)
        s.transient(r)
        s.attributes("-topmost", True)
        s.geometry("+%d+%d" % (r.winfo_x() + r.winfo_width() + 8, r.winfo_y()))
        s.protocol("WM_DELETE_WINDOW", self.close_settings)

        tk.Label(s, text="ปุ่มลัด (คลิกแล้วกดปุ่มใหม่)", font=f, fg=fg, bg=bg).pack(padx=16, pady=(12, 4))
        for key, title in (("hotkey_toggle", "เริ่ม/หยุด"), ("hotkey_quit", "ออก")):
            b = tk.Button(s, width=22, bg="#252b38", fg=fg, relief="flat", font=f,
                          command=lambda k=key: self.w.begin_capture(k))
            b.pack(padx=16, pady=3)
            self.bind_buttons[key] = (b, title)
        self.lbl_settings_note = tk.Label(s, text=" ", font=("Segoe UI", 8), fg="#9aa5b8", bg=bg)
        self.lbl_settings_note.pack()

        self.var_top = tk.BooleanVar(value=bool(self.w.cfg.get("always_on_top", True)))
        tk.Checkbutton(s, text="อยู่บนสุดเสมอ (Always on top)", variable=self.var_top,
                       command=self.apply_topmost, font=f, fg=fg, bg=bg, selectcolor="#252b38",
                       activebackground=bg, activeforeground=fg).pack(padx=16, pady=(6, 12))
        s.update_idletasks()
        try:
            winio.make_noactivate(self._hwnd(s))
        except Exception:
            pass

    def close_settings(self):
        if self.w.capturing:
            self.w.begin_capture(self.w.capturing)  # same key again = cancel
        if self.settings is not None:
            self.settings.destroy()
        self.settings = None
        self.bind_buttons = {}

    def apply_topmost(self):
        on = bool(self.var_top.get())
        self.root.attributes("-topmost", on)
        self.w.cfg["always_on_top"] = on
        try:
            save_config(self.w.cfg, self.w.config_path)
            self.w.note = "อยู่บนสุด: %s" % ("เปิด" if on else "ปิด")
        except OSError:
            self.w.note = "บันทึกลง config ไม่ได้"

    def tick(self):
        w = self.w
        if w.quit:
            self.root.destroy()
            return
        s = w.status
        self.lbl_status.config(text=s, fg=self.COLORS.get(s, "#dfe6f2"))
        self.lbl_note.config(text=w.note or "กด %s เพื่อเริ่ม" % w.key_label("hotkey_toggle"))
        self.btn.config(text="เริ่ม / หยุด (%s)" % w.key_label("hotkey_toggle"))
        self.btn_quit.config(text="ออก (%s)" % w.key_label("hotkey_quit"))
        if self.settings is not None:
            self.lbl_settings_note.config(text=w.note or " ")
        for key, (b, title) in self.bind_buttons.items():
            waiting = w.capturing == key
            b.config(text="กดปุ่ม..." if waiting else "%s: %s" % (title, w.key_label(key)),
                     bg="#8a6d1d" if waiting else "#252b38")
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
    worker = Worker(cfg, video=args.video, send_keys=not args.no_keys, video_start=args.video_start,
                    config_path=args.config)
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
