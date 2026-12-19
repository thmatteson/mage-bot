"""Decides what to press each tick from the decoded state."""
from __future__ import annotations

from dataclasses import dataclass

from .nav import Navigator
from .protocol import State


@dataclass
class Decision:
    tap: str | None = None           # one key to tap this tick
    held: frozenset[str] = frozenset()  # movement keys to hold
    reason: str = ""


class Brain:
    def __init__(self, config: dict, navigator: Navigator | None = None):
        self.cfg = config
        self.keys = config["keys"]
        self.spells = {name: i for i, name in enumerate(config["spells"]["order"])}
        self.buffs = {name: i for i, name in enumerate(config["buffs"]["order"])}
        self.rot = config["rotation"]
        self.nav = navigator

    def _ready(self, s: State, spell: str) -> bool:
        return spell in self.spells and spell in self.keys and s.spell_ready(self.spells[spell])

    def _buff(self, s: State, name: str) -> bool:
        return name in self.buffs and s.has_buff(self.buffs[name])

    def decide(self, s: State) -> Decision:
        if s.dead:
            return Decision(reason="dead")
        if s.casting:
            return Decision(reason="casting")

        fighting = s.has_target and s.target_attackable and not s.target_dead

        if fighting and (s.in_combat or self.rot["auto_pull"]):
            if not s.target_in_range:
                return Decision(reason="target out of range")
            if s.target_hp <= self.rot["finisher_below_hp"] and self._ready(s, self.rot["finisher"]):
                return Decision(tap=self.keys[self.rot["finisher"]], reason="finisher")
            if self._ready(s, self.rot["filler"]):
                return Decision(tap=self.keys[self.rot["filler"]], reason="filler")
            return Decision(reason="nothing ready")

        if s.in_combat:
            # In combat without a live target: pick one up.
            return Decision(tap=self.keys["target_enemy"], reason="acquire attacker")

        drinking = self._buff(s, "Drink")
        if drinking and s.mana < self.rot["drink_until_mana"]:
            return Decision(reason="drinking")
        if not drinking and s.mana < self.rot["drink_below_mana"] and "drink" in self.keys:
            return Decision(tap=self.keys["drink"], reason="start drinking")

        for name in self.rot["keep_buffs"]:
            if not self._buff(s, name) and self._ready(s, name):
                return Decision(tap=self.keys[name], reason=f"rebuff {name}")

        if self.nav is not None and not s.mounted:
            held = self.nav.step(s)
            if held:
                return Decision(held=frozenset(held), reason=f"walk to waypoint {self.nav.index}")

        if self.rot["auto_pull"]:
            return Decision(tap=self.keys["target_enemy"], reason="look for target")
        return Decision(reason="idle")
