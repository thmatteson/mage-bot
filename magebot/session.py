"""Session log (JSON lines) and outcome metrics.

The log is the raw material for later training: every decoded state, every
key the bot or a human pressed, and every directive with its outcome.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict
from pathlib import Path

from .protocol import State


def state_record(s: State) -> dict:
    d = asdict(s)
    for k in ("x", "y", "facing", "xp"):
        d[k] = round(d[k], 5)
    return d


class SessionLog:
    """Appends one JSON object per line. With no path it does nothing."""

    def __init__(self, path: str | Path | None, state_hz: float = 20, clock=time.monotonic):
        self.path = Path(path) if path else None
        self._file = None
        self._clock = clock
        self._state_gap = 1 / state_hz if state_hz > 0 else float("inf")
        self._last_state = -1e9
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._file = self.path.open("a", encoding="utf-8")

    def write(self, kind: str, **data) -> None:
        if self._file:
            self._file.write(json.dumps({"t": round(time.time(), 3), "kind": kind, **data}) + "\n")

    def state(self, s: State) -> None:
        now = self._clock()
        if now - self._last_state >= self._state_gap:
            self._last_state = now
            self.write("state", **state_record(s))

    def close(self) -> None:
        if self._file:
            self._file.close()
            self._file = None


class Metrics:
    """Running totals that say how well a session went."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self.started = clock()
        self._last: State | None = None
        self._last_t = self.started
        self._first_money = 0
        self.levels_gained = 0.0
        self.deaths = 0
        self.combat_seconds = 0.0
        self.directives = 0
        self.stuck = 0
        self.call_seconds: list[float] = []

    def observe(self, s: State) -> None:
        now = self._clock()
        last = self._last
        if last is None:
            self._first_money = s.money
        else:
            if s.level > last.level:
                self.levels_gained += (1 - last.xp) + s.xp + (s.level - last.level - 1)
            elif s.level == last.level and s.xp > last.xp:
                self.levels_gained += s.xp - last.xp
            if s.dead and not last.dead:
                self.deaths += 1
            if last.in_combat:
                self.combat_seconds += now - self._last_t
        self._last, self._last_t = s, now

    def directive_finished(self, outcome: str) -> None:
        self.directives += 1
        if "stuck" in outcome:
            self.stuck += 1

    def director_call(self, seconds: float) -> None:
        self.call_seconds.append(seconds)

    def summary(self) -> dict:
        elapsed = max(self._clock() - self.started, 1e-9)
        calls = self.call_seconds
        return {
            "minutes": round(elapsed / 60, 2),
            "levels_gained": round(self.levels_gained, 4),
            "levels_per_hour": round(self.levels_gained / elapsed * 3600, 3),
            "deaths": self.deaths,
            "money_gained_copper": (self._last.money - self._first_money) if self._last else 0,
            "combat_fraction": round(self.combat_seconds / elapsed, 3),
            "directives": self.directives,
            "stuck": self.stuck,
            "director_calls": len(calls),
            "director_seconds_avg": round(sum(calls) / len(calls), 2) if calls else None,
            "director_seconds_max": round(max(calls), 2) if calls else None,
        }
