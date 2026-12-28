"""Pure packet builders and parsers. Nothing here touches the device.

Every command is a 64-byte HID feature report. Most carry a checksum of bytes
0-6 in byte 7; the lighting command checks bytes 0-7 and stores it in byte 8.
See docs/PROTOCOL.md.
"""
from __future__ import annotations

from dataclasses import dataclass

REPORT = 64
SLOTS = 128
LAYER_BYTES = SLOTS * 4
PICTURE_SLOTS = 126
PICTURES = 5      # stored per-key colour sets
FN_SETS = 2       # the firmware refuses 2 and 3

GET_ID = 0x8F
SET_RATE, GET_RATE = 0x03, 0x83
SET_PROFILE, GET_PROFILE = 0x04, 0x84
SET_LED, GET_LED = 0x07, 0x87
SET_OPTIONS, GET_OPTIONS = 0x09, 0x89
SET_KEYS, GET_KEYS = 0x0A, 0x8A
SET_MACRO, GET_MACRO = 0x0B, 0x8B
SET_PICTURE, GET_PICTURE = 0x0C, 0x8C
SET_FN, GET_FN = 0x10, 0x90
SET_SWITCH, GET_SWITCH = 0x65, 0xE5
TRAVEL_STREAM = 0x1B

RATES = {0: 8000, 1: 4000, 2: 2000, 3: 1000, 4: 500, 5: 250, 6: 125}

# Switch setting columns (one value per key slot).
ACTUATION, RELEASE, RT_PRESS, RT_RELEASE, DKS_FIRST = 0, 1, 2, 3, 4
TAP_TIME, DEAD_ZONE, MODE, DKS_ACTIONS, PARTNER = 5, 6, 7, 8, 9
WIDE_COLUMNS = frozenset({ACTUATION, RELEASE, RT_PRESS, RT_RELEASE, DKS_FIRST, DEAD_ZONE})
BYTE_COLUMNS = frozenset({TAP_TIME, MODE, PARTNER})

# Key behaviour stored in the low bits of the MODE column.
NORMAL, DKS, MOD_TAP, TOGGLE, TOGGLE_REPEAT, SNAP = 0, 2, 3, 4, 5, 7
RAPID_TRIGGER = 0x80


