"""Shows key presses, clicks and wheel steps, to find keys that fail or fire twice."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from .. import actions
from ..keycodes import usage_of
from ..system import keyboard_places
from .board import Board, Cap
from .widgets import button, label, panel, row

DOUBLE_MS = 60          # nobody presses the same key again this fast
WORKING, HELD = (46, 92, 66), (255, 133, 82)


class Tester(QWidget):
    def __init__(self, kind: str, places=None):
        super().__init__()
        self.kind = kind
        self.counts: dict = {}
        self.fast: dict = {}
        self.held: set = set()
        self._last: dict = {}
        self._running = False
        self.text = label("", "muted")
        self.warning = label("", "bad", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        top = row(label("Test the keys" if kind == "keyboard" else "Test the mouse", "heading"), self.text, None,
                  button("Start over", self.reset))
        layout.addLayout(top)
        if kind == "keyboard":
            self.board = Board()
            self.board.set_places(places or keyboard_places())
            self.board.selecting = False
            self.board.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            layout.addWidget(self.board, 1)
        else:
            self.board = None
            self.values = {}
            grid = QGridLayout()
            for i, name in enumerate(("Left", "Right", "Middle", "Back", "Forward", "Wheel up", "Wheel down")):
                self.values[name] = label("0", "count")
                grid.addWidget(panel(label(name, "muted"), self.values[name]), i // 4, i % 4)
            box = QHBoxLayout()
            box.addLayout(grid, 1)
            layout.addLayout(box)
            layout.addStretch(1)
        layout.addWidget(self.warning)
        self.refresh()

    def set_places(self, places) -> None:
        self.board.set_places(places)
        self.refresh()

    # ----- listening -----
    def start(self) -> None:
        if not self._running:
            self._running = True
            QApplication.instance().installEventFilter(self)

    def stop(self) -> None:
        if self._running:
            self._running = False
            self.held.clear()
            QApplication.instance().removeEventFilter(self)

    def reset(self) -> None:
        for store in (self.counts, self.fast, self.held, self._last):
            store.clear()
        self.refresh()

    def pressed(self, name, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.held.add(name)
        self.counts[name] = self.counts.get(name, 0) + 1
        if (now - self._last.get(name, -9)) * 1000 < DOUBLE_MS:
            self.fast[name] = self.fast.get(name, 0) + 1
        self._last[name] = now
        self.refresh()

    def released(self, name) -> None:
        self.held.discard(name)
        self.refresh()

    def eventFilter(self, _watched, event):
        kind = event.type()
        if self.kind == "keyboard":
            if kind == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if kind not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
                return False
            usage = usage_of(event.nativeScanCode(), event.nativeVirtualKey())
            if usage is not None and not event.isAutoRepeat():
                down = kind == QEvent.Type.KeyPress
                if down and usage not in self.held:        # the same event reaches several widgets
                    self.pressed(usage)
                elif not down and usage in self.held:
                    self.released(usage)
            return True
        # Window events come first and only once, so clicks are not counted twice.
        if not _watched.isWindowType():
            return False
        names = {Qt.MouseButton.LeftButton: "Left", Qt.MouseButton.RightButton: "Right", Qt.MouseButton.MiddleButton: "Middle",
                 Qt.MouseButton.BackButton: "Back", Qt.MouseButton.ForwardButton: "Forward"}
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and event.button() in names:
            self.pressed(names[event.button()])
        elif kind == QEvent.Type.MouseButtonRelease and event.button() in names:
            self.released(names[event.button()])
        elif kind == QEvent.Type.Wheel and event.angleDelta().y():
            name = "Wheel up" if event.angleDelta().y() > 0 else "Wheel down"
            self.counts[name] = self.counts.get(name, 0) + 1
            self.refresh()
        return False

    def refresh(self) -> None:
        if self.board:
            self.board.set_caps({k.slot: Cap(k.label, str(n) if (n := self.counts.get(k.slot)) else "",
                                             colour=HELD if k.slot in self.held else WORKING if n else None)
                                 for k in self.board.keys})
            found = sum(k.slot in self.counts for k in self.board.keys)
            names = {k.slot: k.label for k in self.board.keys}
            others = [actions.USAGES.get(usage, str(usage)) for usage in self.counts if usage not in names]
            self.text.setText(f"{found} of {sum(k.slot > 0 for k in self.board.keys)} keys answered. " + (
                f"Not in the drawing, but working: {', '.join(others[:6])}" if others else "Press every key; it turns green when it works."))
        else:
            for name, field in self.values.items():
                field.setText(str(self.counts.get(name, 0)))
            self.text.setText("Click and scroll anywhere in this window.")
            names = {}
        self.warning.setText("Fired twice within 60 ms, which often means a worn switch: " + ", ".join(
            f"{names.get(k, k)} ({n}×)" for k, n in self.fast.items()) if self.fast else "")
