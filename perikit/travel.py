"""Live key travel: a reader thread for the keyboard's analog input reports."""
from __future__ import annotations

from threading import Event, Thread

from .packets import parse_travel
from .transport import INPUT, DeviceError, find, open_device


def open_input(address: str | None = None):
    path = find(address).get(INPUT)
    if not path:
        raise DeviceError("The live travel input was not found.")
    return open_device(path)


class TravelReader(Thread):
    """Keeps the newest travel of each key slot, in 0.01 mm, in `values`."""

    def __init__(self, device, counts_per_mm: int = 100):
        super().__init__(daemon=True)
        self._scale = 100 / counts_per_mm
        self.values: dict[int, int] = {}
        self.error = ""
        self._device, self._stop_event = device, Event()

    def run(self) -> None:
        try:
            while not self._stop_event.is_set():
                sample = parse_travel(self._device.read(0.1))
                if sample:
                    self.values[sample[0]] = round(sample[1] * self._scale)
        except DeviceError as exc:
            self.error = str(exc)
        finally:
            self._device.close()

    def stop(self) -> None:
        self._stop_event.set()
        if self.is_alive():
            self.join(1)
