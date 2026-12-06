"""
idle.py — Dot conversion and the attract animations shown when nobody is there.

Copied from FlipPyDot's backend/generative.py (V8.7) so FlipdotMirror runs
without the console installed. Only the pieces the mirror needs came across:
the field -> dots converter and the seven idle animations offered in the
"When Nobody's There" setting.

Each animation is a generator yielding (dots, delay). Fields are float 0..1
per dot; to_dots() turns them into 1-bit dots with ordered (Bayer) dithering,
which keeps a slowly changing field from making the whole panel buzz.
"""

import math
import random

import numpy as np


def _bayer(n):
    m = np.array([[0, 2], [3, 1]])
    while m.shape[0] < n:
        m = np.block([[4 * m, 4 * m + 2], [4 * m + 3, 4 * m + 1]])
    return (m + 0.5) / m.size


BAYER8 = _bayer(8)
_THRESH = {}
_GRIDS = {}


def threshold_map(w, h):
    t = _THRESH.get((w, h))
    if t is None:
        t = np.tile(BAYER8, (h // 8 + 1, w // 8 + 1))[:h, :w].astype(np.float32)
        _THRESH[(w, h)] = t
    return t


def grid(w, h):
    g = _GRIDS.get((w, h))
    if g is None:
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        g = (x, y)
        _GRIDS[(w, h)] = g
    return g


def to_dots(field, style="dither", bands=5):
    """Field (0..1 floats) -> uint8 dots.

    dither  — ordered dither: brightness becomes dot density
    solid   — hard threshold at 0.5: crisp shapes
    contour — 1px isolines between brightness bands: topographic look
    invert  — dither, negative
    """
    f = np.clip(field, 0.0, 1.0)
    h, w = f.shape
    if style == "solid":
        out = f >= 0.5
    elif style == "contour":
        q = np.floor(f * max(1, int(bands)) - 1e-6).astype(np.int16)
        out = np.zeros((h, w), dtype=bool)
        out[:, 1:] |= q[:, 1:] != q[:, :-1]
        out[1:, :] |= q[1:, :] != q[:-1, :]
    elif style == "invert":
        out = (1.0 - f) > threshold_map(w, h)
    else:
        out = f > threshold_map(w, h)
    return out.astype(np.uint8)


def _times(duration, delay, speed=1.0):
    """Yield animation time for each frame. Time is frame-index based so the
    preview and the panel agree, and `speed` scales motion without changing
    the frame rate (which is the wire's business, not the animation's)."""
    delay = max(0.01, float(delay))
    n = max(1, int(round(float(duration) / delay)))
    s = float(speed)
    for i in range(n):
        yield i * delay * s


# ── idle animations ───────────────────────────────────────────────

def anim_plasma(w=84, h=42, duration=30, delay=0.1, speed=1.0, scale=1.0,
                style="dither", **kw):
    x, y = grid(w, h)
    s = 0.12 / max(0.2, float(scale))
    cx, cy = x * s, y * s
    mx, my = w * s / 2, h * s / 2
    for t in _times(duration, delay, speed):
        v  = np.sin(cx + t)
        v += np.sin((cy + t) * 0.9)
        v += np.sin((cx + cy + t) * 0.6)
        v += np.sin(np.sqrt((cx - mx - 3 * math.sin(t * 0.5)) ** 2 +
                            (cy - my - 2 * math.cos(t * 0.3)) ** 2) * 1.5 + t)
        yield to_dots(0.5 + v / 5.5, style), delay


def anim_interference(w=84, h=42, duration=30, delay=0.1, speed=1.0,
                      sources=3, wavelength=8, style="solid", **kw):
    x, y = grid(w, h)
    n = max(1, int(sources))
    k = 2 * math.pi / max(2.0, float(wavelength))
    for t in _times(duration, delay, speed):
        acc = np.zeros((h, w), dtype=np.float32)
        for i in range(n):
            ph = i * 2 * math.pi / n
            sx = w / 2 + w * 0.38 * math.sin(t * 0.37 * (1 + i * 0.21) + ph)
            sy = h / 2 + h * 0.38 * math.cos(t * 0.29 * (1 + i * 0.17) + ph * 1.3)
            acc += np.sin(k * np.hypot(x - sx, y - sy) - t * 3)
        yield to_dots(0.5 + 0.5 * acc / n, style), delay


def anim_ocean(w=84, h=42, duration=30, delay=0.1, speed=1.0, swell=1.0,
               level=0.5, style="dither", **kw):
    x, y = grid(w, h)
    xs = np.arange(w, dtype=np.float32)
    sw = float(swell)
    for t in _times(duration, delay, speed):
        surf = h * (1 - float(level)) + sw * (
            h * 0.12 * np.sin(xs * 0.08 - t * 1.1) +
            h * 0.06 * np.sin(xs * 0.19 + t * 1.7) +
            h * 0.03 * np.sin(xs * 0.41 - t * 2.9))
        depth = y - surf[None, :]
        body = 0.45 + 0.55 * np.clip(depth / (h * 0.6), 0, 1)
        body += 0.12 * np.sin(x * 0.5 + np.sin(y * 0.3 + t * 2) * 2)   # caustics
        f = np.where(depth < 0, 0.0, body)
        f = np.where((depth >= 0) & (depth < 1.5), 1.0, f)              # crest
        yield to_dots(f, style), delay


def anim_wave_tank(w=84, h=42, duration=40, delay=0.1, drops=1.0,
                   damping=0.97, style="dither", **kw):
    """A real 2D wave equation. Raindrops land, rings spread, reflect off
    the panel edges and interfere — nothing here is faked with circles."""
    x, y = grid(w, h)
    u  = np.zeros((h, w), dtype=np.float32)
    up = np.zeros((h, w), dtype=np.float32)
    damp = float(damping)
    rate = float(drops) * float(delay)
    first = True
    for _ in _times(duration, delay):
        if first or random.random() < rate:
            first = False
            cx, cy = random.uniform(4, w - 4), random.uniform(4, h - 4)
            bump = 2.5 * np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / 4.0)
            u -= bump
            up -= bump
        for _ in range(3):
            p = np.pad(u, 1, mode="edge")
            lap = p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] - 4 * u
            un = (2 * u - up + 0.4 * lap) * damp       # c^2 = 0.4 < 0.5: stable
            up, u = u, un
        # Still water is dark; crests and troughs both light up, so a ring
        # reads as a bright double line spreading across a black pond.
        yield to_dots(np.abs(u) * 1.6 - 0.08, style), delay


