"""The best name for a device that does not say which model it is."""
from __future__ import annotations

import re
from functools import lru_cache

from . import known, mouse, storage
from .devices import Device

BRANDS = {
    0x03F0: "HP", 0x045E: "Microsoft", 0x046A: "Cherry", 0x046D: "Logitech", 0x04E8: "Samsung", 0x054C: "Sony", 0x05AC: "Apple",
    0x0853: "Topre", 0x0951: "HyperX", 0x09DA: "A4Tech", 0x0B05: "ASUS", 0x1038: "SteelSeries", 0x145F: "Trust", 0x1462: "MSI",
    0x1532: "Razer", 0x17EF: "Lenovo", 0x18D1: "Google", 0x19F5: "NuPhy", 0x1B1C: "Corsair", 0x1E7D: "ROCCAT", 0x24AE: "Rapoo",
    0x2516: "Cooler Master", 0x260D: "Dareu", 0x2717: "Xiaomi", 0x29EA: "Kinesis", 0x2B89: "Ugreen", 0x2DC8: "8BitDo", 0x2F68: "Durgod",
    0x3297: "ZSA", 0x3434: "Keychron", 0x3710: "Pulsar", 0x373B: "ATK", 0x3837: "MCHOSE", 0x413C: "Dell", 0xA8A4: "AJAZZ", 0xA8A5: "AJAZZ",
    0xA8A7: "AJAZZ", 0xA8A9: "AJAZZ"}


def brand(vendor: int) -> str:
    return BRANDS.get(vendor) or known.brand(vendor)


_EMPTY = set("gaming game usb usb1.1 usb2.0 usb-hid hid keyboard keyboards mouse mice touchpad wireless wired receiver dongle device "
             "composite optical mechanical bluetooth bt 2.4g 2.4ghz rf office pc kb unknown generic interface and with the hs6209 nano "
             "transceiver rf wireless_device technology yjx-chip compx yichip telink hs6209 areson sonix evision semico sinowealth sino wealth mosart "
             "hid-compliant multimedia hi-speed full-speed controller 2.4 g 1k 4k 8k dual tri mode".split()) | {word.lower() for brand in BRANDS.values() for word in brand.split()}


def says_nothing(name: str) -> bool:
    """"Gaming Keyboard", "USB Receiver" and the like."""
    return all(word.lower().strip(".,()") in _EMPTY for word in name.split())


def _known_mice() -> set[str]:
    """Models of the AJAZZ mice this app has met; each left a backup."""
    files = [path.name for path in storage.BACKUPS.glob("first-connect-mouse-*.json")]
    return {model.name for id_, model in mouse.MODELS.items() if any(id_ in name for name in files)}


def best(device: Device) -> tuple[str, bool]:
    """(name, whether it tells the model)"""
    if device.link in ("Built in", "PS/2"):
        return device.name, True
    if re.fullmatch(r"AJAZZ BT-?\d", device.name):          # all their mice use this name on Bluetooth
        met = _known_mice()
        return (met.pop(), True) if len(met) == 1 else (f"AJAZZ {device.kind}", False)
    if not says_nothing(device.name):
        return _listed(device) or device.name, True
    row = known.entry(device.vendor, device.product) if device.link == "USB" else None
    if row and row.name:
        return row.name, True
    maker = brand(device.vendor)
    return (f"{maker} {device.kind}" if maker else device.name or device.kind.title()), False


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9+]", "", name.lower())


@lru_cache(maxsize=1)
def _by_plain() -> dict[str, str]:
    return {_plain(name): name for kind in ("mouse", "keyboard") for name in known.models(kind)}


def _listed(device: Device) -> str:
    """"FBX51C Keyboard" of A4Tech -> "A4Tech FBX51C", if the list has it."""
    short = re.sub(r"\s+(wireless |gaming |bluetooth )*(keyboard|mouse)$", "", device.name, flags=re.I)
    return _by_plain().get(_plain(f"{brand(device.vendor)} {short}"), "") if short != device.name or " " not in short else ""


def maybe(device: Device) -> list[str]:
    """Models this device may be, as far as its number tells."""
    row = known.entry(device.vendor, device.product) if device.link == "USB" else None
    return list(row.maybe) if row else []


def mice() -> list[str]:
    """Every mouse in the tables, to choose from."""
    own = {model.name for model in mouse.MODELS.values()}
    lower = {name.lower() for name in own}
    return sorted(own | {name for name in known.models("mouse") if name.lower() not in lower}, key=str.lower)
