"""
people.py — Finds the people in a camera frame, for People mode.

Silhouette mode works by spotting what has CHANGED in the picture, which has
two weaknesses: someone who stands still slowly fades into the background,
and anything else that changes (a shadow, a door, a screen) shows up too.

People mode instead asks a small neural network, Google's MediaPipe Selfie
Segmentation model (models/selfie_segmentation_landscape.tflite), "which
pixels are a person?" on every frame. It doesn't care whether the person is
moving, and it draws a smooth outline around the whole body.

    camera crop ──resize──> 256x144 RGB ──model──> 256x144 person map (0..1)

The model runs with LiteRT (pip package ai-edge-litert), Google's
lightweight runner for .tflite models: a few milliseconds per frame on an
Apple Silicon Mac, entirely on the Mac, with no internet connection needed.

If LiteRT isn't installed or the model file is missing, available() says why
and the mirror falls back to motion-based Silhouette, so the wall never just
goes dark.
"""

import os
import logging
import threading

import numpy as np

log = logging.getLogger(__name__)

MODEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "models", "selfie_segmentation_landscape.tflite")

_status = {"checked": False, "ok": False, "error": None}
_status_lock = threading.Lock()


def _make_interpreter():
    import sys
    if sys.version_info < (3, 10):
        # LiteRT's last build for Python 3.9 (2.0.3) ships without one of its
        # own libraries on Apple Silicon, so it installs but can never load.
        raise RuntimeError(
            f"People mode needs Python 3.10 or newer; this mirror runs on "
            f"Python {sys.version.split()[0]}. See README: 'Upgrading Python'.")
    try:
        from ai_edge_litert.interpreter import Interpreter
    except ModuleNotFoundError:
        raise RuntimeError("LiteRT is not installed — run: "
                           ".venv/bin/pip install -r requirements.txt")
    except ImportError as e:
        # Installed but broken: say exactly why, not just "not installed".
        raise RuntimeError(f"LiteRT is installed but won't load: {str(e).splitlines()[0][:300]}")
    if not os.path.isfile(MODEL):
        raise RuntimeError(f"Person model missing: {MODEL}")
    it = Interpreter(model_path=MODEL, num_threads=2)
    it.allocate_tensors()
    return it


def available():
    """(ok, error). Tries loading the model once and remembers the answer."""
    with _status_lock:
        if not _status["checked"]:
            try:
                _make_interpreter()
                _status.update(ok=True, error=None)
                log.info("People mode ready (MediaPipe selfie segmentation via LiteRT)")
            except Exception as e:
                _status.update(ok=False, error=str(e))
                log.warning(f"People mode unavailable, using Silhouette instead: {e}")
            _status["checked"] = True
        return _status["ok"], _status["error"]


class PersonSegmenter:
    """One model instance. Not thread-safe, so each MirrorProcessor owns one:
    the wall's processor and the web page's preview never share."""

    def __init__(self):
        self._it = None
        self._smooth = None

    def _ensure(self):
        if self._it is None:
            self._it = _make_interpreter()
            inp = self._it.get_input_details()[0]
            self._in_index = inp["index"]
            self._in_h, self._in_w = int(inp["shape"][1]), int(inp["shape"][2])
            self._out_index = self._it.get_output_details()[0]["index"]

    def mask(self, bgr, steadiness=0.0):
        """Person probability (float32 0..1) at the model's 256x144 size.

        bgr: the cropped, upright, mirrored camera image (HxWx3 BGR, or HxW
        grey). steadiness 0..0.9 blends in previous frames so the outline
        doesn't shimmer; higher is steadier but lags behind fast movement.
        """
        import cv2
        self._ensure()
        if bgr.ndim == 2:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_GRAY2RGB)
        else:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        x = cv2.resize(rgb, (self._in_w, self._in_h), interpolation=cv2.INTER_AREA)
        self._it.set_tensor(self._in_index, (x.astype(np.float32) / 255.0)[None])
        self._it.invoke()
        m = self._it.get_tensor(self._out_index)[0, :, :, 0].astype(np.float32)

        k = max(0.0, min(0.9, float(steadiness)))
        if k > 0 and self._smooth is not None and self._smooth.shape == m.shape:
            m = self._smooth * k + m * (1 - k)
        self._smooth = m
        return m
