"""List the keyboards, mice and touchpads of this computer, with their batteries."""
from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from . import shell, transport

INPUTS = Path("/sys/class/input")
POWER = Path("/sys/class/power_supply")
UDEV = Path("/run/udev/data")
KINDS = (("ID_INPUT_TOUCHPAD", "touchpad"), ("ID_INPUT_KEYBOARD", "keyboard"), ("ID_INPUT_MOUSE", "mouse"))
_LINKS = {0x03: "USB", 0x05: "Bluetooth", 0x11: "Built in", 0x18: "Built in", 0x1D: "Built in"}


@dataclass(frozen=True)
class Device:
    address: str                   # USB port or other stable place
    kind: str                      # keyboard, mouse or touchpad
    name: str
    link: str
    battery: int | None = None
    charging: bool = False
    bus: int = 0x03                # Linux bus number: 3 USB, 5 Bluetooth, 0x11 PS/2
    vendor: int = 0
    product: int = 0

    @property
    def key(self) -> str:
        """The same on every USB port, so names and choices follow the device."""
        if self.bus != 3 or not self.vendor:
            return self.address
        part = self.address.partition(":")[2]      # one of several devices behind a receiver
        return f"{self.vendor:04x}:{self.product:04x}" + (f":{part}" if part else "")


MICE = frozenset({0xA8A4, 0xA8A5, 0xA8A7, 0xA8A9})           # vendor numbers used for AJAZZ mice only
_RECEIVER = re.compile(r"receiver|dongle|2\.4 ?g|wireless device|transceiver|\bnano\b", re.I)
BOTH = "both"


def main_kind(parts: list[tuple[int, str]], name: str, vendor: int = 0, keyboard: bool = False) -> str:
    """What a USB device is, from its (interface, kind) pairs.

    Gaming mice bring a keyboard for their extra buttons, and keyboards a mouse for
    their mouse keys, so the first interface decides only when nothing else does.
    `keyboard` means that it has the settings interface of a known kind of keyboard.
    """
    kinds = {kind for _, kind in parts}
    if len(kinds) == 1:
        return kinds.pop()
    if "mouse" in kinds:
        text = name.lower()
        if vendor in MICE or "mouse" in text and "keyboard" not in text:
            return "mouse"
        # Receivers call themselves a keyboard first, so that it works before the system starts. Those of
        # mice still have a mouse of its own; a keyboard's mouse keys share the interface of its media keys.
        first = {kind: min(i for i, k in parts if k == kind) for kind in kinds}
        if "keyboard" not in text and not keyboard and _RECEIVER.search(name) and first["mouse"] != first.get("keyboard"):
            return "mouse"
    return min(parts)[1]


def as_told(found: list[Device], kinds: dict[str, str]) -> list[Device]:
    """The devices with the kinds the user chose for them. A receiver can be a keyboard and a mouse at once."""
    out = []
    for device in found:
        kind = kinds.get(device.key)
        if device.link == "Built in" or kind not in ("keyboard", "mouse", BOTH):
            out.append(device)
        elif kind != BOTH:
            out.append(replace(device, kind=kind))
        else:
            out += [replace(device, kind="keyboard"), replace(device, kind="mouse", address=f"{device.address}:mouse")]
    return out


@dataclass(frozen=True)
class Charge:
    """The battery of one wireless device, as the tray and the desktop widget show it."""

    key: str
    address: str
    name: str
    kind: str
    percent: int
    charging: bool = False


@dataclass(frozen=True)
class _Battery:
    place: str                     # sysfs path or Bluetooth address it belongs to
    percent: int
    charging: bool
    system: bool


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def _number(path: Path) -> int:
    try:
        return int(_read(path), 16)
    except ValueError:
        return 0


def _batteries() -> list[_Battery]:
    out = []
    for item in POWER.glob("*"):
        if _read(item / "type") != "Battery" or not (percent := _read(item / "capacity")).isdigit():
            continue
        out.append(_Battery(os.path.realpath(item), min(100, int(percent)),
                            _read(item / "status") == "Charging", _read(item / "scope") != "Device"))
    return out


@lru_cache(maxsize=2)
def _upower(_half_minute: int, _places: frozenset) -> tuple[_Battery, ...]:
    """Bluetooth devices often report their charge only through UPower. Asked again when a device comes or goes."""
    out, text = [], shell.output("upower", "--dump", timeout=2) or ""
    for block in text.split("\n\n"):
        serial = re.search(r"serial:\s+([0-9A-Fa-f:]{17})\s", block)
        percent = re.search(r"percentage:\s+(\d+)%", block)
        if serial and percent and "should be ignored" not in block:
            out.append(_Battery(serial[1].lower(), int(percent[1]), "state:               charging" in block, False))
    return tuple(out)


_known: dict[str, tuple[str, str]] = {}


def _bluetooth(address: str) -> tuple[str, str]:
    """(name, kind) as Bluetooth itself knows the device: mice often bring a keyboard for their extra buttons."""
    if address not in _known:
        text = shell.output("bluetoothctl", "info", address, timeout=2) or ""
        name, icon = re.search(r"^\s*Alias: (.+)$", text, re.M), re.search(r"^\s*Icon: input-(\w+)", text, re.M)
        if not name:
            return "", ""
        _known[address] = name[1].strip(), icon[1] if icon and icon[1] in ("keyboard", "mouse") else ""
    return _known[address]


