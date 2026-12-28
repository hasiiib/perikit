"""Find HID devices and exchange reports with them.

Linux uses the kernel's hidraw files directly. Windows and macOS go through the
hidapi library, which lists every collection of a device separately.
"""
from __future__ import annotations

import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, RLock

LINUX = sys.platform.startswith("linux")
if LINUX:
    import fcntl
    import select

# USB vendors of the ROYUAN keyboard platform (AJAZZ, Akko, Epomaker, MonsGeek...).
# One USB id stands for many models, so the model always comes from the Identify command.
KEYBOARD_VENDORS = frozenset({
    0x3151, 0x145F, 0x14A5, 0x2EA8, 0x3121, 0x3299, 0x331A, 0x374A, 0x379A, 0x38A9, 0x38EE,
    0x391D, 0x3984, 0x39A8, 0x39AB, 0x046A, 0x54AB, 0x0DB0, 0x0461})
CONTROL, INPUT = "control", "input"   # what a node of such a keyboard is for
SYSFS = Path("/sys/class/hidraw")
GAP = 0.012


class DeviceError(RuntimeError):
    """Something went wrong talking to a device; the text is user-facing."""


class AccessError(DeviceError):
    """The system does not let this user open the device yet."""


def _ioctl(number: int, size: int) -> int:
    return 3 << 30 | size << 16 | ord("H") << 8 | number


@dataclass(frozen=True)
class Collection:
    """One top-level HID collection: what it is, and the reports it takes."""

    page: int
    usage: int
    feature: int = 0      # bytes of the feature report without a number, 0 if there is none


@dataclass(frozen=True)
class Node:
    """One openable HID interface."""

    path: str
    address: str          # USB port such as 1-4.3, or vendor:product:serial
    interface: int
    vendor: int
    product: int
    collections: tuple[Collection, ...] = ()
    name: str = ""
    serial: str = ""
    bus: int = 3          # 3 USB, 5 Bluetooth

    def has(self, page: int, usage: int) -> bool:
        return any((c.page, c.usage) == (page, usage) for c in self.collections)


def parse_descriptor(raw: bytes) -> tuple[Collection, ...]:
    """The top-level collections of a HID report descriptor."""
    out: list[list[int]] = []
    page = size = count = depth = at = 0
    numbered = False
    usage: int | None = None
    while at < len(raw):
        prefix = raw[at]
        length = (0, 1, 2, 4)[prefix & 3]
        value, tag = int.from_bytes(raw[at + 1 : at + 1 + length], "little"), prefix & 0xFC
        at += 1 + length
        if prefix == 0xFE:                       # long item: skip it
            at += (value & 0xFF) + 1 if length else 2
        elif tag == 0x04:
            page = value
        elif tag == 0x08 and usage is None:
            usage = value
        elif tag == 0x74:
            size = value
        elif tag == 0x94:
            count = value
        elif tag == 0x84:
            numbered = True
        elif tag == 0xA0:
            if not depth:
                numbered = False
                out.append([usage >> 16 if usage and usage > 0xFFFF else page, (usage or 0) & 0xFFFF, 0])
            depth += 1
        elif tag == 0xC0:
            depth -= 1
        elif tag == 0xB0 and out and not numbered:
            out[-1][2] += size * count // 8
        if tag in (0x80, 0x90, 0xA0, 0xB0, 0xC0):   # main items use up the usages
            usage = None
    return tuple(Collection(*item) for item in out)


_listing, _listed = Lock(), (0.0, [])


def nodes() -> list[Node]:
    if LINUX:
        return _hidraw_nodes()
    global _listed                 # listing through hidapi is slow, and many parts of the app ask
    with _listing:
        if time.monotonic() - _listed[0] > 1.5 or not _listed[0]:
            _listed = time.monotonic(), _hidapi_nodes()
        return _listed[1]


def _hidraw_nodes() -> list[Node]:
    found = []
    for item in sorted(SYSFS.glob("hidraw*")):
        try:
            uevent = (item / "device" / "uevent").read_text(errors="replace")
            real = os.path.realpath(item / "device")
            descriptor = (item / "device" / "report_descriptor").read_bytes()
        except OSError:
            continue
        if re.search(r"HID_PHYS=\S+/input\d+:\d+$", uevent, re.M):
            continue                                 # a device behind a receiver, reached through the receiver
        ids = re.search(r"HID_ID=0003:([0-9A-F]{8}):([0-9A-F]{8})", uevent)
        place = re.search(r"/([^/:]+):\d+\.(\d+)/", real)
        if ids and place:
            text = dict(line.split("=", 1) for line in uevent.splitlines() if "=" in line)
            found.append(Node(f"/dev/{item.name}", place[1], int(place[2]), int(ids[1], 16), int(ids[2], 16),
                              parse_descriptor(descriptor), text.get("HID_NAME", "").strip(),
                              text.get("HID_UNIQ", "")))
    return found


