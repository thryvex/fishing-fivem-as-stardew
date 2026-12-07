"""Decides hold/release of SPACE so the frame follows the fish.

Frame physics measured from the clip (30 fps video, converted to seconds):
released -> falls with ~950 px/s^2, held -> rises with ~1250 px/s^2 net,
with ~1-3 frames of input lag. A predictive PD + hysteresis controller
(switching on position error plus velocity error) is robust to that.
"""
from __future__ import annotations

from typing import Optional


class Controller:
    def __init__(self, kd: float = 0.16, lag_s: float = 0.07, hold_on: float = 4.0,
                 hold_off: float = 4.0, vel_alpha: float = 0.5, bias: float = 0.0):
        self.kd = kd            # seconds of velocity error added to position error
        self.lag = lag_s        # how far ahead to predict the frame centre
        self.on = hold_on       # px beyond which we start holding
        self.off = hold_off     # px beyond which we release
        self.alpha = vel_alpha
        self.bias = bias        # px, positive makes the frame sit lower than the fish
        self.reset()

    def reset(self):
        self.t_prev: Optional[float] = None
        self.f_prev: Optional[float] = None
        self.c_prev: Optional[float] = None
        self.vf = 0.0
        self.vc = 0.0
        self.hold = False

    def update(self, t: float, fish: Optional[float], center: Optional[float]) -> bool:
        if fish is None or center is None:
            return self.hold  # keep last command for a missed frame
        if self.t_prev is not None and t > self.t_prev:
            dt = t - self.t_prev
            vf = (fish - self.f_prev) / dt
            vc = (center - self.c_prev) / dt
            self.vf += self.alpha * (vf - self.vf)
            self.vc += self.alpha * (vc - self.vc)
        self.t_prev, self.f_prev, self.c_prev = t, fish, center
        c_pred = center + self.vc * self.lag
        f_pred = fish + self.vf * self.lag + self.bias
        # u > 0 : frame is (or is heading) below the fish -> need to go up -> hold
        u = (c_pred - f_pred) + self.kd * (self.vc - self.vf)
        if self.hold:
            if u < -self.off:
                self.hold = False
        else:
            if u > self.on:
                self.hold = True
        return self.hold
