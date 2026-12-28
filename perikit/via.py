"""VIA and Vial keyboards: QMK boards that keep their key map in the keyboard.

Messages are 32 bytes on the raw HID collection FF60/61. The keyboard keeps every
change by itself. VIA boards are drawn from the VIA project's definitions
(via.json.xz, GPL-3.0); Vial boards carry their own definition.
"""
from __future__ import annotations

import ast
import colorsys
import json
import lzma
import operator
import re
from functools import lru_cache
from pathlib import Path

from . import actions, kle
from .driver import LIGHTING, SETTINGS, Control, Driver, Keymap
from .layout import GAP, UNIT, Place
from .shapes import Key, size_of
from .storage import remember
from .transport import DeviceError, Node, nodes, open_device

PAGE, USAGE, SIZE, CHUNK = 0xFF60, 0x61, 32, 28
VERSION, GET_KEY, SET_KEY, SET_LIGHT, GET_LIGHT, SAVE_LIGHT = 0x01, 0x04, 0x05, 0x07, 0x08, 0x09
MACRO_COUNT, MACRO_SIZE, GET_MACROS, SET_MACROS, LAYERS, GET_KEYS = 0x0C, 0x0D, 0x0E, 0x0F, 0x11, 0x12
VIAL = 0xFE
TRANSPARENT = 0x0001
LIMIT = 120       # a few definitions list thousands of values


def raw(code: int) -> bytes:
    """An app entry holding a QMK key code that has no common form."""
    return bytes([0xF1, code >> 8, code & 0xFF, 0])


# ----- QMK key codes and the app's entries -----
_SYSTEM = {0xA5: "02810000", 0xA6: "02820000", 0xA7: "02830000"}
_MEDIA = {0xA8: 0xE2, 0xA9: 0xE9, 0xAA: 0xEA, 0xAB: 0xB5, 0xAC: 0xB6, 0xAD: 0xB7, 0xAE: 0xCD, 0xAF: 0x183,
          0xB1: 0x18A, 0xB2: 0x192, 0xB3: 0x194, 0xB4: 0x221, 0xB5: 0x223, 0xB6: 0x224, 0xB7: 0x225, 0xB9: 0x227,
          0xBD: 0x6F, 0xBE: 0x70}
_COMMON = {**{k: bytes.fromhex(v) for k, v in _SYSTEM.items()},
           **{k: bytes([3, 0, v & 0xFF, v >> 8]) for k, v in _MEDIA.items()}}
_MOVES = ("0100f7fb", "0100f705", "0100f6fb", "0100f605")          # up, down, left, right
_BUTTONS = ("0100f000", "0100f100", "0100f200", "0100f300", "0100f400")
_WHEEL = ("0100f501", "0100f5ff")


class Codes:
    """The two generations of QMK numbers."""

    def __init__(self, new: bool, macro: int):
        self.new = new
        self.macro = macro
        (self.mod_tap, self.go, self.hold, self.toggle, self.once, self.custom, self.light) = (
            (0x2000, 0x5200, 0x5220, 0x5260, 0x5280, 0x7E00, 0x7820) if new else
            (0x6000, 0x5010, 0x5100, 0x5300, 0x5400, 0x5F80, 0x5CC2))
        self.backlight = 0x7802 if new else 0x5CBF
        moves, buttons, wheel = (0xCD, 0xD1, 0xD9) if new else (0xF0, 0xF4, 0xF9)
        self.common = dict(_COMMON)
        for start, group in ((moves, _MOVES), (buttons, _BUTTONS), (wheel, _WHEEL)):
            self.common |= {start + i: bytes.fromhex(text) for i, text in enumerate(group)}
        self.codes = {entry: code for code, entry in self.common.items()}

    def entry(self, code: int) -> bytes:
        if code in self.common:
            return self.common[code]
        if code == 0 or 4 <= code <= 0xA4 or 0xE0 <= code <= 0xE7:
            return actions.key(code)
        if 0x0100 <= code <= 0x1FFF and 4 <= code & 0xFF <= 0xA4:
            side = 4 if code & 0x1000 else 0
            held = [224 + side + i for i in range(4) if code >> 8 + i & 1]
            if 1 <= len(held) <= 2:
                return actions.combo(*held, code & 0xFF)
        return raw(code)

    def code(self, entry: bytes) -> int:
        entry = bytes(entry)
        if entry[0] == 0xF1:
            return entry[1] << 8 | entry[2]
        if entry in self.codes:
            return self.codes[entry]
        if entry[0] == 0:
            used = [u for u in entry[1:] if u]
            held = [u for u in used if u >= 224] if len(used) > 1 else []
            plain = [u for u in used if u not in held]
            if len(plain) <= 1 and len({u >= 228 for u in held}) <= 1:
                flags = sum(1 << (u - 224) % 4 for u in held) | (16 if held and held[0] >= 228 else 0)
                return flags << 8 | (plain[0] if plain else 0)
        raise ValueError("This keyboard cannot do that action.")


