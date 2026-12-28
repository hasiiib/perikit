"""Factory key tables and switch values of board 2255, by key slot.

A slot is matrix column * 6 + row. Slots left out are empty.
"""
from __future__ import annotations

from dataclasses import dataclass, field

_KEYS = {
    1: "00002900", 2: "00002b00", 3: "00003900", 4: "0000e100", 5: "0000e000", 7: "00001e00",
    8: "00001400", 9: "00000400", 13: "00001f00", 14: "00001a00", 15: "00001600", 16: "00001d00",
    17: "0000e300", 19: "00002000", 20: "00000800", 21: "00000700", 22: "00001b00",
    23: "0000e200", 25: "00002100", 26: "00001500", 27: "00000900", 28: "00000600",
    31: "00002200", 32: "00001700", 33: "00000a00", 34: "00001900", 37: "00002300",
    38: "00001c00", 39: "00000b00", 40: "00000500", 41: "00002c00", 43: "00002400",
    44: "00001800", 45: "00000d00", 46: "00001100", 49: "00002500", 50: "00000c00",
    51: "00000e00", 52: "00001000", 55: "00002600", 56: "00001200", 57: "00000f00",
    58: "00003600", 59: "0000e600", 61: "00002700", 62: "00001300", 63: "00003300",
    64: "00003700", 65: "0a010000", 67: "00002d00", 68: "00002f00", 69: "00003400",
    70: "00003800", 71: "0000e400", 73: "00002e00", 74: "00003000", 76: "0000e500",
    77: "00005000", 79: "00002a00", 80: "00003100", 81: "00002800", 82: "00005200",
    83: "00005100", 85: "00004a00", 86: "00004c00", 87: "00004b00", 88: "00004e00",
    89: "00004f00",
}
_FN = {
    1: "00003500", 5: "0a0d0000", 7: "00003a00", 9: "0a050100", 13: "00003b00", 15: "0a050000",
    17: "0a030000", 19: "00003c00", 22: "0a0c0000", 25: "00003d00", 31: "00003e00",
    37: "00003f00", 41: "0a020000", 43: "00004000", 49: "00004100", 55: "00004200",
    61: "00004300", 67: "00004400", 68: "0d030100", 73: "00004500", 74: "0d030200",
    77: "0d050000", 80: "0d010000", 82: "0d020100", 83: "0d020200", 85: "00004900",
    86: "00004d00", 87: "00004600", 88: "00004800", 89: "0d050100",
}
_FN_MAC = _FN  # the board ships the same Fn layer for Windows and Mac mode


def _table(entries: dict[int, str]) -> tuple[bytes, ...]:
    return tuple(bytes.fromhex(entries.get(slot, "00000000")) for slot in range(128))


KEY_ENTRIES = _table(_KEYS)
FN_ENTRIES = (_table(_FN), _table(_FN_MAC))
# Switch setting column -> factory value (travel in 0.01 mm).
SWITCH_DEFAULTS = {0: 200, 1: 280, 2: 50, 3: 50, 4: 50, 5: 0, 6: 30, 7: 0, 9: 255}


@dataclass
class Factory:
    """What "reset" goes back to: factory tables, or the first state this app saw."""

    keys: list[bytes] = field(default_factory=lambda: list(KEY_ENTRIES))
    fn: dict[int, list[bytes]] = field(default_factory=lambda: {i: list(t) for i, t in enumerate(FN_ENTRIES)})
    switches: dict[int, list[int]] = field(
        default_factory=lambda: {c: [v] * 128 for c, v in SWITCH_DEFAULTS.items()})
    known: bool = True  # real factory values, not just the first ones seen
