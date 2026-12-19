"""The director: asks Claude for the next high-level directive.

Each call is independent. It carries the objective, the decoded game state,
a short log of recent directives and their outcomes, and optionally a
screenshot. The reply is one structured directive.
"""
from __future__ import annotations

import base64
import json
from dataclasses import asdict
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel

from .executor import Directive
from .protocol import State

SYSTEM = """\
You direct a mage character in World of Warcraft on a private test server the user runs themselves. \
A local program handles the moment-to-moment control: it reads the game state from the screen about \
twenty times a second, walks, casts the combat rotation, re-applies buffs, and defends the character \
whenever it is attacked. You choose what the character does next, one directive at a time. After each \
directive finishes, you are called again with the outcome and the new state.

Directives (set unused fields to 0 or an empty string):
- go_to: walk in a straight line to map position x, y. Coordinates are fractions of the current zone \
map from 0 to 1; x grows east and y grows south. The walker has no pathfinding, so if an outcome says \
it got stuck, route around the obstacle with intermediate points.
- fight: target the nearest enemy and kill it. Ends when the fight is over or no enemy is in reach.
- rest: sit and drink until mana is restored.
- press: tap one named key from the allowed list (key field holds the name).
- wait: do nothing for `seconds` (at most 30) while reflexes stay active.
- done: the objective is complete, or cannot be completed; say which in the note.

Facing is in degrees: 0 is north, 90 west, 180 south, 270 east. The state is exact; when a screenshot \
is attached, use it for what the state cannot tell you, such as quest text, the minimap, nearby \
creatures, and open windows.

The `note` field is your memory: it is shown back to you in the log on later calls. Use it to record \
what you just learned and what you intend next, in a sentence or two.

The `remember` field is long-term memory: anything you put there is saved to a file and shown to you \
in every later session. Use it rarely, for durable facts that would save time or a death next time, \
such as a route around an obstacle, a spot that is dangerous at this level, or where a vendor stands. \
Include coordinates where they help. Leave it empty otherwise.
"""


class DirectiveModel(BaseModel):
    action: Literal["go_to", "fight", "rest", "press", "wait", "done"]
    x: float
    y: float
    key: str
    seconds: float
    note: str
    remember: str


class DirectorError(Exception):
    pass


class Memory:
    """Lessons the director chose to keep, one per line in a text file."""

    def __init__(self, path: str | Path | None, frozen: bool = False):
        self.path = Path(path) if path else None
        self.frozen = frozen
        self.lessons: list[str] = []
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip().removeprefix("- ").strip()
                if line:
                    self.lessons.append(line)

    def add(self, text: str) -> bool:
        """Save a lesson. Returns False when frozen, empty or already known."""
        text = " ".join(text.split())
        if self.frozen or not text or text in self.lessons:
            return False
        self.lessons.append(text)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(f"- {text}\n")
        return True


def state_summary(s: State) -> dict:
    d = asdict(s)
    d["x"], d["y"], d["xp"] = round(s.x, 4), round(s.y, 4), round(s.xp, 3)
    d["facing_degrees"] = round(s.facing * 180 / 3.141592653589793)
    for k in ("facing", "spell_bits", "buff_bits", "debuff_bits"):
        d.pop(k)
    return d


class Director:
    def __init__(self, config: dict, goal: str, notes: str = "", memory: Memory | None = None, client=None):
        a = config["agent"]
        self.model = a["model"]
        self.effort = a["effort"]
        self.history_length = a["history_length"]
        self.memory_length = a["memory_length"]
        self.goal = goal
        self.memory = memory or Memory(None)
        self.client = client or anthropic.Anthropic()
        background = [f"Allowed key names for press: {', '.join(sorted(a['keys'])) or 'none'}."]
        places = config.get("places", {})
        if places:
            background.append("Known places (x, y): " + "; ".join(f"{n}: {p[0]}, {p[1]}" for n, p in places.items()))
        if notes:
            background.append("Notes from the user:\n" + notes)
        self.system = [{
            "type": "text",
            "text": SYSTEM + "\n" + "\n\n".join(background),
            "cache_control": {"type": "ephemeral"},
        }]

    def build_content(self, state: State, history: list[str], png: bytes | None) -> list[dict]:
        content: list[dict] = []
        if png:
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/png",
                "data": base64.standard_b64encode(png).decode("ascii"),
            }})
        log = "\n".join(history[-self.history_length:]) or "(nothing yet)"
        lessons = "\n".join(f"- {x}" for x in self.memory.lessons[-self.memory_length:]) or "(none)"
        content.append({"type": "text", "text": (
            f"Objective: {self.goal}\n\n"
            f"Lessons saved from earlier sessions:\n{lessons}\n\n"
            f"Recent directives and outcomes, oldest first:\n{log}\n\n"
            f"Current state:\n{json.dumps(state_summary(state))}\n\n"
            "Choose the next directive."
        )})
        return content

    def next_directive(self, state: State, history: list[str], png: bytes | None = None) -> Directive:
        """Blocking call; run it off the control loop's thread."""
        try:
            response = self.client.beta.messages.parse(
                model=self.model,
                max_tokens=4000,
                system=self.system,
                messages=[{"role": "user", "content": self.build_content(state, history, png)}],
                output_format=DirectiveModel,
                output_config={"effort": self.effort},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as e:
            raise DirectorError("not signed in to the Claude API (run `ant auth login` or set ANTHROPIC_API_KEY)") from e
        except anthropic.RateLimitError as e:
            raise DirectorError("rate limited") from e
        except anthropic.APIStatusError as e:
            raise DirectorError(f"API error {e.status_code}: {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise DirectorError("could not reach the Claude API") from e
        if response.stop_reason == "refusal":
            raise DirectorError("the model declined this request")
        parsed = response.parsed_output
        if parsed is None:
            raise DirectorError(f"no directive returned (stop reason: {response.stop_reason})")
        return Directive(**parsed.model_dump())
