"""Owns the keyboard connection and runs all device work on one background thread."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from PySide6.QtCore import QObject, QTimer, Signal

from .. import packets as p
from ..changes import Change
from ..keyboard import Keyboard, State
from ..storage import BACKUPS, Preferences, backup_path, export_state, first_seen
from ..transport import CONTROL, AccessError, DeviceError, find
from ..travel import TravelReader, open_input

WAITING = "No keyboard connected"
READING = "Reading the keyboard…"
BUSY_MS, HIDDEN_MS, BATTERY_TICKS = 1000, 5000, 60


class Worker(QObject):
    """Runs one job at a time on its own thread and hands the results to the UI thread."""

    _finished = Signal(object, object, object, object)

    def __init__(self, name: str):
        super().__init__()
        self.busy = 0
        self.denied = False          # the last failure was a missing permission
        self._pool = ThreadPoolExecutor(1, thread_name_prefix=name)
        self._finished.connect(self._deliver)

    def _submit(self, work, done, failed) -> None:
        self.busy += 1

        def job():
            try:
                self._finished.emit(done, failed, work(), None)
            except Exception as exc:
                self._finished.emit(done, failed, None, exc)
        self._pool.submit(job)

    def _deliver(self, done, failed, result, error) -> None:
        self.busy -= 1
        if error is None:
            done(result)
            return
        self.denied = isinstance(error, AccessError)
        # A bug must surface in the window, not vanish in a thread.
        failed(str(error) if isinstance(error, (DeviceError, ValueError, OSError)) else f"Unexpected error: {error!r}")


class Session(Worker):
    loaded = Signal()            # a complete fresh state is available
    changed = Signal()           # part of the state changed
    connection = Signal(bool, str)
    message = Signal(str, str)   # text, kind: "", good, bad
    travel_changed = Signal(bool)

    def __init__(self, opener=None, finder=None, preferences: Preferences | None = None,
                 backups: bool = True):
        super().__init__("keyboard")
        self.address: str | None = None   # USB port of the chosen keyboard; None takes the first
        self.state: State | None = None
        self.macros: dict[int, bytes] = {}
        self.preferences = preferences or Preferences()
        self.undo_change: Change | None = None
        self.reader: TravelReader | None = None
        self._board: Keyboard | None = None
        self._path = ""
        self.present = False         # a keyboard is plugged in, ready or not
        self._opener = opener or (lambda: Keyboard.open(self.address))
        self._finder = finder or (lambda: find(self.address))
        self._backups = backups
        self._opening = False
        self._retry = 0
        self._ticks = 0
        self.adopt = lambda _state: None           # live light: a fresh state, and a keyboard that goes away
        self.before_drop = lambda _board: None
        self.own_light = lambda work: work         # wraps work that needs the keyboard's own light
        self.light_back = lambda: None             # and this comes after it
        self._timer = QTimer(self, interval=BUSY_MS)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start()
        self.check()

    def pace(self, hidden: bool) -> None:
        """Look less often while no window is open."""
        self._timer.setInterval(HIDDEN_MS if hidden else BUSY_MS)

    def _tick(self) -> None:
        self.check()
        self._ticks += 1
        board, state = self._board, self.state
        if self._ticks % BATTERY_TICKS == 0 and state and state.battery is not None and not self.busy:
            def done(percent):
                if self.state is state and percent is not None and percent != state.battery:
                    state.battery = percent
                    self.changed.emit()
            self._submit(lambda: board.link.battery, done, lambda _error: None)

    def close(self) -> None:
        self._timer.stop()
        self.stop_travel()
        self._pool.shutdown(wait=True)
        if self._board:
            self._board.close()
            self._board = None

    # ----- connection -----
    def check(self) -> None:
        """Notice plugging and unplugging; opens the board when it appears."""
        path = self._finder().get(CONTROL)
        present = self.present = path is not None
        if self._board is not None and present and path != self._path:
            self._drop()   # another keyboard, or the same one plugged in again
        if not present:
            self._retry = 0
            if self.state is not None or self._board is not None:
                self._drop()
            if not self._opening:
                self.connection.emit(False, WAITING)
        elif self._board is None and not self._opening:
            if self._retry:
                self._retry -= 1
                return
            self._path = path
            self.reload()

    def choose(self, address: str) -> None:
        """Switch to another connected keyboard."""
        if address != self.address:
            self.address, self._retry = address, 0
            if self._board is not None:
                self._drop()
        self.check()

    def try_again(self) -> None:
        self._retry = 0
        self.check()

    def open_again(self) -> None:
        """Start over, because the same keyboard is now taken for another model."""
        if self._board is not None:
            self._drop()
        self.try_again()

    def _drop(self) -> None:
        self._end_reader()
        board, self._board, self.state, self.undo_change = self._board, None, None, None
        if board:
            self.before_drop(board)
            self._pool.submit(board.close)
        self.changed.emit()

    def reload(self) -> None:
        self._opening = True
        self.connection.emit(False, READING)

        def work():
            board = self._board or self._opener()
            try:
                state = board.load()
                macros = {slot: board.macro(slot) for slot in range(p.MACRO_SLOTS)}
                # The AK680 MAX HE has no number in its file name, as in earlier versions.
                name = "first-connect" + ("" if state.model.tested else f"-{state.model.id}")
                if self._backups and not any(BACKUPS.glob(f"{name}-20" + "[0-9]" * 6 + "-*.json")):
                    export_state(backup_path(name), state, macros)
                if not state.model.tested:
                    state.factory = first_seen(state)
            except Exception:
                board.close()
                raise
            return board, state, macros

        def done(result):
            self._opening = False
            self._board, self.state, self.macros = result
            self.adopt(self.state)
            self.undo_change, self.denied = None, False
            self.connection.emit(True, "Connected")
            self.loaded.emit()
            self.changed.emit()

        def failed(error):
            self._opening, self._board, self._retry, self.state = False, None, 4, None
            self.changed.emit()
            self.connection.emit(False, error)
        self._submit(work, done, failed)

    # ----- jobs -----
    def run(self, work, done=None, text: str = "Saved to the keyboard") -> None:
        """Run work(board) in the background, then done(result) on the UI thread."""
        if self._board is None or self.state is None:
            self.message.emit("The keyboard is not connected.", "bad")
            return
        board = self._board
        self.message.emit("Saving…", "")

        def finished(result):
            if self._board is not board:
                return
            if done:
                done(result)
            self.changed.emit()
            self.message.emit(text, "good")

        def failed(error):
            self.message.emit(error, "bad")
            if self._board is board:
                self.reload()  # show what the keyboard really holds
        self._submit(lambda: work(board), finished, failed)

    def apply(self, change: Change, text: str = "Saved to the keyboard", undoing: bool = False) -> None:
        """Send an edit, keeping its inverse for Undo."""
        if self.state is None:
            self.message.emit("The keyboard is not connected.", "bad")
            return
        state = self.state
        change = change.trimmed(state)
        if not change:
            self.message.emit("Nothing to change", "")
            return
        inverse = change.inverse(state)

        # The state is updated up front so that quick edits build on each other.
        change.update(state)
        self.undo_change = None if undoing else inverse
        self.changed.emit()
        self.run(lambda board: change.send(board, state), None, text)

    def undo(self) -> None:
        if self.undo_change:
            self.apply(self.undo_change, "Undone", undoing=True)

    def set_options(self, **values) -> None:
        if self.state is None:
            return
        state = self.state
        options = replace(state.options, **values)
        state.options = options  # updated up front so a second quick change builds on this one

        def work(board):
            board.set_options(options)
            return board.fn_layer(int(options.mac), options.fn_profile)

        def done(fn):
            state.fn = fn
            state.factory.fn.setdefault(int(options.mac), list(fn))
            self.undo_change = None
        self.run(work, done)

    # ----- live travel -----
    def start_travel(self) -> None:
        if self.reader or self._board is None:
            return

        def work(board):
            device = open_input(self.address)
            try:
                board.link.send(p.packet(p.TRAVEL_STREAM, 1))
            except Exception:
                device.close()
                raise
            return device, board.counts_per_mm

        def done(result):
            self.reader = TravelReader(*result)
            self.reader.start()
            self.travel_changed.emit(True)
        self.run(work, done, "Live travel is on. Press any key.")

    def stop_travel(self) -> None:
        if not self.reader:
            return
        self._end_reader()
        if self._board:
            self.run(lambda board: board.link.send(p.packet(p.TRAVEL_STREAM, 0)), None, "Live travel is off")

    def _end_reader(self) -> None:
        if self.reader:
            self.reader.stop()
            self.reader = None
            self.travel_changed.emit(False)
