"""Keyboard output. Movement keys are held; everything else is tapped."""
from __future__ import annotations

import time


class Inputs:
    """Base class that tracks held keys so they can always be released."""

    def __init__(self):
        self.held: set[str] = set()

    def tap(self, key: str) -> None:
        self._down(key)
        time.sleep(0.03)
        self._up(key)

    def hold(self, key: str) -> None:
        if key not in self.held:
            self._down(key)
            self.held.add(key)

    def release(self, key: str) -> None:
        if key in self.held:
            self._up(key)
            self.held.discard(key)

    def set_held(self, keys: set[str]) -> None:
        for key in list(self.held - keys):
            self.release(key)
        for key in keys - self.held:
            self.hold(key)

    def release_all(self) -> None:
        self.set_held(set())

    def _down(self, key: str) -> None:
        raise NotImplementedError

    def _up(self, key: str) -> None:
        raise NotImplementedError


class DryRunInputs(Inputs):
    """Records what would be pressed instead of pressing it."""

    def __init__(self, echo: bool = True):
        super().__init__()
        self.log: list[tuple[str, str]] = []
        self.echo = echo

    def tap(self, key: str) -> None:
        self._emit("tap", key)

    def _down(self, key: str) -> None:
        self._emit("down", key)

    def _up(self, key: str) -> None:
        self._emit("up", key)

    def _emit(self, kind: str, key: str) -> None:
        self.log.append((kind, key))
        if self.echo:
            print(f"[dry-run] {kind} {key}")


class DirectInputs(Inputs):
    """Sends scan-code key events on Windows through pydirectinput."""

    def __init__(self):
        super().__init__()
        import pydirectinput

        pydirectinput.PAUSE = 0
        pydirectinput.FAILSAFE = False
        self._pdi = pydirectinput

    def _down(self, key: str) -> None:
        self._pdi.keyDown(key)

    def _up(self, key: str) -> None:
        self._pdi.keyUp(key)
