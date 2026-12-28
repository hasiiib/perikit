"""The light under a laptop's own keyboard, on every system and laptop this app knows a way for.

`show` changes the colour for a moment and never writes to the laptop's permanent
memory; `apply` keeps an effect. What the laptop cannot tell is remembered here.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

from . import transport
from .bus import Bus
from .storage import device_file, read_json, write_json
from .transport import AccessError, DeviceError

LEDS = Path("/sys/class/leds")
STATES = (("boot", "While starting"), ("awake", "While in use"), ("sleep", "While asleep"), ("off", "While switched off"))
STATIC = 0
START = {"mode": None, "colour": [255, 255, 255], "second": [255, 255, 255], "speed": 1,
         "boot": True, "awake": True, "sleep": False, "off": False}
LEVEL_WORDS = ("Off", "Low", "Medium", "High")


class Lamp:
    """Base: a light with nothing but brightness steps."""

    modes: tuple[tuple[str, int], ...] = ()    # effects the laptop plays by itself
    two_colours: tuple[int, ...] = ()          # modes that take a second colour
    no_colour: tuple[int, ...] = ()
    colour = False
    states = False                             # can choose when the light is on
    top = 3
    tested = True

    def __init__(self) -> None:
        self._file = device_file("laptop-light")
        saved = read_json(self._file)
        self.saved = {**START, **{k: v for k, v in saved.items() if k in START}}
        for old in ("mode", "colour", "speed"):            # names of the first version
            if f"rgb_{old}" in saved:
                self.saved[old] = saved[f"rgb_{old}"]

    def keep(self) -> None:
        write_json(self._file, self.saved)

    def level(self) -> int:
        return self.saved.get("level", self.top)

    def set_level(self, level: int) -> None:
        raise NotImplementedError

    def apply(self) -> None:
        """Send the saved effect, to stay."""

    def set_states(self) -> None:
        """Send when the light is on."""

    def show(self, rgb: tuple[int, int, int]) -> None:
        """A colour for now. Without colours, its strength becomes a brightness step."""
        raise NotImplementedError

    def restore(self) -> None:
        """Back to what was there before `show`."""

    def close(self) -> None:
        pass


# ----- Linux -----
class Led(Lamp):
    """A light the kernel knows. Colours need a laptop driver that offers them."""

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.top = max(1, int((path / "max_brightness").read_text()))
        self.rgb, self.multi = (path / "kbd_rgb_mode").exists(), (path / "multi_intensity").exists()
        self.colour = self.rgb or self.multi
        self.modes = (("Static", 0), ("Breathing", 1), ("Colour cycle", 2), ("Strobe", 10)) if self.rgb else \
            (("Static", 0),) if self.multi else ()
        self.no_colour = (2,)
        self.states = (path / "kbd_rgb_state").exists()
        self._before: int | None = None
        self._bus: Bus | None = None

    def close(self) -> None:
        if self._bus:
            self._bus.close()
            self._bus = None

    def _write(self, name: str, text: str) -> None:
        try:
            with open(self.path / name, "w") as file:
                file.write(text)
        except PermissionError as exc:
            if name != "brightness":
                raise AccessError("Linux does not let this app change the colour of the light yet.") from exc
            self._ask_login(int(text))
        except OSError as exc:
            raise DeviceError(f"The light did not accept this ({exc.strerror}).") from exc

    def _ask_login(self, level: int) -> None:
        """The login manager may change the brightness for the user at the screen."""
        if self._bus is None:
            self._bus = Bus(system=True)
        self._bus.call("org.freedesktop.login1", "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
                       "SetBrightness", "ssu", "leds", self.path.name, level)

    def level(self) -> int:
        return int((self.path / "brightness").read_text())

    def set_level(self, level: int) -> None:
        self._write("brightness", str(level))
        for _ in range(20):                    # the kernel applies it a moment later
            if self.level() == level:
                return
            time.sleep(0.02)
        raise DeviceError("The backlight did not change.")

    def _send(self, command: int, mode: int, rgb, speed: int) -> None:
        if self.rgb:
            self._write("kbd_rgb_mode", " ".join(map(str, (command, mode, *rgb, speed))))
        else:
            names = (self.path / "multi_index").read_text().split()
            top = 255
            self._write("multi_intensity", " ".join(
                str(round(rgb[("red", "green", "blue").index(n)] * top / 255)) if n in ("red", "green", "blue") else "0"
                for n in names))

    def apply(self) -> None:
        self._send(1, self.saved["mode"] or STATIC, self.saved["colour"], self.saved["speed"])

    def set_states(self) -> None:
        self._write("kbd_rgb_state", " ".join(["1", *(str(int(self.saved[name])) for name, _ in STATES)]))

    def show(self, rgb) -> None:
        if self.colour:
            self._send(0, STATIC, rgb, 0)
            return
        now = self.level()
        if self._before is None:
            self._before = now
        level = round(max(rgb) * self.top / 255)
        if level != now:
            self._write("brightness", str(level))

    def restore(self) -> None:
        if self.colour:
            self._send(0, self.saved["mode"] or STATIC, self.saved["colour"], self.saved["speed"])
        elif self._before is not None:
            before, self._before = self._before, None
            self._write("brightness", str(before))


# ----- ASUS TUF and similar, on Windows -----
class Acpi:
    """The driver every ASUS laptop brings along."""

    READ, WRITE = 0x53545344, 0x53564544
    COLOUR, COLOUR_NEW, LEVEL, STATE, HEAT = 0x00100056, 0x0010005A, 0x00050021, 0x00100057, 0x00120094
    PRESENT = 0x00010000

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes
        self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel.CreateFileW.restype = wintypes.HANDLE
        self._kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                             wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        self._kernel.DeviceIoControl.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                                 wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID)
        self._kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        self._handle = self._kernel.CreateFileW(r"\\.\ATKACPI", 0xC0000000, 3, None, 3, 0x80, None)
        if self._handle in (None, wintypes.HANDLE(-1).value):
            self._handle = None
            raise DeviceError("This laptop has no ASUS driver.")

    @staticmethod
    def request(method: int, device: int, data: bytes) -> bytes:
        return b"".join(n.to_bytes(4, "little") for n in (method, 4 + len(data), device)) + data

    def _call(self, method: int, device: int, data: bytes = bytes(4)) -> int:
        import ctypes
        text, out, size = self.request(method, device, data), ctypes.create_string_buffer(16), ctypes.c_ulong()
        if not self._kernel.DeviceIoControl(self._handle, 0x0022240C, text, len(text), out, 16, ctypes.byref(size), None):
            raise DeviceError("The laptop did not accept this.")
        return int.from_bytes(out.raw[:4], "little")

    def read(self, device: int) -> int | None:
        value = self._call(self.READ, device)
        return value - self.PRESENT if value & self.PRESENT else None

    def write(self, device: int, data: bytes) -> bool:
        return self._call(self.WRITE, device, data) == 1

    def close(self) -> None:
        if self._handle:
            self._kernel.CloseHandle(self._handle)
            self._handle = None


class Tuf(Lamp):
    modes = (("Static", 0), ("Breathing", 1), ("Colour cycle", 2), ("Strobe", 10))
    no_colour, colour, states, tested = (2,), True, True, False

    def __init__(self, acpi: Acpi):
        super().__init__()
        self._acpi = acpi
        if acpi.read(acpi.COLOUR) is None and acpi.read(acpi.COLOUR_NEW) is None:
            raise DeviceError("The light of this laptop has no colours this app can change.")

    def close(self) -> None:
        self._acpi.close()

    def set_level(self, level: int) -> None:
        self._acpi.write(Acpi.LEVEL, (0x80 | level).to_bytes(4, "little"))
        self.saved["level"] = level
        self.keep()

    def _send(self, command: int, mode: int, rgb, speed: int) -> None:
        data = bytes([command, mode, *rgb, speed])
        if self._acpi.write(Acpi.COLOUR, data):
            return
        done = [self._acpi.write(Acpi.COLOUR_NEW, bytes([first]) + data[1:]) for first in (0xB3, 0xB4)]
        if not any(done):
            raise DeviceError("The laptop did not accept this colour.")

    def apply(self) -> None:
        self._send(0xB4, self.saved["mode"] or STATIC, self.saved["colour"], self.saved["speed"])

    restore = apply

    def show(self, rgb) -> None:
        self._send(0xB3, STATIC, rgb, 0)

    def set_states(self) -> None:
        bits = sum(mask << 16 for (name, _), mask in zip(STATES, (0x03, 0x0C, 0x30, 0xC0)) if self.saved[name])
        self._acpi.write(Acpi.STATE, (0xBD | bits | 1 << 8).to_bytes(4, "little"))


# ----- ASUS ROG, on Linux and Windows -----
class Aura(Lamp):
    """The light of ROG laptops sits on the keyboard's own USB connection."""

    VENDOR, NUMBER, INPUT = 0x0B05, 0x5D, 0x5A
    PRODUCTS = frozenset({
        0x1A30, 0x1854, 0x1869, 0x1866, 0x19B6, 0x1822, 0x1837, 0x184A, 0x183D, 0x8502, 0x1807, 0x17E0, 0x1ABE, 0x1B4C,
        0x1B6E, 0x1B2C, 0x8854, 0x1CE7, 0x1CE6, 0x1BF2, 0x1BF3, 0x1CD7, 0x1CD8, 0x4B42})
    modes = (("Static", 0), ("Breathing", 1), ("Colour cycle", 2), ("Rainbow", 3), ("Star", 4), ("Rain", 5), ("Highlight", 6),
             ("Laser", 7), ("Ripple", 8), ("Strobe", 10), ("Comet", 11), ("Flash", 12))
    two_colours, no_colour = (1, 4), (2, 3, 5)
    colour, states, tested = True, True, False
    SPEEDS = (0xE1, 0xEB, 0xF5)

    def __init__(self, path: str = "", device=None, led: Path | None = None):
        super().__init__()
        self._device = device or transport.open_device(path, "keyboard light")
        self._led = Led(led) if led else None
        self._live = False

    @classmethod
    def find(cls) -> str | None:
        return next((n.path for n in transport.nodes()
                     if n.vendor == cls.VENDOR and n.product in cls.PRODUCTS and n.has(0xFF31, 0x79)), None)

    def close(self) -> None:
        self._device.close()

    def _send(self, *data: int, size: int = 17) -> None:
        self._device.send_numbered(bytes(data).ljust(size, b"\0"))

    def level(self) -> int:
        return self._led.level() if self._led else super().level()

    def set_level(self, level: int) -> None:
        if self._led:
            self._led.set_level(level)
        else:
            self._send(self.INPUT, 0xBA, 0xC5, 0xC4, level)
        self.saved["level"] = level
        self.keep()

    @classmethod
    def message(cls, mode: int, colour, second, speed: int) -> bytes:
        return bytes([cls.NUMBER, 0xB3, 0, mode, *colour, cls.SPEEDS[speed], 0, int(mode == 1), *second])

    def apply(self) -> None:
        s = self.saved
        self._live = False
        self._send(*self.message(s["mode"] or STATIC, s["colour"], s["second"], s["speed"]))
        self._send(self.NUMBER, 0xB5)
        self._send(self.NUMBER, 0xB4)

    restore = apply

    def show(self, rgb) -> None:
        if not self._live:                     # colours come from the computer now
            self._live = True
            self._send(self.NUMBER, 0xBC, 1)
            time.sleep(0.05)
        self._send(self.NUMBER, 0xBC, 1, 1, 0, 0, 0, 0, 0, *rgb)

    def set_states(self) -> None:
        bits = sum(3 << 2 * i for i, (name, _) in enumerate(STATES) if self.saved[name])     # keys and logo
        self._send(self.NUMBER, 0xBD, 0x01, bits, 0x1F, 0xFF, 0xFF, 0xFF)                    # other lights stay on


