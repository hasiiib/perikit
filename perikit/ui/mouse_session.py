"""Owns the mouse connection: settings, buttons and battery."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Signal

from .. import mouse as m
from ..storage import BACKUPS, backup_path, write_json
from .session import BUSY_MS, HIDDEN_MS, Worker

READING = "Reading the mouse…"
BATTERY_SECONDS, SYNC_SECONDS = 60, 4


class MouseSession(Worker):
    loaded = Signal()
    changed = Signal()
    message = Signal(str, str)   # text, kind: "", good, bad

    def __init__(self, opener=m.Mouse.open, finder=m.find, backups: bool = True):
        super().__init__("mouse")
        self.state: m.MouseState | None = None
        self.address: str | None = None
        self.status = ""             # why there is no state
        self.watching = False        # the mouse page is open
        self._mouse: m.Mouse | None = None
        self._place = None
        self._opener, self._finder, self._backups = opener, finder, backups
        self._opening, self._retry, self._ticks = False, 0, 0
        self._timer = QTimer(self, interval=BUSY_MS)
        self._timer.timeout.connect(self.check)

    def start(self) -> None:
        self._timer.start()
        self.check()

    def pace(self, hidden: bool) -> None:
        """Look less often while no window is open."""
        self._timer.setInterval(HIDDEN_MS if hidden else BUSY_MS)

    def close(self) -> None:
        self._timer.stop()
        self._pool.shutdown(wait=True)
        if self._mouse:
            self._mouse.close()
            self._mouse = None

    # ----- connection -----
    def check(self) -> None:
        place = self._finder()
        if place != self._place:
            self._drop()
            self._place, self._retry = place, 0
            self.address = place[0] if place else None
            self.changed.emit()
        if not place or self._opening:
            return
        if self._mouse is None:
            if self._retry:
                self._retry -= 1
            else:
                self._open()
            return
        self._ticks += 1
        if self.busy:
            return
        if self._ticks % BATTERY_SECONDS == 0:
            self._refresh(False)
        elif self.watching and self.state.cable and self._ticks % SYNC_SECONDS == 0:
            self._refresh(True)      # follows the DPI button; a wireless mouse is left to sleep

    def try_again(self) -> None:
        self._retry = 0
        self.check()

    def _drop(self) -> None:
        mouse, self._mouse, self.state, self.status = self._mouse, None, None, ""
        if mouse:
            self._pool.submit(mouse.close)

    def _open(self) -> None:
        self._opening, place = True, self._place
        if not self.status:
            self.status = READING
        self.changed.emit()

        def work():
            mouse = self._opener()
            try:
                state = mouse.load()
                name = f"first-connect-mouse-{state.id}"
                if state.model and self._backups and not any(BACKUPS.glob(f"{name}-*.json")):
                    write_json(backup_path(name), m.dumped(state))
            except Exception:
                mouse.close()
                raise
            return mouse, state

        def done(result):
            self._opening = False
            if place != self._place:
                self._pool.submit(result[0].close)
                return
            self._mouse, self.state = result
            self.status, self._ticks, self.denied = "", 0, False
            self.loaded.emit()
            self.changed.emit()

        def failed(error):
            self._opening, self._retry, self.status = False, 4, error
            self.changed.emit()
        self._submit(work, done, failed)

    def _refresh(self, everything: bool) -> None:
        mouse, state = self._mouse, self.state
        before = (state.settings, list(state.buttons))

        def work():
            battery = mouse.battery()
            return battery, mouse.settings() if everything and state.model else None

        def done(result):
            if self.state is not state:
                return
            (state.battery, state.charging), settings = result
            if settings and (state.settings, state.buttons) == before:
                state.settings = settings
            self.changed.emit()
        # A wireless mouse may be asleep; the last known charge stays on screen.
        self._submit(work, done, lambda _error: None)

    # ----- edits -----
    def _run(self, work, text: str) -> None:
        mouse = self._mouse
        self.message.emit("Saving…", "")

        def failed(error):
            self.message.emit(error, "bad")
            if self._mouse is mouse:
                self._drop()         # read again what the mouse really holds
                self._retry = 0
                self.check()
        self._submit(lambda: work(mouse), lambda _r: self.message.emit(text, "good"), failed)

    def set_settings(self, settings: m.Settings, text: str = "Saved in the mouse") -> None:
        if not self.state or not self.state.model or settings == self.state.settings:
            return
        try:
            m.build_settings(settings, self.state.model)
        except ValueError as exc:
            self.message.emit(str(exc), "bad")
            return
        self.state.settings = settings  # updated up front so quick edits build on each other
        self.changed.emit()
        self._run(lambda mouse: mouse.set_settings(settings), text)

    def set_buttons(self, buttons: list[bytes], text: str = "Saved in the mouse") -> None:
        if not self.state or not self.state.model or buttons == self.state.buttons:
            return
        self.state.buttons = list(buttons)
        self.changed.emit()
        self._run(lambda mouse: mouse.set_buttons(buttons), text)
