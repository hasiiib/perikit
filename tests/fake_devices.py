"""In-memory devices of the other brands. Each checks the packets it gets."""
from fake_board import FakeBoard
from perikit import ak820, packets as p, via
from perikit.defaults import FN_ENTRIES, KEY_ENTRIES
from perikit.keyboard import connect
from perikit.transport import Collection, Link, Node


def node(vendor, product, *collections, interface=0, name="", serial=""):
    return Node("x", "1-1", interface, vendor, product, tuple(Collection(*c) for c in collections), name, serial)


class FakeClassic(FakeBoard):
    """The older ROYUAN command set. Board 1694 is the AJAZZ AK820 MAX."""

    def __init__(self, board_id=1694, takes_single_keys=True):
        super().__init__(board_id, 0x200, False)
        self.single = takes_single_keys
        self.tables = {i: list(KEY_ENTRIES) for i in range(4)}
        self.fns = {i: list(FN_ENTRIES[0]) for i in range(4)}
        self.flags, self.bulk = bytearray([0x10, 7, 9]), {}
        self.led = bytes([1, 5, 1, 7, 117, 5, 140])

    def _handle(self, r):
        op, data = r[0], bytes(r[8:])
        for kind, one, get, whole in ((self.tables, 0x13, 0x89, 0x09), (self.fns, 0x15, 0x90, 0x10)):
            if op == get:
                return b"".join(kind[r[1]])[r[2] * 64:]
            if op == one:
                if self.single:
                    kind[r[1]][r[2]] = data[:4]
                return None
            if op == whole:
                raw = bytearray(b"".join(kind[r[1]]))
                raw[r[4] * 56 : r[4] * 56 + 56] = data[: max(0, len(raw) - r[4] * 56)]
                kind[r[1]] = p.split_entries(bytes(raw))
                return None
        if op == 0x80:
            return [op, 5, 1]
        if op == 0x85:
            return [op, self.profile]
        if op == 0x05:
            self.profile = r[1]
        elif op == 0x86:
            return bytes([op, 0]) + self.flags
        elif op == 0x06:
            self.flags = bytearray(r[2:5])
        elif op == 0x91:
            return [op, 0, self.debounce]
        elif op == 0x11:
            self.debounce = r[2]
        elif op == 0x92:
            return bytes([op]) + self.sleep
        elif op == 0x12:
            self.sleep = data[:8]
        elif op == 0x16:
            start = r[1] * 256 + r[2] * 56
            self.macros[start:start + 56] = data
        elif op == p.SET_PICTURE:
            self.pictures[0][r[4] * 56 : r[4] * 56 + 56] = data[: max(0, 384 - r[4] * 56)]
        else:
            return super()._handle(r)
        return None


class FakeReceiver:
    """A 2.4 GHz receiver in front of a keyboard."""

    def __init__(self, board):
        self.board, self.reply, self.target, self.waiting = board, bytes(64), False, False

    def open(self):
        return connect(Link(self, sleep=lambda _s: None))

    def close(self):
        self.board.close()

    def send_feature(self, r):
        if r[0] == 0xF7:
            self.reply = bytes([int(self.waiting), 63, 0, 0, 0, 1, 1]).ljust(64, b"\0")
        elif r[0] == 0xF6:
            assert r[1] == 10
            self.target = True
        elif r[0] == 0xFC:
            self.reply, self.waiting = self.board.get_feature(), False
        elif self.target:
            self.board.send_feature(r)
            self.waiting = True
        # Before it is told where to send packets, the receiver keeps silent.

    def get_feature(self):
        return self.reply


