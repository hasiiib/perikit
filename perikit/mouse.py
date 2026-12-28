"""AJAZZ mice on the YJX platform: settings, buttons and battery.

64-byte reports with number F0 go out and come back on the vendor collection of
USB interface 2. Byte 1 is the command, and an answer repeats it. See docs/PROTOCOL.md.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

from . import actions
from .transport import DeviceError, nodes, open_device

CABLES, RECEIVERS = (0xA8A4, 0xA8A7), (0xA8A5, 0xA8A9)
REPORT = 0xF0
VERSION, KEYS, SET_KEYS, CONFIG, SET_CONFIG, BATTERY, IDENTIFY = 0x04, 0x08, 0x09, 0x0E, 0x0F, 0x30, 0x52
RATES = {1: 125, 2: 250, 3: 500, 4: 1000}
DPI_STEP, LEVELS = 50, 6
LEVEL_COLOURS = ("#ff0000", "#00ff00", "#0000ff", "#00ffff", "#ffff00", "#800080")
LIGHTS = ("Wave", "Neon", "Touring flash", "Yo-yo", "One-way flash", "Breathing", "Off")

LEFT, RIGHT, MIDDLE, BACK, FORWARD = (bytes([32, 1 << i, 0, 0]) for i in range(5))
DISABLED, DPI_LOOP = bytes([32, 0, 0, 0]), bytes([33, 85, 0, 0])


@dataclass(frozen=True)
class MouseModel:
    name: str
    lights: tuple[str, ...] = LIGHTS
    dpi_max: int = 12800
    dpi_button: bool = False       # the DPI button takes other actions
    fixed_levels: bool = False     # the firmware always keeps six DPI levels
    buttons: tuple[tuple[str, bytes], ...] = (
        ("Left", LEFT), ("Right", RIGHT), ("Middle", MIDDLE), ("Back", BACK),
        ("Forward", FORWARD), ("DPI", DPI_LOOP))


# The firmware names itself; the text comes from Identify.
MODELS = {
    "20260317180000-AJ39-S203": MouseModel("AJAZZ AJ039 V2", fixed_levels=True),
    "2026063016290000-M3-S203": MouseModel("AJAZZ AJ139 AI SE", dpi_button=True, buttons=(
        *MouseModel("").buttons, ("Extra", DISABLED), ("Wheel left", bytes([33, 248, 255, 0])),
        ("Wheel right", bytes([33, 248, 1, 0])))),
    "202606161502000-G90-S203": MouseModel("AJAZZ AJ159 V2 SE", ("Breathing", "On", "Off")),
    "2026072809400-AJ200-3315": MouseModel("AJAZZ T1", dpi_max=36000),
    "20261008160300-M4V2-S203": MouseModel("AJAZZ AJ039 V3", dpi_button=True, buttons=(
        *MouseModel("").buttons[:5], ("DPI +", bytes([240, 1, 1, 0])), ("Wheel up", bytes([33, 56, 1, 0])),
        ("Wheel down", bytes([33, 56, 255, 0])), ("DPI −", bytes([240, 1, 2, 0])), ("Fire", bytes([33, 97, 0, 0])))),
}
TESTED = "20260317180000-AJ39-S203"


@dataclass(frozen=True)
class Settings:
    """The settings block. Fields this app does not offer are carried unchanged."""

    light: int = 0
    rate: int = 4
    count: int = 6
    active: int = 2                # counted from 1
    dpi: tuple[int, ...] = (400, 800, 1200, 1600, 2400, 3200)
    reverse_wheel: int = 0
    lift_off: int = 1
    sensor: int = 0
    debounce: int = 8
    sleep: int = 5                 # minutes, 0 = never
    fast: int = 0
    wake_light: int = 0x10         # high half: wake by moving, low half: light while moving

    @property
    def wake_by_moving(self) -> bool:
        return self.wake_light >> 4 == 1


def parse_settings(raw: bytes) -> Settings | None:
    """None means the block is empty: the mouse is asleep, off or out of reach."""
    if not any(raw[9:55]):
        return None
    if all(b == 0xFF for b in raw[14:17]):
        return Settings()          # never written; the vendor app shows these values too
    out = Settings(raw[9], raw[10], raw[11], raw[12],
                   tuple(raw[i] | raw[i + 1] << 8 for i in range(13, 25, 2)), *raw[48:55])
    if out.rate not in RATES or not 1 <= out.count <= LEVELS or not 1 <= out.active <= LEVELS:
        raise DeviceError("The mouse sent settings this app does not understand. Nothing was changed.")
    return out


def build_settings(s: Settings, model: MouseModel) -> bytes:
    if s.rate not in RATES or not 1 <= s.count <= LEVELS or not 1 <= s.active <= s.count:
        raise ValueError("These mouse settings are out of range.")
    if len(s.dpi) != LEVELS or any(not DPI_STEP <= d <= model.dpi_max for d in s.dpi[:s.count]):
        raise ValueError(f"DPI must be between {DPI_STEP} and {model.dpi_max}.")
    if not 0 <= s.sleep <= 100:
        raise ValueError("Sleep time must be 0 to 100 minutes.")
    out = bytearray(64)
    out[:5] = REPORT, SET_CONFIG, 1, 10, 47
    out[9:13] = s.light, s.rate, s.count, s.active
    for i, dpi in enumerate(s.dpi):
        out[13 + 2 * i : 15 + 2 * i] = dpi.to_bytes(2, "little")
    out[48:55] = (s.reverse_wheel, s.lift_off, s.sensor, s.debounce, s.sleep, s.fast, s.wake_light)
    return bytes(out)


@dataclass
class MouseState:
    id: str
    model: MouseModel | None       # None: the battery can be read, nothing can be changed
    cable: bool
    version: str = ""
    settings: Settings | None = None
    buttons: list[bytes] = field(default_factory=list)
    battery: int | None = None
    charging: bool = False


def find(address: str | None = None) -> tuple[str, str, bool] | None:
    """(USB address, hidraw path, on cable) of a mouse this app can talk to."""
    mice = [(n.address, n.path, n.vendor in CABLES) for n in nodes()
            if n.vendor in CABLES + RECEIVERS and n.has(0xFF01, 0x10)]
    mice.sort(key=lambda m: (m[0] != address, not m[2]))   # the cable wins over the receiver
    return mice[0] if mice else None


class Mouse:
    TRIES, WAIT = 4, 0.4

    def __init__(self, device, cable: bool, address: str = "", sleep=time.sleep):
        self.device, self.cable, self.address, self._sleep = device, cable, address, sleep
        self.id = self._text(self.ask(IDENTIFY, 0, 0x1A), 33)
        self.model = MODELS.get(self.id)

    @classmethod
    def open(cls) -> "Mouse":
        place = find()
        if not place:
            raise DeviceError("No supported mouse found.")
        address, path, cable = place
        device = open_device(path, "mouse")
        try:
            return cls(device, cable, address)
        except Exception:
            device.close()
            raise

    def close(self) -> None:
        self.device.close()

    # ----- exchange -----
    def _answer(self, command: int) -> bytes | None:
        """The interface also carries key presses and messages of its own; skip those."""
        end = time.monotonic() + self.WAIT
        while (left := end - time.monotonic()) > 0:
            report = self.device.read(left)
            if not report:
                return None
            if len(report) == 64 and report[0] == REPORT and report[1] == command:
                return bytes(report)
        return None

    def ask(self, command: int, *head: int) -> bytes:
        request = bytes([REPORT, command, 1, *head]).ljust(64, b"\0")
        for _ in range(self.TRIES):
            while self.device.read(0):   # drop old reports, so the answer is to this question
                pass
            self.device.write(request)
            answer = self._answer(command)
            if answer:
                return answer
        raise DeviceError("The mouse did not answer. Move it to wake it up."
                          if not self.cable else "The mouse did not answer.")

    @staticmethod
    def _text(raw: bytes, end: int) -> str:
        text = ""
        for byte in raw[9:end]:
            if not 32 <= byte < 127:
                break
            text += chr(byte)
        return text.strip()

    # ----- reading -----
    def battery(self) -> tuple[int | None, bool]:
        raw = self.ask(BATTERY)
        return (raw[8] if 0 < raw[8] <= 100 else None), raw[9] != 0

    def settings(self) -> Settings:
        for _ in range(3):
            found = parse_settings(self.ask(CONFIG, 0, 46))
            if found:
                return found
            self._sleep(0.2)
        raise DeviceError("The mouse is asleep or switched off. Move it to wake it up.")

    def _table(self) -> bytes:
        return self.ask(KEYS, 0, 40)[8:]

    def buttons(self) -> list[bytes]:
        raw = self._table()
        out = [raw[4 * i : 4 * i + 4] for i in range(len(self.model.buttons))]
        # An empty entry means the button still has its own function.
        return [e if e[0] not in (0, 0xFF) else own for e, (_, own) in zip(out, self.model.buttons)]

    def load(self) -> MouseState:
        battery, charging = self.battery()
        state = MouseState(self.id, self.model, self.cable, battery=battery, charging=charging)
        if self.model:
            state.settings, state.buttons = self.settings(), self.buttons()
        return state

    # ----- writing: always whole blocks, always read back -----
    def _save(self, report: bytes, read, wanted, what: str) -> None:
        self.device.write(report)
        self._answer(report[1])
        for _ in range(8):
            self._sleep(0.12)
            if read() == wanted:
                return
        raise DeviceError(f"The mouse did not keep the new {what}.")

    def set_settings(self, wanted: Settings) -> None:
        self._save(build_settings(wanted, self.model), self.settings, wanted, "settings")

    def set_buttons(self, entries: list[bytes]) -> None:
        if len(entries) != len(self.model.buttons) or any(len(e) != 4 for e in entries):
            raise ValueError("Every mouse button needs an action.")
        if entries[0] != LEFT:
            raise ValueError("The left button stays the left button.")
        # Entries after the buttons belong to the wheel; they go back as they were.
        table = b"".join(entries) + self._table()[4 * len(entries):]
        self._save(bytes([REPORT, SET_KEYS, 1, 34, 40, 0, 0, 0]) + table, self._table, table, "buttons")


# ----- what a button can do -----
def key(usage: int, modifiers: int = 0) -> bytes:
    return bytes([16, modifiers, usage, 0])


def from_keyboard(entry: bytes) -> bytes | None:
    """The mouse form of a keyboard key, shortcut or media action."""
    if entry[0] == 3:
        return bytes([48, entry[2], entry[3], 0])
    if entry[0] or not any(entry):
        return None
    held, plain = 0, []
    used = [u for u in entry[1:] if u]
    for usage in used:
        if usage >= 224 and len(used) > 1:
            held |= 1 << usage - 224
        else:
            plain.append(usage)
    return key(plain[0], held) if len(plain) == 1 else None


def _groups() -> dict[str, list[tuple[str, bytes]]]:
    out = {"Mouse": [("Left click", LEFT), ("Right click", RIGHT), ("Middle click", MIDDLE),
                     ("Back", BACK), ("Forward", FORWARD), ("Next DPI level", DPI_LOOP),
                     ("DPI up", bytes([240, 1, 1, 0])), ("DPI down", bytes([240, 1, 2, 0])),
                     ("Wheel up", bytes([33, 56, 1, 0])), ("Wheel down", bytes([33, 56, 255, 0])),
                     ("Disabled", DISABLED)]}
    for group in ("Shortcuts", "Media", "Editing", "Letters & numbers", "Symbols", "F-keys", "Numpad", "Modifiers"):
        out[group] = [(name, made) for name, entry in actions.GROUPS[group] if (made := from_keyboard(entry))]
    return out


GROUPS = _groups()
_NAMES = {entry: name for items in reversed(GROUPS.values()) for name, entry in items}


def name(entry: bytes) -> str:
    entry = bytes(entry)
    if entry in _NAMES:
        return _NAMES[entry]
    if entry[0] == 16:
        held = [actions.USAGES[224 + i] for i in range(8) if entry[1] >> i & 1]
        return " + ".join(held + [actions.USAGES.get(entry[2], f"0x{entry[2]:02X}")])
    if entry[0] == 112:
        return f"Macro {entry[1] + 1}"
    return f"Custom {entry.hex(' ').upper()}"


def dumped(state: MouseState) -> dict:
    """Plain data for a backup file."""
    return {"format": "ajazz-mouse", "version": 1, "id": state.id,
            "settings": build_settings(state.settings, state.model).hex(),
            "buttons": [e.hex() for e in state.buttons]}


def with_level(s: Settings, **values) -> Settings:
    """Change the levels, keeping the active one inside the count."""
    out = replace(s, **values)
    return replace(out, active=min(out.active, out.count))
