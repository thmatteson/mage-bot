"""Decode the cell strip painted by the MageBotState addon.

The layout here must match addon/MageBotState/MageBotState.lua.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

CELLS = 12
START_MARKER = (255, 0, 255)
END_MARKER = (0, 255, 255)
CHECK_CONSTANT = 0x5A
MARKER_TOLERANCE = 40


@dataclass(frozen=True)
class State:
    hp: int
    mana: int
    in_combat: bool
    casting: bool
    dead: bool
    has_target: bool
    target_attackable: bool
    target_dead: bool
    mounted: bool
    moving: bool
    target_hp: int
    target_in_range: bool
    target_casting: bool
    target_on_me: bool
    level: int
    x: float
    y: float
    facing: float  # radians, 0 = north, increasing counter-clockwise
    position_valid: bool
    spell_bits: int
    buff_bits: int
    debuff_bits: int
    xp: float = 0.0   # fraction of the current level, 0..1
    money: int = 0    # copper

    def spell_ready(self, slot: int) -> bool:
        return bool(self.spell_bits >> slot & 1)

    def has_buff(self, slot: int) -> bool:
        return bool(self.buff_bits >> slot & 1)

    def target_has_debuff(self, slot: int) -> bool:
        return bool(self.debuff_bits >> slot & 1)


@dataclass(frozen=True)
class Strip:
    """Where the strip sits in a screenshot: centre of cell 0, and cell pitch."""
    x0: float
    y0: float
    pitch: float

    def centre(self, i: int) -> tuple[int, int]:
        return int(round(self.x0 + i * self.pitch)), int(round(self.y0))


def _bbox(mask: np.ndarray):
    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        return None
    return xs.min(), xs.max(), ys.min(), ys.max()


def _near(img: np.ndarray, colour) -> np.ndarray:
    diff = np.abs(img[:, :, :3].astype(np.int16) - np.array(colour, dtype=np.int16))
    return diff.max(axis=2) <= MARKER_TOLERANCE


def locate(img: np.ndarray) -> Strip | None:
    """Find the strip in an RGB image by its magenta and cyan end markers."""
    start = _bbox(_near(img, START_MARKER))
    if start is None:
        return None
    sx0, sx1, sy0, sy1 = start
    # Only look for the end marker on the same rows, to the right of the start.
    rows = img[sy0:sy1 + 1, sx1 + 1:]
    end = _bbox(_near(rows, END_MARKER))
    if end is None:
        return None
    ex0, ex1 = end[0] + sx1 + 1, end[1] + sx1 + 1
    start_cx = (sx0 + sx1) / 2
    end_cx = (ex0 + ex1) / 2
    pitch = (end_cx - start_cx) / (CELLS - 1)
    if pitch < 3:
        return None
    return Strip(x0=start_cx, y0=(sy0 + sy1) / 2, pitch=pitch)


def read_cells(img: np.ndarray, strip: Strip) -> list[tuple[int, int, int]] | None:
    h, w = img.shape[:2]
    out = []
    for i in range(CELLS):
        cx, cy = strip.centre(i)
        if not (1 <= cx < w - 1 and 1 <= cy < h - 1):
            return None
        patch = img[cy - 1:cy + 2, cx - 1:cx + 2, :3].reshape(-1, 3)
        r, g, b = np.median(patch, axis=0).astype(int)
        out.append((int(r), int(g), int(b)))
    return out


def decode_cells(cells: list[tuple[int, int, int]]) -> State | None:
    """Turn the RGB cells into a State, or None if markers or checksum fail."""
    if len(cells) != CELLS:
        return None
    for got, want in ((cells[0], START_MARKER), (cells[-1], END_MARKER)):
        if max(abs(a - b) for a, b in zip(got, want)) > MARKER_TOLERANCE:
            return None
    total = sum(sum(c) for c in cells[1:10])
    chk = cells[10]
    if chk[2] != CHECK_CONSTANT or chk[0] * 256 + chk[1] != total % 65536:
        return None

    def u24(c):
        return c[0] << 16 | c[1] << 8 | c[2]

    hp, mana, f1 = cells[1]
    thp, f2, level = cells[2]
    return State(
        hp=hp, mana=mana,
        in_combat=bool(f1 & 1), casting=bool(f1 & 2), dead=bool(f1 & 4),
        has_target=bool(f1 & 8), target_attackable=bool(f1 & 16),
        target_dead=bool(f1 & 32), mounted=bool(f1 & 64), moving=bool(f1 & 128),
        target_hp=thp,
        target_in_range=bool(f2 & 1), target_casting=bool(f2 & 2), target_on_me=bool(f2 & 4),
        level=level,
        x=u24(cells[3]) / 16777215, y=u24(cells[4]) / 16777215,
        facing=(cells[5][0] * 256 + cells[5][1]) / 65535 * 2 * math.pi,
        position_valid=bool(cells[5][2]),
        spell_bits=u24(cells[6]),
        buff_bits=cells[7][0], debuff_bits=cells[7][1],
        xp=u24(cells[8]) / 16777215, money=u24(cells[9]),
    )


def decode(img: np.ndarray, strip: Strip | None = None) -> tuple[State | None, Strip | None]:
    """Decode a screenshot. Reuses `strip` if given, relocating when it fails."""
    if strip is not None:
        cells = read_cells(img, strip)
        state = decode_cells(cells) if cells else None
        if state is not None:
            return state, strip
    strip = locate(img)
    if strip is None:
        return None, None
    cells = read_cells(img, strip)
    state = decode_cells(cells) if cells else None
    return state, (strip if state is not None else None)
