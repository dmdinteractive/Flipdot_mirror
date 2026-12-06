"""
camera.py — Webcam capture and camera discovery.

One background thread owns the camera and keeps only the newest frame, so
however slowly the panel consumes frames (~10 fps on the wire) we never fall
behind a 30 fps camera. The camera opens on first use and is released again
after IDLE_RELEASE seconds with nobody reading, so its light goes off when
the mirror is stopped and the web page is closed.

macOS: the process that opens the camera needs Camera permission (System
Settings > Privacy & Security > Camera). That is why install.sh sets this
program up as a LaunchAgent, which runs in the logged-in user's session and
can be granted the permission, rather than as a boot-time LaunchDaemon,
which cannot.
"""

import re
import json
import time
import logging
import threading
import subprocess

from settings import resolution as resolution_of

log = logging.getLogger(__name__)

IDLE_RELEASE = 8.0      # seconds with no reader before the camera is closed
RETRY_AFTER  = 5.0      # seconds to wait before retrying a camera that failed


# ── Capture ───────────────────────────────────────────────────────

class Camera:
    def __init__(self):
        self._lock      = threading.Lock()
        self._gen       = 0
        self._running   = False
        self._frame     = None
        self._pair      = None        # (grey, colour) of the newest frame
        self._last_use  = 0.0
        self._failed_at = 0.0
        self._failed_key = None
        self.key        = None        # (device, width, height) currently open
        self.error      = None
        self.fps        = 0.0
        self.shape      = None

    def read(self, device=0, resolution="640x480", timeout=4.0):
        """Newest grayscale frame (uint8 HxW), or None if there is no camera."""
        key = (int(device),) + resolution_of(resolution)
        self._last_use = time.time()
        with self._lock:
            if self._running and key != self.key:
                self._gen += 1                       # retire the old thread
                self._running = False
                self._frame = None
            if not self._running:
                if key == self._failed_key and time.time() - self._failed_at < RETRY_AFTER:
                    return None
                self._gen += 1
                self._running = True
                self.key = key
                threading.Thread(target=self._loop, args=(key, self._gen),
                                 daemon=True, name="camera").start()
        end = time.time() + timeout
        while self._frame is None and self._running and time.time() < end:
            time.sleep(0.02)
        return self._frame

    def color_for(self, grey):
        """The colour (BGR) version of a frame read() returned, or None if a
        newer frame has replaced it. People mode is more accurate in colour."""
        pair = self._pair
        return pair[1] if pair is not None and pair[0] is grey else None

    @property
    def running(self):
        return self._running

    def status(self):
        return {"running": self._running, "error": self.error,
                "device": self.key[0] if self.key else None,
                "fps": round(self.fps, 1),
                "frame": list(self.shape[::-1]) if self.shape else None}

    def _fail(self, msg, key, gen):
        log.warning(f"Camera: {msg}")
        with self._lock:
            if self._gen == gen:
                self.error = msg
                self._failed_at = time.time()
                self._failed_key = key
                self._running = False

    def _loop(self, key, gen):
        device, cw, ch = key
        try:
            import cv2
        except ImportError:
            return self._fail("OpenCV is not installed — run: .venv/bin/pip install "
                              "-r requirements.txt", key, gen)
        cap = cv2.VideoCapture(device)
        if not cap.isOpened():
            cap.release()
            return self._fail(f"Camera {device} could not be opened — is it plugged in, and "
                              "does this app have Camera permission?", key, gen)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, cw)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, ch)
        log.info(f"Camera {device} opened ({cw}x{ch} requested)")
        misses, count, t0 = 0, 0, time.time()
        try:
            while self._gen == gen and time.time() - self._last_use < IDLE_RELEASE:
                ok, img = cap.read()
                if not ok or img is None:
                    misses += 1
                    if misses > 40:
                        return self._fail(f"Camera {device} stopped delivering frames "
                                          "(permission denied or in use by another app?)",
                                          key, gen)
                    time.sleep(0.05)
                    continue
                misses = 0
                frame = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
                self._pair = (frame, img if img.ndim == 3 else None)
                self._frame = frame
                self.shape = frame.shape
                self.error = None
                count += 1
                if time.time() - t0 >= 2.0:
                    self.fps = count / (time.time() - t0)
                    count, t0 = 0, time.time()
        finally:
            cap.release()
            with self._lock:
                if self._gen == gen:
                    self._running = False
                    self._frame = None
                    self._pair = None
                    self.fps = 0.0
            log.info(f"Camera {device} released")


CAMERA = Camera()


# ── Device discovery ──────────────────────────────────────────────

_names_cache = {"t": 0.0, "list": []}


def _parse_unique_id(uid):
    """macOS reports a USB camera's unique id as location + vendor + product,
    e.g. 0x14200000046d0825 -> location 0x14200000, 046d:0825."""
    if not re.fullmatch(r"0x[0-9a-fA-F]{9,}", uid or ""):
        return {}
    n = int(uid, 16)
    return {"usb_location": "0x%08x" % (n >> 32),
            "vid_pid": "%04x:%04x" % ((n >> 16) & 0xFFFF, n & 0xFFFF)}


def _system_camera_names():
    """Names and USB addresses of attached cameras, from macOS. Cached briefly
    because system_profiler takes the better part of a second."""
    if time.time() - _names_cache["t"] < 10:
        return _names_cache["list"]
    out = []
    try:
        raw = subprocess.run(["system_profiler", "SPCameraDataType", "-json"],
                             capture_output=True, text=True, timeout=10).stdout
        for c in json.loads(raw).get("SPCameraDataType", []):
            uid = c.get("spcamera_unique-id", "")
            info = {"name": c.get("_name", "Camera"), "model": c.get("spcamera_model-id", ""),
                    "unique_id": uid}
            info.update(_parse_unique_id(uid))
            out.append(info)
    except Exception as e:                       # not macOS, or no profiler
        log.debug(f"system_profiler unavailable: {e}")
    _names_cache.update(t=time.time(), list=out)
    return out


def list_devices(max_index=6):
    """Probe OpenCV device indices and pair them with the system's camera list.

    OpenCV addresses cameras by index only. macOS usually enumerates them in
    the same order system_profiler lists them, but not always — which is why
    the Camera tab shows a live snapshot: pick a device and look.
    """
    names = _system_camera_names()
    try:
        import cv2
    except ImportError:
        return {"devices": [], "system": names,
                "error": "OpenCV is not installed — run: .venv/bin/pip install -r requirements.txt"}

    devices, misses = [], 0
    for i in range(max_index):
        if CAMERA.running and CAMERA.key and CAMERA.key[0] == i:
            ok, w, h = True, *(CAMERA.shape[::-1] if CAMERA.shape else (0, 0))
        else:
            cap = cv2.VideoCapture(i)
            ok = cap.isOpened()
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) if ok else 0
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) if ok else 0
            cap.release()
        if not ok:
            misses += 1
            if misses >= 2:
                break
            continue
        misses = 0
        d = {"index": i, "width": w, "height": h}
        if i < len(names):
            d.update(names[i])
        devices.append(d)
    err = None
    if not devices:
        err = ("No cameras could be opened. Check the USB cable, and that this app has "
               "Camera permission (System Settings › Privacy & Security › Camera).")
    return {"devices": devices, "system": names, "error": err}
