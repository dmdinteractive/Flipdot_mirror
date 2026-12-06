"""
settings.py — The mirror's settings: defaults, the web form's schema, and
the live values.

Settings are read on every frame, so a change made on the web page shows up
on the wall within a tenth of a second, even while the mirror is running.
They are saved to ~/.flipdot-mirror/settings.json on every change.

To add a setting: give it a default in DEFAULTS and an entry in SCHEMA. The
web page builds its form from SCHEMA, so no HTML or JavaScript changes.
"""

import config as cfg_mod
from idle import IDLE


# ── Settings ──────────────────────────────────────────────────────

DEFAULTS = {
    "device":      0,
    "resolution":  "640x480",
    "rotate":      "0",
    "mode":        "silhouette",
    "flip":        "on",
    "invert":      "off",
    "zoom":        1.0,
    "pan_x":       0.0,
    "pan_y":       0.0,
    "brightness":  0.0,
    "contrast":    1.0,
    "threshold":   0.5,
    "detail":      0.5,
    "sensitivity": 0.5,
    "presence":    1.0,
    "trails":      0.0,
    "person_cut":    0.5,
    "person_steady": 0.4,
    "idle":        "plasma",
    "idle_after":  15,
    "delay":       0.1,
    "autostart":   "on",
}

IDLE_OPTIONS = [["none", "Nothing (stay blank)"]] + [[k, v[1]] for k, v in IDLE.items()]


def _r(id_, label, mn, mx, step, help_=""):
    return {"id": id_, "label": label, "type": "range", "min": mn, "max": mx,
            "step": step, "help": help_}


def _s(id_, label, options, help_=""):
    return {"id": id_, "label": label, "type": "select", "options": options, "help": help_}


# Grouped for the Camera tab. "device" is rendered by the tab itself, because
# its options come from a live scan rather than a fixed list.
SCHEMA = [
    {"section": "Capture", "params": [
        _s("rotate", "Camera Orientation",
           [["0", "Normal"], ["180", "Upside down — turn picture 180°"],
            ["90", "Turned — rotate picture 90° clockwise"],
            ["270", "Turned — rotate picture 90° counter-clockwise"]],
           "Matches how the camera is mounted. Set this first: zoom, pan and "
           "mirroring all apply to the picture after it is turned upright."),
        _s("resolution", "Capture Resolution",
           [["640x480", "640×480 (fast)"], ["1280x720", "1280×720 (wide)"],
            ["1920x1080", "1920×1080"]],
           "Wide resolutions match the panel's 2:1 shape better, so less is cropped."),
        _r("delay", "Frame Time (s)", 0.05, 0.3, 0.01,
           "How often the panel updates. The serial link tops out around 0.1 s."),
    ]},
    {"section": "Look", "params": [
        _s("mode", "Mode", [["people", "People (person detection)"],
                            ["silhouette", "Silhouette (motion)"],
                            ["dither", "Photo (dithered)"], ["threshold", "Posterised"],
                            ["edges", "Outlines"]],
           "People finds the people in the picture, moving or not, with a "
           "smooth outline. Silhouette shows whatever moves, so still people "
           "fade away."),
        _r("person_cut", "Person Outline", 0.2, 0.8, 0.05,
           "People mode: lower grows the outline (catches hair and loose "
           "clothes), higher tightens it."),
        _r("person_steady", "Outline Steadiness", 0, 0.9, 0.05,
           "People mode: higher stops the outline shimmering, but it trails "
           "behind fast movement."),
        _s("flip", "Mirror Image", [["on", "On — like a mirror"], ["off", "Off — like a camera"]]),
        _s("invert", "Invert", [["off", "Off"], ["on", "On"]]),
        _r("brightness", "Brightness", -0.5, 0.5, 0.05, "Photo and Posterised modes."),
        _r("contrast", "Contrast", 0.5, 3.0, 0.1, "Photo and Posterised modes."),
        _r("threshold", "Posterise Level", 0.1, 0.9, 0.05, "Posterised mode: where black turns white."),
        _r("detail", "Outline Detail", 0.0, 1.0, 0.05, "Outlines mode: higher finds fainter edges."),
        _r("trails", "Motion Trails", 0.0, 0.95, 0.05, "Moving shapes leave a fading ghost."),
    ]},
    {"section": "Framing", "params": [
        _r("zoom", "Zoom", 1.0, 4.0, 0.1),
        _r("pan_x", "Pan ←→", -1.0, 1.0, 0.05, "Only has an effect when zoomed or cropped."),
        _r("pan_y", "Pan ↑↓", -1.0, 1.0, 0.05),
    ]},
    {"section": "Presence", "params": [
        _r("sensitivity", "Motion Sensitivity", 0.0, 1.0, 0.05,
           "Higher picks up subtler movement; lower ignores flicker and noise."),
        _r("presence", "Presence Threshold (%)", 0.2, 10.0, 0.2,
           "How much of the frame must be moving (in People mode: covered by "
           "a person) to count as someone there."),
        _s("idle", "When Nobody's There", IDLE_OPTIONS),
        _r("idle_after", "Idle After (s)", 3, 120, 1),
    ]},
    {"section": "Startup", "params": [
        _s("autostart", "Mirror On Launch",
           [["on", "On — start mirroring when the program starts"],
            ["off", "Off — wait for the Start button"]],
           "On is what you want for an unattended exhibit: after a power cut "
           "the wall comes back as a mirror by itself."),
    ]},
]

_settings = dict(DEFAULTS)


def _coerce(key, value):
    d = DEFAULTS[key]
    if isinstance(d, bool):
        return bool(value)
    if isinstance(d, int):
        return int(float(value))
    if isinstance(d, float):
        return float(value)
    return str(value)


def _load():
    saved = cfg_mod.load_settings()
    for k, v in saved.items():
        if k in DEFAULTS:
            try:
                _settings[k] = _coerce(k, v)
            except (TypeError, ValueError):
                pass


def get_settings():
    return dict(_settings)


def update_settings(changes):
    for k, v in (changes or {}).items():
        if k in DEFAULTS:
            try:
                _settings[k] = _coerce(k, v)
            except (TypeError, ValueError):
                pass
    cfg_mod.save("settings", _settings)
    return get_settings()


def reset_settings():
    _settings.clear()
    _settings.update(DEFAULTS)
    cfg_mod.save("settings", _settings)
    return get_settings()


def resolution(s):
    """"640x480" -> (640, 480), falling back to 640x480 for anything unparseable."""
    try:
        w, h = (int(v) for v in str(s).lower().split("x"))
        return w, h
    except ValueError:
        return 640, 480


_load()
