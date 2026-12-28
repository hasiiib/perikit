"""Where each key sits in the drawing.

The AK680 MAX HE has a measured layout, and most other ROYUAN boards a drawing in shapes.py. A board
without one is drawn from its own key table: a slot is matrix column * 6 + row, and the matrix follows
the keys.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from . import actions, models, shapes
from .models import AK680
from .shapes import GAP, UNIT

FN_ID = 1033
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


def places(board: int, keys: list[bytes], iso: bool = False) -> list[Place]:
    """`keys` is the factory key table of the board, or what comes closest to it."""
    if board == AK680 and not iso:
        return _measured(keys)
    for find in (lambda: shapes.picture(board) or shapes.picture(models.CHOSEN.get(board, -1)), lambda: shapes.similar(keys)):
        if (drawing := find()) and (out := _fitted(shapes.iso(drawing) if iso else drawing, keys)):
            return out
    return _derived(keys)


def _fitted(drawing, table) -> list[Place] | None:
    """Find the slot of every drawn key in the table. Nothing, when the drawing is of another keyboard."""
    free = {slot: bytes(e) for slot, e in enumerate(table[:126]) if any(e)}
    drawn, there = Counter(k.entry for k in drawing), Counter(free.values())
    found: dict[int, int] = {}

    def take(i: int, slots: list[int]) -> None:
        if i not in found and slots:
            found[i] = drawing[i].slot if drawing[i].slot in slots else slots[0]
            del free[found[i]]

    def same(key) -> list[int]:
        entries = (key.entry, bytes((0, 0, 49, 0))) if key.usage == 50 else (key.entry,)
        return next((slots for e in entries if (slots := [s for s, here in free.items() if here == e])), [])

    def between(key) -> list[int]:
        """Free slots between those of the neighbours in the same row."""
        near = [(drawing[j].x, slot) for j, slot in found.items() if abs(drawing[j].y - key.y) < UNIT / 2]
        row = Counter(slot % 6 for _, slot in near).most_common(1)[0][0] if near else -1
        left = max((slot // 6 for x, slot in near if x < key.x and slot % 6 == row), default=-1)
        right = min((slot // 6 for x, slot in near if x > key.x and slot % 6 == row), default=21)
        return [slot for slot in free if slot % 6 == row and left < slot // 6 < right]

    keys = list(enumerate(drawing))
    for i, key in keys:                    # what only one key does
        if drawn[key.entry] == there[key.entry] == 1:
            take(i, same(key))
    for i, key in keys:                    # the place the drawing names
        take(i, [key.slot] if key.slot in free else [])
    for i, key in keys:                    # one of several that do the same
        slots = same(key)
        take(i, [s for s in between(key) if s in slots] or (slots if there[key.entry] <= drawn[key.entry] or key.usage == 50 else []))
    if len(found) < .85 * len(drawing):
        return None
    for i, key in keys:                    # a key that was changed before this app saw the keyboard
        take(i, slots if len(slots := between(key)) == 1 else same(key))
    return [Place(found[i], label(k.entry), k.x, k.y, k.w, k.h) for i, k in keys if i in found]


def by_usage(drawn: list[Place], entries: dict[int, bytes]) -> list[Place]:
    """The same drawing with the HID usage of each key as its slot, for finding a pressed key."""
    out = []
    for place in drawn:
        entry = bytes(entries.get(place.slot, bytes(4)))
        usage = 49 if _usage(entry) == 50 else _usage(entry)
        out.append(replace(place, slot=usage or -1000 - place.slot, label=label(entry) if usage else place.label))
    return out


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
            out.append((slot, label(entry), x, rows.index(row), width))
            ends[row] = x + width
    return [Place(s, text, x * UNIT, y * UNIT, w * UNIT - GAP) for s, text, x, y, w in out]


def _has(used, column, row) -> bool:
    return any(c * 6 + row in used for c in range(column, 21))


def label(entry: bytes) -> str:
    """What is printed on the key."""
    if _usage(entry) == 50:
        return "#"
    if entry[0] == 10 and entry[1] == 1:
        return "Fn"
    if 84 <= _usage(entry) <= 99:
        return actions.USAGES[_usage(entry)].removeprefix("Num ")
    text = actions.short(entry)
    return text[2:] if text[:2] in ("L ", "R ") else text