def _check(name: str, value: int, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be a whole number from {low} to {high}.")
    return value


def packet(*head: int, data: bytes = b"", wide_checksum: bool = False) -> bytes:
    """Build one report: header bytes, checksum, then up to 56 data bytes."""
    at = 8 if wide_checksum else 7
    if len(head) > at:
        raise ValueError("Packet header is too long.")
    if len(data) > REPORT - 8 or (wide_checksum and data):
        raise ValueError("Packet data is too long.")
    out = bytearray(REPORT)
    out[: len(head)] = bytes(head)
    out[at] = 0xFF - (sum(out[:at]) & 0xFF)
    if data:
        out[8 : 8 + len(data)] = data
    return bytes(out)


# ----- keys -----
def get_keys(profile: int, page: int, sublayer: int = 0) -> bytes:
    _check("Profile", profile, 0, 3)
    _check("Page", page, 0, 7)
    _check("Sub-layer", sublayer, 0, 3)
    return packet(GET_KEYS, profile, 0xFF, page, sublayer)


def set_key(profile: int, slot: int, entry: bytes, sublayer: int = 0, commit: bool = True) -> bytes:
    _check("Profile", profile, 0, 3)
    _check("Slot", slot, 0, SLOTS - 1)
    _check("Sub-layer", sublayer, 0, 3)
    return packet(SET_KEYS, profile, slot, 0, 0, int(commit), sublayer, data=_entry(entry))


def get_fn(system: int, profile: int, page: int) -> bytes:
    _check("System", system, 0, 1)
    _check("Profile", profile, 0, 3)
    _check("Page", page, 0, 7)
    return packet(GET_FN, system, profile, 0xFF, page)


def set_fn(system: int, profile: int, slot: int, entry: bytes) -> bytes:
    _check("System", system, 0, 1)
    _check("Profile", profile, 0, 3)
    _check("Slot", slot, 0, SLOTS - 1)
    return packet(SET_FN, system, profile, slot, data=_entry(entry))


def _entry(entry: bytes) -> bytes:
    if len(entry) != 4:
        raise ValueError("A key assignment is exactly four bytes.")
    return bytes(entry)


def split_entries(blob: bytes) -> list[bytes]:
    return [bytes(blob[i : i + 4]) for i in range(0, len(blob), 4)]


# ----- switches -----
def get_switch(column: int, page: int) -> bytes:
    _check_column(column)
    _check("Page", page, 0, 3 if column in WIDE_COLUMNS else 1)
    return packet(GET_SWITCH, column, 1, page)


def get_dks_actions(slot: int) -> bytes:
    return packet(GET_SWITCH, DKS_ACTIONS, 0, _check("Slot", slot, 0, SLOTS - 1))


def set_switch(column: int, slot: int, value: int, commit: bool = True) -> bytes:
    _check_column(column)
    _check("Slot", slot, 0, 125)
    if column in WIDE_COLUMNS:
        data = _check("Value", value, 0, 0xFFFF).to_bytes(2, "little")
    else:
        data = bytes([_check("Value", value, 0, 0xFF)])
    return packet(SET_SWITCH, column, 0, slot, int(commit), data=data)


def set_dks_actions(slot: int, actions: bytes, commit: bool = True) -> bytes:
    _check("Slot", slot, 0, 125)
    return packet(SET_SWITCH, DKS_ACTIONS, 0, slot, int(commit), data=_entry(actions))


def _check_column(column: int) -> None:
    if column not in WIDE_COLUMNS | BYTE_COLUMNS:
        raise ValueError(f"Unknown switch setting {column}.")


def decode_column(column: int, raw: bytes) -> list[int]:
    if column in WIDE_COLUMNS:
        return [raw[i] | raw[i + 1] << 8 for i in range(0, SLOTS * 2, 2)]
    return list(raw[:SLOTS])


# ----- lighting -----
@dataclass(frozen=True)
class Lighting:
    """Backlight state. speed runs 0 (slow) to 4 (fast)."""

    mode: int = 1
    speed: int = 2
    brightness: int = 4
    option: int = 0
    rainbow: bool = False
    rgb: tuple[int, int, int] = (255, 255, 255)


PRESET_COLOURS = ((255, 0, 0), (255, 127, 0), (255, 255, 0), (0, 255, 0),
                  (0, 255, 255), (0, 0, 255), (255, 0, 255))
PICTURE_MODE = 13


def get_lighting() -> bytes:
    return packet(GET_LED, wide_checksum=True)


def set_lighting(light: Lighting, swapped: bool = False, slowest: int = 4) -> bytes:
    """`slowest` is the speed byte of the slowest step; newer boards count 4 to 0, older ones 5 to 1."""
    _check("Effect", light.mode, 0, 24)
    _check("Speed", light.speed, 0, 4)
    _check("Brightness", light.brightness, 0, 9)
    _check("Option", light.option, 0, 15)
    rgb = [_check("Colour", channel, 0, 255) for channel in light.rgb]
    flag = 8 if light.rainbow != swapped else 7
    if light.mode == PICTURE_MODE:  # the picture slot lives in the option nibble
        flag, rgb = 0, [0, 200, 200]
    return packet(SET_LED, light.mode, slowest - light.speed, light.brightness,
                  light.option << 4 | flag, *rgb, wide_checksum=True)


def parse_lighting(reply: bytes, swapped: bool = False, slowest: int = 4) -> Lighting:
    flag = reply[4] & 0x0F
    rgb = PRESET_COLOURS[flag] if flag < 7 and reply[1] != PICTURE_MODE else tuple(reply[5:8])
    return Lighting(reply[1], min(4, max(0, slowest - reply[2])), min(9, reply[3]), reply[4] >> 4,
                    flag == (7 if swapped else 8) and reply[1] != PICTURE_MODE, rgb)


# ----- light played by the computer; the keyboard shows it and stores nothing -----
MUSIC, FROM_SCREEN, MUSIC_BARS = 20, 21, 22          # modes in which the keyboard waits for the reports below
LIVE_MODES = (MUSIC, FROM_SCREEN, MUSIC_BARS)
SHOW_BARS, SHOW_COLOUR = 0x0D, 0x0E


def show_colour(rgb: tuple[int, int, int]) -> bytes:
    return packet(SHOW_COLOUR, *(_check("Colour", c, 0, 255) for c in rgb))


def show_bars(levels: list[int], wireless: bool = False) -> bytes:
    """16 heights, 0 to 6. Over the receiver two share a byte, only 5 is allowed, and there is no checksum."""
    if len(levels) != 16:
        raise ValueError("There are 16 bars.")
    levels = [_check("Bar", level, 0, 6) for level in levels]
    if not wireless:
        return packet(SHOW_BARS, data=bytes(levels))
    low = [min(5, level) for level in levels]
    return bytes([SHOW_BARS, *(low[i] | low[i + 1] << 4 for i in range(0, 16, 2))]).ljust(REPORT, b"\0")


def get_picture(slot: int, page: int) -> bytes:
    return packet(GET_PICTURE, _check("Picture", slot, 0, PICTURES - 1), 0xFF, _check("Page", page, 0, 5))


def set_picture(slot: int, colours: dict[int, tuple[int, int, int]]) -> list[bytes]:
    """Seven pages holding one RGB triple per key slot; missing keys are dark."""
    _check("Picture", slot, 0, PICTURES - 1)
    blob = bytearray(PICTURE_SLOTS * 3)
    for key, rgb in colours.items():
        _check("Key slot", key, 0, PICTURE_SLOTS - 1)
        blob[key * 3 : key * 3 + 3] = bytes(rgb)
    return [
        packet(SET_PICTURE, slot, 0xFF, page, 42 if page == 6 else 56, int(page == 6),
               data=bytes(blob[page * 56 : page * 56 + 56]))
        for page in range(7)
    ]


# ----- light strip on the edge -----
SET_EDGE, GET_EDGE = 0x08, 0x88
EDGE_EFFECTS = ("Off", "Static", "Breathing", "Neon", "Wave", "Snake")


def set_edge(light: Lighting, swapped: bool = False) -> bytes:
    _check("Effect", light.mode, 0, len(EDGE_EFFECTS) - 1)
    rainbow = light.rainbow or light.mode == 3
    return packet(SET_EDGE, light.mode, _check("Speed", light.speed, 0, 4), _check("Brightness", light.brightness, 0, 4),
                  8 if rainbow != swapped else 7, *(_check("Colour", c, 0, 255) for c in light.rgb),
                  wide_checksum=True)


def parse_edge(reply: bytes, swapped: bool = False) -> Lighting:
    flag = reply[4] & 0x0F
    return Lighting(min(reply[1], len(EDGE_EFFECTS) - 1), min(4, reply[2]), min(4, reply[3]), 0,
                    flag == (7 if swapped else 8), PRESET_COLOURS[flag] if flag < 7 else tuple(reply[5:8]))


# ----- power -----
def sleep_packet(opcode: int, seconds: tuple[int, int, int, int]) -> bytes:
    """Sleep over Bluetooth and 2.4 GHz, then deep sleep over both."""
    return packet(opcode, data=b"".join(_check("Sleep time", s, 0, 0xFFFF).to_bytes(2, "little") for s in seconds))


def parse_sleep(raw: bytes) -> tuple[int, ...]:
    return tuple(raw[i] | raw[i + 1] << 8 for i in range(0, 8, 2))


# ----- macros -----
# The board stores macros 256 bytes apart but reads slot N from N * 512, so
# reads always go through slot 0 with a running page number. Slots past 7 land
# in the wrong flash sector and can hang the firmware; they are never written.
MACRO_SLOTS = 8
MACRO_BYTES = 256


def get_macro(slot: int, page: int, direct: bool = False) -> bytes:
    """`direct` asks for the slot by number, for boards without the read quirk above."""
    _check("Macro", slot, 0, MACRO_SLOTS - 1)
    _check("Page", page, 0, 3)
    return packet(GET_MACRO, slot, page) if direct else packet(GET_MACRO, 0, slot * 4 + page)


def set_macro(slot: int, blob: bytes, opcode: int = SET_MACRO) -> list[bytes]:
    """The used 56-byte pages of a macro, at most four so a write stays in its slot."""
    _check("Macro", slot, 0, MACRO_SLOTS - 1)
    used = blob.rstrip(b"\0")
    if len(used) > 4 * 56:
        raise ValueError("This macro is too long for one keyboard slot.")
    pages = max(1, -(-len(used) // 56))
    padded = used.ljust(pages * 56, b"\0")
    return [
        packet(opcode, slot, page, 56, int(page == pages - 1),
               data=padded[page * 56 : page * 56 + 56])
        for page in range(pages)
    ]


# ----- device options -----
@dataclass(frozen=True)
class Options:
    mac: bool = False
    fn_profile: int = 0
    tap_guard: bool = False      # ignore very short accidental touches
    rt_stability: int = 0        # 0-5, 25 ms steps


def set_options(o: Options) -> bytes:
    return packet(SET_OPTIONS, int(o.mac), _check("Fn set", o.fn_profile, 0, FN_SETS - 1),
                  int(o.tap_guard), _check("Stability", o.rt_stability, 0, 5))


def parse_options(reply: bytes) -> Options:
    return Options(reply[1] == 1, reply[2] if reply[2] < FN_SETS else 0, reply[3] == 1,
                   reply[4] if reply[4] <= 5 else 0)


def set_rate(hz: int) -> bytes:
    for code, value in RATES.items():
        if value == hz:
            return packet(SET_RATE, 0, code)
    raise ValueError(f"Unsupported polling rate {hz} Hz.")


def parse_travel(report: bytes) -> tuple[int, int] | None:
    """(slot, raw travel) from one live-travel input report, or None."""
    if len(report) < 5 or report[0] != 5 or report[1] != TRAVEL_STREAM or report[4] >= SLOTS:
        return None
    return report[4], report[2] | report[3] << 8


# ----- dynamic keystroke actions -----
# Four events: first press point, full press, release past full, release past first.
# An action is (start, end): equal = tap, later end = hold until that event.
def encode_dks(action: tuple[int, int] | None) -> int:
    if action is None:
        return 0
    start, end = action
    _check("Start", start, 0, 3)
    _check("End", end, start, 3)
    if start == end:
        return 1 << 2 * start
    held = sum(3 << 2 * i for i in range(start, end - 1))
    return held | 2 << 2 * (end - 1)


def decode_dks(value: int) -> tuple[int, int] | None:
    cells = [value >> 2 * i & 3 for i in range(4)]
    for i, cell in enumerate(cells):
        if cell == 1:
            return i, i
        if cell:
            end = i
            while end < 4 and cells[end] == 3:
                end += 1
            if end < 4 and cells[end] == 2:
                end += 1
            return i, min(max(end, i), 3)
    return None