# ----- definitions -----
RGB = ("Off", "Solid colour", *(f"Breathing {i}" for i in range(1, 5)), *(f"Rainbow mood {i}" for i in range(1, 4)),
       *(f"Rainbow swirl {i}" for i in range(1, 7)), *(f"Snake {i}" for i in range(1, 7)),
       *(f"Knight {i}" for i in range(1, 4)), "Christmas", *(f"Gradient {i}" for i in range(1, 11)), "RGB test",
       "Alternating", *(f"Twinkle {i}" for i in range(1, 7)))
MATRIX = ("Off", "Solid colour", "Letters and modifiers", "Gradient up/down", "Gradient left/right", "Breathing",
          "Band saturation", "Band brightness", "Pinwheel saturation", "Pinwheel brightness", "Spiral saturation",
          "Spiral brightness", "Cycle all", "Cycle left/right", "Cycle up/down", "Rainbow chevron", "Cycle out/in",
          "Cycle out/in dual", "Cycle pinwheel", "Cycle spiral", "Dual beacon", "Rainbow beacon", "Rainbow pinwheels",
          "Raindrops", "Jellybean raindrops", "Hue breathing", "Hue pendulum", "Hue wave", "Pixel rain", "Pixel flow",
          "Pixel fractal", "Typing heatmap", "Digital rain", "Reactive simple", "Reactive", "Reactive wide",
          "Reactive multi wide", "Reactive cross", "Reactive multi cross", "Reactive nexus", "Reactive multi nexus",
          "Splash", "Multi splash", "Solid splash", "Solid multi splash")
VIAL_RGB = ("Off", "Direct control", "Solid colour", "Letters and modifiers", "Gradient up/down", "Gradient left/right",
            "Breathing", "Band saturation", "Band brightness", "Pinwheel saturation", "Pinwheel brightness",
            "Spiral saturation", "Spiral brightness", "Cycle all", "Cycle left/right", "Cycle up/down",
            "Rainbow chevron", "Cycle out/in", "Cycle out/in dual", "Cycle pinwheel", "Cycle spiral", "Dual beacon",
            "Rainbow beacon", "Rainbow pinwheels", "Raindrops", "Jellybean raindrops", "Hue breathing",
            "Hue pendulum", "Hue wave", "Typing heatmap", "Digital rain", "Reactive simple", "Reactive",
            "Reactive wide", "Reactive multi wide", "Reactive cross", "Reactive multi cross", "Reactive nexus",
            "Reactive multi nexus", "Splash", "Multi splash", "Solid splash", "Solid multi splash", "Pixel rain",
            "Pixel fractal")


def _listed(names) -> list:
    return [[name, i] for i, name in enumerate(names)]