def find() -> Lamp | None:
    """The light of this laptop, opened, or None."""
    led = None
    if transport.LINUX:
        led = next(iter(sorted(LEDS.glob("*kbd_backlight*"))), None)
        if led and ((led / "kbd_rgb_mode").exists() or (led / "multi_intensity").exists()):
            return Led(led)
    if sys.platform != "darwin" and (path := Aura.find()):
        try:
            return Aura(path, led=led)
        except AccessError:
            if not led:
                raise
        except DeviceError:
            pass
    if sys.platform == "win32":
        try:
            acpi = Acpi()
        except (DeviceError, OSError):
            return None
        try:
            return Tuf(acpi)
        except DeviceError:
            acpi.close()
            return None
    return Led(led) if led else None


_one: Lamp | None = None
_opening = threading.Lock()


def shared() -> Lamp | None:
    """One for the whole app: settings page and live light use it together."""
    global _one
    with _opening:
        if isinstance(_one, Led) and not _one.path.exists():       # its kernel driver was loaded again
            _one = None
        if _one is None:
            _one = find()
        return _one


def forget() -> None:
    global _one
    with _opening:
        lamp, _one = _one, None
    if lamp:
        lamp.close()


def writable() -> bool:
    """Whether the colour can be changed without a password. Only Linux may refuse it."""
    if not transport.LINUX:
        return True
    files = [f for led in LEDS.glob("*kbd_backlight*") for f in (led / "kbd_rgb_mode", led / "multi_intensity") if f.exists()]
    return all(os.access(f, os.W_OK) for f in files)
