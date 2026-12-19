"""Screen capture of the region that holds the addon strip."""
from __future__ import annotations

import numpy as np


class Capture:
    def __init__(self, left: int, top: int, width: int, height: int):
        import mss  # imported here so tests do not need a display

        self._sct = mss.mss()
        self._region = {"left": left, "top": top, "width": width, "height": height}

    def grab(self) -> np.ndarray:
        """Return the region as an RGB uint8 array."""
        raw = np.asarray(self._sct.grab(self._region))  # BGRA
        return raw[:, :, 2::-1]


def screenshot_png(max_width: int = 1100) -> bytes:
    """Capture the primary monitor, shrink it, and return PNG bytes."""
    import mss
    import mss.tools

    with mss.mss() as sct:
        raw = np.asarray(sct.grab(sct.monitors[1]))
    step = max(1, -(-raw.shape[1] // max_width))
    rgb = np.ascontiguousarray(raw[::step, ::step, 2::-1])
    return mss.tools.to_png(rgb.tobytes(), (rgb.shape[1], rgb.shape[0]))
