"""The page for every device that has no page of its own: it draws what the driver offers."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLineEdit, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from .. import actions, system
from ..driver import LIGHTING, SETTINGS, Control, Driver
from ..layout import by_usage
from .board import Board, Cap
from .device_session import DeviceSession
from .live_light import LAPTOP, LiveLights, LivePanel
from .tester import Tester
from .widgets import ActionPicker, Choice, ColourRow, Title, ValueSlider, battery_bar, button, label, panel, restyle, row

KEYS, TEST = "Keys", "Test"
DARK = (12, 13, 16)


def clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()


class ControlView(QWidget):
    """One setting of the driver, as a slider, list, box or button."""

    def __init__(self, control: Control, save):
        super().__init__()
        self.control = control
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)
        kind = control.kind
        if kind == "range":
            step = max(1, control.step)
            self.field = ValueSlider(control.label, 0, (control.high - control.low) // step,
                                     lambda v: f"{control.low + v * step}{control.unit}", 1, control.hint)
            self.field.committed.connect(lambda v: save(control.key, control.low + v * step))
            box.addWidget(self.field)
        elif kind == "toggle":
            self.field = QCheckBox(control.label)
            self.field.clicked.connect(lambda on: save(control.key, on))
            box.addWidget(self.field)
        elif kind == "action":
            self.field = button(control.label, lambda: save(control.key, None))
            box.addLayout(row(self.field, None))
        elif kind == "colour":
            self.field = ColourRow()
            self.field.picked.connect(lambda rgb: save(control.key, rgb))
            box.addWidget(self.field)
        elif kind == "text":
            self.field = QLineEdit(placeholderText="Text to type, for example an address")
            self.field.returnPressed.connect(lambda: save(control.key, self.field.text()))
            box.addLayout(row(label(control.label), self.field, button("Save", lambda: save(control.key, self.field.text()))))
        else:
            short = len(control.options) <= 4 and sum(len(name) for name, _ in control.options) < 34
            if short:
                self.field = Choice(control.options)
                self.field.changed.connect(lambda value: save(control.key, value))
            else:
                self.field = QComboBox()
                for name, value in control.options:
                    self.field.addItem(name, value)
                self.field.activated.connect(lambda i: save(control.key, control.options[i][1]))
            box.addLayout(row(label(control.label), self.field, None))
        self.field.setAccessibleName(control.label)
        if control.hint and kind != "range":
            box.addWidget(label(control.hint, "muted", True))

    def show_value(self, value) -> None:
        control, field = self.control, self.field
        if control.kind == "range":
            field.set_value(round((value - control.low) / max(1, control.step)))
        elif control.kind == "toggle":
            field.setChecked(bool(value))
        elif control.kind == "colour":
            field.set_colour(value)
        elif control.kind == "text":
            if not field.hasFocus():
                field.setText(value)
        elif control.kind == "choice":
            if isinstance(field, Choice):
                field.set_value(value)
            else:
                field.setCurrentIndex(next((i for i, (_, v) in enumerate(control.options) if v == value), -1))


class ControlsTab(QWidget):
    """All settings of one tab, grouped into panels over two columns. A single panel sits in the middle."""

    def __init__(self, driver: Driver, controls: list[Control], save):
        super().__init__()
        self.setObjectName("page")
        self.views: list[ControlView] = []
        self._panels: list[tuple[QWidget, list[ControlView]]] = []
        columns, heights = [QVBoxLayout(), QVBoxLayout()], [0, 0]
        for name in dict.fromkeys(c.group for c in controls):
            views = [ControlView(c, save) for c in controls if c.group == name]
            self.views += views
            frame = panel(label(name, "heading"), *views)
            self._panels.append((frame, views))
            at = heights.index(min(heights))
            heights[at] += len(views) + 1
            columns[at].addWidget(frame)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(12)
        for column in columns:
            column.setSpacing(12)
            column.addStretch(1)
        if len(self._panels) == 1:
            self._panels[0][0].setMaximumWidth(640)
            layout.addStretch(1)
            layout.addLayout(columns[0], 100)
            layout.addStretch(1)
        else:
            for column in columns:
                layout.addLayout(column, 1)
        self.driver = driver
        self.refresh()

    def refresh(self) -> None:
        shown = {}
        for view in self.views:
            shown[view] = self.driver.visible(view.control)
            view.setVisible(shown[view])
            if view.control.key in self.driver.values:
                view.show_value(self.driver.values[view.control.key])
        for frame, views in self._panels:
            frame.setVisible(any(shown[v] for v in views))


class ComputerPanel(QWidget):
    """What this computer sets for all devices of a kind, as a part of the page of a device with settings of its own."""

    def __init__(self, message, skip: tuple[str, ...] = ()):
        super().__init__()
        self.session, self._skip = DeviceSession(), skip
        self.views: list[ControlView] = []
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(12)
        self.hide()
        self.session.loaded.connect(self._build)
        self.session.changed.connect(self.refresh)
        self.session.message.connect(message)

    def open(self, device) -> None:
        """Read the values again each time: other programs change them too."""
        if device:
            self.session.open(device, lambda: system.open_system(device, True, self._skip))

    def _build(self) -> None:
        driver = self.session.driver
        if driver is None:                     # reading, or not possible here
            return
        clear(self.box)
        self.views = [ControlView(c, self.session.set_value) for c in driver.controls]
        for name in dict.fromkeys(c.group for c in driver.controls):
            self.box.addWidget(panel(label(name, "heading"), *(v for v in self.views if v.control.group == name)))
        self.setVisible(bool(self.views))
        self.refresh()

    def refresh(self) -> None:
        if self.session.driver:
            for view in self.views:
                view.show_value(self.session.driver.values[view.control.key])


class KeyEditor(QWidget):
    """Choose what the selected key does. With `save_together` changes wait for one Save."""

    def __init__(self, page: "DevicePage", driver: Driver):
        super().__init__()
        self.page, self.driver = page, driver
        self.waiting: dict[int, dict[int, bytes]] = {}
        many = len(driver.layers) > 4
        self.layer = QComboBox() if many else Choice([(k.name, i) for i, k in enumerate(driver.layers)])
        if many:
            self.layer.addItems([k.name for k in driver.layers])
            self.layer.activated.connect(lambda _i: page.refresh())
        else:
            self.layer.set_value(0)
            self.layer.changed.connect(lambda _v: page.refresh())
        self.title, self.now = label("", "heading", True), label("", "muted", True)
        self.reset = button("Reset", lambda: self.assign(self.keymap.own[self.slot]))
        self.reset_all = button("Reset all", self._reset_all)
        self.save = button("Save changes", self._save, "primary")
        self.drop = button("Discard", self._discard)
        left = panel(self.layer, self.title, self.now, None, label(driver.note, "muted", True) if driver.note else None,
                     row(self.reset, self.reset_all, None, *([button(
                         "Layout…", lambda: page.layout_wanted.emit(page.session.device), "action",
                         "Choose the model or the size, if the drawing does not look like this keyboard")]
                         if getattr(driver, "drawn_by", None) is not None and driver.kind == "keyboard" else [])),
                     row(self.save, self.drop))
        left.setFixedWidth(270)
        self.layer.setVisible(len(driver.layers) > 1)      # only now: without a parent it would open a window
        for widget in (self.save, self.drop):
            widget.setVisible(driver.save_together)
        self.picker = ActionPicker(driver.actions)
        self.picker.picked.connect(self.assign)
        right = [self.picker]
        if driver.combos:
            self.held, self.key = QComboBox(), QComboBox()
            for usage in actions.MODIFIERS:
                self.held.addItem(actions.USAGES[usage], usage)
            for usage, name in actions.USAGES.items():
                if usage not in actions.MODIFIERS:
                    self.key.addItem(name, usage)
            right.append(row(label("Combination", "muted"), self.held, self.key, button("Set combination", lambda: self.assign(
                actions.combo(self.held.currentData(), self.key.currentData()))), None))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(left)
        layout.addWidget(panel(*right), 1)

    @property
    def index(self) -> int:
        return max(0, self.layer.currentIndex() if isinstance(self.layer, QComboBox) else self.layer.value() or 0)

    @property
    def keymap(self):
        return self.driver.layers[self.index]

    @property
    def slot(self) -> int | None:
        chosen = self.page.board.selected
        return chosen[-1] if chosen and chosen[-1] in self.keymap.own else None

    def entry(self, slot: int) -> bytes:
        return self.waiting.get(self.index, {}).get(slot, self.keymap.keys[slot])

    def caps(self) -> dict[int, Cap]:
        out, base = {}, self.index == 0
        for key in self.page.board.keys:
            if key.slot not in self.keymap.own:
                out[key.slot] = Cap(key.label)
                continue
            entry = self.entry(key.slot)
            changed = entry != self.keymap.own[key.slot]
            text = self.driver.key_short(entry) or ("Off" if changed else "")
            out[key.slot] = Cap(key.label, "" if base and not changed else text, changed)
        return out

    def refresh(self) -> None:
        slot, count = self.slot, sum(len(v) for v in self.waiting.values())
        for widget in (self.picker, self.reset):
            widget.setEnabled(slot is not None)
        self.save.setEnabled(bool(count) and not self.page.session.busy)
        self.drop.setEnabled(bool(count))
        self.save.setText(f"Save {count} change{'s' if count != 1 else ''}" if count else "Save changes")
        if slot is None:
            self.title.setText("Select a key" if self.driver.kind == "keyboard" else "Select a button")
            self.now.setText("Click it above, then choose what it does.")
            return
        self.title.setText(self.page.board.by_slot[slot].label or "Key")
        self.now.setText(f"Now: {self.driver.key_name(self.entry(slot))}")

    def assign(self, entry: bytes) -> None:
        if self.slot is not None:
            self._change({self.slot: bytes(entry)}, f"{self.page.board.by_slot[self.slot].label} is now "
                                                   f"{self.driver.key_name(entry)}")

    def _reset_all(self) -> None:
        self._change(dict(self.keymap.own), f"{self.keymap.name} reset")

    def _change(self, entries: dict[int, bytes], text: str) -> None:
        stored = self.keymap.keys
        if self.driver.save_together:
            here = {**self.waiting.get(self.index, {}), **entries}
            self.waiting[self.index] = {s: e for s, e in here.items() if stored[s] != e}
            self.page.refresh()
        elif changed := {s: e for s, e in entries.items() if stored[s] != e}:
            self.page.session.set_keys(self.index, changed, text)

    def _save(self) -> None:
        for index, changes in list(self.waiting.items()):
            if changes:
                self.page.session.set_keys(index, dict(changes), "Keys saved", lambda i=index: self.waiting.pop(i, None))
        self.refresh()

    def _discard(self) -> None:
        self.waiting.clear()
        self.page.refresh()


class PaintBar(QWidget):
    """Colours for single keys, painted on the drawing."""

    def __init__(self, page: "DevicePage", driver: Driver):
        super().__init__()
        self.page, self.colours = page, dict(driver.colours or {})
        self.row = ColourRow()
        self.row.set_colour((255, 32, 32))
        self.send = button("Send to keyboard", self._send, "primary")
        frame = panel(row(label("Colour each key", "heading"), label("Pick a colour, then click or drag over keys.", "muted"),
                          None), row(self.row, button("Fill all", self._fill), button("Clear", self._clear), self.send))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)

    def caps(self) -> dict[int, Cap]:
        return {k.slot: Cap(k.label, colour=self.colours.get(k.slot, DARK)) for k in self.page.board.keys}

    def paint(self, slot: int) -> None:
        self.colours[slot] = self.row.colour
        self.page.refresh()

    def _fill(self) -> None:
        self.colours = {k.slot: self.row.colour for k in self.page.board.keys}
        self.page.refresh()

    def _clear(self) -> None:
        self.colours = {}
        self.page.refresh()

    def _send(self) -> None:
        self.page.session.set_colours(dict(self.colours))


class LampTab(QWidget):
    """The light of a laptop: its own effects, or live light from the computer."""

    def __init__(self, own: QWidget, lights: LiveLights, driver):
        super().__init__()
        self.views = QStackedWidget()
        self.live = LivePanel(lights, lambda: LAPTOP, plain=not driver.lamp.colour, note=driver.light_note)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.live)
        self.views.addWidget(own)
        self.views.addWidget(area)
        self.source = Choice((("Effects of the laptop", 0), ("Live from this computer", 1)))
        self.source.changed.connect(self.show_source)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.source, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.views, 1)
        self.show_source(int(bool(lights.look(LAPTOP).effect)))

    def show_source(self, index: int) -> None:
        self.source.set_value(index)
        self.views.setCurrentIndex(index)


class DevicePage(QWidget):
    back = Signal()
    layout_wanted = Signal(object)             # the drawing does not look like this device

    def __init__(self, session: DeviceSession, title=lambda _address, name: name, lights: LiveLights | None = None):
        super().__init__()
        self.setObjectName("page")
        self.session, self._title, self._lights = session, title, lights
        self.why = ""
        self.editor: KeyEditor | None = None
        self.painter: PaintBar | None = None
        self.controls: dict[str, ControlsTab] = {}
        self.name, self.link = Title(), label("", "muted")
        self.tab_host, self.gauge = QHBoxLayout(), QHBoxLayout()
        self.tabs: Choice | None = None
        header = row(button("‹ Devices", self.back.emit, tip="All connected devices"), self.name, self.tab_host, None,
                     self.link, self.gauge, spacing=10)
        self.board = Board()
        self.board.selection_changed.connect(self.refresh)
        self.board.painted.connect(lambda slot: self.painter and self.painter.paint(slot))
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.problem = label("", "muted", True)
        self.problem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.again = button("Try again", session.reload)
        self.without = button("Only what this computer can set", self._without, tip="Opens without the device's own settings")
        self.allow = button("Allow access…", self._allow, "primary", "Asks for your password once")
        self.empty = QWidget()
        box = QVBoxLayout(self.empty)
        box.addStretch(1)
        box.addWidget(self.problem)
        box.addLayout(row(None, self.allow, self.again, self.without, None))
        box.addStretch(2)
        self.status = label("", "status")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(10)
        layout.addLayout(header)
        layout.addWidget(self.empty, 20)
        layout.addWidget(self.board, 11)
        layout.addWidget(self.stack, 9)
        layout.addWidget(self.status)
        self._clear = QTimer(self, singleShot=True, interval=5000)
        self._clear.timeout.connect(lambda: self._message("", ""))
        session.loaded.connect(self._build)
        session.changed.connect(self.refresh)
        session.message.connect(self._message)

    @property
    def tab(self) -> str:
        return self.tabs.value() or "" if self.tabs else ""

    def leave(self) -> None:
        for i in range(self.stack.count()):
            if isinstance(self.stack.widget(i), Tester):
                self.stack.widget(i).stop()

    def _build(self) -> None:
        """Make the tabs this device needs."""
        driver, before = self.session.driver, self.tab
        self.leave()
        clear(self.tab_host)
        while self.stack.count():
            old = self.stack.widget(0)
            self.stack.removeWidget(old)
            old.deleteLater()
        self.editor = self.painter = self.tabs = None
        self.controls = {}
        device = self.session.device
        self.name.setText(self._title(device.address, driver.name if driver else device.name) if device else "")
        self._message(self.why, "bad" if self.why else "")
        self.empty.setVisible(driver is None)
        self.stack.setVisible(driver is not None)
        if driver is None:
            self.board.hide()
            self.problem.setText(self.session.status)
            waiting = bool(self.session.busy) and not self.session.denied
            self.allow.setVisible(self.session.denied)
            self.again.setVisible(not waiting)
            self.without.setVisible(not waiting)
            self._show_battery()
            return
        self.board.selected = []
        self.board.set_places(driver.places)
        names = {}
        if driver.layers and driver.places:
            self.editor = KeyEditor(self, driver)
            names[KEYS if driver.kind == "keyboard" else "Buttons"] = self.editor
        by_tab = {tab: [c for c in driver.controls if c.tab == tab] for tab in dict.fromkeys(c.tab for c in driver.controls)}
        if driver.colours is not None:
            by_tab.setdefault(LIGHTING, [])
            self.painter = PaintBar(self, driver)
        for tab in sorted(by_tab, key=lambda t: (t != LIGHTING, t == SETTINGS, t)):
            view = self.controls[tab] = ControlsTab(driver, by_tab[tab], self._set)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(view)
            holder = area
            if tab == LIGHTING and self.painter:
                holder = QWidget()
                inner = QVBoxLayout(holder)
                inner.setContentsMargins(0, 0, 0, 0)
                inner.addWidget(self.painter)
                inner.addWidget(area, 1)
            elif tab == LIGHTING and getattr(driver, "lamp", None) and self._lights:
                holder = LampTab(area, self._lights, driver)
            names[tab] = holder
        if driver.kind != "touchpad":
            drawn = None
            if driver.kind == "keyboard" and driver.layers:
                fixed = {p.slot: actions.key(p.slot) for p in driver.places if p.slot > 0} if getattr(
                    driver, "drawn_by", None) is not None else {}        # there a slot is the usage itself
                drawn = by_usage(driver.places, {**fixed, **driver.layers[0].keys})
            names[TEST] = Tester(driver.kind, drawn)
        if not names:
            names["About"] = panel(label(driver.note or "This device has no settings.", "muted", True), None)
        for widget in names.values():
            self.stack.addWidget(widget)
        self.tabs = Choice([(name, name) for name in names], name="tab")
        self.tabs.changed.connect(self.open_tab)
        self.tab_host.addWidget(self.tabs)
        self._names = names
        self.open_tab(before if before in names else next(iter(names)))

    def _set(self, key: str, value) -> None:
        if key.startswith("rgb_") and self._lights:      # an effect of the laptop itself ends the live light
            self._lights.stop(LAPTOP)
        self.session.set_value(key, value)

    def open_tab(self, name: str) -> None:
        self.leave()
        self.tabs.set_value(name)
        self.stack.setCurrentWidget(self._names[name])
        if name == TEST:
            self._names[name].start()
        self.refresh()

    def refresh(self) -> None:
        driver = self.session.driver
        if driver is None or not self.tabs:
            return
        keys = self.editor is not None and self.stack.currentWidget() is self.editor
        paint = self.painter is not None and self.tab == LIGHTING
        self.board.setVisible(keys or paint)
        self.board.painting, self.board.selecting = paint, keys
        if keys:
            self.board.set_caps(self.editor.caps())
        elif paint:
            self.board.set_caps(self.painter.caps())
        if self.editor:
            self.editor.refresh()
        for view in self.controls.values():
            view.refresh()
        self._show_battery()

    def _show_battery(self) -> None:
        driver = self.session.driver
        self.link.setText(driver.link if driver else "")
        clear(self.gauge)
        if driver and driver.battery is not None:
            self.gauge.addWidget(battery_bar(driver.battery, driver.charging))

    def _without(self) -> None:
        device, self.why = self.session.device, self.session.status
        self.session.open(device, lambda: system.open_system(device))

    def _allow(self) -> None:
        device, session = self.session.device, self.session
        session._submit(lambda: system.allow(device), lambda _r: session.reload(),
                        lambda error: self.problem.setText(error))

    def _message(self, text: str, kind: str) -> None:
        self.status.setText(text)
        restyle(self.status, kind=kind)
        self._clear.start() if kind == "good" else self._clear.stop()
