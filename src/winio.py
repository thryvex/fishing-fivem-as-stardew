"""Tiny dependency-free Windows helpers: screen capture (GDI), SendInput, hotkeys."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

import numpy as np

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

try:  # real pixel coordinates on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
BI_RGB = 0
DIB_RGB_COLORS = 0

user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
gdi32.BitBlt.restype = wt.BOOL
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
                            ctypes.c_void_p, wt.UINT]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class ScreenCapture:
    """Grabs one fixed screen rectangle as a BGR numpy array (fast for small areas)."""

    def __init__(self, left: int, top: int, width: int, height: int):
        self.left, self.top, self.w, self.h = left, top, width, height
        self._screen = user32.GetDC(None)
        self._mem = gdi32.CreateCompatibleDC(self._screen)
        self._bmp = gdi32.CreateCompatibleBitmap(self._screen, width, height)
        gdi32.SelectObject(self._mem, self._bmp)
        bi = BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.biWidth = width
        bi.biHeight = -height  # top-down
        bi.biPlanes = 1
        bi.biBitCount = 32
        bi.biCompression = BI_RGB
        self._bi = bi
        self._buf = (ctypes.c_ubyte * (width * height * 4))()

    @property
    def origin(self):
        return (self.left, self.top)

    def grab(self) -> np.ndarray:
        gdi32.BitBlt(self._mem, 0, 0, self.w, self.h, self._screen,
                     self.left, self.top, SRCCOPY | CAPTUREBLT)
        gdi32.GetDIBits(self._mem, self._bmp, 0, self.h, self._buf,
                        ctypes.byref(self._bi), DIB_RGB_COLORS)
        arr = np.frombuffer(self._buf, dtype=np.uint8).reshape(self.h, self.w, 4)
        return arr[:, :, :3]

    def close(self):
        try:
            gdi32.DeleteObject(self._bmp)
            gdi32.DeleteDC(self._mem)
            user32.ReleaseDC(None, self._screen)
        except Exception:
            pass


# ---- SendInput (scan-code keyboard, works for games that ignore virtual keys) ----
ULONG_PTR = ctypes.c_size_t
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
INPUT_KEYBOARD = 1

SCANCODES = {"space": 0x39, "e": 0x12, "f": 0x21, "x": 0x2D, "enter": 0x1C}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT


def _send_scan(scan: int, up: bool):
    flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
    inp = INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(0, scan, flags, 0, 0))
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


class KeyHolder:
    """Holds/releases one key; re-sends key-down like auto-repeat while held."""

    def __init__(self, key: str = "space", repeat_s: float = 0.03, enabled: bool = True):
        self.scan = SCANCODES[key.lower()]
        self.repeat_s = repeat_s
        self.enabled = enabled
        self.down = False
        self._last = 0.0

    def set(self, want: bool, now: float):
        if want:
            if not self.down or now - self._last >= self.repeat_s:
                if self.enabled:
                    _send_scan(self.scan, up=False)
                self.down = True
                self._last = now
        elif self.down:
            if self.enabled:
                _send_scan(self.scan, up=True)
            self.down = False

    def release(self):
        if self.down and self.enabled:
            _send_scan(self.scan, up=True)
        self.down = False


# ---- global hotkeys by polling ----
VK = {"f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
      "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B}
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short


class Hotkey:
    def __init__(self, name: str):
        self.vk = VK[name.lower()]
        self._was = False

    def pressed(self) -> bool:
        now = bool(user32.GetAsyncKeyState(self.vk) & 0x8000)
        fired = now and not self._was
        self._was = now
        return fired


def foreground_title() -> str:
    h = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, buf, n + 1)
    return buf.value


def make_noactivate(hwnd: int):
    """Clicking the overlay must not steal focus from the game."""
    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
