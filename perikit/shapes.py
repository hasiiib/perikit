"""What a keyboard looks like: exact drawings of known models, and the usual sizes for the others.

shapes.json.xz holds the drawings of the ROYUAN models. They come from sharkfin (GPL-3.0-or-later).
A model without a drawing gets the size its name stands for, and the user can choose another one.
"""
from __future__ import annotations

import json
import lzma
import re
import sys
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from . import models, shell

UNIT, GAP = 46, 6
FN = bytes((10, 1, 0, 0))
# Device key -> {"model": name, "size": one of SIZES or "", "iso": truth value}: what the user told the app.
CHOSEN: dict[str, dict] = {}


@dataclass(frozen=True)
class Key:
    """One key. `usage` is its HID usage, or 0 for Fn, knobs and the like."""

    entry: bytes
    x: float
    y: float
    w: float = UNIT - GAP
    h: float = UNIT - GAP
    slot: int = -1                 # its place in the keyboard's own table, if the drawing tells it

    @property
    def usage(self) -> int:
        return self.entry[2] if not (self.entry[0] or self.entry[1] or self.entry[3]) else 0


# ----- usual sizes: rows of "usage x:width:height" in key units; 0 is Fn -----
_LETTERS = (
    (1, "53 0 30 1 31 2 32 3 33 4 34 5 35 6 36 7 37 8 38 9 39 10 45 11 46 12 42 13:2"),
    (2, "43 0:1.5 20 1.5 26 2.5 8 3.5 21 4.5 23 5.5 28 6.5 24 7.5 12 8.5 18 9.5 19 10.5 47 11.5 48 12.5 49 13.5:1.5"),
    (3, "57 0:1.75 4 1.75 22 2.75 7 3.75 9 4.75 10 5.75 11 6.75 13 7.75 14 8.75 15 9.75 51 10.75 52 11.75 40 12.75:2.25"),
    (4, "225 0:2.25 29 2.25 27 3.25 6 4.25 25 5.25 5 6.25 17 7.25 16 8.25 54 9.25 55 10.25 56 11.25 229 12.25:2.75"),
)
_BOTTOM = "224 0:1.25 227 1.25:1.25 226 2.5:1.25 44 3.75:6.25 "
_FULL_BOTTOM = _BOTTOM + "230 10:1.25 231 11.25:1.25 101 12.5:1.25 228 13.75:1.25"
_ARROWS = "230 10 0 11 228 12 80 13 81 14 79 15"
_F_ROW = "41 0 58 2 59 3 60 4 61 5 62 6.5 63 7.5 64 8.5 65 9.5 66 11 67 12 68 13 69 14"
_NAV = ((0, "70 15.25 71 16.25 72 17.25"), (1, "73 15.25 74 16.25 75 17.25"), (2, "76 15.25 77 16.25 78 17.25"),
        (4, "82 16.25"), (5, "80 15.25 81 16.25 79 17.25"))
_PAD = ((1, "83 0 84 1 85 2 86 3"), (2, "95 0 96 1 97 2 87 3:1:2"), (3, "92 0 93 1 94 2"),
        (4, "89 0 90 1 91 2 88 3:1:2"), (5, "98 0:2 99 2"))
_TALL = {0: 0.0, **{row: row + .25 for row in range(1, 6)}}          # a small gap below the F-keys
_FLAT = {row: row - 1.0 for row in range(1, 6)}                      # no F-keys at all
_LAPTOP = {0: 0.0, **{row: row - .2 for row in range(1, 6)}}         # low F-keys


def _pairs(text: str) -> list[tuple[int, str]]:
    items = text.split()
    return list(zip(map(int, items[::2]), items[1::2]))


def _shifted(rows, by: float):
    out = []
    for row, text in rows:
        moved = [(usage, *place.partition(":")) for usage, place in _pairs(text)]
        out.append((row, " ".join(f"{usage} {float(x) + by:g}{colon}{size}" for usage, x, colon, size in moved)))
    return tuple(out)


def _less(text: str, *usages: int) -> str:
    return " ".join(f"{usage} {place}" for usage, place in _pairs(text) if usage not in usages)


