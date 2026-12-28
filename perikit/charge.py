"""The battery of wireless mice and keyboards whose receivers can only be asked for that.

Two kinds of receivers, used by many brands:
  * CompX (VGN, VXE, ATK, Attack Shark, Dareu, Pulsar, Hator, Endorfy...): report 08, 17 bytes.
  * The small receivers of office and budget mice (A4Tech, Fantech, Ugreen, HP...): report B5, 8 bytes.
The questions are read-only. They come from BatteryHub (github.com/krisgfx9/Wireless-Device-Battery-Monitor, GPL-3.0).
"""
from __future__ import annotations

import time

from . import known
from .driver import Driver
from .transport import DeviceError, Node, nodes, open_device

COMPX, SMALL = (0xFF02, 0x02), (0xFFB5, 0x01)
_COMPX = frozenset({0x3554, 0x373B, 0x3710, 0x260D, 0x379A, 0x3738, 0x3299, 0x25AA, 0x35BB})
_SMALL = frozenset({0x1EA7, 0x32C2, 0x276D, 0x09DA, 0x2B89, 0x03F0, 0x145F, 0x1956, 0x17EF, 0x046A, 0x056E, 0x3285, 0x3938, 0x3044,
                    0x2717, 0x339B})
ONLINE, LEVEL = 0x03, 0x04


def find() -> dict[str, Node]:
    """Address -> the interface that knows the battery."""
    out = {}
    for node in nodes():
        if node.bus == 3 and (node.vendor in _COMPX and node.has(*COMPX) or node.vendor in _SMALL and node.has(*SMALL)):
            row = known.entry(node.vendor, node.product)
            if node.has(*SMALL) or not row or row.kind != "keyboard":      # CompX keyboards use another language
                out[node.address] = node
    return out


def checksum(report: bytes) -> int:
    return (0x55 - sum(report[:16])) & 0xFF


class Charge(Driver):
    def __init__(self, node: Node, device=None):
        super().__init__()
        self.node, self.name = node, node.name
        self.device = device or open_device(node.path, "receiver")

    def close(self) -> None:
        self.device.close()

    def _replies(self, question: bytes, seconds: float):
        while self.device.read(0):                 # old news
            pass
        self.device.write(question)
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            if reply := self.device.read(left):
                yield bytes(reply)

    def _compx(self, command: int) -> bytes | None:
        question = bytes([0x08, command]).ljust(16, b"\0")
        return next((r for r in self._replies(question + bytes([checksum(question)]), .5)
                     if len(r) >= 17 and r[:2] == question[:2] and r[16] == checksum(r)), None)

    def peek(self) -> tuple[int | None, bool]:
        if self.node.has(*COMPX):
            online = self._compx(ONLINE)
            reply = self._compx(LEVEL) if online is None or online[6] else None
            if reply is None or reply[6] > 100:
                raise DeviceError("The device is asleep.")
            return reply[6], bool(reply[7])
        for r in self._replies(bytes([0xB5, 0x05]).ljust(8, b"\0"), 1.2):
            level = r[6] if r[:4] == b"\xB5\x05\x94\x04" else r[7] if r[:2] == b"\xB5\x67" else 0
            if len(r) == 8 and 0 < level <= 100:
                return level, False                # these do not tell whether they charge
        raise DeviceError("The receiver did not answer.")
