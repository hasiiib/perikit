"""Where each key sits in the drawing.

The AK680 MAX HE has a measured layout. Every other board is drawn from its own
key table: a slot is matrix column * 6 + row, and the matrix follows the keys.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import actions
from .models import AK680

FN_ID = 1033
UNIT, GAP = 46, 6
_WIDTHS = {42: 2, 43: 1.5, 49: 1.5, 57: 1.75, 40: 2.25, 225: 2.25, 224: 1.25, 226: 1.25, 227: 1.25, 44: 6.25}
_RIGHT = frozenset(range(70, 100))  # navigation, arrows and numpad


@dataclass(frozen=True)
class Place:
    slot: int
    label: str
    x: float
    y: float
    w: float
    h: float = UNIT - GAP


def places(board: int, keys: list[bytes]) -> list[Place]:
    return _measured(keys) if board == AK680 else _derived(keys)


def _measured(keys) -> list[Place]:
    slots = {(FN_ID if e[0] == 10 else e[2]): s for s, e in enumerate(keys) if any(e)}
    data = json.loads((Path(__file__).parent / "layout.json").read_text(encoding="utf-8"))
    return [Place(slots[k["hid"]], k["label"], k["x"], k["y"], k["w"], k["h"]) for k in data["keys"]]


def _usage(entry: bytes) -> int:
    return entry[2] if entry[0] == 0 and not entry[1] and not entry[3] else 0


def _derived(keys) -> list[Place]:
    used = {slot: bytes(e) for slot, e in enumerate(keys[:126]) if any(e)}
    rows = sorted({slot % 6 for slot in used})
    ends = dict.fromkeys(rows, 0.0)
    out, right = [], False
    for column in range(21):
        here = [(slot, used[slot]) for slot in (column * 6 + row for row in rows) if slot in used]
        usages = [_usage(e) for _, e in here]
        # From the first column of navigation keys on, keys in one column line up.
        right = right or sum(u in _RIGHT for u in usages) * 2 > len(here) > 0
        start = max((ends[slot % 6] for slot, _ in here), default=0.0)
        for slot, entry in here:
            row, usage = slot % 6, _usage(entry)
            width = _WIDTHS.get(usage, 1)
            if usage == 229:
                width = max(1, 14 - ends[row]) if _has(used, column + 1, row) else max(1, 15 - ends[row])
            x = start if right else ends[row]
            out.append((slot, _label(entry), x, rows.index(row), width))
            ends[row] = x + width
    return [Place(s, text, x * UNIT, y * UNIT, w * UNIT - GAP) for s, text, x, y, w in out]


def _has(used, column, row) -> bool:
    return any(c * 6 + row in used for c in range(column, 21))


def _label(entry: bytes) -> str:
    if entry[0] == 10 and entry[1] == 1:
        return "Fn"
    text = actions.short(entry)
    return text[2:] if text[:2] in ("L ", "R ") else text
