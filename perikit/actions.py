"""What a key can do: the assignable actions and readable names for entries."""
from __future__ import annotations

from .packets import MACRO_SLOTS

USAGES = {
    **{4 + i: chr(65 + i) for i in range(26)},
    **{30 + i: str((i + 1) % 10) for i in range(10)},
    40: "Enter", 41: "Esc", 42: "Backspace", 43: "Tab", 44: "Space", 45: "-", 46: "=",
    47: "[", 48: "]", 49: "\\", 51: ";", 52: "'", 53: "`", 54: ",", 55: ".", 56: "/", 57: "Caps",
    **{58 + i: f"F{i + 1}" for i in range(12)},
    70: "PrtSc", 71: "ScrLk", 72: "Pause", 73: "Ins", 74: "Home", 75: "PgUp", 76: "Del",
    77: "End", 78: "PgDn", 79: "Right", 80: "Left", 81: "Down", 82: "Up", 83: "NumLk",
    84: "Num /", 85: "Num *", 86: "Num -", 87: "Num +", 88: "Num Enter",
    **{89 + i: f"Num {(i + 1) % 10}" for i in range(10)}, 99: "Num .", 100: "ISO \\", 101: "Menu",
    **{104 + i: f"F{i + 13}" for i in range(12)},
    224: "L Ctrl", 225: "L Shift", 226: "L Alt", 227: "L Win",
    228: "R Ctrl", 229: "R Shift", 230: "R Alt", 231: "R Win",
}
MODIFIERS = tuple(range(224, 232))


def key(usage: int) -> bytes:
    return bytes([0, 0, usage, 0])


def combo(first: int, second: int, third: int = 0) -> bytes:
    """Up to three keys pressed together."""
    return bytes([0, first, second, third])


def macro(slot: int, mode: int) -> bytes:
    return bytes([9, mode, slot, 0])


def _keys(*usages: int) -> list[tuple[str, bytes]]:
    return [(USAGES[u], key(u)) for u in usages]


def _raw(text: str) -> list[tuple[str, bytes]]:
    return [(name.strip(), bytes.fromhex(code)) for code, name in
            (line.split(" ", 1) for line in text.strip().splitlines())]


DISABLED = bytes(4)
FN = bytes([10, 1, 0, 0])
MACRO_MODES = ("Play", "Toggle", "While held")
GROUPS: dict[str, list[tuple[str, bytes]]] = {
    "Letters & numbers": _keys(*range(4, 40)),
    "Symbols": _keys(*range(45, 50), *range(51, 57)),
    "Editing": _keys(41, 43, 57, 44, 40, 42, 76, 73, 74, 77, 75, 78, 82, 81, 80, 79, 70, 71, 72, 101),
    "Modifiers": _keys(*MODIFIERS) + [("Fn", FN)],
    "F-keys": _keys(*range(58, 70), *range(104, 116)),
    "Numpad": _keys(*range(83, 100)),
    "Media": _raw("""
0300cd00 Play / Pause
0300b500 Next track
0300b600 Previous track
0300b700 Stop
0300e200 Mute
0300e900 Volume up
0300ea00 Volume down
03006f00 Screen brighter
03007000 Screen dimmer
03009201 Calculator
03009401 File manager
03008a01 Mail
03008302 Media player
03002302 Browser home
03002102 Search
03002402 Browser back
03002502 Browser forward
03002702 Refresh"""),
    "Mouse": _raw("""
0100f000 Left click
0100f100 Right click
0100f200 Middle click
0100f300 Mouse back
0100f400 Mouse forward
0100f501 Wheel up
0100f5ff Wheel down
0100f6fb Move left
0100f605 Move right
0100f7fb Move up
0100f705 Move down"""),
    "Shortcuts": [
        ("Copy", combo(224, 6)), ("Paste", combo(224, 25)), ("Cut", combo(224, 27)),
        ("Undo", combo(224, 29)), ("Select all", combo(224, 4)), ("Save", combo(224, 22)),
        ("Find", combo(224, 9)), ("Switch window", combo(226, 43)), ("Close window", combo(226, 61)),
        ("Lock screen", combo(227, 15)), ("Show desktop", combo(227, 7)),
    ],
    "Lighting": _raw("""
0d000000 Light on / off
0d010000 Next effect
0d010200 Previous effect
0d020100 Light brighter
0d020200 Light dimmer
0d030100 Effect faster
0d030200 Effect slower
0d050000 Effect direction
0d050001 Direction right
0d050002 Direction left
0d050100 Next colour
0d050104 Previous colour
0d050102 White light
0d020000 Brightness steps
0d030000 Speed steps"""),
    "Keyboard": _raw("""
0a030000 Win lock
0a0d0000 Fn lock
08000300 Next profile
08000100 Profile up
08000200 Profile down
05000300 Next polling rate
05000100 Polling rate up
05000200 Polling rate down
0a050000 Windows mode
0a050100 Mac mode
0a050300 Windows / Mac
0a0b0000 Switch Fn set
0a0a0000 Swap WASD and arrows
0a0f0000 Swap Caps and Ctrl
0a110000 Caps Lock light
02820000 System sleep
02810000 System power
02830000 System wake
0a0c0000 Power save
0a020000 Factory reset (hold)"""),
    "Macros": [(f"M{slot + 1} {name.lower()}", macro(slot, mode))
               for slot in range(MACRO_SLOTS) for mode, name in enumerate(MACRO_MODES)],
}
_NAMES = {entry: name for items in GROUPS.values() for name, entry in items}


def name(entry: bytes, fn_layer: bool = False) -> str:
    """Readable name of a key assignment."""
    entry = bytes(entry)
    if entry == DISABLED:
        return "Same as base layer" if fn_layer else "Disabled"
    if entry in _NAMES:
        return _NAMES[entry]
    if entry[0] == 0:
        return " + ".join(USAGES.get(u, f"0x{u:02X}") for u in entry[1:] if u)
    return f"Custom {entry.hex(' ').upper()}"


_SHORT = {
    "Play / Pause": "Play", "Next track": "Next", "Previous track": "Prev", "Volume up": "Vol+",
    "Volume down": "Vol-", "Backspace": "Back", "Light brighter": "Bri+", "Light dimmer": "Bri-",
    "Effect faster": "Spd+", "Effect slower": "Spd-", "Effect direction": "Dir",
    "Next colour": "Color", "Next effect": "Effect", "Light on / off": "Light", "Win lock": "WinLk",
    "Fn lock": "FnLk", "Windows mode": "Win", "Mac mode": "Mac", "Power save": "Save",
    "Factory reset (hold)": "Reset", "Disabled": "Off", "Same as base layer": "",
}


def short(entry: bytes, fn_layer: bool = False) -> str:
    """Name that fits on a drawn keycap."""
    full = name(entry, fn_layer)
    if full in _SHORT:
        return _SHORT[full]
    if entry[0] == 9:
        return f"M{entry[2] + 1}"
    return full.replace("Num ", "N").replace(" + ", "+")
