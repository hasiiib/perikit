"""Logitech mice and keyboards that speak HID++ 2.0, on a cable, Bluetooth or a receiver.

A device lists its own features, so this covers most models since about 2012
without a model table. Many forget settings when they are switched off; the app
keeps them and puts them back when it sees the device again.
"""
from __future__ import annotations

import time

from .driver import Control, Driver
from .storage import device_file, read_json, write_json
from .transport import DeviceError, Node, nodes, open_device

VENDOR, SOFTWARE = 0x046D, 0x0B
NAME, BATTERY, VOLTAGE, POWER = 0x0005, 0x1000, 0x1001, 0x1004
SMART_SHIFT, SMART_SHIFT_2, WHEEL, DPI, DPI_2, RATE, PROFILES = 0x2110, 0x2111, 0x2121, 0x2201, 0x2202, 0x8060, 0x8100
FN_SWAPS = (0x40A0, 0x40A2)
STEPS = (400, 800, 1000, 1200, 1600, 2000, 2400, 3200, 4000, 6400, 8000)
_MILLIVOLT = ((4186, 100), (4067, 90), (3989, 80), (3922, 70), (3859, 60), (3811, 50), (3778, 40), (3751, 30),
              (3717, 20), (3671, 10), (3646, 5), (3579, 2), (3500, 0))


def find() -> dict[str, Node]:
    """Address -> HID++ node. Windows lists short and long messages apart; the long one carries everything."""
    out: dict[str, Node] = {}
    for n in nodes():
        if n.vendor == VENDOR and any(c.page in (0xFF00, 0xFF43) for c in n.collections):
            long = any(c.page == 0xFF00 and c.usage == 2 or c.page == 0xFF43 and c.usage == 0x0202 for c in n.collections)
            if long:
                out[n.address] = n
    return out


class Channel:
    """One HID++ node, shared by every device behind a receiver."""

    def __init__(self, device, sleep=time.sleep):
        self.device, self._sleep = device, sleep

    def call(self, index: int, feature: int, function: int, *data: int, wait: float = 1.0) -> bytes | None:
        """The 16 answer bytes, or None when the device refuses or is away."""
        head = bytes([0x11, index, feature, function << 4 | SOFTWARE])
        while self.device.read(0):
            pass
        self.device.write((head + bytes(data)).ljust(20, b"\0"))
        end = time.monotonic() + wait
        while (left := end - time.monotonic()) > 0:
            reply = self.device.read(left)
            if not reply:
                return None
            if len(reply) < 7 or reply[1] != index:
                continue
            if reply[2] in (0x8F, 0xFF) and reply[3:5] == head[2:4]:
                return None
            if reply[2:4] == head[2:4]:
                return bytes(reply[4:]).ljust(16, b"\0")
        return None

    def present(self, index: int) -> bool:
        reply = self.call(index, 0, 1, 0, 0, 0x5A, wait=0.4)
        return bool(reply and reply[0] >= 2 and reply[2] == 0x5A)

    def indexes(self) -> list[int]:
        """Device numbers that answer: FF is the device itself, 1 to 6 sit behind a receiver."""
        return [0xFF] if self.present(0xFF) else [i for i in range(1, 7) if self.present(i)]

    def close(self) -> None:
        self.device.close()


