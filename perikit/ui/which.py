"""Watches uncertain receivers while the window is open, until they show whether they are a mouse or a keyboard."""
from __future__ import annotations

import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from .. import transport, which

WORKS = transport.LINUX or sys.platform == "win32"


class Which(QObject):
    found = Signal(str, str)       # address, kind

    def __init__(self, window, parent=None):
        super().__init__(parent)
        self._window = window      # gives the window whose keys count
        self._devices: dict[str, object] = {}
        self._others: list[str] = []
        self._told: dict[str, str] = {}
        self._before: dict[str, int | None] = {}      # reports of the others at the last tick
        self._handle = self._raw = None
        self._timer = QTimer(self, interval=which.TICK_MS)
        self._timer.timeout.connect(self._tick)

    def watch(self, uncertain: list, others: list) -> None:
        """`others`: connected devices whose kind is known. Keys that come from them prove nothing."""
        self._others = [d.address for d in others if d.link == "USB"]
        places = {d.address: d for d in uncertain}
        self._devices = {a: self._devices.get(a) or (which.Evidence() if transport.LINUX else which.Reports()) for a in places}
        self._told = {a: kind for a, kind in self._told.items() if a in places}
        if not self._devices or not WORKS:
            self.stop()
        elif not self._timer.isActive() and self._window().isVisible():
            self._start(places)
        if self._raw:
            self._raw.places = {f"{d.vendor:04x}:{d.product:04x}": self._devices[d.address] for d in uncertain}

    def _start(self, places: dict) -> None:
        self._timer.start()
        if transport.LINUX:
            self._handle = self._window().windowHandle()
            if self._handle:
                self._handle.installEventFilter(self)
        elif self._raw is None:
            self._raw = RawInput(int(self._window().winId()))
            QApplication.instance().installNativeEventFilter(self._raw)

    def stop(self) -> None:
        self._timer.stop()
        if self._handle:
            self._handle.removeEventFilter(self)
        if self._raw:
            QApplication.instance().removeNativeEventFilter(self._raw)
            self._raw.close()
        self._handle = self._raw = None

    def _tick(self) -> None:
        if not self._window().isVisible():
            self.stop()
            return
        for address, evidence in self._devices.items():
            if transport.LINUX:
                evidence.tick(which.count(address))
            self._tell(address, evidence.kind)
        if transport.LINUX:
            self._before = {a: which.count(a) for a in self._others}

    def eventFilter(self, _object, event) -> bool:
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and not event.isAutoRepeat():
            if not any((which.count(a) or 0) > (then or 0) for a, then in self._before.items()):
                for address, evidence in self._devices.items():
                    evidence.key(which.count(address))
                    self._tell(address, evidence.kind)
        return False

    def _tell(self, address: str, kind: str) -> None:
        if kind and self._told.get(address) != kind:
            self._told[address] = kind
            self.found.emit(address, kind)


class RawInput(QAbstractNativeEventFilter):
    """Windows sends a copy of all keys and movements with the device they come from (WM_INPUT)."""

    MESSAGE, HEADER, PATH, MOUSE, KEYBOARD = 0x00FF, 0x10000005, 0x20000007, 0, 1

    def __init__(self, window: int):
        super().__init__()
        self.places: dict[str, which.Reports] = {}
        self._names: dict[int, str] = {}
        self._register(window, 0x100)              # also while another window has the focus

    def _register(self, window: int, flags: int) -> bool:
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT), ("flags", wintypes.DWORD), ("window", wintypes.HWND)]
        entries = (Entry * 2)(Entry(1, 2, flags, window or None), Entry(1, 6, flags, window or None))
        return bool(ctypes.windll.user32.RegisterRawInputDevices(entries, 2, ctypes.sizeof(Entry)))

    def close(self) -> None:
        self._register(0, 1)                       # RIDEV_REMOVE

    def _name(self, handle: int) -> str:
        import ctypes
        if handle not in self._names:
            text, size = ctypes.create_unicode_buffer(512), ctypes.c_uint(512)
            got = ctypes.windll.user32.GetRawInputDeviceInfoW(ctypes.c_void_p(handle), self.PATH, text, ctypes.byref(size))
            self._names[handle] = which.numbers(text.value) if 0 < got < 512 else ""
        return self._names[handle]

    def nativeEventFilter(self, _kind, message):
        import ctypes
        from ctypes import wintypes
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == self.MESSAGE:
            raw, size = ctypes.create_string_buffer(128), ctypes.c_uint(128)
            header = 24 if ctypes.sizeof(ctypes.c_void_p) == 8 else 16
            got = ctypes.windll.user32.GetRawInputData(ctypes.c_void_p(msg.lParam), 0x10000003, raw, ctypes.byref(size), header)
            if 0 < got <= 128:
                self.read(raw.raw[:got], header)
        return False, 0

    def read(self, raw: bytes, header: int) -> None:
        reports = self.places.get(self._name(int.from_bytes(raw[8:16] if header == 24 else raw[8:12], "little")))
        if reports is None:
            return
        kind, body = int.from_bytes(raw[:4], "little"), raw[header:]
        if kind == self.MOUSE and any(body[12:20]):                                         # lLastX, lLastY
            reports.move()
        elif kind == self.KEYBOARD and not body[2] & 1:                                     # not a release
            reports.key(int.from_bytes(body[6:8], "little"))
