"""Owns the connection to one device that is shown on the general page."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Signal

from ..devices import Device
from ..driver import Driver
from .session import Worker

BATTERY_MS = 60_000


class DeviceSession(Worker):
    loaded = Signal()            # another device, or the same one read again
    changed = Signal()
    message = Signal(str, str)   # text, kind: "", good, bad

    def __init__(self):
        super().__init__("device")
        self.device: Device | None = None
        self.driver: Driver | None = None
        self.status = ""         # why there is no driver
        self._opener = None
        self._timer = QTimer(self, interval=BATTERY_MS)
        self._timer.timeout.connect(self._battery)

    def open(self, device: Device, opener) -> None:
        self.leave()
        self.device, self._opener = device, opener
        self.reload()

    def leave(self) -> None:
        """Let go of the device, so that other programs can use it."""
        driver, self.driver, self.device = self.driver, None, None
        self._timer.stop()
        if driver:
            self._pool.submit(driver.close)

    def close(self) -> None:
        self.leave()
        self._pool.shutdown(wait=True)

    def reload(self) -> None:
        device, opener = self.device, self._opener
        old, self.driver, self.status = self.driver, None, "Reading the device…"
        self.denied = False
        self.loaded.emit()

        def work():
            if old:
                old.close()
            driver = opener()
            try:
                driver.load()
            except Exception:
                driver.close()
                raise
            return driver

        def done(driver):
            if self.device is not device:       # the user went on to something else
                try:
                    self._pool.submit(driver.close)
                except RuntimeError:            # the app is closing
                    driver.close()
                return
            self.driver, self.status = driver, ""
            self._timer.start()
            self.loaded.emit()

        def failed(error):
            if self.device is device:
                self.status = error
                self.loaded.emit()
        self._submit(work, done, failed)

    def _battery(self) -> None:
        driver = self.driver
        if driver and not self.busy:
            self._submit(driver.refresh_battery, lambda _r: self.changed.emit(), lambda _e: None)

    # ----- edits -----
    def run(self, work, text: str, done=None) -> None:
        """Run work(driver) in the background. The page shows the driver's values afterwards."""
        driver = self.driver
        if driver is None:
            return
        self.message.emit("Saving…", "")

        def finished(_result):
            if self.driver is driver:
                if done:
                    done()
                self.message.emit(text, "good")
                self.changed.emit()

        def failed(error):
            if self.driver is driver:
                self.message.emit(error, "bad")
                self.changed.emit()             # the controls go back to what is stored
        self._submit(lambda: work(driver), finished, failed)

    def set_value(self, key: str, value, text: str = "Saved") -> None:
        self.run(lambda driver: driver.set_value(key, value), text)

    def set_keys(self, layer: int, changes: dict[int, bytes], text: str, done=None) -> None:
        self.run(lambda driver: driver.set_keys(layer, changes), text, done)

    def set_colours(self, colours: dict[int, tuple[int, int, int]], done=None) -> None:
        self.run(lambda driver: driver.set_colours(colours), "Key colours saved", done)
