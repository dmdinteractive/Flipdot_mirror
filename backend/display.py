"""
display.py — The serial link to the flip dot panel.

Adapted from FlipPyDot's backend/display.py. Reconnects every 10 seconds if
the USB-RS485 adapter drops out; flip dots hold their state without power, so
the wall never goes blank while it waits.

The port is opened EXCLUSIVELY. Only one program can drive the panel, and
without the lock the FlipDot Console and this mirror could both open the same
port and interleave their bytes into garbage. With it, whichever starts second
gets a clear "port busy" error and keeps retrying until the other one quits.
"""

import time
import logging
import threading

import numpy as np

try:
    from serial import SerialTimeoutException
except Exception:                    # pyserial absent — this path can't fire
    class SerialTimeoutException(Exception):
        pass

log = logging.getLogger(__name__)

MECHANICAL_MAX_FPS = 30          # how fast the dots themselves can flip
BYTES_PER_MODULE   = 32          # 0x80, cmd, addr, 28 data bytes, 0x8F
RETRY_EVERY        = 10.0        # seconds between reconnect attempts


def wire_fps(baud, modules):
    """Full frames/sec the serial link can carry (8N1 = 10 bits per byte)."""
    return (float(baud) / 10.0) / (max(1, int(modules)) * BYTES_PER_MODULE)


class Display:
    def __init__(self, port, baud, layout):
        self.port   = port
        self.baud   = int(baud)
        self.layout = layout
        self._ser   = None
        self._panel = None
        self._lock  = threading.Lock()
        self.W      = 84
        self.H      = 42
        self.buffer = np.zeros((self.H, self.W), dtype=np.uint8)
        self.connected     = False
        self.connect_error = None
        self._running      = False

    @property
    def module_count(self):
        return sum(len(row) for row in self.layout) or 1

    @property
    def max_fps(self):
        """The real frame ceiling: whichever is lower, the wire or the dots."""
        return max(1.0, min(float(MECHANICAL_MAX_FPS), wire_fps(self.baud, self.module_count)))

    def start(self):
        self._running = True
        threading.Thread(target=self._loop, daemon=True, name="display").start()

    def stop(self):
        self._running = False
        self._close()

    def _loop(self):
        while self._running:
            if not self.connected:
                self._connect()
            time.sleep(RETRY_EVERY)

    def _close(self):
        with self._lock:
            self.connected = False
            if self._ser:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None

    def _connect(self):
        try:
            import serial
            from flippydot import Panel
            panel = Panel(self.layout, 28, 7, module_rotation=0, screen_preview=False)
            try:
                ser = serial.Serial(
                    port=self.port, baudrate=self.baud,
                    bytesize=serial.EIGHTBITS, parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE, timeout=1.0,
                    write_timeout=2.0, exclusive=True)
            except serial.SerialException as e:
                if "lock" in str(e).lower() or "busy" in str(e).lower():
                    raise RuntimeError(f"{self.port} is in use by another program — "
                                       "is the FlipDot Console running?") from e
                raise
            with self._lock:
                self._ser    = ser
                self._panel  = panel
                self.W       = panel.get_total_width()
                self.H       = panel.get_total_height()
                if self.buffer.shape != (self.H, self.W):
                    self.buffer = np.zeros((self.H, self.W), dtype=np.uint8)
                self.connected     = True
                self.connect_error = None
            log.info(f"Connected: {self.port} @ {self.baud} — {self.W}x{self.H}, "
                     f"max {self.max_fps:.1f} fps")
        except Exception as e:
            self.connect_error = str(e)
            self.connected = False
            log.warning(f"Connection failed: {e}")

    def reconnect(self, port=None, baud=None, layout=None):
        if port:
            self.port = port
        if baud:
            self.baud = int(baud)
        if layout:
            self.layout = layout
        self._close()
        self._connect()

    def send(self, frame):
        """Write one frame. Always updates .buffer, so the web page's monitor
        works even with no panel attached."""
        with self._lock:
            self.buffer = frame.copy()
            if not self.connected or self._ser is None:
                return False
            try:
                data = self._panel.apply_frame(frame)
                if isinstance(data, np.ndarray):
                    raw = b"".join(data.flatten().tolist())
                else:
                    raw = bytes(data)
                self._ser.write(raw)
                return True
            except SerialTimeoutException:
                # We outran the link. Dropping is right: the next frame is
                # more current than the one we would be queueing.
                log.warning("Serial write timed out — frame dropped")
                return False
            except Exception as e:
                log.warning(f"Send failed: {e}")
                self.connected = False
                return False

    def clear(self):
        self.send(np.zeros((self.H, self.W), dtype=np.uint8))