def _pretty(name: str, kind: str, link: str) -> str:
    if link == "Built in" and kind != "mouse":
        return f"Laptop {kind}"
    if link == "PS/2":
        return f"PS/2 {kind}"
    words = name.split()           # "Logitech Logitech G304" and the like
    return " ".join(w for i, w in enumerate(words) if i == 0 or w.lower() != words[i - 1].lower())


def _usb_name(real: str, address: str, fallback: str) -> str:
    return _read(Path(real.split(f"/{address}/")[0]) / address / "product") or fallback


def scan() -> list[Device]:
    found = _linux() if transport.LINUX else _windows() if sys.platform == "win32" else _mac()
    kinds = ("keyboard", "mouse", "touchpad")
    return sorted(found, key=lambda d: (d.link == "Built in", kinds.index(d.kind), d.address))


def _keyboards() -> set[str]:
    """Addresses that have the settings interface of a keyboard this app knows."""
    from . import ak820
    return {*transport.keyboards(), *ak820.find(), *(n.address for n in transport.nodes() if n.has(0xFF60, 0x61))}


def _hid(built_in=lambda name: False) -> list[Device]:
    """Devices as hidapi lists them: one entry per collection, grouped by device."""
    groups: dict[str, list] = {}
    for node in transport.nodes():
        kind = next((k for page, usage, k in ((13, 5, "touchpad"), (1, 6, "keyboard"), (1, 2, "mouse"))
                     if node.has(page, usage)), None)
        if kind:
            groups.setdefault(node.address, []).append((max(0, node.interface), kind == "mouse", kind, node))
    out, known = [], _keyboards()
    for address, group in groups.items():
        node = min(group, key=lambda g: g[:2])[3]
        kind = main_kind([(g[0], g[2]) for g in group], node.name, node.vendor, address in known) if node.bus != 5 else \
            min(group, key=lambda g: g[:2])[2]
        link = "Built in" if built_in(node.name) else "Bluetooth" if node.bus == 5 else "USB"
        out.append(Device(address, kind, _pretty(node.name or kind.title(), kind, link), link,
                          bus=node.bus, vendor=node.vendor, product=node.product))
    return out


def _windows() -> list[Device]:
    import ctypes

    out, power = _hid(), (ctypes.c_ubyte * 12)()
    if ctypes.windll.kernel32.GetSystemPowerStatus(power) and power[1] != 255 and not power[1] & 128:
        out.append(Device("built-in", "keyboard", "Laptop keyboard", "Built in",     # not a HID device
                          bus=0x11, vendor=1, product=1))
    return out


def _mac() -> list[Device]:
    out, charges = [], {}
    for block in (shell.output("ioreg", "-r", "-l", "-k", "BatteryPercent") or "").split("+-o "):
        name, percent = re.search(r'"Product" = "([^"]+)"', block), re.search(r'"BatteryPercent" = (\d+)', block)
        if name and percent:
            charges[name[1]] = int(percent[1])
    for d in _hid(lambda name: "Internal" in name):
        charge = None if d.link == "Built in" else charges.get(d.name)
        out.append(Device(d.address, d.kind, d.name, d.link, charge, False, d.bus, d.vendor, d.product))
    return out


def _linux() -> list[Device]:
    groups: dict[str, list[tuple]] = {}
    for item in INPUTS.glob("event*"):
        flags = _read(UDEV / f"c{_read(item / 'dev')}")
        kind = next((k for flag, k in KINDS if f"E:{flag}=1" in flags), None)
        if not kind:
            continue
        device = item / "device"
        real, phys = os.path.realpath(device), _read(device / "phys")
        bus = _number(device / "id/bustype")
        if bus not in _LINKS:
            continue               # virtual and platform devices
        usb = re.search(r"/([^/:]+):\d+\.(\d+)/", real) if bus == 0x03 else None
        # A receiver may carry several devices; the kernel numbers them after the colon.
        part = phys.rsplit("/", 1)[-1].partition(":")[2]
        place = f"{usb[1]}{':' + part if part else ''}" if usb else _read(device / "uniq") or phys.split("/input")[0]
        order = int(usb[2]) if usb else 0 if kind == "touchpad" else 1
        name = _read(device / "name")
        if usb and not part:
            name = _usb_name(real, usb[1], name)
        groups.setdefault(place, []).append(
            (order, kind, name, _LINKS[bus], real, bus, _number(device / "id/vendor"), _number(device / "id/product")))

    batteries = _batteries()
    wireless = frozenset(place for place, group in groups.items() if group[0][3] == "Bluetooth")
    if wireless:
        batteries += _upower(int(time.monotonic() / 30), wireless)
    laptop = next((b for b in batteries if b.system), None)
    out, known = [], _keyboards()
    for place, group in groups.items():
        _, kind, name, link, real, bus, vendor, product = min(group)
        if link == "USB":
            kind = main_kind([(g[0], g[1]) for g in group], name, vendor, place in known)
        if link == "Built in" and not laptop:
            link = "PS/2"          # a desktop computer
        if link == "Bluetooth":
            known = _bluetooth(place)
            name, kind = known[0] or name, known[1] or kind
        hid = re.search(r"^(.*/[0-9A-F]{4}:[0-9A-F]{4}:[0-9A-F]{4}\.[0-9A-F]{4})/", real)
        own = next((b for b in batteries if not b.system and (
            b.place == place.lower() or hid and b.place.startswith(hid[1] + "/")
            or link == "USB" and f"/{place.split(':')[0]}/" in b.place)), None)
        out.append(Device(place, kind, _pretty(name, kind, link), link,
                          own.percent if own else None, bool(own and own.charging),
                          bus, vendor, product))
    return out
