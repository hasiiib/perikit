"""AJAZZ AK820 Pro (SONiX, cable and 2.4 GHz receiver) and AK820 (EVision, cable).

The packet formats come from the ak820-rs project (MIT). The AK820 Pro cannot be
read back, so the app keeps a copy of what it sent and checks the byte sum the
keyboard returns after each upload.
"""
from __future__ import annotations

import time
from datetime import datetime

from . import actions
from .driver import LIGHTING, Control, Driver, Keymap
from .layout import GAP, UNIT, Place
from .storage import device_file, read_json, write_json
from .transport import DeviceError, Node, nodes, open_device

CABLE, RECEIVER, EVISION = (0x0C45, (0x8009, 0x800A)), (0x0C45, (0xFDFD,)), (0x320F, (0x505B,))
PAUSE = 0.035
TABLE, MAX_MACROS, MACRO_AREA = 576, 8, 3584
CUSTOM = -1                                    # per-key colours, on both models

_ROWS = (
    (0.0, "41 0 58 1.25 59 2.25 60 3.25 61 4.25 62 5.5 63 6.5 64 7.5 65 8.5 66 9.75 67 10.75 68 11.75 69 12.75 76 15"),
    (1.25, "53 0 30 1 31 2 32 3 33 4 34 5 35 6 36 7 37 8 38 9 39 10 45 11 46 12 42 13:2 74 15"),
    (2.25, "43 0:1.5 20 1.5 26 2.5 8 3.5 21 4.5 23 5.5 28 6.5 24 7.5 12 8.5 18 9.5 19 10.5 47 11.5 48 12.5 49 13.5:1.5 75 15"),
    (3.25, "57 0:1.75 4 1.75 22 2.75 7 3.75 9 4.75 10 5.75 11 6.75 13 7.75 14 8.75 15 9.75 51 10.75 52 11.75 40 12.75:2.25 78 15"),
    (4.25, "225 0:2.25 29 2.25 27 3.25 6 4.25 25 5.25 5 6.25 17 7.25 16 8.25 54 9.25 55 10.25 56 11.25 229 12.25:1.75 82 14 77 15"),
    (5.25, "224 0:1.25 227 1.25:1.25 226 2.5:1.25 44 3.75:6.25 230 10 0 11 228 12 80 13 81 14 79 15"),
)
# HID usage -> position number; 0 is the Fn key.
SLOTS = {41: 1, **{58 + i: 2 + i for i in range(12)}, 76: 119, 53: 19, **{30 + i: 20 + i for i in range(10)},
         45: 30, 46: 31, 42: 103, 74: 117, 43: 37, 20: 38, 26: 39, 8: 40, 21: 41, 23: 42, 28: 43, 24: 44, 12: 45,
         18: 46, 19: 47, 47: 48, 48: 49, 49: 67, 75: 118, 57: 55, 4: 56, 22: 57, 7: 58, 9: 59, 10: 60, 11: 61,
         13: 62, 14: 63, 15: 64, 51: 65, 52: 66, 40: 85, 78: 121, 225: 73, 29: 74, 27: 75, 6: 76, 25: 77, 5: 78,
         17: 79, 16: 80, 54: 81, 55: 82, 56: 83, 229: 84, 82: 101, 224: 91, 227: 92, 226: 93, 44: 94, 230: 95,
         0: 96, 228: 98, 80: 99, 81: 100, 79: 102, 77: 120}
FN, END = 96, 120
FN_LOCKED = {1, 103, 117, 67, 92, 119}
# Position -> matrix number on the AK820.
MATRIX = {1: 0, **{2 + i: 8 + 8 * i for i in range(12)}, 119: 114, **{19 + i: 1 + 8 * i for i in range(13)}, 103: 105,
          117: 121, **{37 + i: 2 + 8 * i for i in range(13)}, 67: 106, 118: 122, **{55 + i: 3 + 8 * i for i in range(12)},
          85: 107, 121: 115, 73: 4, **{74 + i: 20 + 8 * i for i in range(10)}, 84: 108, 101: 116, 120: 123,
          91: 5, 92: 13, 93: 21, 94: 45, 95: 77, 96: 85, 98: 93, 99: 109, 100: 117, 102: 125}

