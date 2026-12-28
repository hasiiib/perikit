"""In-memory devices: a keyboard like board 2255, and an AJ039 V2 mouse."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from perikit import packets as p  # noqa: E402
from perikit.defaults import FN_ENTRIES, KEY_ENTRIES, SWITCH_DEFAULTS  # noqa: E402
from perikit.keyboard import connect  # noqa: E402
from perikit import mouse as m  # noqa: E402
from perikit.transport import DeviceError, Link  # noqa: E402


class FakeBoard:
    def __init__(self, board_id=2255, firmware=0x306, magnetic=True):
        self.firmware, self.magnetic = firmware, magnetic
        self.board_id, self.profile, self.rate = board_id, 0, 1
        self.led = bytes([1, 4, 1, 7, 117, 5, 140])
        self.options = bytes(4)
        self.keys = {(pr, sub): list(KEY_ENTRIES) if sub == 0 else [bytes(4)] * 128
                     for pr in range(4) for sub in range(4)}
        self.fn = {(s, pr): list(FN_ENTRIES[s]) for s in range(2) for pr in range(4)}
        self.columns = {pr: {c: [v] * 128 for c, v in SWITCH_DEFAULTS.items()} for pr in range(4)}
        self.dks = {}
        self.macros = bytearray(b"\xff" * 256 * 64)
        self.macros[:18] = bytes.fromhex("0500049e041e059e051e069e061e2c9e2c1e")
        self.macros[18:256] = bytes(238)
        self.pictures = [bytearray(384) for _ in range(5)]
        self.edge, self.debounce, self.sleep = bytes([1, 2, 3, 7, 9, 8, 7]), 4, bytes(8)
        self.reply = bytes(64)
        self.sent, self.ignore, self.gone, self.closed = [], set(), False, False

    def open(self):
        return connect(Link(self, sleep=lambda _s: None))

    def close(self):
        self.closed = True

    def get_feature(self):
        if self.gone:
            raise DeviceError("gone")
        return self.reply

    def send_feature(self, r):
        if self.gone:
            raise DeviceError("gone")
        assert len(r) == 64
        at = 8 if r[0] in (p.SET_LED, p.GET_LED, p.SET_EDGE, p.GET_EDGE) else 7
        assert r[at] == 0xFF - (sum(r[:at]) & 0xFF), "bad checksum"
        self.sent.append(bytes(r))
        if r[0] in self.ignore:
            return
        answer = self._handle(r)
        if answer is not None:
            self.reply = bytes(answer).ljust(64, b"\0")[:64]

    def _handle(self, r):
        op, data = r[0], bytes(r[8:])
        if op == p.GET_ID:
            return bytes([op]) + self.board_id.to_bytes(4, "little") + b"\0\0" + self.firmware.to_bytes(2, "little")
        if op == p.GET_PROFILE:
            return [op, self.profile]
        if op == p.SET_PROFILE:
            self.profile = r[1]
        elif op == p.GET_RATE:
            return [op, 0, self.rate]
        elif op == p.SET_RATE:
            self.rate = r[2]
        elif op == p.GET_LED:
            return bytes([op]) + self.led
        elif op == p.SET_LED:
            self.led = bytes(r[1:8])
        elif op == p.GET_OPTIONS:
            return bytes([op]) + self.options
        elif op == p.SET_OPTIONS:
            self.options = bytes([r[1], r[2] if r[2] < 2 else self.options[1], r[3], r[4]])
        elif op == p.GET_KEYS:
            assert r[2] == 0xFF
            return b"".join(self.keys[r[1], r[4]])[r[3] * 64:]
        elif op == p.SET_KEYS:
            self.keys[r[1], r[6]][r[2]] = data[:4]
        elif op == p.GET_FN:
            return b"".join(self.fn[r[1], r[2]])[r[4] * 64:]
        elif op == p.SET_FN:
            self.fn[r[1], r[2]][r[3]] = data[:4]
        elif op == p.GET_SWITCH:
            assert self.magnetic, "this board has no magnetic switches"
            if r[1] == p.DKS_ACTIONS:
                return self.dks.get(r[3], bytes(4))
            values = self.columns[self.profile][r[1]]
            wide = r[1] in p.WIDE_COLUMNS
            raw = b"".join(v.to_bytes(2, "little") for v in values) if wide else bytes(values)
            return raw[r[3] * 64:]
        elif op == p.SET_SWITCH:
            assert r[2] == 0 and r[3] < 126
            if r[1] == p.DKS_ACTIONS:
                self.dks[r[3]] = data[:4]
            else:
                wide = r[1] in p.WIDE_COLUMNS
                self.columns[self.profile][r[1]][r[3]] = int.from_bytes(data[:2 if wide else 1], "little")
        elif op == p.GET_MACRO and self.board_id != 2255:
            return self.macros[r[1] * 256 + r[2] * 64:]
        elif op == p.GET_MACRO:  # real firmware: slots are read 512 bytes apart
            return self.macros[r[1] * 512 + r[2] * 64:]
        elif op == p.SET_MACRO:
            assert r[1] < 8, "high macro slots hang the real board"
            start = r[1] * 256 + r[2] * 56
            self.macros[start:start + 56] = data
        elif op == p.SET_PICTURE:
            start = r[3] * 56
            self.pictures[r[1]][start:start + r[4]] = data[:r[4]]
        elif op == p.GET_PICTURE:
            return self.pictures[r[1]][r[3] * 64:]
        elif op == 0x86:
            return [op, self.debounce]
        elif op == 0x06:
            self.debounce = r[1]
        elif op == 0x91:
            return bytes([op]) + bytes(7) + self.sleep
        elif op == 0x11:
            self.sleep = data[:8]
        elif op == p.GET_EDGE:
            return bytes([op]) + self.edge
        elif op == p.SET_EDGE:
            self.edge = bytes(r[1:8])
        elif op != p.TRAVEL_STREAM:
            if op not in (p.SHOW_COLOUR, p.SHOW_BARS):      # colours from the computer; nothing is stored
                raise AssertionError(f"unexpected command {op:#x}")
        return None


class FakeMouse:
    """Answers on the F0 report and mixes in reports of its own, like the real one."""

    def __init__(self, id="20260317180000-AJ39-S203", cable=True):
        self.id, self.cable = id, cable
        self.block = m.build_settings(m.Settings(debounce=6, sensor=1), m.MouseModel("x"))[9:55]
        self.keys = b"".join(e for _, e in m.MODELS.get(id, m.MODELS[m.TESTED]).buttons)
        self.keys = (self.keys + bytes([33, 56, 1, 0, 33, 56, 255, 0])).ljust(56, b"\0")
        self.charge, self.charging = 80, 1
        self.asleep = self.ignore = self.silent = self.closed = False
        self.queue, self.written = [], []

    def open(self):
        mouse = m.Mouse(self, self.cable, "1-2", sleep=lambda _s: None)
        mouse.WAIT = .01
        return mouse

    def close(self):
        self.closed = True

    def read(self, _timeout):
        return self.queue.pop(0) if self.queue else b""

    def write(self, r):
        assert len(r) == 64 and r[0] == 0xF0 and r[2] == 1
        if self.silent:
            return
        command, body = r[1], b""
        if command == m.IDENTIFY:
            body = b"\0" + self.id.encode()
        elif command == m.BATTERY:
            body = bytes([self.charge, self.charging])
        elif command == m.CONFIG:
            body = b"" if self.asleep else b"\0" + self.block
        elif command == m.KEYS:
            body = self.keys
        elif command == m.SET_CONFIG:
            self.written.append(bytes(r))
            if not self.ignore:
                self.block = r[9:55]
                if self.id == m.TESTED:   # this firmware always keeps six levels
                    self.block = self.block[:2] + b"\x06" + self.block[3:]
        elif command == m.SET_KEYS:
            self.written.append(bytes(r))
            assert r[3:5] == bytes([34, 40])
            self.keys = r[8:]
        else:
            raise AssertionError(f"unexpected mouse command {command:#x}")
        self.queue += [bytes([1, 0, 4, 0, 0, 0, 0, 0]), bytes([0xF0, 0xFA, 0xAE]).ljust(64, b"\0"),
                       (bytes([0xF0, command, 0, 0, 0, 0, 0, 0]) + body).ljust(64, b"\0")]
