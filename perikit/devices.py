"""List the keyboards, mice and touchpads of this computer, with their batteries."""
from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from . import known, shell, transport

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
    sure: bool = True              # whether its kind is certain
    asks: bool = False             # nobody has said yet what it is
    tag: str = ""                  # tells it from another device with the same number

    @property
    def key(self) -> str:
        """The same on every USB port, so names and choices follow the device."""
        return self._number(self.address) + self.tag

    def _number(self, address: str) -> str:
        if self.bus != 3 or not self.vendor:
            return address
        part = address.partition(":")[2]           # one of several devices behind a receiver
        return f"{self.vendor:04x}:{self.product:04x}" + (f":{part}" if part else "")

    @property
    def place(self) -> str:
        """What the kind is remembered by. Equal receivers have no serial number, so the USB port tells them apart."""
        address = self.address.removesuffix(":mouse")
        number = self._number(address)
        return number if self.sure or number == address else f"{number}@{address}"

    @property
    def unclear(self) -> bool:
        """Neither its name nor its number speaks for a mouse or for a keyboard."""
        row, name = known.entry(self.vendor, self.product), self.name.lower()
        return (self.vendor not in MICE and ("mouse" in name) == ("keyboard" in name)
                and not (row and row.kind in ("mouse", "keyboard")))

    @property
    def receiver(self) -> bool:
        row = known.entry(self.vendor, self.product)
        return bool(_RECEIVER.search(self.name) or row and row.receiver)


MICE = frozenset({0xA8A4, 0xA8A5, 0xA8A7, 0xA8A9})           # vendor numbers of the chip in AJAZZ mice
_RECEIVER = re.compile(r"receiver|dongle|2\.4 ?g|wireless[ _-]device|transceiver|\bnano\b|\brf\b", re.I)
BOTH = "both"


def main_kind(parts: list[tuple[int, str]], name: str, vendor: int = 0, product: int = 0, keyboard: bool = False) -> tuple[str, bool]:
    """(what a device is, whether that is certain), from its (interface, kind) pairs.

    Gaming mice bring a keyboard for their extra buttons, keyboards a mouse for their mouse keys, and a
    receiver mostly brings both, whatever it was sold with. What is not certain is found out from what
    the device sends (see which.py). `keyboard` means that it has the settings interface of a known keyboard.
    """
    kinds = {kind for _, kind in parts}
    if len(kinds) == 1 or "touchpad" in kinds:
        return min(parts)[1], True
    if keyboard:
        return "keyboard", True
    receiver, text = bool(_RECEIVER.search(name)), name.lower()
    row = known.entry(vendor, product)
    if row and row.kind and (row.name or not (receiver or row.receiver)):
        return row.kind, True
    if vendor in MICE:
        return "mouse", vendor in (0xA8A4, 0xA8A7)
    if "mouse" in text and "keyboard" in text:
        return BOTH, False
    if "mouse" in text or "keyboard" in text:
        return "mouse" if "mouse" in text else "keyboard", not receiver
    if row and row.kind:
        return row.kind, False
    first = {kind: min(i for i, k in parts if k == kind) for kind in kinds}
    # Nothing tells: a mouse has an interface for itself, the mouse keys of a keyboard share the one of its media keys.
    return "mouse" if receiver and first["mouse"] != first.get("keyboard") else min(parts)[1], False


def as_told(found: list[Device], kinds: dict[str, str]) -> list[Device]:
    """The devices with their final kinds. `kinds`: place -> what the user chose, or what the device showed by itself."""
    out = []
    for device in found:
        told = kinds.get(device.place) if device.link != "Built in" else None
        if told == BOTH or not told and device.kind == BOTH and device.sure:
            out += [replace(device, kind="keyboard"), replace(device, kind="mouse", address=f"{device.address}:mouse")]
        elif told:
            # The keyboard and the mouse with the same receiver keep their names and models apart.
            tag = f"/{told}" if not device.sure and told != device.kind else ""
            out.append(replace(device, kind=told, tag=tag))
        else:
            kind = "mouse" if device.kind == BOTH else device.kind
            out.append(replace(device, kind=kind, asks=not device.sure and device.unclear))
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
    kinds = ("keyboard", BOTH, "mouse", "touchpad")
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
    out, boards = [], _keyboards()
    for address, group in groups.items():
        node = min(group, key=lambda g: g[:2])[3]
        kind, sure = main_kind([(g[0], g[2]) for g in group], node.name, node.vendor, node.product, address in boards)
        link = "Built in" if built_in(node.name) else "Bluetooth" if node.bus == 5 else "USB"
        out.append(Device(address, kind, _pretty(node.name or kind.title(), kind, link), link,
                          bus=node.bus, vendor=node.vendor, product=node.product, sure=sure or link == "Built in"))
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
        out.append(replace(d, battery=charge))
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
    out, boards = [], _keyboards()
    for place, group in groups.items():
        _, kind, name, link, real, bus, vendor, product = min(group)
        sure = True
        if link == "USB":
            kind, sure = main_kind([(g[0], g[1]) for g in group], name, vendor, product, place in boards)
        if link == "Built in" and not laptop:
            link = "PS/2"          # a desktop computer
        if link == "Bluetooth":
            told = _bluetooth(place)
            name, kind = told[0] or name, told[1] or kind
        hid = re.search(r"^(.*/[0-9A-F]{4}:[0-9A-F]{4}:[0-9A-F]{4}\.[0-9A-F]{4})/", real)
        own = next((b for b in batteries if not b.system and (
            b.place == place.lower() or hid and b.place.startswith(hid[1] + "/")
            or link == "USB" and f"/{place.split(':')[0]}/" in b.place)), None)
        out.append(Device(place, kind, _pretty(name, kind, link), link,
                          own.percent if own else None, bool(own and own.charging),
                          bus, vendor, product, sure))
    return out