class Logitech(Driver):
    note = "Settings made here come back each time this app sees the device."

    def __init__(self, node: Node, index: int | None = None, device=None, sleep=time.sleep):
        super().__init__()
        self.node = node
        self.channel = Channel(device or open_device(node.path), sleep)
        self.index = index
        self._features: dict[int, int] = {}

    def close(self) -> None:
        self.channel.close()

    def _feature(self, number: int) -> int:
        if number not in self._features:
            reply = self.channel.call(self.index, 0, 0, number >> 8, number & 0xFF)
            self._features[number] = reply[0] if reply else 0
        return self._features[number]

    def _ask(self, number: int, function: int, *data: int) -> bytes:
        place = self._feature(number)
        reply = self.channel.call(self.index, place, function, *data) if place else None
        if reply is None:
            raise DeviceError(f"{self.name} did not accept this. Move it or press a key, then try again.")
        return reply

    # ----- loading -----
    def _wake(self) -> None:
        if self.index is None or not self.channel.present(self.index):
            found = self.channel.indexes()
            if not found:
                raise DeviceError("The Logitech device is asleep or switched off. Move it or press a key.")
            self.index = found[0]

    def peek(self) -> tuple[int | None, bool]:
        self._wake()
        self._charge()
        return self.battery, self.charging

    def load(self) -> None:
        self._wake()
        self.link = "USB cable or Bluetooth" if self.index == 0xFF else "Wireless receiver"
        if self._feature(NAME):
            size, text = self._ask(NAME, 0)[0], b""
            while len(text) < size:
                text += self._ask(NAME, 1, len(text))
            self.name = "Logitech " + text[:size].decode("latin-1").strip("\0 ").removeprefix("Logitech ")
            self.kind = "keyboard" if self._ask(NAME, 2)[0] in (0, 2) else "mouse"
        self.controls, self.values = [], {}
        self._charge()
        for part in (self._load_dpi, self._load_rate, self._load_wheel, self._load_fn):
            try:
                part()
            except DeviceError:
                pass               # listed but not usable right now
        self._path = device_file("".join(c if c.isalnum() else "-" for c in self.name).lower())
        for key, value in read_json(self._path).items():
            if key in self.values and type(value) is type(self.values[key]) and value != self.values[key]:
                try:
                    self._write(key, value)
                except (DeviceError, ValueError):
                    continue
        if not self.controls:
            self.note = "This model reports its battery but has no settings this app can change."

    def _charge(self) -> None:
        try:
            if self._feature(POWER):
                raw = self._ask(POWER, 1)
                level = raw[0] or {8: 90, 4: 50, 2: 20, 1: 5}.get(raw[1])
                self.battery, self.charging = level, raw[2] in (1, 2)
            elif self._feature(BATTERY):
                raw = self._ask(BATTERY, 0)
                self.battery, self.charging = raw[0] or None, raw[2] in (1, 2, 4)
            elif self._feature(VOLTAGE):
                raw = self._ask(VOLTAGE, 0)
                volts = raw[0] << 8 | raw[1]
                self.battery = next((p for v, p in _MILLIVOLT if volts >= v), 0)
                self.charging = bool(raw[2] & 0x80)
        except DeviceError:
            pass

    def refresh_battery(self) -> None:
        self._charge()

    def _load_dpi(self) -> None:
        feature = DPI if self._feature(DPI) else DPI_2 if self._feature(DPI_2) else 0
        if not feature:
            return
        self._dpi_feature = feature
        found, at, raw = [], 0, b""
        if feature == DPI:
            raw = self._ask(DPI, 1, 0)[1:]
        else:
            for page in range(16):
                raw += self._ask(DPI_2, 2, 0, 0, page)[3:]
                if raw[-2:] == b"\0\0":
                    break
        words = [raw[i] << 8 | raw[i + 1] for i in range(0, len(raw) - 1, 2)]
        while at < len(words) and words[at]:
            if words[at] >> 13 == 7 and found and at + 1 < len(words):
                found += range(found[-1] + (words[at] & 0x1FFF or 1), words[at + 1] + 1, words[at] & 0x1FFF or 1)
                at += 1
            else:
                found.append(words[at])
            at += 1
        if len(found) < 2:
            return
        now = self._dpi()
        self._allowed = found
        step = found[1] - found[0]
        even = all(b - a == step for a, b in zip(found, found[1:]))
        if even and len(found) > 12:
            self.controls.append(Control("dpi", "Resolution", "range", "DPI", low=found[0], high=found[-1], step=step,
                                         unit=" DPI"))
        else:
            chosen = sorted({*found[:: max(1, len(found) // 12)], *(s for s in STEPS if s in found), now})
            self.controls.append(Control("dpi", "Resolution", "choice", "DPI",
                                         options=tuple((f"{d} DPI", d) for d in chosen)))
        self.values["dpi"] = now

    def _dpi(self) -> int:
        raw = self._ask(DPI, 2, 0) if self._dpi_feature == DPI else self._ask(DPI_2, 5, 0)
        return raw[1] << 8 | raw[2] or raw[3] << 8 | raw[4]

    def _load_rate(self) -> None:
        if not self._feature(RATE):
            return
        flags, now = self._ask(RATE, 0)[0], self._ask(RATE, 1)[0]
        self.controls.append(Control("rate", "Polling rate", "choice", "Mouse" if self.kind == "mouse" else "Keyboard",
                                     options=tuple((f"{1000 // (i + 1)} Hz", i + 1) for i in range(8) if flags >> i & 1),
                                     hint="Lower rates make the battery last longer"))
        self.values["rate"] = now

    def _load_wheel(self) -> None:
        if self._feature(WHEEL):
            mode = self._ask(WHEEL, 1)[0]
            self.values |= {"wheel_reverse": bool(mode & 4), "wheel_smooth": bool(mode & 2)}
            self.controls += [Control("wheel_reverse", "Reverse the wheel", "toggle", "Wheel"),
                              Control("wheel_smooth", "Fine scroll steps", "toggle", "Wheel",
                                      hint="Turn off if scrolling is too fast")]
        shift = SMART_SHIFT if self._feature(SMART_SHIFT) else SMART_SHIFT_2 if self._feature(SMART_SHIFT_2) else 0
        if shift:
            self._shift = shift, 0 if shift == SMART_SHIFT else 1
            mode, threshold = self._ask(shift, self._shift[1])[:2]
            self.values |= {"ratchet": mode, "threshold": min(50, max(1, threshold))}
            self.controls += [Control("ratchet", "Wheel", "choice", "Wheel", options=(("Free spin", 1), ("Steps", 2))),
                              Control("threshold", "Free spin when scrolled this fast", "range", "Wheel", low=1, high=50,
                                      hint="50 keeps the steps at any speed")]

    def _load_fn(self) -> None:
        self._fn = next((f for f in FN_SWAPS if self._feature(f)), 0)
        if self._fn:
            self.values["fn_swap"] = bool(self._ask(self._fn, 0)[0] & 1)
            self.controls.append(Control("fn_swap", "F-keys do their special action first", "toggle", "Keyboard"))

    def visible(self, control: Control) -> bool:
        return control.key != "threshold" or self.values.get("ratchet") == 2

    # ----- writing -----
    def _host_mode(self) -> None:
        """Gaming models follow their own memory until the computer takes over."""
        if self._feature(PROFILES) and self._ask(PROFILES, 2)[0] == 1:
            self._ask(PROFILES, 1, 2)

    def _write(self, key: str, value) -> None:
        if key == "dpi":
            if value not in self._allowed:
                value = min(self._allowed, key=lambda d: abs(d - value))
            self._host_mode()
            if self._dpi_feature == DPI:
                self._ask(DPI, 3, 0, value >> 8, value & 0xFF)
            else:
                raw = self._ask(DPI_2, 5, 0)      # x, its default, y, its default, lift-off
                self._ask(DPI_2, 6, 0, value >> 8, value & 0xFF, value >> 8, value & 0xFF, raw[9])
            kept = self._dpi()
        elif key == "rate":
            self._host_mode()
            self._ask(RATE, 2, value)
            kept = self._ask(RATE, 1)[0]
        elif key.startswith("wheel_"):
            bit = 4 if key == "wheel_reverse" else 2
            mode = self._ask(WHEEL, 1)[0] & 7
            self._ask(WHEEL, 2, mode | bit if value else mode & ~bit)
            kept = bool(self._ask(WHEEL, 1)[0] & bit)
        elif key in ("ratchet", "threshold"):
            now = {**self.values, key: value}
            feature, read = self._shift
            self._ask(feature, read + 1, now["ratchet"], now["threshold"])
            kept = self._ask(feature, read)[key == "threshold"]
        elif key == "fn_swap":
            self._ask(self._fn, 1, int(value))
            kept = bool(self._ask(self._fn, 0)[0] & 1)
        else:
            raise ValueError("Unknown setting.")
        if kept != value:
            raise DeviceError(f"{self.name} did not keep the new setting.")
        self.values[key] = value

    def set_value(self, key: str, value) -> None:
        self._write(key, value)
        write_json(self._path, {**read_json(self._path), key: self.values[key]})
