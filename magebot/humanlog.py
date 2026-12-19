"""Record a human playing: decoded state plus the player's own key and mouse input.

Only keys on an allow-list are recorded, and nothing is recorded while the
game's state strip is not visible, so typing elsewhere is not captured.
"""
from __future__ import annotations

import threading
import time


class InputTap:
    """Collects input events from listener threads; `drain` hands them over per tick."""

    def __init__(self, allowed_keys: set[str]):
        self.allowed = {k.lower() for k in allowed_keys}
        self._lock = threading.Lock()
        self._down: set[str] = set()
        self._reset()
        self._pos = None
        self._listeners = []

    def _reset(self) -> None:
        self._keys: list[list] = []
        self._buttons: list[list] = []
        self._dx = self._dy = self._scroll = 0

    # --- callbacks (plain names, so they can be driven by tests) -------------

    def on_key(self, name: str, down: bool) -> None:
        name = name.lower()
        if name not in self.allowed:
            return
        with self._lock:
            if down == (name in self._down):
                return  # ignore auto-repeat
            (self._down.add if down else self._down.discard)(name)
            self._keys.append([round(time.time(), 3), name, down])

    def on_move(self, x: int, y: int) -> None:
        with self._lock:
            if self._pos is not None:
                self._dx += x - self._pos[0]
                self._dy += y - self._pos[1]
            self._pos = (x, y)

    def on_click(self, x: int, y: int, button: str, down: bool) -> None:
        with self._lock:
            self._buttons.append([round(time.time(), 3), button, down, x, y])

    def on_scroll(self, dy: int) -> None:
        with self._lock:
            self._scroll += dy

    def drain(self) -> dict:
        with self._lock:
            out = {"keys": self._keys, "buttons": self._buttons, "mouse_dx": self._dx,
                   "mouse_dy": self._dy, "scroll": self._scroll, "held": sorted(self._down)}
            self._reset()
        return out

    # --- real listeners ------------------------------------------------------

    def start(self) -> None:
        from pynput import keyboard, mouse

        def key_name(key) -> str:
            char = getattr(key, "char", None)
            return char if char else str(getattr(key, "name", key))

        self._listeners = [
            keyboard.Listener(on_press=lambda k: self.on_key(key_name(k), True),
                              on_release=lambda k: self.on_key(key_name(k), False)),
            mouse.Listener(on_move=self.on_move,
                           on_click=lambda x, y, b, pressed: self.on_click(x, y, b.name, pressed),
                           on_scroll=lambda x, y, dx, dy: self.on_scroll(dy)),
        ]
        for listener in self._listeners:
            listener.start()

    def stop(self) -> None:
        for listener in self._listeners:
            listener.stop()


def record_keys(cfg: dict) -> set[str]:
    """Keys worth recording: every bound game key plus the configured extras."""
    keys = set(cfg["keys"].values()) | set(cfg["agent"]["keys"].values())
    return keys | set(cfg["record"]["extra_keys"])
