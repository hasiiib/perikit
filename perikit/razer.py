"""Razer mice and keyboards: DPI, polling rate, light and battery.

Written from the packet format the OpenRazer project documented. A device answers
"not supported" to commands it lacks, so only what it answers is offered.
"""
from __future__ import annotations

import time

from . import known
from .driver import LIGHTING, Control, Driver
from .transport import DeviceError, Node, nodes, open_device

VENDOR, SIZE = 0x1532, 90
BUSY, DONE = 1, 2
RATES = (("125 Hz", 8), ("500 Hz", 2), ("1000 Hz", 1))
FAST_RATES = (("125 Hz", 0x40), ("500 Hz", 0x10), ("1000 Hz", 8), ("2000 Hz", 4), ("4000 Hz", 2), ("8000 Hz", 1))
ZONES = ((5, "Light"), (4, "Logo"), (1, "Wheel"), (0, "Light"))
EFFECTS = (("Off", 0), ("Static", 1), ("Breathing", 2), ("Spectrum", 3), ("Wave", 4))


def find() -> dict[str, Node]:
    """Address -> the interface that takes 90-byte feature reports."""
    out: dict[str, Node] = {}
    for n in sorted(nodes(), key=lambda n: n.interface):
        if n.vendor != VENDOR:
            continue
        sized = any(c.feature == SIZE for c in n.collections)
        # hidapi does not give sizes; the settings sit on the mouse collection of interface 0.
        guess = not any(c.feature for c in n.collections) and n.interface in (0, -1) and n.has(1, 2)
        if sized or guess and n.address not in out:
            out.setdefault(n.address, n)
    return out