def _hidapi_nodes() -> list[Node]:
    import hid

    found = []
    for item in hid.enumerate():
        vendor, product, serial = item["vendor_id"], item["product_id"], item.get("serial_number") or ""
        path = item["path"]
        found.append(Node(path.decode(errors="surrogateescape") if isinstance(path, bytes) else path,
                          f"{vendor:04x}:{product:04x}:{serial}", item.get("interface_number", -1), vendor, product,
                          (Collection(item.get("usage_page", 0), item.get("usage", 0)),),
                          (item.get("product_string") or "").strip(), serial,
                          5 if item.get("bus_type") == 2 else 3))
    return found


def keyboards() -> dict[str, dict[str, str]]:
    """Address -> {CONTROL: path, INPUT: path} for every board that may speak the ROYUAN protocols."""
    boards: dict[str, dict[str, str]] = {}
    spare: dict[str, str] = {}
    for node in nodes():
        if node.vendor not in KEYBOARD_VENDORS or not node.collections:
            continue
        first = node.collections[0]
        if (first.page, first.usage) == (0xFFFF, 2):
            boards.setdefault(node.address, {})[CONTROL] = node.path
        elif (first.page, first.usage) == (0xFFFF, 1) and first.feature == 64:
            spare[node.address] = node.path          # some boards use usage 1 for settings
        elif node.has(0xFFFF, 1):
            boards.setdefault(node.address, {})[INPUT] = node.path
            if not LINUX:                            # hidapi does not tell which of the two it is
                spare.setdefault(node.address, node.path)
    for address, path in spare.items():
        boards.setdefault(address, {}).setdefault(CONTROL, path)
    return {address: board for address, board in boards.items() if CONTROL in board}


def find(address: str | None = None) -> dict[str, str]:
    """The nodes of the chosen keyboard, or of the first one."""
    boards = keyboards()
    return boards.get(address) or next(iter(boards.values()), {})


def open_device(path: str, what: str = "keyboard"):
    return Hidraw(path, what) if LINUX else Hidapi(path, what)


class Hidraw:
    def __init__(self, path: str, what: str = "keyboard"):
        self.what = what
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC | os.O_NONBLOCK)
        except PermissionError as exc:
            raise AccessError(f"Linux does not let this app open the {what} yet.") from exc
        except OSError as exc:
            raise DeviceError(f"Could not open the {what}: {exc.strerror}.") from exc
        try:  # replies carry no sender, so two programs would read each other's answers
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.close()
            raise DeviceError(f"The {what} is in use by another window of this app. Close it first.") from exc

    def send_feature(self, report: bytes, number: int = 0) -> None:
        """`report` comes without its number; most of these devices do not use one."""
        buffer = bytearray(bytes([number]) + report)
        try:
            fcntl.ioctl(self.fd, _ioctl(0x06, len(buffer)), buffer)
        except OSError as exc:
            raise DeviceError(f"The {self.what} did not accept a command ({exc.strerror}).") from exc

    def send_numbered(self, report: bytes) -> None:
        """For devices whose reports begin with their number."""
        self.send_feature(report[1:], report[0])

    def get_feature(self, size: int = 64) -> bytes:
        buffer = bytearray(size + 1)
        try:
            fcntl.ioctl(self.fd, _ioctl(0x07, len(buffer)), buffer)
        except OSError as exc:
            raise DeviceError(f"The {self.what} did not answer ({exc.strerror}).") from exc
        return bytes(buffer[1:])

    def read(self, timeout: float) -> bytes:
        try:
            if not select.select([self.fd], [], [], timeout)[0]:
                return b""
            return os.read(self.fd, 64)
        except OSError as exc:
            raise DeviceError(f"The {self.what} was disconnected.") from exc

    def write(self, report: bytes) -> None:
        try:
            os.write(self.fd, report)
        except OSError as exc:
            raise DeviceError(f"The {self.what} did not accept a command ({exc.strerror}).") from exc

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


