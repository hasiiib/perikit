"""Mouse settings on one page: DPI levels, buttons, and the rest."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QMessageBox, QScrollArea, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import mouse as m, system
from .device_page import TEST, ComputerPanel
from .mouse_session import MouseSession
from .tester import Tester
from .widgets import ActionButton, Choice, Title, ValueSlider, battery_bar, button, label, panel, restyle, row


class Level(QWidget):
    """One DPI level: choose it, or change its value."""

    chosen = Signal(int)
    edited = Signal(int, int)

    def __init__(self, index: int):
        super().__init__()
        self.index = index
        self.pick = button(str(index + 1), lambda: self.chosen.emit(index), "level",
                           f"Use level {index + 1}")
        self.pick.setCheckable(True)
        self.pick.setStyleSheet(f"border-left: 4px solid {m.LEVEL_COLOURS[index]};")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName(f"DPI of level {index + 1}")
        self.box = QSpinBox()
        self.box.setSuffix(" DPI")
        self.box.setSingleStep(m.DPI_STEP)
        self.box.setFixedWidth(92)
        self.box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.box.setAccessibleName(f"DPI of level {index + 1}")
        self.box.setKeyboardTracking(False)
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(self._done)
        self.box.editingFinished.connect(self._typed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for widget in (self.pick, self.slider, self.box):
            layout.addWidget(widget)
        self._saved = 0

    def show_value(self, dpi: int, active: bool, top: int) -> None:
        self._saved = dpi
        self.pick.setChecked(active)
        if self.slider.isSliderDown() or self.box.hasFocus() and self.box.lineEdit().isModified():
            return
        for widget in (self.slider, self.box):
            widget.blockSignals(True)
        self.slider.setRange(1, top // m.DPI_STEP)
        self.box.setRange(m.DPI_STEP, top)
        self.slider.setValue(round(dpi / m.DPI_STEP))
        self.box.setValue(dpi)
        for widget in (self.slider, self.box):
            widget.blockSignals(False)

    def _slid(self, value: int) -> None:
        self.box.setValue(value * m.DPI_STEP)
        if not self.slider.isSliderDown():
            self._done()

    def _typed(self) -> None:
        self.box.setValue(max(m.DPI_STEP, round(self.box.value() / m.DPI_STEP) * m.DPI_STEP))
        self._done()

    def _done(self) -> None:
        if self.box.value() != self._saved:
            self.edited.emit(self.index, self.box.value())


class MousePage(QWidget):
    back = Signal()

    def __init__(self, session: MouseSession, title=lambda _address, name: name):
        super().__init__()
        self.setObjectName("page")
        self.session, self._title = session, title
        self._built = None
        self.name = Title()
        self.battery = QHBoxLayout()
        self._gauge = None
        self.tabs = Choice([("Settings", 0), (TEST, 1)], name="tab")
        self.tabs.changed.connect(self.open_tab)
        header = row(button("‹ Devices", self.back.emit), self.name, self.tabs, None, self.battery,
                     spacing=10)

        self.count = Choice([(str(i), i) for i in range(1, m.LEVELS + 1)])
        self.count.changed.connect(lambda n: self._save(m.with_level(self._settings, count=n)))
        self.levels = [Level(i) for i in range(m.LEVELS)]
        for level in self.levels:
            level.chosen.connect(lambda i: self._save(replace(self._settings, active=i + 1)))
            level.edited.connect(self._dpi)
        self.count_row = QWidget()
        inner = row(label("Levels"), self.count, None)
        inner.setContentsMargins(0, 0, 0, 0)
        self.count_row.setLayout(inner)
        dpi = panel(label("DPI", "heading"), self.count_row, *self.levels,
                    label("The DPI button on the mouse steps through these levels. "
                          "Its light shows the colour of the level.", "muted", True), None)

        self.grid = QGridLayout()
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(1, 1)
        buttons = panel(label("Buttons", "heading"), self.grid, None)
        self.actions: list[ActionButton | None] = []

        self.rate = Choice([(f"{hz} Hz", code) for code, hz in m.RATES.items() if hz != 250])
        self.rate.changed.connect(lambda code: self._save(replace(self._settings, rate=code)))
        self.rate_hint = label("", "muted", True)
        self.light = QComboBox()
        self.light.activated.connect(lambda i: self._save(replace(self._settings, light=i)))
        self.light_row = QWidget()
        inner = row(label("Light"), self.light, None)
        inner.setContentsMargins(0, 0, 0, 0)
        self.light_row.setLayout(inner)
        self.wheel = Choice([("Normal", 0), ("Reversed", 1)])
        self.wheel.changed.connect(lambda v: self._save(replace(self._settings, reverse_wheel=v)))
        self.wake = Choice([("Click", 0), ("Move or click", 1)])
        self.wake.changed.connect(lambda v: self._save(
            replace(self._settings, wake_light=v << 4 | self._settings.wake_light & 15)))
        self.sleep = ValueSlider("Sleep after", 0, 60, lambda v: f"{v} min" if v else "Never", 1,
                                 "The mouse sleeps to save its battery when it is not used")
        self.sleep.committed.connect(lambda v: self._save(replace(self._settings, sleep=v)))
        self.info = label("", "muted", True)
        general = panel(
            label("Polling rate", "heading"), row(self.rate, None), self.rate_hint,
            self.light_row, row(label("Wheel"), self.wheel, None),
            label("Power", "heading"), self.sleep, row(label("Wake by"), self.wake, None), None,
            self.info, row(button("Factory settings…", self._factory), None))
        self.computer = ComputerPanel(self._message, (system.REVERSED,))
        middle = QVBoxLayout()
        middle.setSpacing(12)
        middle.addWidget(buttons, 1)
        middle.addWidget(self.computer)
        host = QWidget()
        host.setObjectName("page")
        body = QHBoxLayout(host)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        body.addWidget(dpi, 5)
        body.addLayout(middle, 4)
        body.addWidget(general, 4)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(host)
        self.tester = Tester("mouse")
        self.stack = QStackedWidget()
        self.stack.addWidget(area)
        self.stack.addWidget(self.tester)
        self.status = label("", "status")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self.status)
        self._clear = QTimer(self, singleShot=True, interval=5000)
        self._clear.timeout.connect(lambda: self._message("", ""))
        session.changed.connect(self.refresh)
        session.message.connect(self._message)

        self.open_tab(0)

    def open_tab(self, index: int) -> None:
        self.tabs.set_value(index)
        self.stack.setCurrentIndex(index)
        self._listen()

    def _listen(self) -> None:
        self.tester.start() if self.stack.currentIndex() and self.isVisible() else self.tester.stop()

    @property
    def _settings(self) -> m.Settings:
        return self.session.state.settings

    def showEvent(self, event) -> None:
        self.session.watching = True
        super().showEvent(event)
        self._listen()

    def hideEvent(self, event) -> None:
        self.session.watching = False
        self.tester.stop()
        super().hideEvent(event)

    def _build(self, state: m.MouseState) -> None:
        """Rows and lists that depend on the model."""
        self._built = state.id
        while self.grid.count():
            self.grid.takeAt(0).widget().deleteLater()
        self.actions = []
        for i, (name, own) in enumerate(state.model.buttons):
            self.grid.addWidget(label(name), i, 0)
            fixed = i == 0 or own == m.DPI_LOOP and not state.model.dpi_button
            if fixed:
                self.grid.addWidget(label("Always left click" if i == 0 else "Next DPI level", "muted"), i, 1)
                self.actions.append(None)
                continue
            choose = ActionButton(m.GROUPS, m.name)
            choose.setAccessibleName(f"{name} button")
            choose.changed.connect(lambda entry, i=i: self._button(i, entry))
            self.grid.addWidget(choose, i, 1)
            self.actions.append(choose)
        self.count_row.setVisible(not state.model.fixed_levels)
        self.light.clear()
        self.light.addItems(state.model.lights)
        self.light_row.setVisible(len(state.model.lights) > 1)

    def refresh(self) -> None:
        state = self.session.state
        self.setEnabled(bool(state and state.model))
        if not state or not state.model:
            return
        if self._built != state.id:
            self._build(state)
        s = state.settings
        self.name.setText(self._title(self.session.address, state.model.name))
        gauge = (state.battery, state.charging)
        if gauge != self._gauge:
            self._gauge = gauge
            while self.battery.count():
                self.battery.takeAt(0).widget().deleteLater()
            if state.battery is not None:
                self.battery.addWidget(battery_bar(*gauge))
        self.count.set_value(s.count)
        for level in self.levels:
            level.setVisible(level.index < s.count)
            level.show_value(s.dpi[level.index], level.index + 1 == s.active, state.model.dpi_max)
        for choose, entry in zip(self.actions, state.buttons):
            if choose:
                choose.set_entry(entry)
        self.rate.set_value(s.rate)
        self.rate.setVisible(not state.cable)
        self.rate_hint.setText("On the cable the mouse always runs at 1000 Hz. Connect it with the "
                               "2.4 GHz receiver to change this." if state.cable
                               else "Lower rates make the battery last longer.")
        self.light.setCurrentIndex(s.light if s.light < self.light.count() else -1)
        self.wheel.set_value(s.reverse_wheel)
        self.wake.set_value(s.wake_light >> 4)
        self.sleep.set_value(s.sleep)
        self.info.setText("Settings stay in the mouse after this app closes."
                          + ("" if state.id == m.TESTED else "\nThis model has not been tested."))

    def _save(self, settings: m.Settings) -> None:
        self.session.set_settings(settings)
        self.refresh()

    def _dpi(self, index: int, value: int) -> None:
        dpi = list(self._settings.dpi)
        dpi[index] = value
        self._save(replace(self._settings, dpi=tuple(dpi)))

    def _button(self, index: int, entry: bytes) -> None:
        buttons = list(self.session.state.buttons)
        buttons[index] = entry
        self.session.set_buttons(buttons, f"{self.session.state.model.buttons[index][0]} button: {m.name(entry)}")

    def _factory(self) -> None:
        if self._ask():
            keep = self._settings
            # Lift-off, sensor and debounce are not shown here, so they stay as they are.
            self.session.set_settings(replace(
                m.Settings(), lift_off=keep.lift_off, sensor=keep.sensor, debounce=keep.debounce, fast=keep.fast))
            self.session.set_buttons([own for _, own in self.session.state.model.buttons], "Factory settings restored")

    def _ask(self) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, "Factory settings", "Restore the mouse's factory settings?",
                          QMessageBox.StandardButton.Cancel, self)
        box.setInformativeText("DPI levels, buttons, light and power settings go back to their first values.")
        go = box.addButton("Restore", QMessageBox.ButtonRole.AcceptRole)
        box.exec()
        return box.clickedButton() is go

    def _message(self, text: str, kind: str) -> None:
        self.status.setText(text)
        restyle(self.status, kind=kind)
        self._clear.start() if kind == "good" else self._clear.stop()
