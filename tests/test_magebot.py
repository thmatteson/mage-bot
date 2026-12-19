import math
import time
import tomllib
from pathlib import Path

import numpy as np
import pytest

from magebot.brain import Brain
from magebot.nav import Navigator, heading_to, turn_error
from magebot.protocol import CELLS, END_MARKER, START_MARKER, decode, decode_cells

ROOT = Path(__file__).resolve().parent.parent


def make_cells(hp=80, mana=60, f1=0, thp=0, f2=0, level=20, x=0.5, y=0.25,
               facing=math.pi / 2, spells=0, buffs=0, debuffs=0, xp=0.0, money=0):
    def s24(v):
        return (v >> 16 & 255, v >> 8 & 255, v & 255)
    f16 = round(facing / (2 * math.pi) * 65535)
    cells = [START_MARKER, (hp, mana, f1), (thp, f2, level),
             s24(round(x * 16777215)), s24(round(y * 16777215)),
             (f16 >> 8, f16 & 255, 1), s24(spells), (buffs, debuffs, 0),
             s24(round(xp * 16777215)), s24(money)]
    total = sum(sum(c) for c in cells[1:])
    cells += [(total >> 8 & 255, total & 255, 0x5A), END_MARKER]
    return cells


def render(cells, cell_px, offset=(3, 2), size=(120, 600)):
    """Paint cells into a noisy fake screenshot with soft cell edges."""
    rng = np.random.default_rng(0)
    img = rng.integers(20, 90, size=(*size, 3), dtype=np.uint8)
    ox, oy = offset
    for i, c in enumerate(cells):
        x0, x1 = ox + i * cell_px, ox + (i + 1) * cell_px
        img[oy:oy + int(cell_px), int(round(x0)):int(round(x1))] = c
    # Blur horizontally by one pixel to mimic non-integer UI scaling.
    f = img.astype(np.float32)
    f[:, 1:-1] = (f[:, :-2] + 2 * f[:, 1:-1] + f[:, 2:]) / 4
    return f.astype(np.uint8)


@pytest.mark.parametrize("cell_px", [6, 8, 11.4, 16])
def test_decode_from_image(cell_px):
    cells = make_cells(hp=73, mana=41, f1=1 | 8 | 16, thp=55, f2=1, spells=0b10101, buffs=3, debuffs=1,
                       xp=0.4, money=123456)
    state, strip = decode(render(cells, cell_px))
    assert state is not None and strip is not None
    assert (state.hp, state.mana, state.target_hp, state.level) == (73, 41, 55, 20)
    assert state.in_combat and state.has_target and state.target_attackable
    assert not state.casting and not state.dead and state.target_in_range
    assert state.x == pytest.approx(0.5, abs=1e-6) and state.y == pytest.approx(0.25, abs=1e-6)
    assert state.facing == pytest.approx(math.pi / 2, abs=1e-3)
    assert state.spell_ready(0) and not state.spell_ready(1) and state.spell_ready(4)
    assert state.has_buff(1) and state.target_has_debuff(0)
    assert state.xp == pytest.approx(0.4, abs=1e-6) and state.money == 123456
    # Second frame reuses the located strip.
    state2, _ = decode(render(make_cells(hp=10), cell_px), strip)
    assert state2.hp == 10


def test_rejects_bad_checksum_and_missing_strip():
    cells = make_cells()
    cells[1] = (cells[1][0] + 1, cells[1][1], cells[1][2])
    assert decode_cells(cells) is None
    assert decode(np.zeros((100, 400, 3), np.uint8)) == (None, None)
    assert len(make_cells()) == CELLS


def test_heading_and_turn():
    assert heading_to(0.5, 0.5, 0.5, 0.4, 1.5) == pytest.approx(0)               # north
    assert heading_to(0.5, 0.5, 0.4, 0.5, 1.5) == pytest.approx(math.pi / 2)     # west
    assert heading_to(0.5, 0.5, 0.5, 0.6, 1.5) == pytest.approx(math.pi)         # south
    assert heading_to(0.5, 0.5, 0.6, 0.5, 1.5) == pytest.approx(3 * math.pi / 2) # east
    assert turn_error(0.1, 6.2) < 0 and turn_error(6.2, 0.1) > 0


