"""The best name for a device that does not say which model it is."""
from __future__ import annotations

import json
import lzma
import re
from functools import lru_cache
from pathlib import Path

from . import mouse, storage
from .devices import Device

BRANDS = {
    0x03F0: "HP", 0x045E: "Microsoft", 0x046A: "Cherry", 0x046D: "Logitech", 0x04E8: "Samsung", 0x054C: "Sony", 0x05AC: "Apple",
    0x0853: "Topre", 0x0951: "HyperX", 0x09DA: "A4Tech", 0x0B05: "ASUS", 0x1038: "SteelSeries", 0x145F: "Trust", 0x1462: "MSI",
    0x1532: "Razer", 0x17EF: "Lenovo", 0x18D1: "Google", 0x19F5: "NuPhy", 0x1B1C: "Corsair", 0x1E7D: "ROCCAT", 0x24AE: "Rapoo",
    0x2516: "Cooler Master", 0x2717: "Xiaomi", 0x29EA: "Kinesis", 0x2DC8: "8BitDo", 0x2F68: "Durgod", 0x3297: "ZSA",
    0x3434: "Keychron", 0x413C: "Dell", 0xA8A4: "AJAZZ", 0xA8A5: "AJAZZ", 0xA8A7: "AJAZZ", 0xA8A9: "AJAZZ"}
_EMPTY = set("gaming game usb usb1.1 usb2.0 usb-hid hid keyboard keyboards mouse mice touchpad wireless wired receiver dongle device "
             "composite optical mechanical bluetooth bt 2.4g 2.4ghz rf office pc kb unknown generic interface and with the hs6209 nano "
             "transceiver".split()) | {word.lower() for brand in BRANDS.values() for word in brand.split()}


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
        known = _known_mice()
        return (known.pop(), True) if len(known) == 1 else (f"AJAZZ {device.kind}", False)
    if not says_nothing(device.name):
        return device.name, True
    brand = BRANDS.get(device.vendor)
    return (f"{brand} {device.kind}" if brand else device.name or device.kind.title()), False


@lru_cache(maxsize=1)
def suggestions() -> list[str]:
    """Every model name in the tables, to choose from."""
    here = Path(__file__).parent
    names = {row[0] for row in json.loads((here / "models.json").read_text(encoding="utf-8"))["boards"].values()}
    with lzma.open(here / "via.json.xz") as file:
        names |= {rows[0][1] for rows in json.load(file)["boards"].values()}
    return sorted(names | {model.name for model in mouse.MODELS.values()} | {"AJAZZ AK820", "AJAZZ AK820 Pro"}, key=str.lower)