class Hidapi:
    """The same calls as Hidraw, on Windows and macOS."""

    def __init__(self, path: str, what: str = "keyboard"):
        import hid

        self.what = what
        self.device = hid.device()
        try:
            self.device.open_path(path.encode(errors="surrogateescape"))
        except OSError as exc:
            hint = (" On a Mac, allow Perikit in System Settings › Privacy & Security › Input Monitoring."
                    if sys.platform == "darwin" else " Close other keyboard or mouse software and try again.")
            raise DeviceError(f"Could not open the {what}.{hint}") from exc

    def _checked(self, call, *args):
        try:
            result = call(*args)
        except (OSError, ValueError) as exc:
            raise DeviceError(f"The {self.what} was disconnected.") from exc
        if isinstance(result, int) and result < 0:
            raise DeviceError(f"The {self.what} did not accept a command.")
        return result

    def send_feature(self, report: bytes, number: int = 0) -> None:
        self._checked(self.device.send_feature_report, bytes([number]) + report)

    def send_numbered(self, report: bytes) -> None:
        self.send_feature(report[1:], report[0])

    def get_feature(self, size: int = 64) -> bytes:
        reply = bytes(self._checked(self.device.get_feature_report, 0, size + 1))
        if not reply:
            raise DeviceError(f"The {self.what} did not answer.")
        return reply[1:].ljust(size, b"\0")

    def read(self, timeout: float) -> bytes:
        return bytes(self._checked(self.device.read, 64, max(1, round(timeout * 1000))))

    def write(self, report: bytes) -> None:
        self._checked(self.device.write, report)

    def close(self) -> None:
        self.device.close()


class Link:
    """Paced command channel: one request at a time with the gap the board needs."""

    def __init__(self, device, sleep=time.sleep):
        self.device, self._sleep = device, sleep
        self._mine = RLock()           # live colours come from another thread

    def stream(self, report: bytes) -> None:
        """Send without waiting for the board, or skip it while a question is being answered."""
        if self._mine.acquire(blocking=False):
            try:
                self.device.send_feature(report)
            finally:
                self._mine.release()

    def send(self, report: bytes, settle: float = 0.0) -> None:
        with self._mine:
            self._sleep(GAP)
            self.device.send_feature(report)
            if settle:
                self._sleep(settle)

    def ask(self, report: bytes) -> bytes:
        with self._mine:
            self.send(report)
            self._sleep(GAP)
            return self.device.get_feature()

    def wait(self, seconds: float) -> None:
        self._sleep(seconds)

    def close(self) -> None:
        self.device.close()


class RelayLink(Link):
    """The same command channel through the 2.4 GHz receiver, which passes packets on."""

    STATUS, TARGET, RELEASE = 0xF7, 0xF6, 0xFC

    def __init__(self, device, sleep=time.sleep):
        super().__init__(device, sleep)
        self._chosen, self._streamed = False, 0.0

    def stream(self, report: bytes) -> None:
        now = time.monotonic()
        if self._chosen and now - self._streamed >= 0.06:      # the radio takes no more
            self._streamed = now
            super().stream(report)

    def _raw(self, *head: int) -> None:
        report = bytearray(64)
        report[: len(head)] = bytes(head)
        report[7] = 0xFF - (sum(report[:7]) & 0xFF)
        self._sleep(GAP)
        self.device.send_feature(bytes(report))
        self._sleep(GAP)

    def status(self) -> bytes | None:
        """The receiver's own state, or None when this is not a receiver."""
        with self._mine:
            self._raw(self.STATUS)
            s = self.device.get_feature()
        return s if s[1] <= 100 and 1 <= s[6] <= 3 and all(s[i] < 2 for i in (0, 3, 5)) else None

    @property
    def battery(self) -> int | None:
        s = self.status()
        return s[1] if s and s[6] & 1 and not s[3] and s[1] else None

    def _wait_for(self, index: int) -> None:
        for _ in range(40):
            s = self.status()
            if s and s[3]:
                raise DeviceError("The keyboard is asleep or switched off. Press a key on it.")
            if s and s[index]:
                return
            self._sleep(GAP)
        self._chosen = False
        raise DeviceError("The keyboard did not answer over the wireless receiver. Press a key on it and try again.")

    def send(self, report: bytes, settle: float = 0.0) -> None:
        with self._mine:
            self._wait_for(5)
            if not self._chosen:
                self._raw(self.TARGET, 10)      # everything after this goes to the keyboard
                self._chosen = True
            self.device.send_feature(report)
            self._sleep(max(settle, 0.07))

    def ask(self, report: bytes) -> bytes:
        with self._mine:
            self.send(report)
            self._wait_for(0)
            self._raw(self.RELEASE)
            return self.device.get_feature()