_NARROW = (*_LETTERS[:3], (4, _less(_LETTERS[3][1], 229) + " 229 12.25:1.75 82 14"), (5, _BOTTOM + _ARROWS))
_ESC_FIRST = ((1, "41" + _LETTERS[0][1][2:]),)
_BOTTOM_60 = _BOTTOM + "230 10:1.25 231 11.25:1.25 0 12.5:1.25 228 13.75:1.25"
_LAPTOP_ROWS = ((0, " ".join(f"{u} {i}:1:.75" for i, u in enumerate((41, *range(58, 70), 70, 76)))), *_LETTERS,
                (5, "224 0:1.25 0 1.25 227 2.25 226 3.25 44 4.25:5.75 230 10 228 11 80 12 82 13:1:.5 81 13:1:.5:.5 79 14"))
SEVENTY_FIVE = ((0, "41 0 58 1.25 59 2.25 60 3.25 61 4.25 62 5.5 63 6.5 64 7.5 65 8.5 66 9.75 67 10.75 68 11.75 69 12.75 76 15"),
                *_NARROW, (1, "74 15"), (2, "75 15"), (3, "78 15"), (4, "77 15"))
SIZES = {              # name -> (label, rows, height of each row)
    "full": ("Full size, 104 keys", ((0, _F_ROW), *_LETTERS, (5, _FULL_BOTTOM), *_NAV, *_shifted(_PAD, 18.5)), _TALL),
    "96": ("96 %, with number pad", (
        (0, " ".join(f"{u} {i}" for i, u in enumerate((41, *range(58, 70), 76, 74, 77, 75, 78, 70)))), *_NARROW,
        *_shifted(_PAD[:4], 15), (5, "98 16 99 17")), _TALL),
    "tkl": ("TKL, 80 %", ((0, _F_ROW), *_LETTERS, (5, _FULL_BOTTOM), *_NAV), _TALL),
    "75": ("75 %", SEVENTY_FIVE, _TALL),
    "65": ("65 %", (*_ESC_FIRST, *_NARROW[1:], (1, "74 15"), (2, "76 15"), (3, "75 15"), (4, "78 15")), _FLAT),
    "60": ("60 %", (*_ESC_FIRST, *_LETTERS[1:], (5, _BOTTOM_60)), _FLAT),
    "laptop": ("Laptop", _LAPTOP_ROWS, _LAPTOP),
    "laptop-pad": ("Laptop with number pad", (*_LAPTOP_ROWS, *_shifted(_PAD, 15.25)), _LAPTOP),
}


@lru_cache(maxsize=None)
def standard(size: str) -> tuple[Key, ...]:
    _label, rows, heights = SIZES[size]
    out = []
    for row, text in rows:
        for usage, place in _pairs(text):
            x, w, h, down = (float(v) for v in (*place.split(":"), *("1", "1", "0")[place.count(":"):]))
            out.append(Key(bytes((0, 0, usage, 0)) if usage else FN, x * UNIT, (heights[row] + down) * UNIT,
                           w * UNIT - GAP, h * UNIT - GAP))
    return tuple(out)


def iso(keys, hash_usage: int = 50) -> tuple[Key, ...]:
    """The same keyboard with a tall Enter, a short left Shift, and the two keys beside them."""
    by = {k.usage: k for k in keys if k.usage}
    if 100 in by or not {40, 49, 225} <= by.keys():
        return tuple(keys)
    enter, back, shift = by[40], by[49], by[225]
    if enter.w < 1.5 * UNIT or not 0 < enter.y - back.y < 1.5 * UNIT or shift.w < 1.5 * UNIT:
        return tuple(keys)
    left, right = enter.x + UNIT, max(enter.x + enter.w, back.x + back.w)
    changed = {
        40: replace(enter, x=left, y=back.y, w=right - left, h=enter.y + enter.h - back.y),
        49: Key(bytes((0, 0, hash_usage, 0)), enter.x, enter.y),
        225: replace(shift, w=shift.w - UNIT)}
    return (*(changed.get(k.usage, k) for k in keys),
            Key(bytes((0, 0, 100, 0)), shift.x + shift.w - UNIT + GAP, shift.y))


# ----- drawings of known models -----
@lru_cache(maxsize=1)
def _table() -> dict:
    return json.loads(lzma.decompress((Path(__file__).parent / "shapes.json.xz").read_bytes()))


@lru_cache(maxsize=16)
def _drawing(index: int) -> tuple[Key, ...]:
    return tuple(Key(bytes((0, 0, e, 0)) if isinstance(e, int) else bytes.fromhex(e), x, y, w, h, slot)
                 for e, x, y, w, h, slot in _table()["shapes"][index])


