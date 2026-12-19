"""Runs one high-level directive at a time on top of the reflex Brain.

The agent picks directives; this turns each into per-tick key decisions and
reports a short outcome string when the directive ends.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from .brain import Brain, Decision
from .nav import Navigator, distance
from .protocol import State

ACTIONS = ("go_to", "fight", "rest", "press", "wait", "done")


@dataclass
class Directive:
    action: str
    x: float = 0.0
    y: float = 0.0
    key: str = ""
    seconds: float = 0.0
    note: str = ""
    remember: str = ""

    def describe(self) -> str:
        if self.action == "go_to":
            return f"go_to({self.x:.4f}, {self.y:.4f})"
        if self.action == "press":
            return f"press({self.key})"
        if self.action == "wait":
            return f"wait({self.seconds:.0f}s)"
        return self.action


class Executor:
    def __init__(self, brain: Brain, config: dict, clock=time.monotonic):
        self.brain = brain
        self.cfg = config
        self.limits = config["agent"]["limits"]
        self.agent_keys = config["agent"]["keys"]
        self.clock = clock
        self.current: Directive | None = None
        self.outcome: str | None = None  # set when a directive ends; read then clear
        self._reset_brain()

    @property
    def idle(self) -> bool:
        return self.current is None

    def start(self, d: Directive) -> None:
        self.current = d
        self.outcome = None
        self.started = self.clock()
        self.saw_combat = False
        self.last_pos = None
        self.last_moved = self.started
        self._reset_brain()
        if d.action == "go_to":
            n = self.cfg["nav"]
            self.brain.nav = Navigator(
                route=[(d.x, d.y)], keys=self.cfg["keys"], aspect=n["aspect"],
                arrive_distance=n["arrive_distance"], loop=False,
            )
        elif d.action == "fight":
            self.brain.rot["auto_pull"] = True

    def on_tap(self, key: str) -> None:
        """Called by the loop when a tap was actually sent."""
        d = self.current
        if d and d.action == "press" and key == self.agent_keys.get(d.key):
            self._finish(f"pressed {d.key}")

    def step(self, s: State) -> Decision:
        d = self.current
        if d is None:
            return self.brain.decide(s)
        t = self.clock() - self.started
        if s.dead:
            return self._finish("character is dead")
        handler = getattr(self, f"_do_{d.action}", None)
        if handler is None:
            return self._finish(f"unknown action {d.action}")
        return handler(d, s, t)

    # --- directive handlers -------------------------------------------------

    def _do_go_to(self, d: Directive, s: State, t: float) -> Decision:
        if not s.position_valid:
            return self._finish("no map position available here")
        dec = self.brain.decide(s)
        if self.brain.nav.done:
            return self._finish(f"arrived at {s.x:.4f}, {s.y:.4f}")
        if t > self.limits["go_to_seconds"]:
            return self._finish(f"timed out walking; now at {s.x:.4f}, {s.y:.4f}")
        now = self.clock()
        aspect = self.cfg["nav"]["aspect"]
        walking = self.cfg["keys"]["forward"] in dec.held
        if self.last_pos is None or not walking or distance(*self.last_pos, s.x, s.y, aspect) > 0.0005:
            self.last_pos, self.last_moved = (s.x, s.y), now
        elif now - self.last_moved > self.limits["stuck_seconds"]:
            return self._finish(f"stuck at {s.x:.4f}, {s.y:.4f}; something blocks the straight path")
        elif now - self.last_moved > 1.5 and "jump" in self.agent_keys:
            return Decision(tap=self.agent_keys["jump"], held=dec.held, reason="jump to get unstuck")
        return dec

    def _do_fight(self, d: Directive, s: State, t: float) -> Decision:
        self.saw_combat = self.saw_combat or s.in_combat
        live_target = s.has_target and s.target_attackable and not s.target_dead
        if self.saw_combat and not s.in_combat and not live_target:
            return self._finish(f"fight over; hp {s.hp} mana {s.mana}")
        if not self.saw_combat and t > self.limits["fight_search_seconds"]:
            why = "target out of range" if live_target and not s.target_in_range else "no enemy found nearby"
            return self._finish(f"no fight started: {why}")
        if t > self.limits["fight_seconds"]:
            return self._finish(f"fight timed out; hp {s.hp} mana {s.mana}")
        return self.brain.decide(s)

    def _do_rest(self, d: Directive, s: State, t: float) -> Decision:
        if s.in_combat:
            return self._finish("rest interrupted by combat")
        if s.mana >= self.brain.rot["drink_until_mana"]:
            return self._finish(f"rested; hp {s.hp} mana {s.mana}")
        if t > self.limits["rest_seconds"]:
            return self._finish(f"rest timed out; hp {s.hp} mana {s.mana}")
        if not self.brain._buff(s, "Drink") and not s.casting and "drink" in self.brain.keys:
            return Decision(tap=self.brain.keys["drink"], reason="drink")
        return Decision(reason="resting")

    def _do_press(self, d: Directive, s: State, t: float) -> Decision:
        if d.key not in self.agent_keys:
            return self._finish(f"unknown key name {d.key!r}; allowed: {', '.join(sorted(self.agent_keys))}")
        if t > 3:
            return self._finish(f"could not press {d.key}")
        return Decision(tap=self.agent_keys[d.key], reason=f"press {d.key}")

    def _do_wait(self, d: Directive, s: State, t: float) -> Decision:
        if t >= min(max(d.seconds, 0), self.limits["wait_seconds"]):
            return self._finish("waited")
        return self.brain.decide(s)

    def _do_done(self, d: Directive, s: State, t: float) -> Decision:
        return self._finish("objective declared complete")

    # ------------------------------------------------------------------------

    def _reset_brain(self) -> None:
        self.brain.nav = None
        self.brain.rot["auto_pull"] = False

    def _finish(self, outcome: str) -> Decision:
        self.outcome = outcome
        self.current = None
        self._reset_brain()
        return Decision(reason=f"finished: {outcome}")
