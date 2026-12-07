"""Offline simulator: tunes the controller against a model of the mini-game."""
import json, os, random, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from controller import Controller

TOP, BOT, H = 362.0, 702.0, 122.0


def fish_path(seed, n, dt, speed=320.0):
    rnd = random.Random(seed)
    y, v = rnd.uniform(420, 640), 0.0
    tgt = y
    out = []
    for i in range(n):
        if rnd.random() < 0.012:
            tgt = rnd.uniform(TOP + 25, BOT - 25)
        v += (np.sign(tgt - y) * speed - v) * 3.0 * dt
        y += v * dt
        y = min(max(y, TOP + 20), BOT - 20)
        out.append(y)
    return out


def run(ctrl, seed, g=950.0, up=1250.0, drag=1.5, lag_frames=2, hz=60, secs=20, noise=1.0, fish_speed=320.0):
    dt = 1.0 / hz
    n = int(secs * hz)
    fish = fish_path(seed, n, dt, fish_speed)
    top, v = 500.0, 0.0
    queue = [False] * lag_frames
    ctrl.reset()
    rnd = random.Random(seed + 99)
    inside = 0
    prog = 0.0
    for i in range(n):
        center = top + H / 2
        hold = ctrl.update(i * dt, fish[i] + rnd.gauss(0, noise), center + rnd.gauss(0, noise))
        queue.append(hold)
        eff = queue.pop(0)
        a = -up if eff else g
        v += (a - drag * v) * dt
        top += v * dt
        if top < TOP:
            top, v = TOP, 0.0
        if top + H > BOT:
            top, v = BOT - H, 0.0
        if abs(fish[i] - (top + H / 2)) < H / 2 - 10:
            inside += 1
    return inside / n


def score(make, **kw):
    r = [run(make(), s, **kw) for s in range(12)]
    return float(np.mean(r)), float(np.min(r))


if __name__ == "__main__":
    base = dict(kd=0.16, lag_s=0.07, hold_on=4.0, hold_off=4.0)
    print("baseline", score(lambda: Controller(**base)))
    best = None
    for kd in (0.08, 0.12, 0.16, 0.2, 0.25):
        for lag in (0.03, 0.07, 0.11):
            for db in (2.0, 6.0, 10.0):
                sc = score(lambda: Controller(kd=kd, lag_s=lag, hold_on=db, hold_off=db))
                if best is None or sc[0] > best[0][0]:
                    best = (sc, (kd, lag, db))
    print("best", best)
