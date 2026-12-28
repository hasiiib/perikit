"""Finds out whether a receiver belongs to a mouse or a keyboard, from how it sends.

Receivers of the same maker often carry the same name and number, whatever they were sold with. But a
mouse that moves sends more than a hundred reports a second, and a keyboard two for each key. Linux counts
the reports of every USB device for all to read; which key was pressed is neither needed nor known here.
"""
from __future__ import annotations

import re
from collections import deque
from pathlib import Path

TICK_MS = 60
_SPAN = 5                          # ticks looked at together: 0.3 seconds
_FAST, _BURSTS = 25, 2             # reports in that time, and how often, until it is a mouse
_KEYS, _MISS = 6, 3                # presses and releases that came with a report, until it is a keyboard
_FEW = 6                           # reports that one key may cause

USB = Path("/sys/bus/usb/devices")


def count(address: str) -> int | None:
    """How many reports a USB device has sent since it was connected."""
    try:
        return int((USB / address.partition(":")[0] / "urbnum").read_text(encoding="ascii"), 0)
    except (OSError, ValueError):
        return None


class Evidence:
    """What one device showed so far."""

    def __init__(self):
        self._counts: deque[int] = deque(maxlen=_SPAN + 1)
        self._bursts = self._hits = 0
        self.kinds: set[str] = set()

    def tick(self, now: int | None) -> None:
        if now is None:
            return
        if self._counts and now < self._counts[-1]:       # another device on the same port
            self.__init__()
        self._counts.append(now)
        if len(self._counts) > _SPAN and now - self._counts[0] >= _FAST:
            self._bursts += 1
            self._counts.clear()
            self._counts.append(now)
            if self._bursts >= _BURSTS:
                self.kinds.add("mouse")

    def sent(self, now: int | None) -> int:
        """Reports since the last tick but one."""
        return 0 if now is None or not self._counts else now - self._counts[max(0, len(self._counts) - 2)]

    def key(self, now: int | None) -> None:
        """A key went down or up somewhere. Receivers also send now and then by themselves, so one hit says little."""
        sent = self.sent(now)
        if sent > _FEW:                                    # a moving mouse
            return
        self._hits = self._hits + 1 if sent > 0 else max(0, self._hits - _MISS)
        if self._hits >= _KEYS:
            self.kinds.add("keyboard")

    @property
    def kind(self) -> str:
        return "both" if len(self.kinds) == 2 else next(iter(self.kinds), "")


# ----- Windows tells the device of each report -----
_MOVES, _LETTERS = 8, 4
_BUTTON_KEYS = frozenset(range(0x01, 0x08)) | frozenset(range(0xA6, 0xB8)) | {0xFF}     # mouse buttons and media keys


class Reports:
    """The same from Windows, which names the sender of each key and movement."""

    def __init__(self):
        self.moves = 0
        self.letters: set[int] = set()

    def move(self) -> None:
        self.moves += 1

    def key(self, code: int) -> None:
        if code not in _BUTTON_KEYS:
            self.letters.add(code)

    @property
    def kind(self) -> str:
        mouse, keyboard = self.moves >= _MOVES, len(self.letters) >= _LETTERS
        return "both" if mouse and keyboard else "mouse" if mouse else "keyboard" if keyboard else ""


def numbers(path: str) -> str:
    r"""\\?\HID#VID_09DA&PID_0025&MI_01#… -> 09da:0025; Bluetooth writes VID&0109da_PID&a050."""
    found = re.search(r"VID[_&](?:[0-9A-F]{2,4}(?=[0-9A-F]{4}_))?([0-9A-F]{4})[_&]+PID[_&]([0-9A-F]{4})", path, re.I)
    return f"{found[1]}:{found[2]}".lower() if found else ""
