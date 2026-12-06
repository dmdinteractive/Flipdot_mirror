"""
config.py — Where FlipdotMirror keeps its settings.

Everything lives in ~/.flipdot-mirror/, never inside the git folder, so
update.sh (git reset --hard) can never wipe a tuned installation.

    settings.json  camera + look + presence settings (the web page edits these)
    panel.json     serial port, baud rate and module layout

On first run, anything missing is borrowed from the FlipDot Console's own
config in ~/.flipdot/ when it exists: the port, the layout the Panel Wizard
built, and the Camera tab's old settings. So a Mac that already ran the
console's mirror comes up with the same picture, without re-entering anything.
The console's files are only ever read, never written.
"""

import os
import json
import logging

log = logging.getLogger(__name__)

CONFIG_DIR  = os.path.expanduser("~/.flipdot-mirror")
CONSOLE_DIR = os.path.expanduser("~/.flipdot")

# The 18-module 84x42 wall this ships for (same as the console's default).
DEFAULT_LAYOUT = [
    [0,  2,  4],
    [1,  3,  5],
    [6,  8,  10],
    [7,  9,  11],
    [12, 14, 16],
    [13, 15, 17],
]

DEFAULT_PANEL = {
    "port":      "/dev/cu.usbserial-BG01DCHX",
    "baud_rate": 57600,
    "layout":    DEFAULT_LAYOUT,
}


def _path(name, base=CONFIG_DIR):
    return os.path.join(base, f"{name}.json")


def _read(path):
    if not os.path.isfile(path):
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except Exception as e:
        log.warning(f"Could not read {path}: {e}")
        return None


def load(name):
    """A saved config as a dict ({} if missing or unreadable)."""
    data = _read(_path(name))
    return data if isinstance(data, dict) else {}


def save(name, data):
    """Write atomically: .tmp then rename, so a power cut can't truncate it."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    p = _path(name)
    try:
        with open(p + ".tmp", "w") as f:
            json.dump(data, f, indent=2)
        os.replace(p + ".tmp", p)
        return True
    except Exception as e:
        log.error(f"Config save failed ({name}): {e}")
        return False


# ── Panel ─────────────────────────────────────────────────────────

def load_panel():
    """Port, baud and layout. Own file first, then the console's, then defaults."""
    panel = dict(DEFAULT_PANEL)
    own = load("panel")
    if own:
        panel.update({k: v for k, v in own.items() if k in DEFAULT_PANEL})
        return panel

    borrowed = []
    console_cfg = _read(_path("config", CONSOLE_DIR)) or {}
    for k in ("port", "baud_rate"):
        if console_cfg.get(k):
            panel[k] = console_cfg[k]
            borrowed.append(k)
    layout = _read(_path("layout", CONSOLE_DIR))
    if isinstance(layout, list) and layout:
        panel["layout"] = layout
        borrowed.append("layout")
    if borrowed:
        log.info(f"Using the FlipDot Console's {', '.join(borrowed)} from {CONSOLE_DIR}")
    save("panel", panel)
    return panel


def save_panel(**changes):
    panel = load_panel()
    panel.update({k: v for k, v in changes.items() if k in DEFAULT_PANEL})
    save("panel", panel)
    return panel


# ── Mirror settings ───────────────────────────────────────────────

def load_settings():
    """Saved mirror settings; on first run, the console's old Camera tab ones."""
    own = load("settings")
    if own:
        return own
    old = _read(_path("camera", CONSOLE_DIR))
    if isinstance(old, dict) and old:
        log.info(f"Imported camera settings from {_path('camera', CONSOLE_DIR)}")
        save("settings", old)
        return old
    return {}