def anim_topography(w=84, h=42, duration=30, delay=0.1, speed=1.0, bands=6,
                    style="contour", **kw):
    x, y = grid(w, h)
    rng = random.Random()
    waves = []
    for i in range(7):
        ang = rng.uniform(0, 2 * math.pi)
        k = rng.uniform(0.04, 0.16)
        waves.append((k * math.cos(ang), k * math.sin(ang),
                      rng.uniform(-0.6, 0.6), rng.uniform(0, 6.3), 1.0 / (1 + i * 0.4)))
    total = sum(wv[4] for wv in waves)
    for t in _times(duration, delay, speed):
        v = np.zeros((h, w), dtype=np.float32)
        for kx, ky, om, ph, a in waves:
            v += a * np.sin(kx * x + ky * y + om * t + ph)
        yield to_dots(0.5 + 0.5 * v / total, style, bands), delay


def anim_breathe(w=84, h=42, duration=30, delay=0.1, period=6.0, depth=1.0, **kw):
    x, y = grid(w, h)
    r = np.hypot((x - w / 2) / (w / 2), (y - h / 2) / (h / 2)) / math.sqrt(2)
    for t in _times(duration, delay):
        level = (0.5 - 0.5 * math.cos(2 * math.pi * t / max(1.0, float(period)))) * float(depth)
        yield to_dots(level * 1.7 - r * 0.7, "dither"), delay


def anim_aurora(w=84, h=42, duration=30, delay=0.1, speed=1.0, **kw):
    x, y = grid(w, h)
    xs = np.arange(w, dtype=np.float32)
    for t in _times(duration, delay, speed):
        phase = np.sin(xs * 0.07 + t * 0.5) * 3 + np.sin(xs * 0.023 - t * 0.3) * 5
        col = 0.55 + 0.45 * np.sin(xs * 0.15 + phase + t)
        y0 = h * 0.25 + h * 0.15 * np.sin(xs * 0.05 + t * 0.4)
        dy = y - y0[None, :]
        tail = np.where(dy > 0, np.exp(-dy / (h * 0.35)), np.exp(-(dy / 3.0) ** 2))
        yield to_dots(col[None, :] * tail, "dither"), delay


# id -> (generator, label). Order here is the order in the settings menu.
IDLE = {
    "plasma":       (anim_plasma,       "Plasma"),
    "ocean":        (anim_ocean,        "Ocean"),
    "aurora":       (anim_aurora,       "Aurora"),
    "interference": (anim_interference, "Interference"),
    "topography":   (anim_topography,   "Topography"),
    "breathe":      (anim_breathe,      "Breathe"),
    "wave_tank":    (anim_wave_tank,    "Wave Tank"),
}
