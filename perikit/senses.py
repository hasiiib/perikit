"""What live lighting listens to: the screen, the sound and the state of the computer.

Pictures and sound are turned into a few numbers here, at once. Nothing is stored or sent anywhere.
"""
from __future__ import annotations

import cmath
import colorsys
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from array import array
from pathlib import Path

from . import shell
from .bus import Bus
from .transport import DeviceError

LINUX = sys.platform.startswith("linux")
WIDE, HIGH = 16, 9                             # the screen is shrunk to this many points
BANDS, RATE, WINDOW = 16, 16000, 512
Colour = tuple[int, int, int]


# ----- numbers out of pictures and sound -----
def screen_colour(raw: bytes) -> tuple[float, float, float]:
    """The colour a picture gives a room (hue, saturation, value). Lively parts count more than grey ones."""
    total, sums, light = 0.0, [0.0, 0.0, 0.0], 0.0
    for i in range(0, len(raw) - 2, 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        high, low = max(r, g, b), min(r, g, b)
        weight = 1 + (high - low) ** 2 / 400
        total += weight
        light += high
        for j, channel in enumerate((r, g, b)):
            sums[j] += channel * weight
    if not total:
        return 0.0, 0.0, 0.0
    h, s, v = colorsys.rgb_to_hsv(*(c / total / 255 for c in sums))
    return h, s, max(v, light / (len(raw) // 3) / 255)


def _twiddles(size: int) -> list[complex]:
    return [cmath.exp(-2j * math.pi * k / size) for k in range(size // 2)]


_TURN = {n: _twiddles(n) for n in (2, 4, 8, 16, 32, 64, 128, 256)}
_HANN = [0.5 - 0.5 * math.cos(2 * math.pi * i / WINDOW) for i in range(WINDOW)]
_FULL = [cmath.exp(-2j * math.pi * k / WINDOW) for k in range(WINDOW // 2)]
_EDGES = [round(2 * (220 / 2) ** (i / BANDS)) for i in range(BANDS + 1)]      # 60 Hz to 7 kHz
_EDGES = [max(edge, _EDGES[0] + i) for i, edge in enumerate(_EDGES)]


def _fft(x: list[complex]) -> list[complex]:
    n = len(x)
    if n == 1:
        return x
    even, odd = _fft(x[::2]), _fft(x[1::2])
    turned = [w * o for w, o in zip(_TURN[n], odd)]
    return [e + t for e, t in zip(even, turned)] + [e - t for e, t in zip(even, turned)]


def bands(samples) -> list[float]:
    """The strength of 16 pitches, low to high, from the newest 512 samples (each -1 to 1)."""
    x = [s * w for s, w in zip(samples, _HANN)]
    half = _fft([complex(a, b) for a, b in zip(x[::2], x[1::2])])          # two real halves in one go
    n = len(half)
    power = [0.0] * n
    for k in range(1, n):
        a, b = half[k], half[n - k].conjugate()
        value = (a + b) / 2 - 0.5j * _FULL[k] * (a - b)
        power[k] = abs(value)
    return [max(power[a:b]) * (1 + i * 0.35) / (WINDOW / 4) for i, (a, b) in enumerate(zip(_EDGES, _EDGES[1:]))]


class Hearing:
    """Follows the loudness, so quiet and loud music move the light alike."""

    def __init__(self) -> None:
        self.levels = [0.0] * BANDS            # 0 to 1
        self.beat = 0                          # counts the beats
        self._peak, self._bass, self._last, self._fed = 0.02, 0.0, 0.0, 0.0

    def fade(self, now: float) -> None:
        """Nothing arrives while nothing plays, so the light has to sink by itself."""
        if now - self._fed > 0.25:
            self.levels = [level * 0.85 if level > 0.01 else 0.0 for level in self.levels]

    def feed(self, samples, now: float) -> None:
        self._fed = now
        raw = bands(samples)
        self._peak = max(max(raw), self._peak * 0.995, 0.012)              # below this it is silence
        fresh = [min(1.0, r / self._peak) if r > 0.0015 else 0.0 for r in raw]
        self.levels = [max(f, old * 0.80) for f, old in zip(fresh, self.levels)]
        bass = sum(fresh[:4]) / 4
        if bass > 0.35 and bass > self._bass * 1.35 and now - self._last > 0.34:       # at most three a second
            self.beat += 1
            self._last = now
        self._bass = self._bass * 0.9 + bass * 0.1

    @property
    def loudness(self) -> float:
        return min(1.0, (sum(self.levels[:6]) / 6 + max(self.levels)) / 2)


# ----- sources that run on a thread of their own -----
class Source(threading.Thread):
    """Reads something continuously until told to stop. `problem` is for the user."""

    def __init__(self, name: str):
        super().__init__(name=name, daemon=True)
        self.problem = ""
        self.ready = False
        self._halt = threading.Event()
        self._process: subprocess.Popen | None = None

    def run(self) -> None:
        try:
            self.work()
        except (DeviceError, OSError, ValueError) as exc:
            if not self._halt.is_set():
                self.problem = str(exc) or "This is not possible on this computer."
        finally:
            self.ready = False
            self._end()

    def work(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        """Does not wait; the thread tidies up."""
        self._halt.set()
        process = self._process
        if process and process.poll() is None:
            process.terminate()

    def _end(self) -> None:
        process = self._process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(1)

    def _pipe(self, command: list[str], size: int, missing: str, fds: tuple[int, ...] = ()):
        """Pieces of `size` bytes from a program's output."""
        try:
            self._process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, pass_fds=fds, env=shell.environment())
        except OSError as exc:
            raise DeviceError(missing) from exc
        while not self._halt.is_set():
            piece = self._process.stdout.read(size)
            if len(piece) < size:
                if not self._halt.is_set():
                    raise DeviceError(missing)
                return
            yield piece


class Sound(Source):
    """What the computer plays. The microphone is not used."""

    MISSING = "The sound cannot be read. On Linux this needs PipeWire (pw-record) or PulseAudio (parec)."

    def __init__(self) -> None:
        super().__init__("sound")
        self.hearing = Hearing()
        self._samples = array("f", bytes(4 * WINDOW))

    def work(self) -> None:
        if sys.platform == "win32":
            from .loopback import chunks
            for chunk in chunks(self._halt, RATE):
                self.ready = True
                self._take(chunk)
            return
        if not LINUX:
            raise DeviceError("macOS does not let programs hear what the Mac plays.")
        self.ready = True                      # nothing comes before something plays
        for piece in self._pipe(self.command(), 1280, self.MISSING):       # 40 ms
            chunk = array("h", piece)
            self._take(s / 32768 for s in chunk)

    @staticmethod
    def command() -> list[str]:
        if shutil.which("pw-record"):
            return ["pw-record", "-P", "{ stream.capture.sink = true, node.name = perikit-light, node.passive = true }",
                    "--rate", str(RATE), "--channels", "1", "--format", "s16", "--latency", "40ms", "--raw", "-"]
        return ["parec", "-d", "@DEFAULT_MONITOR@", "--rate", str(RATE), "--channels", "1", "--format", "s16le",
                "--latency-msec", "40"]

    def _take(self, chunk) -> None:
        self._samples.extend(chunk)
        del self._samples[:-WINDOW]
        self.hearing.feed(self._samples, time.monotonic())


class PortalScreen(Source):
    """The screen on a Wayland desktop. The desktop asks the user once which screen may be seen."""

    PORTAL, WHERE = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
    CAST, REQUEST = "org.freedesktop.portal.ScreenCast", "org.freedesktop.portal.Request"
    MISSING = ("The screen cannot be read. Install the GStreamer tools of your system "
               "(on Ubuntu: gstreamer1.0-tools and gstreamer1.0-pipewire).")
    REFUSED = "The screen was not shared, so its colours are not known."

    def __init__(self, token: str = "", keep_token=lambda _token: None):
        super().__init__("screen")
        self.colour = (0.0, 0.0, 0.0)
        self._token, self._keep_token = token, keep_token

    def work(self) -> None:
        if not shutil.which("gst-launch-1.0"):
            raise DeviceError(self.MISSING)
        with Bus() as bus:                     # sharing ends together with this connection
            opened = self._open(bus)
            if opened is None:
                return
            fd, node = opened
            try:
                for piece in self._pipe(self.command(fd, node), WIDE * HIGH * 3, self.MISSING, (fd,)):
                    self.colour = screen_colour(piece)
                    self.ready = True
            finally:
                os.close(fd)

    @staticmethod
    def command(fd: int, node: int) -> list[str]:
        return ["gst-launch-1.0", "-q", "pipewiresrc", f"fd={fd}", f"path={node}", "do-timestamp=true", "keepalive-time=1000", "!",
                "video/x-raw,max-framerate=10/1", "!", "videorate", "drop-only=true", "!", "video/x-raw,framerate=[0/1,10/1]", "!",
                "videoscale", "method=nearest-neighbour", "!", f"video/x-raw,width={WIDE * 6},height={HIGH * 6}", "!", "videoconvert", "!",
                "videoscale", "method=bilinear", "add-borders=false", "!",
                f"video/x-raw,format=RGB,width={WIDE},height={HIGH},pixel-aspect-ratio=1/1", "!", "fdsink", "fd=1", "sync=false"]

    def _ask(self, bus: Bus, member: str, signature: str, *values, options: dict, wait: float = 20) -> dict | None:
        """Portal calls answer later, with a signal."""
        token = "perikit" + secrets.token_hex(6)
        path = f"/org/freedesktop/portal/desktop/request/{bus.name[1:].replace('.', '_')}/{token}"
        bus.listen(f"type='signal',interface='{self.REQUEST}',member='Response',path='{path}'")
        bus.call(self.PORTAL, self.WHERE, self.CAST, member, signature + "a{sv}", *values,
                 {**options, "handle_token": ("s", token)}, timeout=20)
        answer = bus.signal(path, "Response", wait, self._halt.is_set)
        if answer is None:
            return None
        if answer[0]:
            raise DeviceError(self.REFUSED)
        return answer[1]

    def _open(self, bus: Bus) -> tuple[int, int] | None:
        made = self._ask(bus, "CreateSession", "", options={"session_handle_token": ("s", "perikit" + secrets.token_hex(6))})
        if made is None:
            return None
        session = made["session_handle"]
        choice = {"types": ("u", 1), "multiple": ("b", False), "persist_mode": ("u", 2)}
        if self._token:
            choice["restore_token"] = ("s", self._token)
        if self._ask(bus, "SelectSources", "o", session, options=choice) is None:
            return None
        started = self._ask(bus, "Start", "os", session, "", options={}, wait=300)       # the user is reading the question
        if started is None:
            return None
        if not started.get("streams"):
            raise DeviceError(self.REFUSED)
        if started.get("restore_token"):
            self._keep_token(started["restore_token"])
        fd = bus.call(self.PORTAL, self.WHERE, self.CAST, "OpenPipeWireRemote", "oa{sv}", session, {})[0]
        return fd, started["streams"][0][0]


# ----- the state of the computer -----
def _number(path: Path) -> float | None:
    try:
        return float(path.read_text())
    except (OSError, ValueError):
        return None


class Computer:
    """Temperature, load, charge and time without input. Each is read when asked, at most every `every` seconds."""

    CHIPS = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz")

    def __init__(self) -> None:
        self._kept: dict[str, tuple[float, float | None]] = {}
        self._ticks = (0.0, 0.0)
        self._sensor: Path | None | bool = False
        self._bus: Bus | None = None
        self._acpi = None

    def close(self) -> None:
        for part in (self._bus, self._acpi):
            if part:
                part.close()
        self._bus = self._acpi = None

    def ask(self, what: str, every: float = 2.0) -> float | None:
        now = time.monotonic()
        due, value = self._kept.get(what, (0.0, None))
        if now >= due:
            try:
                value = getattr(self, "_" + what)()
            except (OSError, ValueError, DeviceError, AttributeError):
                value = None
            self._kept[what] = now + every, value
        return value

    def _heat(self) -> float | None:
        """Processor temperature in °C."""
        if sys.platform == "win32":
            from .lamps import Acpi
            if self._acpi is None:
                self._acpi = Acpi()
            return self._acpi.read(Acpi.HEAT)
        if self._sensor is False:
            chips = {(p / "name").read_text().strip(): p for p in sorted(Path("/sys/class/hwmon").glob("hwmon*"), reverse=True)}
            self._sensor = next((chips[c] / "temp1_input" for c in self.CHIPS if c in chips), None)
        value = _number(self._sensor) if self._sensor else None
        return value / 1000 if value else None

    def _load(self) -> float | None:
        """0 to 1"""
        if LINUX:
            parts = [float(n) for n in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
            idle, total = parts[3] + parts[4], sum(parts)
        elif sys.platform == "win32":
            import ctypes
            times = (ctypes.c_ulonglong * 3)()
            ctypes.windll.kernel32.GetSystemTimes(*(ctypes.byref(times, 8 * i) for i in range(3)))
            idle, total = float(times[0]), float(times[1] + times[2])
        else:
            return min(1.0, os.getloadavg()[0] / (os.cpu_count() or 1))
        (last_idle, last_total), self._ticks = self._ticks, (idle, total)
        return max(0.0, min(1.0, 1 - (idle - last_idle) / (total - last_total))) if last_total and total > last_total else 0.0

    def _charge(self) -> float | None:
        """0 to 1"""
        if LINUX:
            for item in Path("/sys/class/power_supply").glob("BAT*"):
                value = _number(item / "capacity")
                if value is not None:
                    return min(1.0, value / 100)
            return None
        if sys.platform == "win32":
            import ctypes
            power = (ctypes.c_ubyte * 12)()
            ctypes.windll.kernel32.GetSystemPowerStatus(power)
            return power[2] / 100 if power[2] <= 100 else None
        found = re.search(r"(\d+)%", shell.output("pmset", "-g", "batt") or "")
        return int(found[1]) / 100 if found else None

    def _away(self) -> float | None:
        """Seconds since the last key or movement."""
        if sys.platform == "win32":
            import ctypes
            info = (ctypes.c_uint * 2)(8, 0)
            ctypes.windll.user32.GetLastInputInfo(info)
            return ((ctypes.windll.kernel32.GetTickCount() - info[1]) & 0xFFFFFFFF) / 1000
        if not LINUX:
            import ctypes
            import ctypes.util
            services = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
            services.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
            services.CGEventSourceSecondsSinceLastEventType.argtypes = (ctypes.c_int32, ctypes.c_uint32)
            return services.CGEventSourceSecondsSinceLastEventType(0, 0xFFFFFFFF)
        if self._bus is None:
            self._bus = Bus()
        try:
            return self._bus.call("org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                                  "org.gnome.Mutter.IdleMonitor", "GetIdletime")[0] / 1000
        except (DeviceError, TimeoutError):    # KDE and others; in milliseconds as well there
            return self._bus.call("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver",
                                  "GetSessionIdleTime")[0] / 1000


def can(what: str) -> bool:
    """Whether this computer can offer a sense at all."""
    if what == "sound":
        return sys.platform == "win32" or LINUX and bool(shutil.which("pw-record") or shutil.which("parec"))
    if what in ("heat", "charge"):
        computer = Computer()
        try:
            return computer.ask(what) is not None
        finally:
            computer.close()
    return True