class FakeVia:
    """A QMK keyboard with VIA protocol 12: two rows, light and two macros."""

    def __init__(self, protocol=12):
        self.protocol, self.queue = protocol, []
        self.light = {(3, 1): [120], (3, 2): [2], (3, 3): [100], (3, 4): [0, 255]}
        self.saved, self.macros, self.closed = 0, bytearray(b"hi\0" + bytes(253)), False
        self.layers, self.keys = 4, {}

    def close(self):
        self.closed = True

    def read(self, _timeout):
        return self.queue.pop(0) if self.queue else b""

    def write(self, message):
        assert len(message) == 33 and message[0] == 0
        m = bytearray(message[1:])
        c = m[0]
        if c == via.VERSION:
            m[1:3] = self.protocol.to_bytes(2, "big")
        elif c == via.LAYERS:
            m[1] = self.layers
        elif c == via.GET_KEYS:
            at, size = m[1] << 8 | m[2], m[3]
            m[4 : 4 + size] = bytes(b for i in range(at // 2, (at + size + 1) // 2 + 1)
                                    for b in self.keys.get(i, 4).to_bytes(2, "big"))[at % 2 : at % 2 + size]
        elif c == via.GET_KEY:
            m[4:6] = self.keys.get(self.place(m), 4).to_bytes(2, "big")
        elif c == via.SET_KEY:
            self.keys[self.place(m)] = m[4] << 8 | m[5]
        elif c == via.MACRO_COUNT:
            m[1] = 2
        elif c == via.MACRO_SIZE:
            m[1:3] = (256).to_bytes(2, "big")
        elif c == via.GET_MACROS:
            at, size = m[1] << 8 | m[2], m[3]
            m[4 : 4 + size] = self.macros[at : at + size]
        elif c == via.SET_MACROS:
            at, size = m[1] << 8 | m[2], m[3]
            self.macros[at : at + size] = m[4 : 4 + size]
        elif c == via.GET_LIGHT and (m[1], m[2]) in self.light:
            value = self.light[m[1], m[2]]
            m[3 : 3 + len(value)] = bytes(value)
        elif c == via.SET_LIGHT and (m[1], m[2]) in self.light:
            self.light[m[1], m[2]] = list(m[3 : 3 + len(self.light[m[1], m[2]])])
        elif c == via.SAVE_LIGHT:
            self.saved += 1
        else:
            m[0] = 0xFF
        self.queue += [b"\x99" * 32, bytes(m)]          # something unrelated first

    def place(self, m):
        return (m[1] * self.rows + m[2]) * self.cols + m[3]


class FakeHidpp:
    """A Logitech mouse behind a receiver, as device number 2."""

    FEATURES = {0x0005: 3, 0x1004: 4, 0x2201: 5, 0x8060: 6, 0x2121: 7, 0x2110: 8, 0x8100: 9, 0x40A0: 0}

    def __init__(self):
        self.dpi, self.rate, self.wheel, self.shift, self.mode = 800, 1, 0, [2, 15], 1
        self.queue, self.closed, self.asleep = [], False, False

    def close(self):
        self.closed = True

    def read(self, _timeout):
        return self.queue.pop(0) if self.queue else b""

    def write(self, r):
        assert len(r) == 20 and r[0] == 0x11
        index, place, function, d = r[1], r[2], r[3] >> 4, r[4:]
        if index != 2 or self.asleep:
            self.queue.append(bytes([0x10, index, 0x8F, place, r[3], 8, 0]))
            return
        name, out = b"G304 Wireless", b""
        if place == 0:
            out = bytes([self.FEATURES.get(d[0] << 8 | d[1], 0)]) if function == 0 else bytes([4, 2, d[2]])
        elif place == 3:
            out = [bytes([len(name)]), name[d[0] : d[0] + 16], bytes([3])][function]
        elif place == 4:
            out = bytes([72, 8, 1])
        elif place == 5:
            if function == 3:
                assert self.mode == 2, "the mouse follows its own memory"
                self.dpi = d[1] << 8 | d[2]
            out = (bytes([0, 0, 200, 0xE0, 50, 12000 >> 8, 12000 & 255, 0, 0]) if function == 1
                   else bytes([0]) + self.dpi.to_bytes(2, "big") + b"\3\x20")
        elif place == 6:
            if function == 2:
                self.rate = d[0]
            out = bytes([0x8B]) if function == 0 else bytes([self.rate])
        elif place == 7:
            self.wheel = d[0] if function == 2 else self.wheel
            out = bytes([self.wheel])
        elif place == 8:
            self.shift = list(d[:2]) if function == 1 else self.shift
            out = bytes(self.shift)
        elif place == 9:
            self.mode = d[0] if function == 1 else self.mode
            out = bytes([self.mode])
        self.queue += [bytes([0x11, 1, 4, 0]).ljust(20, b"\0"), (bytes([0x11, index, place, r[3]]) + out).ljust(20, b"\0")]


class FakeRazer:
    """Answers on transaction number 3F only, and needs a moment for each answer."""

    def __init__(self):
        self.dpi, self.rate, self.level, self.effect, self.idle = 1600, 2, 128, [3, 0, 0, 0, 0, 0, 0], 300
        self.reply, self.busy, self.closed = bytes(90), 0, False

    def close(self):
        self.closed = True

    def send_feature(self, r):
        check = 0
        for b in r[2:88]:
            check ^= b
        assert len(r) == 90 and r[88] == check
        out, d, call = bytearray(r), r[8:88], (r[6], r[7])
        answer = None
        if r[1] != 0x3F:
            self.reply, self.busy = bytes([4]) + r[1:], 0
            return
        if call == (0, 0x81):
            answer = [1, 2]
        elif call == (0, 0x85):
            answer = [self.rate]
        elif call == (0, 5):
            self.rate, answer = d[0], []
        elif call == (4, 0x85):
            answer = [1, *self.dpi.to_bytes(2, "big") * 2]
        elif call == (4, 5):
            self.dpi, answer = d[1] << 8 | d[2], []
        elif call == (7, 0x80):
            answer = [0, 204]
        elif call == (7, 0x84):
            answer = [0, 1]
        elif call == (7, 0x83):
            answer = self.idle.to_bytes(2, "big")
        elif call == (7, 3):
            self.idle, answer = d[0] << 8 | d[1], []
        elif call == (0x0F, 0x84) and d[1] == 4:
            answer = [1, 4, self.level]
        elif call == (0x0F, 4) and d[1] == 4:
            self.level, answer = d[2], []
        elif call == (0x0F, 0x82) and d[1] == 4:
            answer = [1, 4, *self.effect]
        elif call == (0x0F, 2) and d[1] == 4:
            self.effect, answer = list(d[2:9]), []
        out[0] = 5 if answer is None else 2
        out[8 : 8 + len(answer or [])] = bytes(answer or [])
        self.reply, self.busy = bytes(out), 1

    def get_feature(self, size):
        assert size == 90
        if self.busy:
            self.busy -= 1
            return b"\1" + self.reply[1:]
        return self.reply


class FakeAK820Pro:
    """Cable: keeps what each upload carried and answers with its byte sum."""

    def __init__(self, bad_sums=0):
        self.bad, self.step, self.left, self.data = bad_sums, None, 0, b""
        self.stored, self.reply, self.saves, self.closed = {}, bytes(64), 0, False

    def close(self):
        self.closed = True

    def send_feature(self, r):
        assert len(r) == 64
        if self.left:
            self.left -= 1
            self.data += r
            self.reply = r
            return
        assert r[0] == 4, "data without a command"
        self.reply = r
        if r[1] == 0x02:
            total = sum(self.data) + (1 if self.bad > 0 else 0)
            self.bad -= 1
            self.reply = bytes([4, 2, 0, 0]) + (total & 0xFFFF).to_bytes(2, "little") + bytes(58)
            self.stored[self.step], self.data = self.data, b""
        elif r[1] == 0xF0:
            self.saves += 1
        elif r[1] in (0x13, 0x28, 0x17, 0x11, 0x27, 0x23, 0x15):
            self.step = r[1]
            self.left = r[2] if r[1] == 0x17 else r[8] | r[9] << 8 if r[1] != 0x15 else r[8]
            assert self.left
        else:
            assert r[1] in (0x18, 0x19)

    def get_feature(self):
        return self.reply


class FakeAK820Radio:
    """The AK820 Pro's receiver: 32-byte frames that are echoed."""

    def __init__(self):
        self.stored, self.queue, self.closed = {}, [], False

    def close(self):
        self.closed = True

    def write(self, r):
        assert len(r) == 33 and r[0] == 0 and r[32] == sum(r[1:32]) & 0xFF
        order, size, chunk = r[1:4]
        if chunk == 0:
            self.stored[order] = b""
        self.stored[order] += r[4 : 4 + size]
        reply = bytearray(r[1:])
        if order == 0x20:
            reply[3] = 55
        self.queue += [b"\x07" * 32, bytes(reply)]

    def read(self, _timeout):
        return self.queue.pop(0) if self.queue else b""


class FakeAK820:
    """EVision board: config, keys and colours that can be read back."""

    def __init__(self):
        self.config = bytearray(29)
        self.config[1:9] = bytes([6, 3, 1, 0, 0, 10, 20, 30])
        self.config[10], self.config[22] = 0x77, 3
        self.factory = bytearray(384)
        for slot, usage in ((s, u) for u, s in ak820.SLOTS.items() if u):
            at = ak820.MATRIX[slot] * 3
            self.factory[at : at + 3] = bytes([0x20, 1 << usage - 224, 0] if usage >= 224 else [0x20, 0, usage])
        self.keys, self.light = bytearray(self.factory), bytearray(384)
        self.open_, self.queue, self.closed, self.refuse = False, [], False, False

    def close(self):
        self.closed = True

    def read(self, _timeout):
        return self.queue.pop(0) if self.queue else b""

    def write(self, r):
        assert len(r) == 64 and r[0] == 4 and r[1] | r[2] << 8 == sum(r[3:]) & 0xFFFF
        command, size, at = r[3], r[4], r[5] | r[6] << 8
        blocks = {5: self.config, 6: self.config, 7: self.factory, 8: self.keys, 9: self.keys, 10: self.light, 11: self.light}
        reply = bytearray(r)
        if command in (1, 2):
            self.open_ = command == 1
        elif command in (6, 9, 11):
            assert self.open_
            if self.refuse:
                reply[7] = 0xFF
            else:
                blocks[command][at : at + size] = r[8 : 8 + size]
        else:
            reply[8 : 8 + size] = blocks[command][at : at + size]
        self.queue += [bytes([1, 0, 4]), bytes(reply)]
