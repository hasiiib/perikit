"""A small D-Bus client: enough to ask the Linux desktop for things, also on a background thread.

Qt's own D-Bus classes cannot send unsigned numbers from Python, which the screen
sharing dialog of the desktop insists on.
"""
from __future__ import annotations

import os
import re
import select
import socket
import struct
import time

from .transport import DeviceError

CALL, RETURN, ERROR, SIGNAL = 1, 2, 3, 4
PATH, INTERFACE, MEMBER, ERROR_NAME, REPLY, TARGET, SENDER, SIGNATURE, FDS = range(1, 10)
_FIXED = {"y": ("B", 1), "b": ("I", 4), "n": ("h", 2), "q": ("H", 2), "i": ("i", 4), "u": ("I", 4), "x": ("q", 8), "t": ("Q", 8),
          "d": ("d", 8), "h": ("I", 4)}
_ALIGN = {"a": 4, "s": 4, "o": 4, "g": 1, "v": 1, "(": 8, "{": 8}


def split(signature: str) -> list[str]:
    """"a{sv}u" -> ["a{sv}", "u"]"""
    out, at = [], 0
    while at < len(signature):
        end = at
        while signature[end] == "a":
            end += 1
        depth = 0
        while True:
            depth += (signature[end] in "({") - (signature[end] in ")}")
            end += 1
            if not depth:
                break
        out.append(signature[at:end])
        at = end
    return out


def pack(kind: str, value, out: bytearray) -> None:
    """Append one value. A variant is given as (signature, value)."""
    code = kind[0]
    size = _FIXED[code][1] if code in _FIXED else _ALIGN[code]
    out += bytes(-len(out) % size)
    if code in _FIXED:
        out += struct.pack("<" + _FIXED[code][0], value)
    elif code in "so":
        raw = value.encode()
        out += struct.pack("<I", len(raw)) + raw + b"\0"
    elif code == "g":
        out += bytes([len(value)]) + value.encode() + b"\0"
    elif code == "v":
        pack("g", value[0], out)
        pack(value[0], value[1], out)
    elif code == "a":
        at = len(out)
        out += bytes(4)
        inner = kind[1:]
        out += bytes(-len(out) % (_FIXED[inner[0]][1] if inner[0] in _FIXED else _ALIGN[inner[0]]))
        start = len(out)
        for item in value.items() if inner[0] == "{" else value:
            pack(inner, item, out)
        out[at : at + 4] = struct.pack("<I", len(out) - start)
    else:
        for part, item in zip(split(kind[1:-1]), value, strict=True):
            pack(part, item, out)


def unpack(kind: str, raw: bytes, at: int, order: str = "<"):
    """(value, position after it). Variants come as their plain value."""
    code = kind[0]
    size = _FIXED[code][1] if code in _FIXED else _ALIGN[code]
    at += -at % size
    if code in _FIXED:
        value = struct.unpack_from(order + _FIXED[code][0], raw, at)[0]
        return (bool(value) if code == "b" else value), at + size
    if code in "so":
        length = struct.unpack_from(order + "I", raw, at)[0]
        return raw[at + 4 : at + 4 + length].decode(errors="replace"), at + 5 + length
    if code == "g":
        return raw[at + 1 : at + 1 + raw[at]].decode(), at + 2 + raw[at]
    if code == "v":
        inner, at = unpack("g", raw, at, order)
        return unpack(inner, raw, at, order)
    if code == "a":
        length, at = struct.unpack_from(order + "I", raw, at)[0], at + 4
        inner, items = kind[1:], []
        at += -at % (_FIXED[inner[0]][1] if inner[0] in _FIXED else _ALIGN[inner[0]])
        end = at + length
        while at < end:
            item, at = unpack(inner, raw, at, order)
            items.append(item)
        return (dict(items) if inner[0] == "{" else items), at
    items = []
    for part in split(kind[1:-1]):
        item, at = unpack(part, raw, at, order)
        items.append(item)
    return tuple(items), at


