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
