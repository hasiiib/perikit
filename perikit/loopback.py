"""What Windows is playing, through its own sound interface (WASAPI), as numbers from -1 to 1."""
from __future__ import annotations

import ctypes
import struct
import uuid
from array import array

from .transport import DeviceError


def _id(text: str) -> bytes:
    return uuid.UUID(text).bytes_le


ENUMERATOR, ENUMERATOR_FACE = _id("BCDE0395-E52F-467C-8E3D-C4579291692E"), _id("A95664D2-9614-4F35-A746-DE8DB63617E6")
CLIENT, CAPTURE = _id("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"), _id("C8ADBD64-E71E-48A0-A4DE-185C395CD317")
FLOAT = _id("00000003-0000-0010-8000-00AA00389B71")
LOOPBACK, SILENT = 0x20000, 2


def _call(thing, index: int, kinds: tuple, *values) -> None:
    """Call a method of a COM object by its place in the interface."""
    table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *kinds)(table[index])
    result = method(thing, *values)
    if result < 0:
        raise DeviceError(f"Windows did not let this app read the sound ({result & 0xFFFFFFFF:#010x}).")


def _release(thing) -> None:
    if thing:
        table = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(thing)


def to_mono(raw: bytes, channels: int, size: int, is_float: bool, step: int) -> list[float]:
    """Every `step`-th moment of the recording, all channels mixed. Averages in between, so high notes do not fold down."""
    if is_float:
        values, scale = array("f", raw), 1.0
    elif size == 2:
        values, scale = array("h", raw), 1 / 32768
    else:                                      # 24 bits in 3 or 4 bytes, and 32 bits: the top two bytes are enough
        values, scale = array("h", b"".join(raw[i + size - 2 : i + size] for i in range(0, len(raw) - size + 1, size))), 1 / 32768
    wide = channels * step
    return [sum(values[i : i + wide]) * scale / wide for i in range(0, len(values) - wide + 1, wide)]


def chunks(stopped, rate: int):
    """Lists of about 40 ms at roughly `rate` samples per second, until `stopped` is set."""
    pointer, ole = ctypes.c_void_p, ctypes.OleDLL("ole32")
    ole.CoTaskMemFree.argtypes, ole.CoTaskMemFree.restype = (pointer,), None
    ctypes.windll.ole32.CoInitializeEx(None, 0)
    things = [pointer() for _ in range(4)]
    finder, device, client, capture = things
    layout = pointer()
    started = False
    try:
        ole.CoCreateInstance(ENUMERATOR, None, 23, ENUMERATOR_FACE, ctypes.byref(finder))
        _call(finder, 4, (ctypes.c_int, ctypes.c_int, pointer), 0, 0, ctypes.byref(device))
        _call(device, 3, (ctypes.c_char_p, ctypes.c_ulong, pointer, pointer), CLIENT, 23, None, ctypes.byref(client))
        _call(client, 8, (pointer,), ctypes.byref(layout))
        head = ctypes.string_at(layout, 18)
        tag, channels, hertz, _bytes, block, _bits, extra = struct.unpack("<HHIIHHH", head)
        is_float = tag == 3 or tag == 0xFFFE and extra >= 22 and ctypes.string_at(layout.value + 24, 16) == FLOAT
        _call(client, 3, (ctypes.c_int, ctypes.c_ulong, ctypes.c_longlong, ctypes.c_longlong, pointer, pointer),
              0, LOOPBACK, 2_000_000, 0, layout, None)
        _call(client, 14, (ctypes.c_char_p, pointer), CAPTURE, ctypes.byref(capture))
        _call(client, 10, ())
        started = True
        step = max(1, round(hertz / rate))
        while not stopped.wait(0.04):
            got: list[float] = []
            waiting = ctypes.c_uint()
            _call(capture, 5, (pointer,), ctypes.byref(waiting))
            while waiting.value:
                data, frames, flags = pointer(), ctypes.c_uint(), ctypes.c_ulong()
                _call(capture, 3, (pointer,) * 5, ctypes.byref(data), ctypes.byref(frames), ctypes.byref(flags), None, None)
                if not flags.value & SILENT and frames.value:
                    got += to_mono(ctypes.string_at(data, frames.value * block), channels, block // channels, is_float, step)
                _call(capture, 4, (ctypes.c_uint,), frames.value)
                _call(capture, 5, (pointer,), ctypes.byref(waiting))
            yield got or [0.0] * (rate // 25)      # Windows sends nothing while nothing plays
    finally:
        if started:
            _call(client, 11, ())
        for thing in reversed(things):
            _release(thing)
        if layout:
            ole.CoTaskMemFree(layout)
        ctypes.windll.ole32.CoUninitialize()