def state(**kw):
    return decode_cells(make_cells(**kw))


@pytest.fixture
def cfg():
    return tomllib.loads((ROOT / "config.toml").read_text())


def test_navigator(cfg):
    nav = Navigator(route=[(0.4, 0.5), (0.4, 0.4)], keys=cfg["keys"], loop=False)
    assert nav.step(state(x=0.5, y=0.5, facing=math.pi / 2)) == {"w"}        # facing west already
    assert nav.step(state(x=0.5, y=0.5, facing=0)) == {"a"}                  # must turn left
    assert nav.step(state(x=0.5, y=0.5, facing=math.pi)) == {"d"}            # must turn right
    assert nav.step(state(x=0.4, y=0.5, facing=0)) == {"w"} and nav.index == 1
    assert nav.step(state(x=0.4, y=0.4, facing=0)) == set() and nav.done


def test_brain(cfg):
    b = Brain(cfg)
    all_buffs = 0b0011
    fight = 1 | 8 | 16
    assert b.decide(state(f1=4)).reason == "dead"
    assert b.decide(state(f1=fight | 2, f2=1, spells=1)).tap is None                 # casting
    assert b.decide(state(f1=fight, f2=1, thp=80, spells=0b11)).tap == "1"           # filler
    assert b.decide(state(f1=fight, f2=1, thp=20, spells=0b11)).tap == "2"           # finisher
    assert b.decide(state(f1=fight, f2=0, thp=80, spells=0b11)).tap is None          # out of range
    assert b.decide(state(f1=1, buffs=all_buffs)).tap == "tab"                       # attacked, no target
    assert b.decide(state(mana=20, buffs=all_buffs)).tap == "6"                      # drink
    assert b.decide(state(mana=50, buffs=all_buffs | 4)).reason == "drinking"
    assert b.decide(state(buffs=0b0001, spells=0b10000)).tap == "5"                  # rebuff armor
    assert b.decide(state(buffs=all_buffs)).tap == "tab"                             # look for target
    nav = Navigator(route=[(0.4, 0.5)], keys=cfg["keys"])
    assert Brain(cfg, nav).decide(state(buffs=all_buffs, y=0.5, facing=math.pi / 2)).held == {"w"}


# --- agent mode ---------------------------------------------------------------

from magebot.agent import Director, DirectiveModel, DirectorError
from magebot.executor import Directive, Executor


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_executor(cfg):
    clock = Clock()
    return Executor(Brain(cfg), cfg, clock), clock


def test_executor_go_to(cfg):
    ex, clock = make_executor(cfg)
    buffs = 0b0011
    ex.start(Directive("go_to", x=0.4, y=0.5))
    assert ex.step(state(x=0.5, y=0.5, facing=math.pi / 2, buffs=buffs)).held == {"w"}
    # Attacked on the way: fights back instead of walking.
    assert ex.step(state(x=0.45, y=0.5, f1=1 | 8 | 16, f2=1, thp=90, spells=1, buffs=buffs)).tap == "1"
    ex.step(state(x=0.4, y=0.5, buffs=buffs))
    assert ex.idle and ex.outcome.startswith("arrived") and ex.brain.nav is None


def test_executor_stuck(cfg):
    ex, clock = make_executor(cfg)
    s = state(x=0.5, y=0.5, facing=math.pi / 2, buffs=0b0011)
    ex.start(Directive("go_to", x=0.4, y=0.5))
    ex.step(s)
    clock.t = 2
    assert ex.step(s).tap == "space"
    clock.t = 7
    ex.step(s)
    assert ex.idle and "stuck" in ex.outcome