class Bus:
    """One connection. Not for use by several threads at once."""

    def __init__(self, system: bool = False):
        address = (os.environ.get("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/run/dbus/system_bus_socket") if system else
                   os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path=/run/user/{os.getuid()}/bus")
        found = re.search(r"unix:(path|abstract)=([^,;]+)", address)
        if not found:
            raise DeviceError("This desktop has no message bus.")
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._raw, self._fds, self._serial, self._signals = b"", [], 0, []
        try:
            self._socket.settimeout(5)
            self._socket.connect(("\0" if found[1] == "abstract" else "") + found[2])
            self._socket.sendall(b"\0AUTH EXTERNAL " + str(os.getuid()).encode().hex().encode() + b"\r\n")
            self._line()
            self._socket.sendall(b"NEGOTIATE_UNIX_FD\r\n")
            self._line()
            self._socket.sendall(b"BEGIN\r\n")
            self.name = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello")[0]
        except (OSError, DeviceError) as exc:
            self.close()
            raise DeviceError("The desktop did not answer.") from exc

    def __enter__(self):
        return self

    def __exit__(self, *_error) -> None:
        self.close()

    def _line(self) -> None:
        answer = b""
        while not answer.endswith(b"\r\n"):
            piece = self._socket.recv(1)
            if not piece:
                raise DeviceError("The desktop closed the connection.")
            answer += piece
        if not answer.startswith((b"OK", b"AGREE")):
            raise DeviceError("The desktop refused the connection.")

    def close(self) -> None:
        self._socket.close()
        for fd in self._fds:
            os.close(fd)
        self._fds = []

    def call(self, target: str, path: str, interface: str, member: str, signature: str = "", *values, timeout: float = 5) -> list:
        """The values a method returns. A file descriptor among them now belongs to the caller."""
        self._serial += 1
        serial, body = self._serial, bytearray()
        for kind, value in zip(split(signature), values, strict=True):
            pack(kind, value, body)
        fields = [(PATH, ("o", path)), (INTERFACE, ("s", interface)), (MEMBER, ("s", member)), (TARGET, ("s", target))]
        if signature:
            fields.append((SIGNATURE, ("g", signature)))
        head = bytearray(b"l" + bytes([CALL, 0, 1]) + struct.pack("<II", len(body), serial))
        pack("a(yv)", fields, head)
        head += bytes(-len(head) % 8)
        try:
            self._socket.sendall(bytes(head + body))
        except OSError as exc:
            raise DeviceError("The desktop closed the connection.") from exc
        end = time.monotonic() + timeout
        while True:
            kind, about, answer = self._next(end)
            if about.get(REPLY) == serial:
                if kind == ERROR:
                    raise DeviceError(str(answer[0]) if answer else about.get(ERROR_NAME, "The desktop refused this."))
                return answer
            if kind == SIGNAL:
                self._signals.append((about, answer))

    def listen(self, rule: str) -> None:
        self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", rule)

    def signal(self, path: str, member: str, timeout: float, stopped=lambda: False) -> list | None:
        """Wait for one signal. None when `stopped` says so; the time limit is an error."""
        end = time.monotonic() + timeout
        while True:
            for i, (about, answer) in enumerate(self._signals):
                if about.get(PATH) == path and about.get(MEMBER) == member:
                    del self._signals[i]
                    return answer
            try:
                kind, about, answer = self._next(min(end, time.monotonic() + 0.3))
            except TimeoutError:
                if stopped():
                    return None
                if time.monotonic() >= end:
                    raise DeviceError("The desktop did not answer in time.") from None
                continue
            if kind == SIGNAL:
                self._signals.append((about, answer))

    def _next(self, end: float) -> tuple[int, dict, list]:
        while (message := self._message()) is None:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self._socket], [], [], left)[0]:
                raise TimeoutError("The desktop did not answer in time.")
            try:
                piece, fds, _flags, _from = socket.recv_fds(self._socket, 65536, 8)
            except OSError as exc:
                raise DeviceError("The desktop closed the connection.") from exc
            self._fds += fds
            if not piece:
                raise DeviceError("The desktop closed the connection.")
            self._raw += piece
        return message

    def _message(self) -> tuple[int, dict, list] | None:
        raw = self._raw
        if len(raw) < 16:
            return None
        order = "<" if raw[:1] == b"l" else ">"
        size, _serial, fields = struct.unpack_from(order + "III", raw, 4)
        start = 16 + fields + (-(16 + fields) % 8)
        if len(raw) < start + size:
            return None
        about, _at = unpack("a(yv)", raw, 12, order)
        about, body, at, answer = dict(about), raw[start : start + size], 0, []
        self._raw = raw[start + size :]
        for kind in split(about.get(SIGNATURE, "")):
            value, at = unpack(kind, body, at, order)
            answer.append(self._fds.pop(0) if kind == "h" and self._fds else value)
        return raw[1], about, answer
