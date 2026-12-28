"""Keyboards and mice by their USB numbers, and the names of models to choose from.

devices.json.xz is made by packaging/device_table.py from OpenRGB, OpenRazer, libratbag, rivalcfg,
sinowealth-kb-tool, BatteryHub, OpenKey, MouseDock, usb.ids, systemd and linux-hardware.org.
"""
from __future__ import annotations

import json
import lzma
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

KINDS = {"k": "keyboard", "m": "mouse", "b": "both", "": ""}


@dataclass(frozen=True)
class Entry:
    kind: str = ""                 # keyboard, mouse, both, or nothing when this number is used for either
    name: str = ""                 # the model, if only one has this number
    maybe: tuple[str, ...] = ()    # models that share a number of a chip maker
    receiver: bool = False


@lru_cache(maxsize=1)
def _table() -> dict:
    return json.loads(lzma.decompress((Path(__file__).parent / "devices.json.xz").read_bytes()))


@lru_cache(maxsize=256)
def entry(vendor: int, product: int) -> Entry | None:
    row = _table()["ids"].get(f"{vendor:04x}{product:04x}")
    if row is None:
        return None
    kind, name, receiver = row
    return Entry(KINDS[kind], name if isinstance(name, str) else "", () if isinstance(name, str) else tuple(name), bool(receiver))


def models(kind: str) -> list[str]:
    return _table()["k" if kind == "keyboard" else "m"]


def sizes() -> dict[str, str]:
    """Name of a keyboard -> its size, where a shop tells it."""
    return _table()["sizes"]


def brand(vendor: int) -> str:
    return _table()["brands"].get(f"{vendor:04x}", "")


def razer(product: int) -> tuple[int, bool]:
    """The highest DPI of a Razer mouse, and whether it reports faster than 1000 times per second."""
    dpi, fast = _table()["razer"].get(f"{product:04x}", (20000, 0))
    return dpi, bool(fast)