def _standard(kind: str, modern: bool) -> list[list]:
    """The menus most keyboards share. Older firmware numbers its values without a channel."""
    def item(key, text, form, new, old, options, condition="", heading="Light"):
        return [key, text, form, new if modern else old, options, condition, heading]
    out = []
    if kind in ("qmk_backlight", "qmk_backlight_rgblight"):
        out += [item("bl_b", "Brightness", "range", [1, 1], [0x09], [0, 255], heading="Key light"),
                item("bl_e", "Breathing", "toggle", [1, 2], [0x0A], [0, 1], heading="Key light")]
    if kind in ("qmk_rgblight", "qmk_backlight_rgblight"):
        out += [item("rgb_e", "Effect", "dropdown", [2, 2], [0x81], _listed(RGB), heading="Underglow"),
                item("rgb_b", "Brightness", "range", [2, 1], [0x80], [0, 255], "{rgb_e} != 0", "Underglow"),
                item("rgb_s", "Speed", "range", [2, 3], [0x82], [0, 3 if not modern else 255], "{rgb_e} > 1", "Underglow"),
                item("rgb_c", "Colour", "color", [2, 4], [0x83], [], "{rgb_e} != 0", "Underglow")]
    if kind == "qmk_rgb_matrix" and modern:
        out += [item("mx_e", "Effect", "dropdown", [3, 2], [], _listed(MATRIX)),
                item("mx_b", "Brightness", "range", [3, 1], [], [0, 255], "{mx_e} != 0"),
                item("mx_s", "Speed", "range", [3, 3], [], [0, 255], "{mx_e} > 1"),
                item("mx_c", "Colour", "color", [3, 4], [], [], "{mx_e} != 0")]
    if kind == "qmk_audio" and modern:
        out += [item("au", "Sound", "toggle", [4, 1], [], [0, 1], heading="Sound"),
                item("cl", "Key click", "toggle", [4, 2], [], [0, 1], heading="Sound")]
    return out


_TESTS = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
          ast.Gt: operator.gt, ast.GtE: operator.ge}


def holds(condition: str, values: dict) -> bool:
    """Evaluate a VIA showIf text such as "{effect} != 0 && {effect} < 9"."""
    if not condition:
        return True
    text = re.sub(r"\{(\w+)[^}]*\}", lambda m: str(int(v)) if isinstance(v := values.get(m[1], 0), (int, bool)) else "1", condition)
    text = text.replace("&&", " and ").replace("||", " or ")
    text = re.sub(r"!(?!=)", " not ", text)

    def run(node):
        if isinstance(node, ast.Expression):
            return run(node.body)
        if isinstance(node, ast.BoolOp):
            found = [run(v) for v in node.values]
            return all(found) if isinstance(node.op, ast.And) else any(found)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not run(node.operand)
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _TESTS:
            return _TESTS[type(node.ops[0])](run(node.left), run(node.comparators[0]))
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        raise ValueError(condition)
    try:
        return bool(run(ast.parse(text.strip(), mode="eval")))
    except (ValueError, SyntaxError, TypeError):
        return True


@lru_cache(maxsize=1)
def _table() -> dict:
    return json.loads(lzma.decompress((Path(__file__).parent / "via.json.xz").read_bytes()))


def count() -> int:
    return len(_table()["boards"])


def find() -> dict[str, Node]:
    """Address -> raw HID node of every connected VIA or Vial keyboard."""
    return {n.address: n for n in nodes() if n.has(PAGE, USAGE)}


# USB numbers that are not listed -> the listed ones of the model the user says it is.
CHOSEN: dict[str, str] = {}


def _rows(node: Node) -> list | None:
    ident, boards = f"{node.vendor:04x}:{node.product:04x}", _table()["boards"]
    return boards.get(ident) or boards.get(CHOSEN.get(ident))


@lru_cache(maxsize=1)
def models() -> list[tuple[str, str, str]]:
    """(name, size, USB numbers) of every listed keyboard."""
    sizes = [size_of([Key(b"\0\0\0\0", x * UNIT, y * UNIT, w * UNIT - GAP, h * UNIT - GAP) for _r, _c, x, y, w, h in keys])
             for keys in _table()["layouts"]]
    return [(rows[0][1].strip(), sizes[rows[0][4]], ident) for ident, rows in _table()["boards"].items()]


def listed(node: Node) -> str:
    """The product name when this app can draw the keyboard, or nothing."""
    rows = _rows(node)
    return rows[0][1] if rows else node.name if "vial:f64c2b3c" in node.serial else ""