# name, code on the AK820 Pro, code on the AK820, has a direction
EFFECTS = (("Off", 0, 24, 0), ("Static", 1, 6, 0), ("Breathing", 7, 5, 0), ("Spectrum", 8, 4, 0),
           ("Colourful", 6, 2, 0), ("Rolling", 0x0B, 1, 1), ("Rotating", 0x0C, 3, 1), ("Scrolling", 0x0A, 12, 1),
           ("Flowing", 0x10, 13, 1), ("Tilt", 0x12, 0, 1), ("Shuttle", 0x13, 16, 0), ("Ripples", 0x0F, 8, 0),
           ("Outward", 9, 17, 0), ("Pulsating", 0x11, 18, 0), ("Glittering", 4, 10, 0), ("Falling", 5, 15, 0),
           ("Press to light", 2, 7, 0), ("Press to dim", 3, 14, 0), ("Explode", 0x0D, 11, 0), ("Launch", 0x0E, 9, 0),
           ("Per key", 0x80, 20, 0))


NAMES = {"cable": "AJAZZ AK820 Pro", "receiver": "AJAZZ AK820 Pro", "ak820": "AJAZZ AK820"}


def find() -> dict[str, tuple[Node, str]]:
    """Address -> (node, kind)."""
    out = {}
    for n in nodes():
        for (vendor, products), page, kind in ((CABLE, 0xFF13, "cable"), (RECEIVER, 0xFF60, "receiver"),
                                               (EVISION, 0xFF1C, "ak820")):
            if n.vendor == vendor and n.product in products and any(c.page == page for c in n.collections):
                if kind != "receiver" or n.interface in (3, -1):
                    out[n.address] = (n, kind)
    return out


def encode(entry: bytes) -> bytes:
    """An app entry as this keyboard's four bytes."""
    entry = bytes(entry)
    if entry[0] == 0 and any(entry):
        used = [u for u in entry[1:] if u]
        held = sum(1 << u - 224 for u in used if u >= 224)
        plain = [u for u in used if u < 224]
        if len(plain) <= 1:
            return bytes([2, held, plain[0] if plain else 0, 0])
        if len(used) <= 3:
            return bytes([7, *used]).ljust(4, b"\0")
    if entry[0] == 3:
        return bytes([3, entry[2], entry[3], 0])
    if entry[0] == 1 and 0xF0 <= entry[2] <= 0xF4:
        return bytes([1, 1, 1 << entry[2] - 0xF0, 0])
    if entry[0] == 1 and entry[2] == 0xF5:
        return bytes([1, 3, entry[3], 0])
    if entry[0] == 9:
        return bytes([6, entry[2], (0, 2, 3)[entry[1]], 1])
    raise ValueError("This keyboard cannot do that action.")


def table(entries: dict[int, bytes]) -> bytes:
    out = bytearray(TABLE)
    for slot, data in entries.items():
        out[slot * 4 : slot * 4 + 4] = data
    out[-2:] = b"\xaa\x55"
    return bytes(out)


_SHIFTED = dict(zip('!@#$%^&*()_+{}|:"~<>?', "1234567890-=[]\\;'`,./"))
_USAGE = {name.lower(): usage for usage, name in reversed(actions.USAGES.items()) if len(name) == 1} | {" ": 44}


def typed(text: str) -> list[bytes]:
    """Macro events that type an English text."""
    out = []
    for char in text:
        shift = char.isupper() or char in _SHIFTED
        usage = _USAGE.get(_SHIFTED.get(char, char.lower()))
        if usage is None:
            raise ValueError("A macro can type English letters, numbers and signs only.")
        steps = [(usage, 0xB0), (usage, 0x30)]
        for key, action in [(0xE1, 0xB0), *steps, (0xE1, 0x30)] if shift else steps:
            out += [bytes([0, 0, key, action]), bytes([15, 0, 0, 0x50])]
    return out


