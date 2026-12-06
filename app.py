"""
app.py — FlipdotMirror: turns a flip dot wall into a live camera mirror.

A standalone program, split out of the FlipDot Console (FlipPyDot) in V8.8.
It opens the panel's serial port itself, so the console must not be driving
the wall at the same time. The port is locked: whichever program starts
second waits, and says so on its web page.

    Web page:  http://<this mac>:8081        (FLIPDOT_MIRROR_PORT to change)
    Settings:  ~/.flipdot-mirror/
    Logs:      ./logs/mirror.log

Run: ./start.sh   (or install as a login-time service with ./install.sh)
"""

import os
import sys
import time
import logging
import logging.handlers
from datetime import datetime

from flask import Flask, Response, jsonify, request, send_from_directory

# ── Paths ─────────────────────────────────────────────────────────
BASE     = os.path.dirname(os.path.abspath(__file__))
FRONTEND = os.path.join(BASE, "frontend")
sys.path.insert(0, os.path.join(BASE, "backend"))

VERSION = "1.0"

# ── Logging ───────────────────────────────────────────────────────
LOG_DIR = os.path.join(BASE, "logs")
os.makedirs(LOG_DIR, exist_ok=True)
_fh = logging.handlers.RotatingFileHandler(
    os.path.join(LOG_DIR, "mirror.log"), maxBytes=5 * 1024 * 1024, backupCount=3)
_ch = logging.StreamHandler(sys.stdout)
for h in (_fh, _ch):
    h.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
logging.basicConfig(level=logging.INFO, handlers=[_fh, _ch])
log = logging.getLogger("mirror")

# ── Core ──────────────────────────────────────────────────────────
import config   as cfg_mod
import settings as settings_mod
import camera   as camera_mod
import mirror   as mirror_mod
import people   as people_mod
from display import Display

panel   = cfg_mod.load_panel()
PORT    = os.environ.get("FLIPDOT_PORT", panel["port"])
BAUD    = int(os.environ.get("FLIPDOT_BAUD", panel["baud_rate"]))
display = Display(PORT, BAUD, panel["layout"])
runner  = mirror_mod.Runner(display)

# ── Flask ─────────────────────────────────────────────────────────
app = Flask(__name__, static_folder=None)


def body():
    return request.get_json(silent=True) or {}


@app.route("/")
def index():
    return send_from_directory(FRONTEND, "index.html")


@app.route("/<path:p>")
def static_files(p):
    return send_from_directory(FRONTEND, p)


# ── Status ────────────────────────────────────────────────────────
@app.route("/api/status")
def api_status():
    return jsonify({
        "version": VERSION,
        "panel": {
            "connected": display.connected,
            "port":      display.port,
            "baud_rate": display.baud,
            "width":     display.W,
            "height":    display.H,
            "max_fps":   round(display.max_fps, 1),
            "error":     display.connect_error,
        },
        "mirror": runner.status(),
        "camera": camera_mod.CAMERA.status(),
        "people": _people_status(),
        "time":   datetime.now().isoformat(),
    })


@app.route("/api/buffer")
def api_buffer():
    """What was last sent to the panel — drives the page's live monitor."""
    return jsonify({"bitmap": display.buffer.astype(int).tolist(),
                    "mirror": runner.status()})


def _people_status():
    ok, err = people_mod.available()
    return {"ok": ok, "error": err}


# ── Mirror transport ──────────────────────────────────────────────
@app.route("/api/start", methods=["POST"])
def api_start():
    runner.start()
    return jsonify({"success": True, "mirror": runner.status()})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    runner.stop(clear=body().get("clear", True))
    return jsonify({"success": True, "mirror": runner.status()})


# ── Settings ──────────────────────────────────────────────────────
@app.route("/api/settings")
def api_settings():
    return jsonify({"settings": settings_mod.get_settings(),
                    "defaults": settings_mod.DEFAULTS,
                    "schema":   settings_mod.SCHEMA})


@app.route("/api/settings", methods=["POST"])
def api_settings_update():
    return jsonify({"success": True, "settings": settings_mod.update_settings(body())})


@app.route("/api/settings/reset", methods=["POST"])
def api_settings_reset():
    return jsonify({"success": True, "settings": settings_mod.reset_settings()})


# ── Camera ────────────────────────────────────────────────────────
@app.route("/api/camera/devices")
def api_camera_devices():
    return jsonify(camera_mod.list_devices())


@app.route("/api/camera/snapshot")
def api_camera_snapshot():
    """Raw camera image with the panel's crop marked — for aiming the camera."""
    jpg = mirror_mod.snapshot_jpeg(display.W, display.H)
    if jpg is None:
        return jsonify({"error": camera_mod.CAMERA.error or "No camera frame"}), 503
    return Response(jpg, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@app.route("/api/camera/preview")
def api_camera_preview():
    """While the mirror runs: what the wall is showing. While it is stopped:
    a processed frame that is NOT sent to the wall, for tuning in peace."""
    st = camera_mod.CAMERA.status()
    if runner.running:
        m = runner.status()
        return jsonify({"success": True, "live": True,
                        "bitmap": display.buffer.astype(int).tolist(),
                        "presence": m["presence"], "present": m["present"],
                        "state": m["state"], "status": st, "people": _people_status()})
    dots, presence, present = mirror_mod.preview_frame(display.W, display.H)
    st = camera_mod.CAMERA.status()
    if dots is None:
        return jsonify({"success": False, "status": st,
                        "error": st.get("error") or "No camera frame"})
    return jsonify({"success": True, "live": False, "bitmap": dots.astype(int).tolist(),
                    "presence": round(presence * 100, 1), "present": present,
                    "state": "preview", "status": st, "people": _people_status()})


# ── Panel connection ──────────────────────────────────────────────
@app.route("/api/ports")
def api_ports():
    import serial.tools.list_ports
    return jsonify([{"port": p.device, "description": p.description}
                    for p in serial.tools.list_ports.comports()])


@app.route("/api/connect", methods=["POST"])
def api_connect():
    d = body()
    port = d.get("port") or display.port
    baud = int(d.get("baud_rate") or display.baud)
    cfg_mod.save_panel(port=port, baud_rate=baud)
    display.reconnect(port=port, baud=baud)
    return jsonify({"success": display.connected, "connected": display.connected,
                    "error": display.connect_error})


# ── Boot ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    web_port = int(os.environ.get("FLIPDOT_MIRROR_PORT", 8081))
    log.info("=" * 52)
    log.info(f"  FLIPDOT MIRROR {VERSION}")
    log.info("=" * 52)

    display.start()
    time.sleep(1.5)            # let the first connect attempt land

    people_mod.available()     # load the person model now and log the result

    if settings_mod.get_settings().get("autostart") == "on":
        runner.start()
    else:
        log.info("Mirror On Launch is off — press Start on the web page")

    log.info(f"Open: http://localhost:{web_port}")
    log.info("=" * 52)
    app.run(host="0.0.0.0", port=web_port, debug=False, threaded=True)