class Razer(Driver):
    def __init__(self, node: Node, device=None, sleep=time.sleep):
        super().__init__()
        self.node, self._sleep = node, sleep
        self.device = device or open_device(node.path)
        self.name = node.name or "Razer device"
        self.kind = "mouse" if node.has(1, 2) else "keyboard"
        self._fast = False             # takes rates above 1000, with a command of its own
        self._number = 0x1F            # the "transaction id", which differs per generation

    def close(self) -> None:
        self.device.close()

    def _try(self, group: int, command: int, size: int, *data: int) -> bytes | None:
        out = bytearray(SIZE)
        out[1], out[5], out[6], out[7] = self._number, size, group, command
        out[8 : 8 + len(data)] = bytes(data)
        check = 0
        for byte in out[2:88]:
            check ^= byte
        out[88] = check
        self.device.send_feature(bytes(out))
        for _ in range(12):
            self._sleep(0.03)
            reply = self.device.get_feature(SIZE)
            if reply[6:8] == out[6:8] and reply[0] != BUSY:
                return reply[8:88] if reply[0] == DONE else None
        return None

    def _ask(self, *call: int) -> bytes:
        reply = self._try(*call)
        if reply is None:
            raise DeviceError(f"{self.name} did not accept this. Move it or press a key, then try again.")
        return reply

    # ----- loading -----
    def _wake(self) -> None:
        for number in (0x1F, 0x3F, 0xFF):
            self._number = number
            if self._try(0x00, 0x81, 2):       # firmware version
                break
        else:
            raise DeviceError(f"{self.name} did not answer. Move it or press a key, then try again.")

    def peek(self) -> tuple[int | None, bool]:
        self._wake()
        self.refresh_battery()
        return self.battery, self.charging

    def load(self) -> None:
        self._wake()
        self.controls, self.values, self._zones = [], {}, {}
        self.refresh_battery()
        if self.battery is not None:
            idle = self._try(0x07, 0x83, 2)
            if idle and idle[0] << 8 | idle[1]:
                self.values["idle"] = max(1, min(15, (idle[0] << 8 | idle[1]) // 60))
                self.controls.append(Control("idle", "Sleep after", "range", "Power", low=1, high=15, unit=" min"))
        top, self._fast = known.razer(self.node.product) if self.kind == "mouse" else (0, False)
        dpi = self._try(0x04, 0x85, 7, 1) if self.kind == "mouse" else None
        if dpi and dpi[1] << 8 | dpi[2]:
            self.values["dpi"] = dpi[1] << 8 | dpi[2]
            top = max(top, self.values["dpi"])
            self.controls.append(Control("dpi", "Resolution", "range", "DPI", low=100, high=top, step=50, unit=" DPI"))
        rate = self._try(0x00, 0xC0, 1) if self._fast else self._try(0x00, 0x85, 1)
        rate = rate and rate[1:] if self._fast else rate
        rates = FAST_RATES if self._fast else RATES
        if rate and rate[0] in dict(map(reversed, rates)):
            self.values["rate"] = rate[0]
            self.controls.append(Control("rate", "Polling rate", "choice", "DPI" if self.kind == "mouse" else "Keyboard",
                                         options=rates,
                                         hint="Lower rates make the battery last longer"))
        for zone, text in ZONES:
            if zone == 0 and self._zones:
                break
            level = self._try(0x0F, 0x84, 3, 1, zone)
            modern = level is not None
            if not modern:
                level = self._try(0x03, 0x83, 3, 1, zone)
            if level is None:
                continue
            self._zones[zone] = modern
            self.values[f"level{zone}"] = round(level[2] * 100 / 255)
            self.controls.append(Control(f"level{zone}", "Brightness", "range", text, LIGHTING, 0, 100, unit="%"))
            effect = self._try(0x0F, 0x82, 12, 1, zone) if modern else None
            if effect:
                now = effect[2] if effect[2] <= 4 else 0
                self.values[f"effect{zone}"] = now
                self.values[f"colour{zone}"] = tuple(effect[6:9]) if now == 1 and any(effect[6:9]) else (0, 255, 0)
                self.controls += [Control(f"effect{zone}", "Effect", "choice", text, LIGHTING, options=EFFECTS),
                                  Control(f"colour{zone}", "Colour", "colour", text, LIGHTING)]
        if not self.controls:
            self.note = "This model answers, but offers no settings this app can change."

    def refresh_battery(self) -> None:
        raw = self._try(0x07, 0x80, 2)
        if raw and raw[1]:
            self.battery = round(raw[1] * 100 / 255)
            power = self._try(0x07, 0x84, 2)
            self.charging = bool(power and power[1])

    def visible(self, control: Control) -> bool:
        return not control.key.startswith("colour") or self.values.get(f"effect{control.key[6:]}") == 1

    # ----- writing -----
    def set_value(self, key: str, value) -> None:
        kept = value
        if key == "dpi":
            high, low = value >> 8, value & 0xFF
            self._ask(0x04, 0x05, 7, 1, high, low, high, low, 0, 0)
            now = self._ask(0x04, 0x85, 7, 1)
            kept = now[1] << 8 | now[2]
        elif key == "rate":
            if self._fast:
                for store in (0, 1):
                    self._ask(0x00, 0x40, 2, store, value)
                kept = self._ask(0x00, 0xC0, 1)[1]
            else:
                self._ask(0x00, 0x05, 1, value)
                kept = self._ask(0x00, 0x85, 1)[0]
        elif key == "idle":
            seconds = value * 60
            self._ask(0x07, 0x03, 2, seconds >> 8, seconds & 0xFF)
        else:
            zone = int(key[-1])
            if key.startswith("level"):
                level = round(value * 255 / 100)
                self._ask(*((0x0F, 0x04) if self._zones[zone] else (0x03, 0x03)), 3, 1, zone, level)
            else:
                now = {**self.values, key: value}
                self._effect(zone, now[f"effect{zone}"], now[f"colour{zone}"])
        if kept != value:
            raise DeviceError(f"{self.name} did not keep the new setting.")
        self.values[key] = value

    def _effect(self, zone: int, effect: int, colour) -> None:
        if effect == 1:
            self._ask(0x0F, 0x02, 9, 1, zone, 1, 0, 0, 1, *colour)
        elif effect == 4:
            self._ask(0x0F, 0x02, 6, 1, zone, 4, 1, 0x28, 0)
        else:
            self._ask(0x0F, 0x02, 6, 1, zone, effect, 0, 0, 0)
