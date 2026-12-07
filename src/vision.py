"""Reads the FiveM fishing mini-game (vertical REEL bar) from a BGR screenshot.

All coordinates in config.json are full-screen (1920x1080) coordinates;
`origin` is the full-screen position of the top-left pixel of `img`.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Optional

import numpy as np

# When packaged as .exe, config.json lives next to the executable.
HERE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


def load_config(path: str | None = None) -> dict:
    with open(path or os.path.join(HERE, "config.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg: dict, path: str | None = None):
    path = path or os.path.join(HERE, "config.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)  # never leaves a half-written config


@dataclass
class State:
    active: bool = False
    fish_y: Optional[float] = None      # full-screen y of fish centre
    frame_top: Optional[float] = None   # full-screen y of frame top edge
    frame_center: Optional[float] = None
    progress: float = 0.0               # 0..1 green bar on the right
    space_lit: bool = False


class Vision:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        t = cfg["track"]
        self.tx0, self.tx1, self.ty0, self.ty1 = t["x0"], t["x1"], t["y0"], t["y1"]
        self.fh = cfg["frame_height"]
        self.edge_cols = cfg["edge_cols"]
        self.fish_min = cfg["fish_min_channel"]
        self._last_top: Optional[float] = None

    # -- helpers -----------------------------------------------------------
    def _crop(self, img, origin, x0, y0, x1, y1):
        ox, oy = origin
        return img[y0 - oy:y1 - oy, x0 - ox:x1 - ox]

    def is_active(self, img, origin) -> bool:
        # Track top is saturated blue (or teal when the frame sits there):
        # B high, R low, B >= G. Left margin of the HUD panel must be dark.
        top = self._crop(img, origin, self.tx0 + 5, self.ty0 + 3, self.tx1 - 5, self.ty0 + 40)
        if top.size == 0:
            return False
        b, g, r = (top[..., i].astype(float).mean() for i in range(3))
        if not (b > 85 and r < 60 and b >= g and b - r > 55):
            return False
        mg = self._crop(img, origin, self.tx0 - 28, self.ty0 + 20, self.tx0 - 8, self.ty1 - 20)
        return mg.size > 0 and mg.mean() < 70

    def progress(self, img, origin) -> float:
        p = self.cfg["progress"]
        col = self._crop(img, origin, p["x0"] + 2, self.ty0, p["x1"] - 2, self.ty1)
        if col.size == 0:
            return 0.0
        g = col[..., 1].astype(int)
        r = col[..., 2].astype(int)
        green = ((g > 200) & (r < 170)).mean(axis=1)  # per row
        rows = np.where(green > 0.5)[0]
        if len(rows) == 0:
            return 0.0
        return float(len(rows)) / (self.ty1 - self.ty0)

    def fish_y(self, img, origin) -> Optional[float]:
        # Fish icon is white inside the frame and pale blue outside it; the blue
        # track background has R < 30, so "R high" isolates it. Thin horizontal
        # frame-border lines are rejected by dropping rows that are mostly lit.
        reg = self._crop(img, origin, self.tx0 + 8, self.ty0, self.tx1 - 8, self.ty1)
        if reg.size == 0:
            return None
        mask = reg[..., 2] > self.fish_min
        row_counts = mask.sum(axis=1)
        mask[row_counts > 0.6 * mask.shape[1]] = False
        ys, xs = np.where(mask)
        if len(ys) < 12:
            return None
        return float(np.median(ys)) + self.ty0

    def frame_top(self, img, origin) -> Optional[float]:
        # Row luminance over fish-free columns, then look for the two thin bright
        # border lines (top & bottom of the frame) exactly frame_height apart.
        pad = 8
        y_start = self.ty0 - pad
        y_end = self.ty1 + pad
        L = None
        for a, b in self.edge_cols:
            part = self._crop(img, origin, a, y_start, b, y_end).astype(float).mean(axis=2).mean(axis=1)
            L = part if L is None else L + part
        if L is None or len(L) < self.fh + 10:
            return None
        L = L / len(self.edge_cols)
        k = 3
        ridge = np.zeros_like(L)
        ridge[k:-k] = L[k:-k] - 0.5 * (L[:-2 * k] + L[2 * k:])
        n = len(L)
        best, best_s = None, -1e9
        for y in range(pad - 2, n - self.fh - pad + 3):
            if y + self.fh >= n:
                break
            s = ridge[y] + ridge[y + self.fh]
            if s > best_s:
                best_s, best = s, y
        if best is None or best_s < 4:
            return None
        return float(best + y_start)

    def analyze(self, img, origin=(0, 0)) -> State:
        st = State()
        st.active = self.is_active(img, origin)
        if not st.active:
            self._last_top = None
            return st
        st.progress = self.progress(img, origin)
        st.fish_y = self.fish_y(img, origin)
        ft = self.frame_top(img, origin)
        if ft is None:
            ft = self._last_top
        st.frame_top = ft
        self._last_top = ft
        if ft is not None:
            st.frame_center = ft + self.fh / 2.0
        sx, sy = self.cfg["space_btn"]["x"], self.cfg["space_btn"]["y"]
        px = self._crop(img, origin, sx - 6, sy - 3, sx + 6, sy + 3)
        if px.size:
            b, g, r = (px[..., i].astype(float).mean() for i in range(3))
            st.space_lit = bool((b + g + r) / 3 > 120)
        return st
