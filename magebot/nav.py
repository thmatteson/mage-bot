"""Waypoint following from map position and facing."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .protocol import State


def heading_to(x: float, y: float, tx: float, ty: float, aspect: float) -> float:
    """Facing (radians, 0 = north, counter-clockwise) that points at the target.

    Map x grows east and map y grows south. `aspect` is map width / height,
    because map fractions are not square.
    """
    dx = (tx - x) * aspect
    dy = ty - y
    return math.atan2(-dx, -dy) % (2 * math.pi)


def turn_error(facing: float, wanted: float) -> float:
    """Signed turn needed, in (-pi, pi]. Positive means turn left."""
    d = (wanted - facing) % (2 * math.pi)
    return d - 2 * math.pi if d > math.pi else d


def distance(x: float, y: float, tx: float, ty: float, aspect: float) -> float:
    return math.hypot((tx - x) * aspect, ty - y)


@dataclass
class Navigator:
    route: list[tuple[float, float]]
    keys: dict[str, str]
    aspect: float = 1.5
    arrive_distance: float = 0.004
    turn_tolerance: float = 0.15   # radians: stop turning inside this
    walk_tolerance: float = 0.6    # radians: only walk forward inside this
    loop: bool = True
    index: int = 0
    done: bool = field(default=False, init=False)

    def step(self, s: State) -> set[str]:
        """Return the set of movement keys that should be held this tick."""
        if self.done or not self.route or not s.position_valid:
            return set()
        tx, ty = self.route[self.index]
        while distance(s.x, s.y, tx, ty, self.aspect) < self.arrive_distance:
            self.index += 1
            if self.index >= len(self.route):
                if not self.loop:
                    self.done = True
                    return set()
                self.index = 0
            tx, ty = self.route[self.index]
            if len(self.route) == 1:
                return set()
        err = turn_error(s.facing, heading_to(s.x, s.y, tx, ty, self.aspect))
        held = set()
        if abs(err) > self.turn_tolerance:
            held.add(self.keys["turn_left"] if err > 0 else self.keys["turn_right"])
        if abs(err) < self.walk_tolerance:
            held.add(self.keys["forward"])
        return held
