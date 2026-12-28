"""Which driver sets up which connected device."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import ak820, charge, logitech, razer, via
from .devices import Device
from .driver import Driver


@dataclass(frozen=True)
class Opener:
    """Opens the device's own settings when called."""

    make: Callable[[], Driver]
    battery: bool = False          # worth asking for its charge now and then
    name: str = ""                 # the model, when the USB ids tell it
    settings: bool = True          # False: it can be asked for its battery only

    def __call__(self) -> Driver:
        return self.make()


def openers(found: list[Device]) -> dict[str, Opener]:
    """Address -> a function that opens the device's own settings."""
    boards, unifying, razers, keys = ak820.find(), logitech.find(), razer.find(), via.find()
    charges = charge.find()
    out: dict[str, Opener] = {}
    for device in found:
        address = device.address
        port, _, index = address.partition(":")
        if address in boards:
            node, kind = boards[address]
            out[address] = Opener(lambda node=node, kind=kind: ak820.open_board(node, kind), kind == "receiver",
                                  ak820.NAMES[kind])
        elif address in unifying:
            out[address] = Opener(lambda node=unifying[address]: logitech.Logitech(node), True)
        elif port in unifying and index.isdigit():       # one of the devices behind a receiver
            out[address] = Opener(lambda node=unifying[port], index=int(index): logitech.Logitech(node, index), True)
        elif address in razers:
            out[address] = Opener(lambda node=razers[address]: razer.Razer(node), True)
        elif address in keys and via.listed(keys[address]):
            out[address] = Opener(lambda node=keys[address]: via.Via(node), name=via.listed(keys[address]))
        elif address in charges:
            out[address] = Opener(lambda node=charges[address]: charge.Charge(node), True, settings=False)
    return out