def picture(board: int) -> tuple[Key, ...] | None:
    """The drawing of a ROYUAN board, by its number."""
    index = _table()["boards"].get(str(board))
    return None if index is None else _drawing(index)


@lru_cache(maxsize=1)
def _contents() -> list[Counter]:
    return [Counter(bytes((0, 0, e, 0)) if isinstance(e, int) else bytes.fromhex(e) for e, *_ in shape)
            for shape in _table()["shapes"]]


def similar(entries: list[bytes]) -> tuple[Key, ...] | None:
    """The drawing that has nearly the same keys as this table, for a board without its own."""
    here = Counter(bytes(e) for e in entries if any(e))
    if not here:
        return None

    def score(shape: Counter) -> float:
        return 2 * sum((shape & here).values()) / (sum(shape.values()) + sum(here.values()))
    best = max(range(len(_contents())), key=lambda i: score(_contents()[i]))
    return _drawing(best) if score(_contents()[best]) >= .95 else None


def _split(places) -> bool:
    """Whether a keyboard is turned at an angle or has a gap between the hands."""
    rows: dict[int, list] = {}
    for key in places:
        rows.setdefault(round(key.y / 4), []).append(key)
    if len(rows) > 14:
        return True
    left, top = min(k.x for k in places), min(k.y for k in places)
    gaps = 0
    for row in rows.values():
        row = sorted((k for k in row if k.y > top + UNIT / 2 and k.x - left < 14 * UNIT), key=lambda k: k.x)
        gaps += len(row) > 6 and any(b.x - a.x - a.w > .7 * UNIT for a, b in zip(row[1:], row[2:]))
    return gaps > 2


def size_of(places) -> str:
    """The usual size a drawing comes closest to, or nothing for pads and split keyboards."""
    if len(places) < 55 or _split(places):
        return ""
    width = (max(k.x + k.w for k in places) - min(k.x for k in places) + GAP) / UNIT
    height = (max(k.y + k.h for k in places) - min(k.y for k in places) + GAP) / UNIT
    if width > 18.9:
        return "full" if width > 21.8 else "96"
    if height < 5.5:
        return "60" if width < 15.4 else "65" if width < 18.2 else ""
    return "tkl" if width > 17.9 else "75"


# ----- from a name to a size -----
# Models of brands without a drawing of their own, as far as their size is well known.
_KNOWN = {
    "full": """Logitech G213|Logitech G413|Logitech G512|Logitech G513|Logitech G610|Logitech G810|Logitech G815|Logitech G910
        Logitech G915|Logitech K120|Logitech MX Keys|Razer BlackWidow|Razer BlackWidow V3|Razer BlackWidow V4|Razer Huntsman
        Razer Huntsman Elite|Razer Huntsman V2|Razer Ornata|Razer Ornata V2|Razer Ornata V3|Razer Cynosa|Razer Cynosa V2
        Razer DeathStalker V2|Corsair K55|Corsair K60|Corsair K68|Corsair K70|Corsair K95|Corsair K100|Corsair Strafe
        SteelSeries Apex 3|SteelSeries Apex 5|SteelSeries Apex 7|SteelSeries Apex Pro|HyperX Alloy Elite|HyperX Alloy Elite 2
        HyperX Alloy FPS|HyperX Alloy Origins|HyperX Alloy Core|ASUS TUF Gaming K1|ASUS TUF Gaming K3|ASUS TUF Gaming K7
        ASUS ROG Strix Scope|ASUS ROG Strix Flare|Redragon K551|Redragon K556|Redragon K582|Cooler Master CK550
        Cooler Master CK552|Cooler Master MK750|Cooler Master SK650|MSI Vigor GK30|MSI Vigor GK50|Wooting Two|Dell KB216
        Rapoo V500 Pro""",
    "96": "ASUS ROG Strix Scope II 96|Keychron K4|Keychron K4 Pro|Keychron Q5",
    "tkl": """Logitech G PRO|Logitech G PRO X|Logitech G PRO X TKL|Logitech G413 TKL SE|Logitech G915 TKL|Logitech G515
        Razer BlackWidow V3 Tenkeyless|Razer Huntsman Tournament Edition|Razer Huntsman V2 TKL|Razer Huntsman V3 Pro TKL
        Corsair K63|Corsair K70 TKL|SteelSeries Apex 3 TKL|SteelSeries Apex 7 TKL|SteelSeries Apex 9 TKL|SteelSeries Apex Pro TKL
        HyperX Alloy Origins Core|HyperX Alloy FPS Pro|ASUS ROG Strix Scope TKL|Redragon K552|Redragon K587|Cooler Master CK530
        Cooler Master SK630|Cooler Master MK730|MSI Vigor GK50 TKL|Wooting One|Royal Kludge RK87|Leopold FC750R|Varmilo VA87M""",
    "75": """Logitech MX Keys Mini|Logitech K380|Razer BlackWidow V4 75%|ASUS ROG Azoth|Corsair K65 Plus|NuPhy Air75|NuPhy Halo75
        NuPhy Field75|Keychron K2|Keychron K3|Keychron K2 Pro|Keychron K3 Pro|Royal Kludge RK84""",
    "65": "Razer BlackWidow V3 Mini|ASUS ROG Falchion|Cooler Master CK720|Royal Kludge RK68|Keychron K6|Keychron K7|NuPhy Air60",
    "60": """Logitech G PRO X 60|Razer Huntsman Mini|Razer Huntsman V3 Pro Mini|Corsair K65 RGB Mini|Corsair K70 PRO Mini
        SteelSeries Apex 9 Mini|SteelSeries Apex Pro Mini|HyperX Alloy Origins 60|Wooting 60HE|Royal Kludge RK61|Skyloong GK61
        Skyloong SK61|Anne Pro 2|Redragon K617|Redragon K630|Ducky One 2 Mini|Ducky One 3 Mini|HHKB Professional""",
}
_NUMBERS = {"60": "60 61 62 63 64", "65": "65 66 67 68", "75": "75 80 81 82 83 84 85", "tkl": "87 88",
            "96": "96 97 98 99 100", "full": "104 105 108"}
