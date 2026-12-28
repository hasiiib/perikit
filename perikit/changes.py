"""Edits to keys and switches as data, so they can be applied, checked and undone."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import packets as p
from .keyboard import Keyboard, State

BLANK = bytes(4)


@dataclass
class Change:
    layers: dict[int, dict[int, bytes]] = field(default_factory=dict)
    fn: dict[int, bytes] = field(default_factory=dict)
    switches: dict[int, dict[int, int]] = field(default_factory=dict)
    dks: dict[int, bytes] = field(default_factory=dict)

    def key(self, sublayer: int, slot: int, entry: bytes) -> "Change":
        self.layers.setdefault(sublayer, {})[slot] = bytes(entry)
        return self

    def switch(self, column: int, slot: int, value: int) -> "Change":
        self.switches.setdefault(column, {})[slot] = value
        return self

    def trimmed(self, state: State) -> "Change":
        """Drop everything that already has the wanted value."""
        return Change(
            {n: kept for n, v in self.layers.items()
             if (kept := {s: e for s, e in v.items() if state.layers[n][s] != e})},
            {s: e for s, e in self.fn.items() if state.fn[s] != e},
            {c: kept for c, v in self.switches.items()
             if (kept := {s: x for s, x in v.items() if state.switches[c][s] != x})},
            {s: a for s, a in self.dks.items() if state.dks.get(s, BLANK) != a},
        )

    def inverse(self, state: State) -> "Change":
        return Change(
            {n: {s: state.layers[n][s] for s in v} for n, v in self.layers.items()},
            {s: state.fn[s] for s in self.fn},
            {c: {s: state.switches[c][s] for s in v} for c, v in self.switches.items()},
            {s: state.dks.get(s, BLANK) for s in self.dks},
        )

    def __bool__(self) -> bool:
        return bool(self.layers or self.fn or self.switches or self.dks)

    def send(self, board: Keyboard, state: State) -> None:
        for sublayer, entries in self.layers.items():
            board.set_keys(state.profile, entries, sublayer)
        if self.fn:
            board.set_fn_keys(int(state.options.mac), state.options.fn_profile, self.fn)
        if self.switches or self.dks:
            board.set_switches(self.switches, self.dks)

    def update(self, state: State) -> None:
        for sublayer, entries in self.layers.items():
            for slot, entry in entries.items():
                state.layers[sublayer][slot] = entry
        for slot, entry in self.fn.items():
            state.fn[slot] = entry
        for column, values in self.switches.items():
            for slot, value in values.items():
                state.switches[column][slot] = value
        state.dks.update(self.dks)


def kind(state: State, slot: int) -> int:
    return state.switches[p.MODE][slot] & 0x0F if state.switches else p.NORMAL


def partner(state: State, slot: int) -> int | None:
    if kind(state, slot) != p.SNAP:
        return None
    other = state.switches[p.PARTNER][slot]
    return other if other < 126 else None


def set_kind(state: State, change: Change, slot: int, new: int) -> None:
    """Change a key's behaviour, keep its rapid trigger, and free a snap partner."""
    modes = state.switches[p.MODE]
    old_partner = partner(state, slot)
    if old_partner is not None:
        change.switch(p.MODE, old_partner, modes[old_partner] & p.RAPID_TRIGGER)
        change.switch(p.PARTNER, old_partner, 255)
        change.switch(p.PARTNER, slot, 255)
    change.switch(p.MODE, slot, modes[slot] & p.RAPID_TRIGGER | new)


def make_normal(state: State, slot: int) -> Change:
    """Back to one plain key. Behaviours that reused the base layer get their key back."""
    change = Change()
    if kind(state, slot) in (p.DKS, p.MOD_TAP, p.TOGGLE, p.TOGGLE_REPEAT):
        change.key(0, slot, state.factory.keys[slot])
    for sublayer in (1, 2, 3):
        change.key(sublayer, slot, BLANK)
    if kind(state, slot) == p.DKS:
        change.dks[slot] = BLANK
    set_kind(state, change, slot, p.NORMAL)
    return change


def make_mod_tap(state: State, slot: int, hold: bytes, tap: bytes, milliseconds: int) -> Change:
    change = Change().key(0, slot, hold).key(1, slot, tap)
    set_kind(state, change, slot, p.MOD_TAP)
    return change.switch(p.TAP_TIME, slot, max(1, min(255, round(milliseconds / 10))))


def make_toggle(state: State, slot: int, entry: bytes, repeat: bool) -> Change:
    change = Change().key(0, slot, entry)
    set_kind(state, change, slot, p.TOGGLE_REPEAT if repeat else p.TOGGLE)
    return change


def make_dks(state: State, slot: int, actions: list[tuple[bytes, tuple[int, int] | None]],
             first_point: int) -> Change:
    """actions holds four (key, (start, end)) pairs, one per sub-layer."""
    change = Change()
    for sublayer, (entry, _when) in enumerate(actions):
        change.key(sublayer, slot, entry)
    change.dks[slot] = bytes(p.encode_dks(when if any(entry) else None) for entry, when in actions)
    set_kind(state, change, slot, p.DKS)
    return change.switch(p.DKS_FIRST, slot, first_point)


def make_snap(state: State, first: int, second: int) -> Change:
    """Pair two keys: the one pressed last wins."""
    if first == second:
        raise ValueError("Choose two different keys.")
    change = Change()
    for slot in (first, second):
        if kind(state, slot) in (p.DKS, p.MOD_TAP, p.TOGGLE, p.TOGGLE_REPEAT):
            raise ValueError("One of these keys has another advanced behaviour. Set it to Normal first.")
        set_kind(state, change, slot, p.SNAP)
    return change.switch(p.PARTNER, first, second).switch(p.PARTNER, second, first)


def set_travel(state: State, slots, *, actuation: int, release: int | None, rapid: bool,
               rt_press: int, rt_release: int, dead_zone: int) -> Change:
    """Travel settings for several keys. release None means same as actuation."""
    change = Change()
    for slot in slots:
        mode = state.switches[p.MODE][slot] & 0x7F
        change.switch(p.ACTUATION, slot, actuation)
        change.switch(p.RELEASE, slot, actuation if release is None else min(release, actuation))
        change.switch(p.RT_PRESS, slot, rt_press)
        change.switch(p.RT_RELEASE, slot, rt_release)
        change.switch(p.DEAD_ZONE, slot, dead_zone)
        change.switch(p.MODE, slot, mode | (p.RAPID_TRIGGER if rapid else 0))
    return change.trimmed(state)


def reset_travel(state: State, slots) -> Change:
    change = Change()
    for slot in slots:
        for column in (p.ACTUATION, p.RELEASE, p.RT_PRESS, p.RT_RELEASE, p.DEAD_ZONE):
            change.switch(column, slot, state.factory.switches[column][slot])
        change.switch(p.MODE, slot, state.switches[p.MODE][slot] & 0x7F)
    return change.trimmed(state)