def test_executor_fight_rest_press_wait(cfg):
    ex, clock = make_executor(cfg)
    buffs = 0b0011
    ex.start(Directive("fight"))
    assert ex.step(state(buffs=buffs)).tap == "tab"
    assert ex.step(state(f1=1 | 8 | 16, f2=1, thp=50, spells=1, buffs=buffs)).tap == "1"
    ex.step(state(f1=8 | 32, buffs=buffs))
    assert ex.idle and ex.outcome.startswith("fight over") and ex.brain.rot["auto_pull"] is False

    ex.start(Directive("fight"))
    clock.t += 13
    ex.step(state(buffs=buffs))
    assert "no enemy found" in ex.outcome

    ex.start(Directive("rest"))
    assert ex.step(state(mana=40, buffs=buffs)).tap == "6"
    assert ex.step(state(mana=60, buffs=buffs | 4)).tap is None
    ex.step(state(mana=95, buffs=buffs | 4))
    assert ex.outcome.startswith("rested")

    ex.start(Directive("press", key="interact"))
    assert ex.step(state(buffs=buffs)).tap == "f" and not ex.idle
    ex.on_tap("f")
    assert ex.outcome == "pressed interact"
    ex.start(Directive("press", key="format_disk"))
    ex.step(state(buffs=buffs))
    assert "unknown key name" in ex.outcome

    ex.start(Directive("wait", seconds=5))
    ex.step(state(buffs=buffs))
    assert not ex.idle
    clock.t += 5
    ex.step(state(buffs=buffs))
    assert ex.outcome == "waited"

    ex.start(Directive("go_to", x=0.1, y=0.1))
    ex.step(state(f1=4))
    assert ex.outcome == "character is dead"


class FakeClient:
    """Stands in for anthropic.Anthropic; records the request it was given."""

    def __init__(self, stop_reason="end_turn"):
        self.beta = self.messages = self
        self.stop_reason = stop_reason

    def parse(self, **kwargs):
        self.request = kwargs
        parsed = DirectiveModel(action="go_to", x=0.4, y=0.5, key="", seconds=0, note="head west", remember="")
        return type("R", (), {"stop_reason": self.stop_reason, "parsed_output": parsed})()


def test_director_request_and_result(cfg):
    cfg["places"] = {"inn": [0.5, 0.6]}
    client = FakeClient()
    director = Director(cfg, "reach the inn", notes="The inn sells water.", client=client)
    d = director.next_directive(state(hp=77), ["fight -> fight over"], png=b"\x89PNG")
    assert (d.action, d.x, d.y, d.note) == ("go_to", 0.4, 0.5, "head west")
    r = client.request
    assert r["model"] == "claude-opus-5-5" and r["output_config"] == {"effort": "low"}
    assert r["output_format"] is DirectiveModel and r["fallbacks"] == "default"
    system = r["system"][0]["text"]
    assert "inn: 0.5, 0.6" in system and "The inn sells water." in system and "interact" in system
    image, text = r["messages"][0]["content"]
    assert image["type"] == "image" and image["source"]["media_type"] == "image/png"
    assert "reach the inn" in text["text"] and "fight -> fight over" in text["text"] and '"hp": 77' in text["text"]

    with pytest.raises(DirectorError):
        Director(cfg, "x", client=FakeClient(stop_reason="refusal")).next_directive(state(), [])


# --- memory, metrics, logs and the full loops ---------------------------------

import json

from magebot.agent import Memory
from magebot.humanlog import InputTap, record_keys
from magebot.inputs import DryRunInputs
from magebot.runtime import Session, agent_loop, record_play_loop, run_loop
from magebot.session import Metrics, SessionLog


def test_memory(tmp_path):
    path = tmp_path / "memory.md"
    m = Memory(path)
    assert m.add("Boars at 0.42, 0.61 are easy") and not m.add("Boars at 0.42, 0.61 are easy") and not m.add("  ")
    assert Memory(path).lessons == ["Boars at 0.42, 0.61 are easy"]
    frozen = Memory(path, frozen=True)
    assert not frozen.add("new fact") and Memory(path).lessons == frozen.lessons


def test_director_shows_lessons(cfg, tmp_path):
    memory = Memory(tmp_path / "m.md")
    memory.add("The bridge at 0.5, 0.5 is the only way across")
    client = FakeClient()
    Director(cfg, "cross the river", memory=memory, client=client).next_directive(state(), [])
    assert "only way across" in client.request["messages"][0]["content"][0]["text"]


