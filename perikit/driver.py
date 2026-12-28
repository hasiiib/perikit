"""What the general device page needs to know about a keyboard or mouse.

A driver describes its device: keys that can be reassigned, and controls such as
brightness or DPI. The page draws whatever the driver offers, so a new kind of
device needs no new page.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .layout import Place
from .transport import DeviceError

LIGHTING, SETTINGS = "Lighting", "Settings"


@dataclass(frozen=True)
class Control:
    """One setting. Values are numbers, truth values, texts, or (r, g, b) for a colour."""

    key: str
    label: str
    kind: str                      # range, choice, toggle, colour, text or action
    group: str = SETTINGS          # heading it is shown under
    tab: str = SETTINGS
    low: int = 0
    high: int = 100
    step: int = 1
    unit: str = ""
    options: tuple[tuple[str, object], ...] = ()
    hint: str = ""


@dataclass
class Keymap:
    """Assignments of one layer, by key slot. `own` is what Reset goes back to."""

    name: str
    keys: dict[int, bytes] = field(default_factory=dict)
    own: dict[int, bytes] = field(default_factory=dict)


class Driver:
    """Base class. Everything here runs on the background thread, except the plain attributes."""

    name = "Device"
    kind = "keyboard"
    link = "USB"
    note = ""                      # one honest line about how this device is supported
    battery: int | None = None
    charging = False
    save_together = False          # key changes are collected and saved with one button
    combos = False                 # a key can press modifiers together with another key

    def __init__(self) -> None:
        self.places: list[Place] = []
        self.layers: list[Keymap] = []
        self.actions: dict[str, list[tuple[str, bytes]]] = {}
        self.controls: list[Control] = []
        self.values: dict[str, object] = {}
        self.colours: dict[int, tuple[int, int, int]] | None = None   # per-key colours, if any

    def load(self) -> None:
        """Read the device and fill the attributes."""

    def set_keys(self, layer: int, changes: dict[int, bytes]) -> None:
        raise DeviceError("The keys of this device cannot be changed.")

    def set_value(self, key: str, value) -> None:
        raise DeviceError("This setting cannot be changed.")

    def set_colours(self, colours: dict[int, tuple[int, int, int]]) -> None:
        raise DeviceError("The colours of this device cannot be changed.")

    def peek(self) -> tuple[int | None, bool]:
        """(percent, charging) without reading everything else, for the tray and the widget."""
        return None, False

    def refresh_battery(self) -> None:
        """Ask for the charge again, if the device can tell."""

    def visible(self, control: Control) -> bool:
        """Whether a control means anything with the current values."""
        return True

    def key_name(self, entry: bytes) -> str:
        from . import actions
        return actions.name(entry)

    def key_short(self, entry: bytes) -> str:
        from . import actions
        return actions.short(entry)

    def close(self) -> None:
        pass