_WORDS = {"tkl": "tkl", "tenkeyless": "tkl", "mini": "60"}
_NOISE = {"keyboard", "keyboards", "gaming", "mechanical", "wireless", "wired", "bluetooth", "rgb", "usb", "bt", "the", "2", "4ghz",
          "4g", "receiver", "multi", "device", "inc", "ltd", "co", "corp", "technology"}


def _words(name: str) -> tuple[str, ...]:
    words = re.findall(r"[a-z0-9]+", name.lower().replace("+", " plus "))
    return tuple(dict.fromkeys(words))


@lru_cache(maxsize=1)
def names() -> dict[str, tuple[str, str]]:
    """Every keyboard this app has heard of -> (size, "board:…", "via:…" or nothing)."""
    from . import known, naming, via                   # they draw with this module
    out = {"AJAZZ AK820": ("75", ""), "AJAZZ AK820 Pro": ("75", "")}
    out |= {name.strip(): (size, "") for size, text in _KNOWN.items() for name in text.replace("\n", "|").split("|")}
    out |= {name: (size, f"via:{ident}") for name, size, ident in via.models()}
    sizes = {i: size_of([Key(b"\0\0\0\0", x, y, w, h) for _, x, y, w, h, _ in shape])
             for i, shape in enumerate(_table()["shapes"])}
    for board, name in models.names().items():
        if naming.says_nothing(name):                  # "Gaming Keyboard" stands for many models
            continue
        index = _table()["boards"].get(str(board))
        if index is not None or name not in out or not out[name][1].startswith("board:"):
            out[name] = sizes.get(index, ""), f"board:{board}"
    here, told = {_plain(name) for name in out}, known.sizes()
    out |= {name: (told.get(name, ""), "") for name in known.models("keyboard") if _plain(name) not in here}
    return out


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9+]", "", name.lower())


@lru_cache(maxsize=1)
def _by_words() -> dict[frozenset, set[str]]:
    out: dict[frozenset, set[str]] = {}
    for name, (size, _) in names().items():
        out.setdefault(frozenset(_words(name)) - _NOISE, set()).add(size)
    out.pop(frozenset(), None)
    return out


def size_for(name: str) -> str:
    """The size of the model with this name, or nothing when the name does not tell it."""
    words = frozenset(_words(name)) - _NOISE
    if not words:
        return ""
    if len(same := _by_words().get(words, set()) - {""}) == 1:
        return next(iter(same))
    told = next((_WORDS[w] for w in _words(name) if w in _WORDS), "")
    # "Keychron K2 Bluetooth Keyboard" holds the words of a known model; the longest one counts.
    inside = [(len(known), sizes) for known, sizes in _by_words().items()
              if known < words and len(known) > 1 and any(c.isdigit() for word in known for c in word)]
    if inside and not told:
        most = max(length for length, _ in inside)
        found = {size for length, sizes in inside if length == most for size in sizes}
        if len(found) == 1:
            return next(iter(found))
    if told:
        return told
    for number in re.findall(r"\d+", name):
        for size, known in _NUMBERS.items():
            if number in known.split():
                return size
    return ""