def test_metrics():
    clock = Clock()
    m = Metrics(clock)
    m.observe(state(level=5, xp=0.5, money=100))
    clock.t = 10
    m.observe(state(level=5, xp=0.75, money=150, f1=1))
    clock.t = 20
    m.observe(state(level=6, xp=0.25, money=400, f1=4))
    m.observe(state(level=6, xp=0.25, money=400, f1=4))
    m.directive_finished("stuck at 0.1, 0.2")
    m.director_call(2.0)
    m.director_call(4.0)
    clock.t = 3600
    s = m.summary()
    assert s["levels_gained"] == pytest.approx(0.75, abs=1e-3) and s["levels_per_hour"] == pytest.approx(0.75, abs=1e-2)
    assert (s["deaths"], s["money_gained_copper"], s["stuck"], s["directives"]) == (1, 300, 1, 1)
    assert (s["director_seconds_avg"], s["director_seconds_max"]) == (3.0, 4.0)
    assert s["combat_fraction"] == pytest.approx(10 / 3600, abs=1e-3)


class FakeCapture:
    def __init__(self, frames):
        self.frames, self.i = frames, 0

    def grab(self):
        frame = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return frame


def read_log(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_run_loop_logs_and_summarises(cfg, tmp_path):
    frames = [render(make_cells(f1=1 | 8 | 16, f2=1, thp=80, spells=1, buffs=3), 8),
              np.zeros((120, 600, 3), np.uint8)]
    inputs = DryRunInputs(echo=False)
    session = Session(cfg, FakeCapture(frames), inputs, SessionLog(tmp_path / "run.jsonl"), sleep=lambda s: None)
    run_loop(session, Brain(cfg), max_ticks=3)
    summary = session.close()
    kinds = [r["kind"] for r in read_log(tmp_path / "run.jsonl")]
    assert kinds == ["state", "tap", "summary"] and inputs.log == [("tap", "1")]
    assert summary["deaths"] == 0 and inputs.held == set()


class ScriptedClient(FakeClient):
    def __init__(self, replies):
        super().__init__()
        self.replies = list(replies)

    def parse(self, **kwargs):
        self.request = kwargs
        parsed = DirectiveModel(**{"x": 0, "y": 0, "key": "", "seconds": 0, "note": "", "remember": "",
                                   **self.replies.pop(0)})
        return type("R", (), {"stop_reason": "end_turn", "parsed_output": parsed})()


def test_agent_loop_end_to_end(cfg, tmp_path):
    client = ScriptedClient([
        {"action": "press", "key": "interact", "note": "talk first", "remember": "Quest giver is at 0.5, 0.25"},
        {"action": "done", "note": "finished"},
    ])
    memory = Memory(tmp_path / "memory.md")
    director = Director(cfg, "talk to the quest giver", memory=memory, client=client)
    inputs = DryRunInputs(echo=False)
    session = Session(cfg, FakeCapture([render(make_cells(buffs=3), 8)]), inputs,
                      SessionLog(tmp_path / "agent.jsonl", state_hz=0), sleep=lambda s: time.sleep(0.001))
    pngs = []
    done = agent_loop(session, director, Executor(Brain(cfg), cfg), memory,
                      grab_png=lambda: pngs.append(1) or b"\x89PNG", max_ticks=3000)
    summary = session.close()
    assert done and ("tap", "f") in inputs.log
    assert memory.lessons == ["Quest giver is at 0.5, 0.25"] and len(pngs) == 2
    records = read_log(tmp_path / "agent.jsonl")
    assert [r["kind"] for r in records if r["kind"] != "tap"] == ["directive", "outcome", "directive", "summary"]
    assert records[0]["remembered"] is True
    assert "press(interact) [talk first] -> pressed interact" in client.request["messages"][0]["content"][1]["text"]
    assert summary["director_calls"] == 2 and summary["directives"] == 1


def test_human_recording(cfg, tmp_path):
    tap = InputTap(record_keys(cfg))
    assert {"w", "1", "space", "s"} <= tap.allowed
    tap.on_key("w", True)
    tap.on_key("w", True)      # auto-repeat ignored
    tap.on_key("p", True)      # not an allowed key
    tap.on_move(100, 100)
    tap.on_move(110, 95)
    tap.on_click(110, 95, "right", True)
    blank = np.zeros((120, 600, 3), np.uint8)
    frames = [render(make_cells(), 8), blank, render(make_cells(hp=50), 8)]
    log = SessionLog(tmp_path / "human.jsonl", state_hz=1e9)

    class Feed(FakeCapture):
        def grab(self):
            if self.i == 1:
                tap.on_key("1", True)   # pressed while the game is hidden: must be dropped
            return super().grab()

    assert record_play_loop(Feed(frames), tap, log, 0, sleep=lambda s: None, max_ticks=3) == 2
    log.close()
    records = read_log(tmp_path / "human.jsonl")
    assert [r["kind"] for r in records] == ["state", "human", "state"]
    human = records[1]
    assert [k[1:] for k in human["keys"]] == [["w", True]] and (human["mouse_dx"], human["mouse_dy"]) == (10, -5)
    assert human["buttons"][0][1:3] == ["right", True] and human["held"] == ["w"]


# --- the addon itself, run in a Lua 5.1 interpreter with a stubbed game API ---

WOW_STUB = """
painted = {}
local function texture(i)
    local t = {}
    function t:SetWidth() end
    function t:SetHeight() end
    function t:SetPoint() end
    function t:SetTexture(r, g, b) painted[i] = {r, g, b} end
    return t
end
UIParent = {}
function CreateFrame()
    local f, n = {}, 0
    function f:SetFrameStrata() end
    function f:SetPoint() end
    function f:SetWidth() end
    function f:SetHeight() end
    function f:CreateTexture() n = n + 1; return texture(n - 1) end
    function f:SetScript(_, fn) onUpdate = fn end
    return f
end
function UnitExists(u) return u == "target" end
function UnitCastingInfo(u) return nil end
function UnitChannelInfo(u) return nil end
function UnitAffectingCombat() return true end
function UnitIsDeadOrGhost() return false end
function UnitCanAttack() return true end
function UnitIsDead() return false end
function IsMounted() return false end
function GetUnitSpeed() return 7 end
function UnitHealth(u) if u == "player" then return 730 else return 55 end end
function UnitHealthMax(u) if u == "player" then return 1000 else return 100 end end
function UnitMana() return 410 end
function UnitManaMax() return 1000 end
function IsSpellInRange() return 1 end
function UnitIsUnit() return true end
function UnitLevel() return 17 end
function SetMapToCurrentZone() end
function GetPlayerMapPosition() return 0.4321, 0.8765 end
function GetPlayerFacing() return 1.25 end
function IsUsableSpell(name) return name ~= "Frost Nova", false end
function GetSpellCooldown(name) if name == "Fire Blast" then return 100, 8 end return 0, 0 end
function UnitBuff(_, i) return ({"Arcane Intellect", "Drink"})[i] end
function UnitDebuff(_, i) return ({"Frost Nova"})[i] end
function UnitXP() return 300 end
function UnitXPMax() return 1200 end
function GetMoney() return 54321 end
"""


def test_addon_output_decodes():
    lupa = pytest.importorskip("lupa.lua51")
    lua = lupa.LuaRuntime()
    lua.execute(WOW_STUB)
    lua.execute((ROOT / "addon/MageBotState/MageBotState.lua").read_text())
    lua.execute("onUpdate(nil, 1)")
    painted = lua.globals().painted
    cells = [tuple(round(painted[i][c] * 255) for c in (1, 2, 3)) for i in range(CELLS)]
    s = decode_cells(cells)
    assert s is not None, cells
    assert (s.hp, s.mana, s.target_hp, s.level) == (73, 41, 55, 17)
    assert s.in_combat and s.has_target and s.target_attackable and s.moving
    assert not (s.casting or s.dead or s.target_dead or s.mounted)
    assert s.target_in_range and s.target_on_me and not s.target_casting
    assert s.x == pytest.approx(0.4321, abs=1e-6) and s.y == pytest.approx(0.8765, abs=1e-6)
    assert s.facing == pytest.approx(1.25, abs=1e-3) and s.position_valid
    # Spells: Frostbolt ready, Fire Blast on cooldown, Frost Nova unusable, both buffs castable.
    assert [s.spell_ready(i) for i in range(5)] == [True, False, False, True, True]
    # Buff list is Arcane Intellect, Frost Armor, Drink, Food.
    assert [s.has_buff(i) for i in range(4)] == [True, False, True, False]
    assert [s.target_has_debuff(i) for i in range(2)] == [False, True]
    assert s.xp == pytest.approx(0.25, abs=1e-6) and s.money == 54321
