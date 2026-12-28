"""Macro events and the byte format the keyboard stores them in."""
from __future__ import annotations

from dataclasses import dataclass, replace

from .actions import USAGES
from .packets import MACRO_BYTES

MAX_STREAM = 4 * 56 - 2 - 2  # four pages, minus the repeat count and a terminator
MOUSE = {0xF0: "Left click", 0xF1: "Right click", 0xF2: "Middle click",
         0xF3: "Mouse back", 0xF4: "Mouse forward"}


@dataclass(frozen=True)
class Step:
    """One press or release, followed by a wait in milliseconds."""

    code: int
    pressed: bool
    delay: int = 20

    @property
    def label(self) -> str:
        return USAGES.get(self.code) or MOUSE.get(self.code) or f"0x{self.code:02X}"


@dataclass(frozen=True)
class Macro:
    repeat: int = 1
    steps: tuple[Step, ...] = ()


def encode(macro: Macro) -> bytes:
    if not 1 <= macro.repeat <= 0xFFFF:
        raise ValueError("Repeat must be from 1 to 65535.")
    if not macro.steps:
        return bytes(MACRO_BYTES)
    stream = bytearray()
    for step in macro.steps:
        if step.code not in USAGES and step.code not in MOUSE:
            raise ValueError(f"Key code {step.code} cannot be used in a macro.")
        if not 0 <= step.delay <= 0xFFFF:
            raise ValueError("Delays must be from 0 to 65535 ms.")
        down = 0x80 if step.pressed else 0
        if 1 <= step.delay <= 127:
            stream += bytes([step.code, down | step.delay])
        else:
            stream += bytes([step.code, down]) + step.delay.to_bytes(2, "little")
    if len(stream) > MAX_STREAM:
        raise ValueError(f"This macro is too long: {len(stream)} of {MAX_STREAM} bytes. "
                         "Remove some steps.")
    return (macro.repeat.to_bytes(2, "little") + bytes(stream)).ljust(MACRO_BYTES, b"\0")


def decode(blob: bytes) -> Macro:
    """Read a stored macro; empty or erased slots give a macro without steps."""
    steps, at = [], 2
    while at + 1 < len(blob):
        code, info = blob[at], blob[at + 1]
        if code not in USAGES and code not in MOUSE:
            break
        delay, at = info & 0x7F, at + 2
        if not delay:
            if at + 1 >= len(blob):
                break
            delay, at = blob[at] | blob[at + 1] << 8, at + 2
        steps.append(Step(code, bool(info & 0x80), delay))
    if not steps:
        return Macro()
    return Macro(max(1, blob[0] | blob[1] << 8), tuple(steps))


_PLAIN = {name.lower(): usage for usage, name in USAGES.items() if len(name) == 1}
_SHIFTED = dict(zip('!@#$%^&*()_+{}|:"~<>?', "1234567890-=[]\\;'`,./"))


def type_text(text: str, delay: int = 20) -> tuple[Step, ...]:
    """Steps that type text on a US layout."""
    steps: list[Step] = []
    for char in text:
        shift = char.isupper() or char in _SHIFTED
        usage = {" ": 44, "\n": 40, "\t": 43}.get(char) or _PLAIN.get(_SHIFTED.get(char, char).lower())
        if usage is None:
            raise ValueError(f"“{char}” cannot be typed on a US layout.")
        if shift:
            steps.append(Step(225, True, delay))
        steps += [Step(usage, True, delay), Step(usage, False, delay)]
        if shift:
            steps.append(Step(225, False, delay))
    return tuple(steps)


def with_delay(macro: Macro, delay: int) -> Macro:
    return replace(macro, steps=tuple(replace(s, delay=delay) for s in macro.steps))