# ----- this computer -----
def _computer() -> str:
    if sys.platform.startswith("linux"):
        try:
            return Path("/sys/class/dmi/id/product_name").read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\BIOS") as key:
                return str(winreg.QueryValueEx(key, "SystemProductName")[0])
        except OSError:
            return ""
    return "MacBook"


def _screen_width() -> int:
    """Width of the laptop's own screen in centimetres, or 0."""
    for file in sorted(Path("/sys/class/drm").glob("card*-eDP-*/edid")):
        try:
            data = file.read_bytes()
        except OSError:
            continue
        if len(data) > 22:
            return data[21]
    return 0


_NO_PAD = re.compile(r"macbook|xps|surface|thinkpad (x|p1|z)|blade|zephyrus|\bg[au]\d|strix g5[13]3|g5[13]3|framework|galaxy book|spectre|swift x",
                     re.I)


def laptop_size(model: str | None = None, width: int | None = None) -> str:
    """Laptops with a screen of 15.6 inches and more mostly have a number pad."""
    model = _computer() if model is None else model
    width = (_screen_width() if sys.platform.startswith("linux") else 0) if width is None else width
    if _NO_PAD.search(model):
        return "laptop"
    if width:
        return "laptop-pad" if width >= 34 else "laptop"
    inches = re.search(r"\b(1[3-8])(?:\.\d)?\b", model) or re.search(r"\b[A-Z]{1,3}([57])\d\d[A-Z]", model)      # FX506: 15 inches
    return "laptop-pad" if inches and inches[1] in ("15", "16", "17", "18", "5", "7") else "laptop"


# Countries whose keyboards usually have the tall Enter.
_ISO_LAYOUTS = frozenset("gb uk de at ch fr be es pt it se no dk fi is ie hu cz sk si hr rs gr ee lv lt latam".split())
_ISO_WINDOWS = frozenset((0x809, 0x07, 0x0C, 0x0A, 0x10, 0x16, 0x1D, 0x14, 0x06, 0x0B, 0x0F, 0x0E, 0x05, 0x1B, 0x24, 0x08))


@lru_cache(maxsize=1)
def iso_here() -> bool:
    """Whether the keyboard layout this computer types with belongs to the tall Enter."""
    if sys.platform.startswith("linux"):
        found = re.findall(r"'xkb', '(\w+)", shell.output("gsettings", "get", "org.gnome.desktop.input-sources", "sources") or "")
        if not found:
            try:
                found = re.findall(r'XKBLAYOUT="?(\w+)', Path("/etc/default/keyboard").read_text(encoding="utf-8", errors="replace"))
            except OSError:
                found = []
        return bool(found) and found[0] in _ISO_LAYOUTS
    if sys.platform == "win32":
        import ctypes
        language = ctypes.windll.user32.GetKeyboardLayout(0) & 0xFFFF
        return language in _ISO_WINDOWS or language & 0x3FF in _ISO_WINDOWS
    return False


def for_device(device, told: dict | None = None) -> tuple[tuple[Key, ...], str]:
    """The drawing for a keyboard that does not describe itself, and what it was chosen by."""
    from .naming import brand
    told = CHOSEN.get(device.key, {}) if told is None else told
    built_in = device.link == "Built in"
    size, by = told.get("size", ""), "you"
    keys, name = None, told.get("model") or ("" if built_in else device.name)
    if not size:
        keys = _drawn(name)
        size, by = size_for(name) or size_for(f"{brand(device.vendor)} {name}"), "model"
        if built_in and not size and not keys:
            size, by = laptop_size(), "computer"
    if not size and not keys:
        size, by = "full", ""
    keys = keys or standard(size)
    tall = told.get("iso")
    if tall is None:
        tall = "iso" in _words(name) or built_in and iso_here()
    if tall:
        keys = iso(keys, 49 if device.bus == 0x11 or sys.platform == "win32" else 50)
    return keys, by


def _drawn(name: str) -> tuple[Key, ...] | None:
    """The exact drawing for a name out of the list."""
    _, source = names().get(name, ("", ""))
    return picture(int(source[6:])) if source.startswith("board:") else None