class Via(Driver):
    combos = True
    def __init__(self, node: Node, device=None):
        super().__init__()
        self.node = node
        self.device = device or open_device(node.path)
        self.name = listed(node) or node.name
        self._items: dict[str, list] = {}
        self._macros: list[bytes] = []
        self._vial_light: list[int] | None = None

    def close(self) -> None:
        self.device.close()

    # ----- messages -----
    def ask(self, *head: int, data: bytes = b"", echo: bool = True) -> bytes:
        message = (bytes(head) + data).ljust(SIZE, b"\0")
        for _ in range(3):
            while self.device.read(0):
                pass
            self.device.write(b"\0" + message)
            for _ in range(8):          # the keyboard may talk about other things in between
                reply = self.device.read(0.5)
                if not reply:
                    break
                if not echo or reply[0] == head[0]:
                    return bytes(reply).ljust(SIZE, b"\0")
                if reply[0] == 0xFF:    # QMK's answer to a command it does not know
                    raise DeviceError(f"{self.name} does not support this setting.")
        raise DeviceError(f"{self.name} did not answer.")

    def _buffer(self, command: int, size: int) -> bytes:
        out = b""
        while len(out) < size:
            part = min(CHUNK, size - len(out))
            out += self.ask(command, len(out) >> 8, len(out) & 0xFF, part)[4 : 4 + part]
        return out

    # ----- loading -----
    def load(self) -> None:
        reply = self.ask(VERSION)
        self.protocol = reply[1] << 8 | reply[2]
        vial = "vial:f64c2b3c" in self.node.serial
        names = self._vial_definition() if vial else self._definition()
        count = self.ask(LAYERS)[1] if self.protocol >= 8 else 4
        stride = self.rows * self.cols
        if self.protocol >= 8:
            blob = self._buffer(GET_KEYS, count * stride * 2)
            table = [blob[i] << 8 | blob[i + 1] for i in range(0, len(blob), 2)]
        else:
            table = [self._key(layer, slot) for layer in range(count) for slot in range(stride)]
        slots = [r * self.cols + c for r, c, *_ in self._keys]
        first = remember(f"via-{self.node.vendor:04x}-{self.node.product:04x}-{count}-{stride}",
                         {"keys": "".join(f"{code:04x}" for code in table)})["keys"]
        own = [int(first[i : i + 4], 16) for i in range(0, len(first), 4)]
        self.layers = [Keymap("Base layer" if n == 0 else f"Layer {n}",
                              {s: self.codes.entry(table[n * stride + s]) for s in slots},
                              {s: self.codes.entry(own[n * stride + s]) for s in slots}) for n in range(count)]
        self.places = [Place(s, self.key_short(self.layers[0].own[s]), x * UNIT, y * UNIT, w * UNIT - GAP, h * UNIT - GAP)
                       for s, (_r, _c, x, y, w, h) in zip(slots, self._keys)]
        self._custom = names
        self._load_macros()
        self.actions = self._groups(count)
        self._load_controls()

    def _definition(self) -> list[str]:
        rows = _rows(self.node)
        if not rows:
            raise DeviceError(f"{self.node.name or 'This keyboard'} speaks VIA, but its layout is not in the list yet.")
        wanted = 3 if self.protocol >= 11 else 2
        _version, self.name, self.rows, self.cols, layout, menus, names = min(rows, key=lambda r: abs(r[0] - wanted))
        self._keys = _table()["layouts"][layout]
        self.codes = Codes(self.protocol >= 11, 0x7702 if self.protocol == 11 else 0x7700 if self.protocol > 11 else 0x5F12)
        for item in _table()["menus"][menus]:
            for one in _standard(item, self.protocol >= 11) if isinstance(item, str) else [item]:
                if len(one[3]) >= (2 if self.protocol >= 11 else 1):
                    self._items[f"{one[0]}/{'.'.join(map(str, one[3]))}"] = one
        return names

    def _vial_definition(self) -> list[str]:
        ident = self.ask(VIAL, 0, echo=False)
        version = int.from_bytes(ident[:4], "little")
        size = int.from_bytes(self.ask(VIAL, 1, echo=False)[:4], "little")
        if not 0 < size < 1 << 20:
            raise DeviceError(f"{self.name} sent a layout this app does not understand.")
        packed = b"".join(self.ask(VIAL, 2, data=block.to_bytes(4, "little"), echo=False)
                          for block in range(-(-size // SIZE)))[:size]
        try:
            d = json.loads(lzma.LZMADecompressor(memlimit=1 << 27).decompress(packed, 1 << 22))
            self.rows, self.cols = int(d["matrix"]["rows"]), int(d["matrix"]["cols"])
            self._keys = kle.keys(d["layouts"]["keymap"])
            lighting, names = str(d.get("lighting", "none")), [str(k.get("name", "")) for k in d.get("customKeycodes", [])]
            if not self._keys or not 0 < self.rows * self.cols <= 1024:
                raise ValueError("no keys")
        except (lzma.LZMAError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            raise DeviceError(f"{self.name} sent a layout this app does not understand.") from exc
        self.name = str(d.get("name") or self.name)
        self.codes = Codes(version >= 6, 0x7700 if version >= 6 else 0x5F12)
        if lighting == "vialrgb":
            self._vial_light = list(self.ask(GET_LIGHT, 0x41)[2:8])
        for one in _standard(lighting, False):
            self._items[one[0]] = one
        return names

    # ----- keys -----
    def _key(self, layer: int, slot: int) -> int:
        reply = self.ask(GET_KEY, layer, slot // self.cols, slot % self.cols)
        return reply[4] << 8 | reply[5]

    def set_keys(self, layer: int, changes: dict[int, bytes]) -> None:
        for slot, entry in changes.items():
            code = self.codes.code(entry)
            self.ask(SET_KEY, layer, slot // self.cols, slot % self.cols, code >> 8, code & 0xFF)
            if self._key(layer, slot) != code:
                raise DeviceError(f"{self.name} did not keep the new key. If it is locked, unlock it first.")
            self.layers[layer].keys[slot] = bytes(entry)

    def _groups(self, layers: int) -> dict[str, list[tuple[str, bytes]]]:
        out = {}
        for group in ("Letters & numbers", "Symbols", "Editing", "Modifiers", "F-keys", "Numpad", "Media", "Mouse",
                      "Shortcuts"):
            out[group] = [(n, e) for n, e in actions.GROUPS[group]
                          if e[0] == 0 or e in self.codes.codes]
        c = self.codes
        out["Layers"] = [("Same as the layer below", raw(TRANSPARENT))] + [
            (f"{text} layer {n}", raw(base + n)) for text, base in
            (("Hold for", c.hold), ("Turn on / off", c.toggle), ("Go to", c.go), ("Next key on", c.once))
            for n in range(min(layers, 16)) if n or base == c.go]
        taps = (41, 43, 44, 40, 42, 57)
        out["Tap / hold"] = [(self.key_name(raw(code)), raw(code)) for code in
                             [c.mod_tap | 1 << m + 8 | key for key in taps for m in range(4)]
                             + [0x4000 | n << 8 | key for n in range(1, min(layers, 4)) for key in taps]]
        if self._macros:
            out["Macros"] = [(f"Macro {i + 1}", raw(c.macro + i)) for i in range(min(16, len(self._macros)))]
        if self._items or self._vial_light:
            names = ("Light on / off", "Next effect", "Previous effect", "Hue up", "Hue down", "Saturation up",
                     "Saturation down", "Light brighter", "Light dimmer", "Effect faster", "Effect slower")
            out["Lighting"] = [(n, raw(c.light + i)) for i, n in enumerate(names)] + [
                ("Key light on / off", raw(c.backlight))]
        if self._custom:
            out["This keyboard"] = [(n, raw(c.custom + i)) for i, n in enumerate(self._custom) if n]
        out["Other"] = [("Disabled", bytes(4))]
        self._names = {e: n for group in ("Lighting", "This keyboard", "Macros") for n, e in out.get(group, [])}
        return out

    def key_name(self, entry: bytes) -> str:
        entry = bytes(entry)
        if entry[0] != 0xF1:
            return actions.name(entry)
        if entry in getattr(self, "_names", {}):
            return self._names[entry]
        code, c = entry[1] << 8 | entry[2], self.codes
        if code == TRANSPARENT:
            return "Same as the layer below"
        if c.mod_tap <= code < c.mod_tap + 0x2000 and code & 0xFF:
            side = 4 if code & 0x1000 else 0
            held = " + ".join(actions.USAGES[224 + side + i] for i in range(4) if code >> 8 + i & 1)
            return f"{actions.USAGES.get(code & 0xFF, '?')}, hold for {held}"
        if 0x4000 <= code < 0x5000 and code & 0xFF:
            return f"{actions.USAGES.get(code & 0xFF, '?')}, hold for layer {code >> 8 & 15}"
        for text, base in (("Hold for", c.hold), ("Turn on / off", c.toggle), ("Go to", c.go), ("Next key on", c.once)):
            if base <= code < base + 16:
                return f"{text} layer {code - base}"
        return f"QMK key {code:04X}"

    def key_short(self, entry: bytes) -> str:
        entry = bytes(entry)
        if entry[0] != 0xF1:
            return "" if not any(entry) else actions.short(entry)
        code, c = entry[1] << 8 | entry[2], self.codes
        if code == TRANSPARENT:
            return "▽"
        for text, base in (("Fn", c.hold), ("Tg", c.toggle), ("To", c.go), ("1×", c.once), ("M", c.macro - 1)):
            if base <= code < base + 17:
                return f"{text}{code - base}"
        if c.mod_tap <= code < c.mod_tap + 0x2000 or 0x4000 <= code < 0x5000:
            return actions.USAGES.get(code & 0xFF, "?")
        return self.key_name(entry)

    # ----- text macros -----
    def _load_macros(self) -> None:
        self._macros, self._macro_size = [], 0
        try:
            number = self.ask(MACRO_COUNT)[1]
            reply = self.ask(MACRO_SIZE)
            self._macro_size = reply[1] << 8 | reply[2]
            if number and self._macro_size:
                parts = self._buffer(GET_MACROS, self._macro_size).split(b"\0")
                self._macros = (parts + [b""] * number)[:number]
        except DeviceError:
            pass                       # an older firmware without macros

    def _set_macro(self, index: int, text: str) -> None:
        if not text.isascii() or any(ord(ch) < 32 for ch in text):
            raise ValueError("A macro can type English letters, numbers and signs only.")
        macros = list(self._macros)
        macros[index] = text.encode()
        blob = b"\0".join(macros) + b"\0"
        if len(blob) > self._macro_size:
            raise ValueError("The macros do not fit in this keyboard.")
        blob = blob.ljust(min(self._macro_size, len(blob) + CHUNK), b"\0")
        for at in range(0, len(blob), CHUNK):
            part = blob[at : at + CHUNK]
            self.ask(SET_MACROS, at >> 8, at & 0xFF, len(part), data=part)
        if self._buffer(GET_MACROS, len(blob)) != blob:
            raise DeviceError(f"{self.name} did not keep the macro. If it is locked, unlock it first.")
        self._macros = macros

    # ----- lighting and other controls -----
    def _load_controls(self) -> None:
        self.controls, self.values = [], {}
        if self._vial_light:
            self._vial_controls()
        for key, (_id, text, form, command, options, _condition, heading) in list(self._items.items())[:LIMIT]:
            try:
                self.values[key] = self._read(form, command, options)
            except DeviceError:
                del self._items[key]   # listed in the definition but not in this firmware
                continue
            light = bool(re.search(r"light|glow|rgb|led|colou?r|effect|bright", f"{heading} {text}", re.I))
            kind = {"dropdown": "choice", "color": "colour"}.get(form, form)
            self.controls.append(Control(
                key, text.strip() or "Value", kind, heading or ("Light" if light else SETTINGS),
                LIGHTING if light else SETTINGS, *((options[0], options[1]) if form == "range" and len(options) > 1 else (0, 255)),
                options=tuple((re.sub(r"^\d+\.\s*", "", str(n)).replace("_", " ").capitalize(), v) for n, v in options)
                if form == "dropdown" else ()))
        for i, blob in enumerate(self._macros[:16]):
            plain = blob.isascii() and all(b >= 32 for b in blob)
            self.values[f"macro{i}"] = blob.decode() if plain else ""
            self.controls.append(Control(f"macro{i}", f"Macro {i + 1}", "text", "Macros", "Macros",
                                         hint="" if plain else "Holds special keys; typing here replaces them"))

    def _read(self, form: str, command: list[int], options: list):
        got = self.ask(GET_LIGHT, *command)[1 + len(command):]
        if form == "color":
            r, g, b = colorsys.hsv_to_rgb(got[0] / 255, got[1] / 255, 1)
            return round(r * 255), round(g * 255), round(b * 255)
        if form == "range" and len(options) > 1 and options[1] > 255:
            return got[0] << 8 | got[1]
        if form == "toggle":
            return got[0] == (options[1] if len(options) > 1 else 1)
        return got[0]

    def visible(self, control: Control) -> bool:
        item = self._items.get(control.key)
        if not item:
            return True
        return holds(item[5], {key.split("/")[0]: value for key, value in self.values.items()})

    def set_value(self, key: str, value) -> None:
        if key.startswith("macro"):
            self._set_macro(int(key[5:]), value)
        elif key.startswith("vial_"):
            self._set_vial(key, value)
        else:
            _id, _text, form, command, options, *_ = self._items[key]
            if form == "color":
                h, s, _v = colorsys.rgb_to_hsv(*(c / 255 for c in value))
                data = bytes([round(h * 255), round(s * 255)])
            elif form == "toggle":
                data = bytes([(options or [0, 1])[-1] if value else (options or [0, 1])[0]])
            elif form == "range" and len(options) > 1 and options[1] > 255:
                data = int(value).to_bytes(2, "big")
            else:
                data = bytes([value])
            self.ask(SET_LIGHT, *command, data=data)
            self.ask(SAVE_LIGHT, *command[:1] if self.protocol >= 11 else ())
        self.values[key] = value

    def _vial_controls(self) -> None:
        top = self.ask(GET_LIGHT, 0x40)[4]
        found, last = [0], 0
        while True:
            reply = self.ask(GET_LIGHT, 0x42, data=last.to_bytes(2, "little"))[2:]
            here = [reply[i] | reply[i + 1] << 8 for i in range(0, len(reply) - 1, 2)]
            fresh = [e for e in here if last < e < 0xFFFF]
            found += fresh
            if not fresh or 0xFFFF in here:
                break
            last = max(fresh)
        mode, speed, h, s, v = int.from_bytes(self._vial_light[:2], "little"), *self._vial_light[2:6]
        r, g, b = colorsys.hsv_to_rgb(h / 255, s / 255, 1)
        self.values |= {"vial_mode": mode, "vial_speed": speed, "vial_level": v,
                        "vial_colour": (round(r * 255), round(g * 255), round(b * 255))}
        self.controls += [
            Control("vial_mode", "Effect", "choice", "Light", LIGHTING, options=tuple(
                (VIAL_RGB[i] if i < len(VIAL_RGB) else f"Effect {i}", i) for i in dict.fromkeys(found) if i != 1)),
            Control("vial_level", "Brightness", "range", "Light", LIGHTING, 0, top or 255),
            Control("vial_speed", "Speed", "range", "Light", LIGHTING, 0, 255),
            Control("vial_colour", "Colour", "colour", "Light", LIGHTING)]

    def _set_vial(self, key: str, value) -> None:
        now = {**self.values, key: value}
        h, s, _v = colorsys.rgb_to_hsv(*(c / 255 for c in now["vial_colour"]))
        self.ask(SET_LIGHT, 0x41, data=now["vial_mode"].to_bytes(2, "little") + bytes(
            [now["vial_speed"], round(h * 255), round(s * 255), now["vial_level"]]))
        self.ask(SAVE_LIGHT)
