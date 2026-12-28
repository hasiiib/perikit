"""Settings of the app itself: starting, tray, widget and device names. Every change counts at once."""
from __future__ import annotations

import sys

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QGridLayout, QLineEdit, QScrollArea, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget

from .. import desktop, updates
from ..storage import Preferences
from .model_dialog import KINDS
from .widget import look_of
from .widgets import Choice, ColourRow, ValueSlider, button, label, panel, restyle, row

PAGES = ("General", "Tray", "Widget", "Devices")


class OptionsDialog(QDialog):
    changed = Signal()

    def __init__(self, preferences: Preferences, home, parent: QObject | None = None, page: str = "General"):
        super().__init__(parent)
        self.preferences, self.home = preferences, home
        self.setWindowTitle("Perikit settings")
        self.setFixedSize(600, 480)
        self.tabs = Choice([(name, name) for name in PAGES], name="tab")
        self.stack = QStackedWidget()
        for make in (self._general, self._tray, self._widget, self._devices):
            self.stack.addWidget(make())
        self.status = label("", "status", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 14)
        layout.setSpacing(10)
        layout.addLayout(row(self.tabs, None))
        layout.addWidget(self.stack, 1)
        layout.addLayout(row(self.status, None, button("Done", self.accept, "primary")))
        self.tabs.changed.connect(self.open_page)
        self.open_page(page)

    def open_page(self, name: str) -> None:
        self.tabs.set_value(name)
        self.stack.setCurrentIndex(PAGES.index(name))

    # ----- parts -----
    def _set(self, name: str, value) -> None:
        self.preferences.set(name, value)
        self.changed.emit()

    def _check(self, text: str, name: str, start: bool, tip: str = "") -> QCheckBox:
        box = QCheckBox(text)
        box.setChecked(self.preferences.get(name, start))
        box.setToolTip(tip)
        box.toggled.connect(lambda on: self._set(name, on))
        return box

    def _pick(self, text: str, name: str, start, *options) -> QWidget:
        choice = Choice(options)
        choice.set_value(self.preferences.get(name, start))

        def chosen(value):
            choice.set_value(value)
            self._set(name, value)
        choice.changed.connect(chosen)
        line = QWidget()
        box = row(label(text), None, choice)
        box.setContentsMargins(0, 0, 0, 0)
        line.setLayout(box)
        return line

    def _slide(self, text: str, name: str, start: int, low: int, high: int, show, step: int = 5) -> ValueSlider:
        slider = ValueSlider(text, low, high, show, step)
        slider.set_value(self.preferences.get(name, start))
        slider.committed.connect(lambda value: self._set(name, round(value / step) * step))
        return slider

    @staticmethod
    def _page(*items) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        for item in items:
            layout.addWidget(item)
        layout.addStretch(1)
        return page

    def _system(self, box: QCheckBox, change) -> None:
        """A setting that lives in the system, which may refuse it."""
        try:
            change(box.isChecked())
            self.status.setText("")
        except Exception as exc:       # a full disk, a locked registry, another desktop
            self.status.setText(str(exc) or "The system refused this change.")
            restyle(self.status, kind="bad")
            box.blockSignals(True)
            box.setChecked(not box.isChecked())
            box.blockSignals(False)

    # ----- pages -----
    def _general(self) -> QWidget:
        start = QCheckBox("Start with the computer, in the tray")
        start.setChecked(desktop.starts_with_computer())
        start.toggled.connect(lambda _on: self._system(start, desktop.start_with_computer))
        stay = self._check("Keep running in the tray when the window closes", "keep_running", True,
                           "Needed to see the battery all the time")
        closing = [box for box, works in ((start, updates.packaged()), (stay, QSystemTrayIcon.isSystemTrayAvailable())) if works]
        return self._page(
            *([panel(label("Starting and closing", "heading"), *closing)] if closing else []),
            panel(label("Battery messages", "heading"),
                  self._slide("Tell me when a battery falls to", "low", 20, 0, 50, lambda v: f"{v}%" if v else "Never"),
                  self._check("Tell me when a device is fully charged", "tell_full", True)))

    def _tray(self) -> QWidget:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return self._page(panel(label("Battery in the tray", "heading"), label(
                "This desktop has no tray. On GNOME, the extension “AppIndicator Support” adds one.", "muted", True)))
        out = [panel(label("Battery in the tray", "heading"), self._check("Show the battery of wireless devices", "tray", True),
                     self._pick("Icons", "tray_icons", "each", ("One for each device", "each"), ("Only the lowest", "one")),
                     self._pick("Show", "tray_look", "number", ("Percentage", "number"), ("Battery picture", "battery")))]
        if desktop.on_gnome():
            hover = QCheckBox("Show the device name when the mouse is over an icon")
            hover.setChecked(desktop.hover_names())
            hover.toggled.connect(lambda _on: self._system(hover, desktop.show_hover_names))
            out.append(panel(label("GNOME top bar", "heading"), hover,
                             label("GNOME cannot do this by itself, so a small extension is added for you. "
                                   "Log out and in once after you change this.", "muted", True)))
        return self._page(*out)

    def _widget(self) -> QWidget:
        look = look_of(self.preferences)
        own = [self._paint("Background", "widget_back", look["back"]), self._paint("Text", "widget_text", look["text"])]
        bar = self._paint("Level", "widget_bar", look["bar"])
        colours = self._pick("Colours", "widget_colours", "dark", ("Dark", "dark"), ("Light", "light"), ("As the system", "system"),
                             ("Own", "own"))
        own_bar = self._check("Own colour for the level", "widget_own_bar", False, "A low battery stays red")

        def show_own() -> None:
            for line in own:
                line.setVisible(self.preferences.get("widget_colours", "dark") == "own")
            bar.setVisible(self.preferences.get("widget_own_bar", False))
        self.changed.connect(show_own)
        show_own()
        shown = row(*(self._check(text, f"widget_{name}", True) for text, name in (
            ("Icon", "icon"), ("Name", "name"), ("Percent", "number"), ("Level bar", "meter"), ("Outline", "line"))), None, spacing=14)
        corners = QComboBox()
        for text, value in (("Where I drag it", ""), ("Top left", "top-left"), ("Top right", "top-right"),
                            ("Bottom left", "bottom-left"), ("Bottom right", "bottom-right")):
            corners.addItem(text, value)
        corners.setCurrentIndex(max(0, corners.findData(look["corner"])))
        corners.setAccessibleName("Position")
        corners.activated.connect(lambda _i: self._set("widget_corner", corners.currentData()))
        return self._scroll(
            panel(label("Battery card on the desktop", "heading"), self._check("Show the widget", "widget", False),
                  label("Drag it to move it. Click it to open Perikit, right-click it for more.", "muted", True)),
            panel(label("Look", "heading"),
                  self._pick("Layout", "widget_style", "list", ("List", "list"), ("One row", "row"), ("Rings", "rings")),
                  shown, colours, *own, own_bar, bar,
                  self._slide("Size", "widget_scale", look["scale"], 60, 200, lambda v: f"{v}%"),
                  self._slide("Background strength", "widget_opacity", 90, 0, 100, lambda v: f"{v}%"),
                  self._slide("Round corners", "widget_round", 12, 0, 30, lambda v: str(v) if v else "Off", 1)),
            panel(label("Place", "heading"),
                  self._pick("Layer", "widget_top", True, ("Above all windows", True), ("On the desktop", False)),
                  row(label("Position"), None, corners),
                  self._check("Lock it, so that it cannot be dragged by accident", "widget_locked", False)),
            panel(row(button("Back to the first look", self._plain_widget), None)))

    def _paint(self, text: str, name: str, start) -> QWidget:
        colours, line = ColourRow(), QWidget()
        colours.set_colour(start)
        colours.setAccessibleName(text)
        colours.picked.connect(lambda rgb: self._set(name, list(rgb)))
        box = row(label(text), None, colours)
        box.setContentsMargins(0, 0, 0, 0)
        line.setLayout(box)
        return line

    def _plain_widget(self) -> None:
        for name in [n for n in self.preferences.data if n.startswith("widget_") and n not in ("widget_hidden", "widget_place")]:
            del self.preferences.data[name]
        self._set("widget", True)
        old = self.stack.widget(PAGES.index("Widget"))
        self.stack.insertWidget(PAGES.index("Widget"), self._widget())
        self.stack.removeWidget(old)
        old.deleteLater()
        self.open_page("Widget")

    @staticmethod
    def _scroll(*items) -> QScrollArea:
        host = QWidget()
        host.setObjectName("scroll")
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)
        for item in items:
            layout.addWidget(item)
        layout.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(host)
        return area

    def _devices(self) -> QWidget:
        grid = QGridLayout()
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(14)
        grid.setColumnStretch(0, 1)
        for column, text in enumerate(("Name", "It is a", "Tray", "Widget")):
            grid.addWidget(label(text, "muted"), 0, column, Qt.AlignmentFlag.AlignLeft if column < 2 else Qt.AlignmentFlag.AlignCenter)
        found = {d.key: d for d in self.home.found if not d.asks}
        charged = {c.key for c in self.home.charges()}
        names = [(key, own) for key, own in self.home.names().items() if key in found]
        for line, (key, own) in enumerate(sorted(names, key=lambda n: n[0] not in charged), 1):
            name = QLineEdit(self.preferences.get("names", {}).get(key, ""))
            name.setPlaceholderText(own)
            name.setMaxLength(40)
            name.setAccessibleName(f"Name of {own}")
            name.editingFinished.connect(lambda key=key, field=name: self._rename(key, field.text().strip()))
            grid.addWidget(name, line, 0)
            device = found.get(key)
            if device and device.link != "Built in" and device.kind != "touchpad":
                kind = QComboBox()
                for text, value in KINDS:
                    kind.addItem(text.partition(",")[0], value)
                kind.setCurrentIndex(kind.findData(self.home.kind_of(device)))
                kind.setAccessibleName(f"What {own} is")
                kind.activated.connect(lambda _i, field=kind, device=device: self._kind(device, field.currentData()))
                grid.addWidget(kind, line, 1)
            if key not in charged:
                grid.addWidget(label("no battery level", "muted"), line, 2, 1, 2, Qt.AlignmentFlag.AlignCenter)
                continue
            for column, list_name in ((2, "tray_hidden"), (3, "widget_hidden")):
                box = QCheckBox()
                box.setAccessibleName(f"{own} in the {'tray' if column == 2 else 'widget'}")
                box.setChecked(key not in self.preferences.get(list_name, []))
                box.toggled.connect(lambda on, key=key, store=list_name: self._show_device(store, key, on))
                grid.addWidget(box, line, column, Qt.AlignmentFlag.AlignCenter)
        inside = panel(label("Names and places", "heading"),
                       label("Type your own name for a device, and choose where its battery is shown.", "muted", True), grid)
        return self._scroll(inside)

    def _kind(self, device, kind: str) -> None:
        self.home.set_kind(device, kind)
        self.changed.emit()

    def _rename(self, key: str, text: str) -> None:
        names = dict(self.preferences.get("names", {}))
        if names.get(key, "") != text:
            names.pop(key, None)
            self._set("names", names | ({key: text} if text else {}))

    def _show_device(self, store: str, key: str, on: bool) -> None:
        self._set(store, [k for k in self.preferences.get(store, []) if k != key] + ([] if on else [key]))


KEEP_NOTE = ("Perikit is still here", "It shows your batteries. Right-click the icon to quit." if sys.platform == "win32" else
             "It shows your batteries. Quit it from the icon's menu.")
