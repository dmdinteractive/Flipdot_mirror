"""
mirror.py — Camera frame -> panel dots, and the loop that drives the wall.

    MirrorProcessor  one camera frame in, one panel frame out (people,
                     silhouette, photo, posterised or outlines), plus the
                     measure that decides whether anyone is there
    MirrorShow       the endless stream of frames: the mirror while someone
                     is moving, an idle animation after `idle_after` seconds
                     of stillness, "NO CAMERA" if the camera is missing
    Runner           the one and only writer to the panel: plays a MirrorShow
                     at the rate the serial link can actually carry

The processing is unchanged from FlipPyDot V8.7's camera.py, so the picture
looks exactly as it did in the console's Camera tab.
"""

import time
import logging
import threading

import numpy as np

import people
from camera   import CAMERA
from idle     import IDLE, to_dots
from settings import get_settings

log = logging.getLogger(__name__)

TICK = 0.02          # longest single sleep, so Stop reacts within a blink


def _have_cv():
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


# ── Text for status messages on the panel ─────────────────────────

def message(w, h, text, size=10):
    """Render a short message (e.g. NO CAMERA) as panel dots."""
    from PIL import Image, ImageDraw, ImageFont
    try:
        font = ImageFont.load_default(size=size)    # Pillow >= 10.1
    except TypeError:
        font = ImageFont.load_default()
    img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(img)
    l, t, r, b = draw.textbbox((0, 0), text, font=font)
    draw.text(((w - (r - l)) // 2 - l, (h - (b - t)) // 2 - t), text, fill=255, font=font)
    return (np.array(img) >= 128).astype(np.uint8)


# ── Processing ────────────────────────────────────────────────────

# Camera Orientation setting -> quarter turns for np.rot90 (which turns
# counter-clockwise, so a clockwise turn is negative).
_TURNS = {"90": -1, "180": 2, "270": 1}


def upright(g, s):
    """Turn the raw camera frame upright for however the camera is mounted.
    Done before everything else, so crop, zoom, pan and mirroring all work
    on the upright picture and behave the same whichever way it hangs."""
    k = _TURNS.get(str(s.get("rotate", "0")))
    return np.ascontiguousarray(np.rot90(g, k)) if k else g


def crop_box(W, H, tw, th, zoom=1.0, pan_x=0.0, pan_y=0.0):
    """The region of a WxH camera frame that maps onto a tw x th panel."""
    target = tw / th
    cw, ch = (H * target, H) if W / H > target else (W, W / target)
    cw, ch = int(cw / max(1.0, zoom)), int(ch / max(1.0, zoom))
    x0 = int((W - cw) / 2 * (1 + max(-1.0, min(1.0, pan_x))))
    y0 = int((H - ch) / 2 * (1 + max(-1.0, min(1.0, pan_y))))
    return x0, y0, cw, ch


class MirrorProcessor:
    """Camera frame -> panel dots. Holds the state that has to persist between
    frames: the background model, auto-exposure, trails and the motion level."""

    def __init__(self):
        self.mog = None
        self._mog_key = None
        self.heat = None
        self.lo, self.hi = 0.0, 255.0
        self.presence = 0.0          # fraction of the panel that is moving (or,
                                     # in People mode, covered by a person)
        self._learned = 0            # frames the background model has seen
        self.seg = None              # PersonSegmenter, made on first People frame

    def process(self, g, w, h, s, color=None):
        """g: grey camera frame. color: the same frame in colour (BGR), used
        by People mode, which is more accurate in colour; grey works too."""
        import cv2

        mode = s["mode"]
        if mode == "people" and not people.available()[0]:
            mode = "silhouette"          # no model: fall back, never go dark

        g = upright(g, s)
        pw, ph = w * 4, h * 4                    # work at 4x, then downsample
        # Pan is authored in the mirrored view the user sees, so flip it back.
        pan_x = -s["pan_x"] if s["flip"] == "on" else s["pan_x"]
        x0, y0, cw, ch = crop_box(g.shape[1], g.shape[0], w, h,
                                  s["zoom"], pan_x, s["pan_y"])
        img = cv2.resize(g[y0:y0 + ch, x0:x0 + cw], (pw, ph), interpolation=cv2.INTER_AREA)
        if s["flip"] == "on":
            img = img[:, ::-1].copy()

        if mode == "people":
            f = self._people(g if color is None else upright(color, s),
                             x0, y0, cw, ch, w, h, s)
        else:
            f = self._motion_and_picture(img, mode, w, h, pw, ph, s)

        if s["invert"] == "on":
            f = 1 - f
        trail = s["trails"]
        if trail > 0 and self.heat is not None and self.heat.shape == f.shape:
            self.heat = np.maximum(self.heat * trail, f)
        else:
            self.heat = f
        solid = mode in ("people", "silhouette", "threshold") and trail == 0
        return to_dots(self.heat, "solid" if solid else "dither")

    def _people(self, frame, x0, y0, cw, ch, w, h, s):
        """People mode: the person model's outline, at panel size."""
        import cv2
        crop = frame[y0:y0 + ch, x0:x0 + cw]
        if s["flip"] == "on":
            crop = crop[:, ::-1]
        if self.seg is None:
            self.seg = people.PersonSegmenter()
        m = self.seg.mask(np.ascontiguousarray(crop), s["person_steady"])
        # Average the model's 256x144 map down to one value per dot, then
        # cut. Averaging first is what gives a clean, unjagged outline.
        soft = cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA)
        f = (soft >= s["person_cut"]).astype(np.float32)
        self.presence = float(f.mean())
        return f

    def _motion_and_picture(self, img, mode, w, h, pw, ph, s):
        """Every other mode: motion detection (for Silhouette and for
        deciding whether anyone is there) plus the picture itself."""
        import cv2
        var = 8 + (1 - s["sensitivity"]) * 56
        if self.mog is None or self._mog_key != (pw, ph, var):
            self.mog = cv2.createBackgroundSubtractorMOG2(history=300, varThreshold=var,
                                                          detectShadows=False)
            self._mog_key = (pw, ph, var)
            self._learned = 0
        fg = self.mog.apply(img)
        self._learned += 1
        if self._learned < 4:
            fg[:] = 0       # a fresh model calls everything foreground — ignore it
        fg = cv2.morphologyEx(cv2.medianBlur(fg, 5), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        fg_small = cv2.resize(fg, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
        self.presence = float((fg_small > 0.4).mean())

        if mode == "silhouette":
            f = (fg_small > 0.4).astype(np.float32)
        elif mode == "edges":
            hi_t = 40 + (1 - s["detail"]) * 160
            e = cv2.Canny(cv2.GaussianBlur(img, (5, 5), 0), hi_t * 0.4, hi_t)
            f = np.clip(cv2.resize(e, (w, h), interpolation=cv2.INTER_AREA)
                        .astype(np.float32) / 255 * 4, 0, 1)
        else:
            small = cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32)
            # Auto-exposure, smoothed so a person stepping in doesn't make the
            # whole background pump.
            p_lo, p_hi = np.percentile(small, (3, 97))
            self.lo = self.lo * 0.85 + p_lo * 0.15
            self.hi = self.hi * 0.85 + p_hi * 0.15
            f = (small - self.lo) / max(8.0, self.hi - self.lo)
            f = (f - 0.5) * s["contrast"] + 0.5 + s["brightness"]
            if mode == "threshold":
                f = (f >= s["threshold"]).astype(np.float32)
        return f

    def present(self, s):
        return self.presence * 100 >= s["presence"]


class MirrorShow:
    """Endless (dots, delay) frames for a w x h panel.

    `state` says what is on the wall right now: "mirror", "idle" or
    "no camera". Settings are re-read every frame, so edits apply live.
    """

    def __init__(self):
        self.proc = MirrorProcessor()
        self.state = "starting"
        self.present = False

    def frames(self, w, h):
        have_cv = _have_cv()
        quiet = 0.0
        idle_gen = None
        while True:
            s = get_settings()
            delay = max(0.03, s["delay"])
            g = CAMERA.read(s["device"], s["resolution"]) if have_cv else None
            if g is None:
                self.state, self.present = "no camera", False
                idle_gen = None
                yield message(w, h, "NO CAMERA"), max(delay, 1.0)
                continue

            dots = self.proc.process(g, w, h, s, CAMERA.color_for(g))
            self.present = self.proc.present(s)
            quiet = 0.0 if self.present else quiet + delay
            idle = s["idle"]
            if idle in IDLE and quiet >= s["idle_after"]:
                if idle_gen is None:
                    idle_gen = IDLE[idle][0](w, h, duration=10 ** 7, delay=delay)
                self.state = "idle"
                yield next(idle_gen)
                continue
            idle_gen = None
            self.state = "mirror"
            yield dots, delay


# ── Runner: the only thing that writes to the panel ───────────────

class Runner:
    def __init__(self, display):
        self._display = display
        self._lock = threading.Lock()
        self._gen = 0
        self._show = None
        self._last_sent = None
        self.running = False
        self.fps = 0.0

    def start(self):
        with self._lock:
            self._gen += 1
            gen = self._gen
            self._show = MirrorShow()
            self._last_sent = None
            self.running = True
        threading.Thread(target=self._run, args=(gen, self._show),
                         daemon=True, name="mirror").start()
        log.info("Mirror started")

    def stop(self, clear=True):
        with self._lock:
            self._gen += 1
            self.running = False
            self._show = None
            self._last_sent = None
            self.fps = 0.0
        if clear:
            self._display.clear()
        log.info("Mirror stopped")

    def status(self):
        show = self._show
        return {
            "running": self.running,
            "state":   show.state if (show and self.running) else "stopped",
            "present": bool(show and show.present),
            "presence": round(show.proc.presence * 100, 1) if show else 0.0,
            "fps":     round(self.fps, 1),
        }

    def _run(self, gen, show):
        d = self._display
        count, t_count = 0, time.time()
        try:
            while self._gen == gen:
                w, h = d.W, d.H
                for dots, delay in show.frames(w, h):
                    if self._gen != gen:
                        return
                    if (d.W, d.H) != (w, h):
                        break                      # panel reconnected at a new size
                    t0 = time.time()
                    self._emit(dots)
                    count += 1
                    if t0 - t_count >= 2.0:
                        self.fps = count / (t0 - t_count)
                        count, t_count = 0, t0
                    # Never ask for more than the wire can carry, and charge
                    # the write against the frame time so the rate holds.
                    period = max(float(delay), 1.0 / d.max_fps)
                    if not self._sleep(period - (time.time() - t0), gen):
                        return
        except Exception as e:
            log.error(f"Mirror loop crashed: {e}", exc_info=True)
            with self._lock:
                if self._gen == gen:
                    self.running = False

    def _emit(self, frame):
        # Unchanged frames aren't re-sent: an empty room in silhouette mode
        # would otherwise keep the serial line saturated for nothing.
        if self._last_sent is not None and np.array_equal(frame, self._last_sent):
            return
        self._last_sent = frame.copy()
        self._display.send(frame)

    def _sleep(self, seconds, gen):
        end = time.time() + max(0.0, seconds)
        while self._gen == gen:
            left = end - time.time()
            if left <= 0:
                return True
            time.sleep(min(TICK, left))
        return False


# ── Web page live views ───────────────────────────────────────────

_preview_proc = MirrorProcessor()


def snapshot_jpeg(w, h, max_w=480):
    """The raw camera image with the panel's crop drawn on it, as JPEG bytes."""
    if not _have_cv():
        return None
    import cv2
    s = get_settings()
    g = CAMERA.read(s["device"], s["resolution"])
    if g is None:
        return None
    g = upright(g, s)
    from_w, from_h = g.shape[1], g.shape[0]
    pan_x = -s["pan_x"] if s["flip"] == "on" else s["pan_x"]
    x0, y0, cw, ch = crop_box(from_w, from_h, w, h, s["zoom"], pan_x, s["pan_y"])
    img = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    if s["flip"] == "on":
        img = img[:, ::-1].copy()
        x0 = from_w - x0 - cw
    shade = (img * 0.35).astype(np.uint8)
    shade[y0:y0 + ch, x0:x0 + cw] = img[y0:y0 + ch, x0:x0 + cw]
    cv2.rectangle(shade, (x0, y0), (x0 + cw - 1, y0 + ch - 1), (0, 220, 255), 2)
    scale = min(1.0, max_w / from_w)
    if scale < 1.0:
        shade = cv2.resize(shade, (int(from_w * scale), int(from_h * scale)),
                           interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", shade, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return buf.tobytes() if ok else None


def preview_frame(w, h):
    """One processed frame for the web page while the mirror is stopped,
    so settings can be tuned without the wall clacking."""
    if not _have_cv():
        return None, 0.0, False
    s = get_settings()
    g = CAMERA.read(s["device"], s["resolution"])
    if g is None:
        return None, 0.0, False
    dots = _preview_proc.process(g, w, h, s, CAMERA.color_for(g))
    return dots, _preview_proc.presence, _preview_proc.present(s)