def macro_block(macros: list[list[bytes]], unit: int) -> tuple[bytes, int]:
    """(the storage block, its length without padding)."""
    out, at = bytearray(MACRO_AREA), 400
    for i, events in enumerate(macros):
        body = len(events).to_bytes(2, "little") + bytes(6) + b"".join(events)
        if at + len(body) > MACRO_AREA - 2:
            raise ValueError("The macros do not fit in this keyboard.")
        out[i * 4 : i * 4 + 2] = at.to_bytes(2, "little")
        out[at : at + len(body)] = body
        at += len(body)
    size = (at // unit + (2 if at % unit else 1)) * unit
    if size > MACRO_AREA:
        raise ValueError("The macros do not fit in this keyboard.")
    out = out[:size]
    out[-2:] = b"\xaa\x55"
    return bytes(out), at


class _Base(Driver):
    combos = True
    TOP = 5                                    # highest brightness and speed

    def __init__(self, node: Node, kind: str, device=None, sleep=time.sleep):
        super().__init__()
        self.node, self.form, self._sleep = node, kind, sleep
        self.device = device or open_device(node.path)

    def close(self) -> None:
        self.device.close()

    def _drawing(self, plain: bool) -> None:
        self.usages, self.places = {}, []
        for y, text in _ROWS:
            words = text.split()
            for usage, where in zip(map(int, words[::2]), words[1::2]):
                x, _, w = where.partition(":")
                if usage == 77 and not plain:      # only the AK820 has End; the Pro has a knob there
                    continue
                x, slot = 13.75 if usage == 76 and plain else float(x), SLOTS[usage]
                self.usages[slot] = usage
                name = actions.USAGES.get(usage, "Fn")
                self.places.append(Place(slot, name[2:] if name[:2] in ("L ", "R ") else name,
                                         x * UNIT, y * UNIT, float(w or 1) * UNIT - GAP))

    def _groups(self, macros: bool) -> dict:
        out = {g: list(actions.GROUPS[g]) for g in ("Letters & numbers", "Symbols", "Editing", "F-keys", "Numpad", "Media",
                                                    "Shortcuts")}
        out["Modifiers"] = [(n, e) for n, e in actions.GROUPS["Modifiers"] if e != actions.FN]
        out["Mouse"] = [(n, e) for n, e in actions.GROUPS["Mouse"] if e[2] <= 0xF5]
        if macros:
            out["Macros"] = [(n, e) for n, e in actions.GROUPS["Macros"] if e[2] < MAX_MACROS]
        return out

    def _light_controls(self) -> None:
        column = 2 if self.form == "ak820" else 1
        options = tuple((e[0], CUSTOM if e[0] == "Per key" else e[column]) for e in EFFECTS
                        if e[0] != ("Tilt" if column == 2 else None) and (self.form != "receiver" or e[0] != "Per key"))
        self.controls = [
            Control("effect", "Effect", "choice", "Light", LIGHTING, options=options),
            Control("brightness", "Brightness", "range", "Light", LIGHTING, 0, self.TOP),
            Control("speed", "Speed", "range", "Light", LIGHTING, 0, self.TOP),
            Control("reverse", "Other direction", "toggle", "Light", LIGHTING),
            Control("rainbow", "Rainbow colours", "toggle", "Light", LIGHTING),
            Control("colour", "Colour", "colour", "Light", LIGHTING)]
        self._turning = {e[column] for e in EFFECTS if e[3]}
        self._off = next(e[column] for e in EFFECTS if e[0] == "Off")

    def visible(self, control: Control) -> bool:
        effect = self.values.get("effect")
        if control.key in ("speed", "rainbow", "colour") and effect in (self._off, CUSTOM):
            return False
        if control.key == "reverse":
            return effect in self._turning
        return not (control.key == "colour" and self.values.get("rainbow"))


class AK820Pro(_Base):
    name = "AJAZZ AK820 Pro"
    note = ("This keyboard cannot report its settings, so the first change replaces what is in it. "
            "Other SONiX keyboards may place a few keys differently.")
    save_together = True
    _START = {"effect": 0x0B, "brightness": 5, "speed": 3, "reverse": False, "rainbow": True, "colour": [255, 255, 255],
              "fn_toggle": False, "lock_win": False, "lock_altf4": False, "lock_alttab": False, "sleep": 2, "response": 2}

    def load(self) -> None:
        self._drawing(False)
        self._path = device_file(f"ak820pro-{self.node.product:04x}")
        saved = read_json(self._path)
        self.values = {k: saved.get(k, v) if type(saved.get(k, v)) is type(v) else v for k, v in self._START.items()}
        self.values["colour"] = tuple(self.values["colour"])
        macros = saved.get("macros", [])
        self.values |= {f"macro{i}": str(macros[i]) if i < len(macros) else "" for i in range(MAX_MACROS)}
        own = {s: actions.key(u) for s, u in self.usages.items() if u}
        blank = {s: bytes(4) for s in own if s not in FN_LOCKED}
        self.layers = [Keymap("Base layer", {**own, **self._stored(saved, "keys", own)}, own),
                       Keymap("Fn layer", {**blank, **self._stored(saved, "fn", blank)}, blank)]
        if self.form == "cable":
            self.colours = {int(s): tuple(c) for s, c in saved.get("colours", {}).items()}
        self.actions = self._groups(True)
        self._light_controls()
        self.controls += [
            Control("sleep", "Sleep after", "choice", "Power",
                    options=(("Never", 0), ("1 minute", 1), ("5 minutes", 2), ("30 minutes", 3))),
            Control("response", "Key response", "range", "Keys", low=1, high=5, hint="1 is the fastest"),
            Control("fn_toggle", "Fn key switches on and off", "toggle", "Keys"),
            Control("lock_win", "Lock the Windows key", "toggle", "Keys"),
            Control("lock_altf4", "Lock Alt + F4", "toggle", "Keys"),
            Control("lock_alttab", "Lock Alt + Tab", "toggle", "Keys"),
            Control("clock", "Set the screen's clock", "action", "Screen"),
            *(Control(f"macro{i}", f"Macro {i + 1}", "text", "Macros", "Macros") for i in range(MAX_MACROS))]
        if self.form == "receiver":
            self.link = "Wireless receiver"
            self._frames(0x05, self._light()[:14] + b"\xaa\x55", check_only=True)
            self.battery = self._charge()

    @staticmethod
    def _stored(saved: dict, name: str, allowed: dict) -> dict[int, bytes]:
        return {int(s): bytes.fromhex(e) for s, e in saved.get(name, {}).items() if int(s) in allowed}

    def _remember(self) -> None:
        data = {k: list(v) if isinstance(v, tuple) else v for k, v in self.values.items() if not k.startswith("macro")}
        data["macros"] = [self.values[f"macro{i}"] for i in range(MAX_MACROS)]
        for name, layer in zip(("keys", "fn"), self.layers):
            data[name] = {str(s): e.hex() for s, e in layer.keys.items() if e != layer.own[s]}
        data["colours"] = {str(s): list(c) for s, c in (self.colours or {}).items()}
        write_json(self._path, data)

    # ----- cable -----
    def _feature(self, report: bytes) -> None:
        self._sleep(PAUSE)
        self.device.send_feature(report.ljust(64, b"\0"))

    def _command(self, report: bytes) -> bytes:
        self._feature(report)
        self._sleep(PAUSE)
        try:
            return self.device.get_feature()
        except DeviceError:          # the answer is only an acknowledgement
            return bytes(64)

    def _control(self, command: int, argument: int = 0, number: int = 0) -> bytes:
        return self._command(bytes([4, command, argument, 0, 0, 0, 0, 0]) + number.to_bytes(2, "little"))

    def _commit(self, data: bytes) -> bool:
        reply = self._control(0x02)
        return reply[4] | reply[5] << 8 == sum(data) & 0xFFFF

    def _upload(self, what: str, steps, data: bytes, save: bool) -> None:
        for _ in range(3):
            for step in steps:
                self._control(*step)
            for at in range(0, len(data), 64):
                self._feature(data[at : at + 64])
            self._sleep(PAUSE)
            if self._commit(data):
                if save:
                    self._control(0xF0)
                return
            self._sleep(0.2)
        raise DeviceError(f"The keyboard did not accept the {what}.")

    # ----- receiver -----
    def _frames(self, order: int, data: bytes, last: int | None = None, check_only: bool = False) -> bytes:
        reply = b""
        parts = [data[i : i + 28] for i in range(0, len(data), 28)]
        if check_only:
            order, parts = 0x20, [b"\0"]        # asking for the battery changes nothing
        for i, part in enumerate(parts):
            size = last if last is not None and i == len(parts) - 1 else len(part)
            frame = bytearray(bytes([order, size, i]) + part.ljust(29, b"\0"))
            frame[31] = sum(frame[:31]) & 0xFF
            for _ in range(3):
                self.device.write(b"\0" + bytes(frame))
                reply = next((r for r in (self.device.read(0.05) for _ in range(6)) if r[:3] == frame[:3]), b"")
                if reply:
                    break
            else:
                raise DeviceError("The keyboard did not answer over the wireless receiver. Press a key on it and try again.")
        return reply

    def _charge(self) -> int | None:
        reply = self._frames(0x20, b"\0")
        return reply[3] if len(reply) > 3 and 1 <= reply[3] <= 100 else None

    def peek(self) -> tuple[int | None, bool]:
        return self._charge() if self.form == "receiver" else None, False

    # ----- what the page calls -----
    def _light(self, values=None) -> bytes:
        v = values or self.values
        code = 0x80 if v["effect"] == CUSTOM else v["effect"]
        out = bytearray(64)
        out[0] = code
        if code:
            out[1:4] = bytes(v["colour"])
            out[8:12] = bytes([v["rainbow"], v["brightness"], v["speed"], v["reverse"] and v["effect"] in self._turning])
        out[14:16] = b"\xaa\x55"
        return bytes(out)

    def _system(self, v) -> bytes:
        out = bytearray(64)
        out[1:9] = bytes([1, v["lock_win"], v["lock_altf4"], v["lock_alttab"], v["fn_toggle"], v["sleep"], 0, v["response"]])
        out[62:] = b"\xaa\x55"
        return bytes(out)

    def _clock(self) -> None:
        now = datetime.now()
        data = bytearray(64)
        data[1:9] = bytes([1, 0x5A, now.year - 2000, now.month, now.day, now.hour, now.minute, now.second])
        data[10], data[62:] = 4, b"\xaa\x55"
        if self.form == "receiver":
            data[10] = now.isoweekday() % 7
            self._frames(0x0C, bytes(data[:14]) + b"\xaa\x55")
            return
        self._control(0x18, 0, 1)
        self._control(0x28, 0, 1)
        self._command(bytes(data))
        self._control(0x02)

    def _send_light(self, values) -> None:
        if self.form == "receiver":
            self._frames(0x05, self._light(values)[:14] + b"\xaa\x55")
            return
        self._control(0x18, 0, 1)
        self._control(0x13, 0, 1)
        self._command(self._light(values))
        self._control(0x02)
        self._control(0xF0)

    def set_value(self, key: str, value) -> None:
        if key == "clock":
            return self._clock()
        now = {**self.values, key: value}
        if key.startswith("macro"):
            self._send_keys([layer.keys for layer in self.layers], now)
        elif key in ("effect", "brightness", "speed", "reverse", "rainbow", "colour"):
            self._send_light(now)
        elif self.form == "receiver":
            self._frames(0x07, self._system(now)[:14] + b"\xaa\x55")
        else:
            self._upload("settings", ((0x18,), (0x17, 1, 1)), self._system(now), False)
        self.values = now
        self._remember()

    def set_keys(self, layer: int, changes: dict[int, bytes]) -> None:
        wanted = [dict(k.keys) for k in self.layers]
        wanted[layer].update({s: bytes(e) for s, e in changes.items()})
        self._send_keys(wanted, self.values)
        for kept, keys in zip(self.layers, wanted):
            kept.keys = keys
        self._remember()

    def _send_keys(self, layers: list[dict[int, bytes]], values: dict) -> None:
        """Macros and both layers always travel together."""
        macros = [typed(values[f"macro{i}"]) for i in range(MAX_MACROS)]
        # Four zero bytes mean "do what the key does from the factory".
        tables = [table({s: encode(e) for s, e in keys.items() if e != kept.own[s]})
                  for keys, kept in zip(layers, self.layers)]
        if self.form == "receiver":
            block, used = macro_block(macros, 28)
            self._frames(0x09, block, used % 28)
            self._frames(0x10, tables[0])
            self._frames(0x12, tables[1])
            return
        block, _ = macro_block(macros, 64)
        self._upload("macros", ((0x19,), (0x15, 0, len(block) // 64)), block, False)
        for command, data in zip((0x11, 0x27), tables):
            self._upload("keys", ((0x18,), (command, 0, 9)), data, True)

    def set_colours(self, colours) -> None:
        self._send_light({**self.values, "effect": CUSTOM})
        self._upload("key colours", ((0x18,), (0x23, 0, 9)),
                     table({s: bytes([s, *c]) for s, c in colours.items()}), True)
        self.values["effect"], self.colours = CUSTOM, dict(colours)
        self._remember()


class AK820(_Base):
    """Keeps everything readable; settings are one 29-byte block."""

    name = "AJAZZ AK820"
    TOP = 4
    _FIELDS = {"swap_wasd": 19, "lock_win": 20, "nkro": 21, "rate": 22, "response": 26, "fn_toggle": 27}

    def _exchange(self, command: int, size: int = 0, offset: int = 0, data: bytes = b"") -> bytes:
        out = bytearray(64)
        out[0], out[3], out[4], out[5:7] = 4, command, size, offset.to_bytes(2, "little")
        out[8 : 8 + len(data)] = data
        out[1:3] = (sum(out[3:]) & 0xFFFF).to_bytes(2, "little")
        self.device.write(bytes(out))
        for _ in range(8):
            reply = self.device.read(1)
            if not reply:
                break
            if len(reply) == 64 and reply[0] == 4 and reply[3] == command:
                if reply[7] >= 0xFE:
                    raise DeviceError("The keyboard refused this change.")
                return reply
        raise DeviceError("The keyboard did not answer.")

    def _read(self, command: int, size: int) -> bytes:
        return b"".join(self._exchange(command, min(56, size - at), at)[8 : 8 + min(56, size - at)]
                        for at in range(0, size, 56))

    def _write(self, blocks: list[tuple[int, bytes]]) -> None:
        self._exchange(0x01)
        for command, data in blocks:
            for at in range(0, len(data), 56):
                part = data[at : at + 56]
                self._exchange(command, len(part), at, part)
        self._sleep(0.01)
        self._exchange(0x02)
        self._sleep(0.05)

    def load(self) -> None:
        self._drawing(True)
        config, factory, now, light = self._read(5, 29), self._read(7, 384), self._read(8, 384), self._read(10, 384)
        self._light_controls()
        self.values = self._parse(config)
        here = {s: MATRIX[s] * 3 for s in self.usages if s != FN}
        own = {s: self._entry(factory[at : at + 3]) for s, at in here.items()}
        self.layers = [Keymap("Keys", {s: self._entry(now[at : at + 3]) for s, at in here.items()}, own)]
        self.colours = {s: tuple(light[m * 3 : m * 3 + 3]) for s, m in MATRIX.items() if any(light[m * 3 : m * 3 + 3])}
        self.actions = self._groups(False)
        self.controls += [
            Control("rate", "Polling rate", "choice", "Keys",
                    options=(("125 Hz", 0), ("250 Hz", 1), ("500 Hz", 2), ("1000 Hz", 3))),
            Control("response", "Key response", "range", "Keys", low=0, high=3, hint="0 is the fastest"),
            Control("nkro", "Any number of keys at once", "toggle", "Keys"),
            Control("lock_win", "Lock the Windows key", "toggle", "Keys"),
            Control("swap_wasd", "Swap WASD and arrow keys", "toggle", "Keys"),
            Control("fn_toggle", "Fn key switches on and off", "toggle", "Keys")]

    def _parse(self, c: bytes) -> dict:
        out = {"effect": CUSTOM if c[1] == 20 else 24 if c[1] == 0 else c[1], "brightness": min(4, c[2]),
               "speed": 4 - min(4, c[3]), "reverse": c[4] == 1, "rainbow": c[5] != 0, "colour": tuple(c[6:9])}
        for key, at in self._FIELDS.items():
            out[key] = c[at] if key in ("rate", "response") else c[at] != 0
        return out

    @staticmethod
    def _entry(raw: bytes) -> bytes:
        if raw[0] == 0x20:
            held = [224 + i for i in range(8) if raw[1] >> i & 1]
            used = held + ([raw[2]] if raw[2] else [])
            if len(used) == 1:
                return actions.key(used[0])
            if len(used) <= 3:
                return bytes([0, *used]).ljust(4, b"\0")
        if raw[0] == 0x30:
            return bytes([3, 0, raw[1], raw[2]])
        if raw[0] == 0x40 and raw[1] in (1, 2, 4, 8, 16):
            return bytes([1, 0, 0xF0 + raw[1].bit_length() - 1, 0])
        if raw[0] == 0x40:
            return bytes([1, 0, 0xF5, raw[2]])
        return bytes([0xF1, *raw])

    @staticmethod
    def _raw(entry: bytes) -> bytes:
        if entry[0] == 0xF1:
            return bytes(entry[1:])
        data = encode(entry)
        if data[0] == 2:
            return bytes([0x20, data[1], data[2]])
        if data[0] == 3:
            return bytes([0x30, data[1], data[2]])
        if data[0] == 1:
            return bytes([0x40, data[2] if data[1] == 1 else 0, data[2] if data[1] == 3 else 0])
        raise ValueError("This keyboard cannot do that action.")

    def set_value(self, key: str, value) -> None:
        now = {**self.values, key: value}
        c = bytearray(self._read(5, 29))         # keep the bytes this app does not know
        c[1:9] = bytes([20 if now["effect"] == CUSTOM else now["effect"], now["brightness"], 4 - now["speed"],
                        now["reverse"], now["rainbow"], *now["colour"]])
        for name, at in self._FIELDS.items():
            c[at] = int(now[name])
        self._write([(6, bytes(c))])
        if self._read(5, 29) != bytes(c):
            raise DeviceError("The keyboard did not keep the new setting.")
        self.values = now

    def set_keys(self, layer: int, changes: dict[int, bytes]) -> None:
        keys = bytearray(self._read(8, 384))
        for slot, entry in changes.items():
            keys[MATRIX[slot] * 3 : MATRIX[slot] * 3 + 3] = self._raw(entry)
        self._write([(9, bytes(keys))])
        if self._read(8, 384) != bytes(keys):
            raise DeviceError("The keyboard did not keep the new key.")
        self.layers[0].keys.update({s: bytes(e) for s, e in changes.items()})

    def set_colours(self, colours) -> None:
        data = bytearray(384)
        for slot, rgb in colours.items():
            data[MATRIX[slot] * 3 : MATRIX[slot] * 3 + 3] = bytes(rgb)
        self._write([(0x0B, bytes(data))])
        self.set_value("effect", CUSTOM)
        self.colours = dict(colours)


def open_board(node: Node, kind: str) -> Driver:
    return (AK820 if kind == "ak820" else AK820Pro)(node, kind)
