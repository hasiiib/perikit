"""Small shared widgets."""
from __future__ import annotations

from weakref import ref

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup, QColorDialog, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QListWidget, QProgressBar, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)

from .. import actions


def label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


class Title(QLabel):
    """The name of a device in the header. A long one is cut, so that the tabs keep their place."""

    def __init__(self):
        super().__init__()
        self.setObjectName("brand")

    def minimumSizeHint(self) -> QSize:
        return QSize(60, super().minimumSizeHint().height())

    def paintEvent(self, event) -> None:
        cut = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        if cut == self.text():
            super().paintEvent(event)
        else:
            self.style().drawItemText(QPainter(self), self.rect(), Qt.AlignmentFlag.AlignVCenter, self.palette(), True, cut,
                                      self.foregroundRole())

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)


def button(text: str, on_click=None, name: str = "", tip: str = "") -> QPushButton:
    widget = QPushButton(text)
    widget.setObjectName(name)
    widget.setToolTip(tip)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if on_click:
        widget.clicked.connect(_caller(on_click))
    return widget


def _caller(action):
    """A click handler that does not keep the page of a method alive: the page owns the button, not the reverse."""
    owner = getattr(action, "__self__", None)
    if not isinstance(owner, QObject):
        return lambda _=False: action()
    owner, name = ref(owner), action.__name__

    def call(_=False):
        if (live := owner()) is not None:
            getattr(live, name)()
    return call


def panel(*items, horizontal: bool = False, margins: int = 14, spacing: int = 10) -> QFrame:
    frame = QFrame()
    frame.setObjectName("panel")
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(frame)
    layout.setContentsMargins(margins, margins - 2, margins, margins - 2)
    layout.setSpacing(spacing)
    fill(layout, *items)
    return frame


def row(*items, spacing: int = 8) -> QHBoxLayout:
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    fill(layout, *items)
    return layout


def fill(layout, *items) -> None:
    for item in items:
        if item is None:
            layout.addStretch(1)
        elif isinstance(item, QLayout):
            layout.addLayout(item)
        else:
            layout.addWidget(item)


def restyle(widget, **properties) -> None:
    """Set properties the stylesheet looks at."""
    for name, value in properties.items():
        widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def battery_bar(percent: int, charging: bool) -> QWidget:
    """A small gauge with its value."""
    bar = QProgressBar()
    bar.setObjectName("low" if percent <= 20 and not charging else "battery")
    bar.setRange(0, 100)
    bar.setValue(percent)
    bar.setTextVisible(False)
    bar.setFixedSize(56, 8)
    bar.setAccessibleName("Battery")
    box = QWidget()
    layout = QHBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.addWidget(bar)
    layout.addWidget(label(f"{percent}%" + (" · charging" if charging else "")))
    return box


SWATCHES = ("#ff2020", "#ff7a00", "#ffd400", "#20e040", "#00d8ff", "#2050ff", "#b030ff", "#ff3fa0", "#ffffff")


class ColourRow(QWidget):
    """Ready colours and a button for any other one."""

    picked = Signal(object)      # (red, green, blue)

    def __init__(self):
        super().__init__()
        self.colour = (255, 255, 255)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        for code in SWATCHES:
            item = button("", lambda c=code: self._pick(QColor(c)), "swatch", code)
            item.setAccessibleName(f"Colour {code}")
            item.setStyleSheet(f"background: {code};")
            layout.addWidget(item)
        self.custom = button("Custom…", self._custom, tip="Pick any colour")
        layout.addWidget(self.custom)
        layout.addStretch(1)

    def set_colour(self, colour) -> None:
        self.colour = tuple(colour)
        self.custom.setStyleSheet(f"border: 2px solid {QColor(*self.colour).name()};")

    def _pick(self, colour: QColor) -> None:
        self.set_colour((colour.red(), colour.green(), colour.blue()))
        self.picked.emit(self.colour)

    def _custom(self) -> None:
        colour = QColorDialog.getColor(QColor(*self.colour), self, "Choose a colour",
                                       QColorDialog.ColorDialogOption.DontUseNativeDialog)
        if colour.isValid():
            self._pick(colour)


class Choice(QWidget):
    """A row of buttons where one is active."""

    changed = Signal(object)

    def __init__(self, options, name: str = ""):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0 if name else 4)
        self._group = QButtonGroup(self)
        self._values = []
        for text, value in options:
            item = button(text, name=name)
            item.setCheckable(True)
            self._group.addButton(item, len(self._values))
            self._values.append(value)
            layout.addWidget(item)
        self._group.idClicked.connect(lambda i: self.changed.emit(self._values[i]))

    def value(self):
        index = self._group.checkedId()
        return self._values[index] if index >= 0 else None

    def limit(self, values) -> None:
        """Show only these values."""
        for i, known in enumerate(self._values):
            self._group.button(i).setVisible(known in values)

    def set_value(self, value) -> None:
        for i, known in enumerate(self._values):
            self._group.button(i).setChecked(known == value)


class ValueSlider(QWidget):
    """Slider with a name and a live value; `committed` fires once per change."""

    committed = Signal(int)

    def __init__(self, text: str, low: int, high: int, show, step: int = 1, tip: str = ""):
        super().__init__()
        self._show, self._quiet = show, False
        self.name, self.value_label = label(text), label("", "value")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(low, high)
        self.slider.setSingleStep(step)
        self.slider.setPageStep(step * 5)
        self.slider.setAccessibleName(text)
        self.setToolTip(tip)
        self.slider.valueChanged.connect(self._moved)
        self.slider.sliderReleased.connect(lambda: self.committed.emit(self.value()))
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setVerticalSpacing(0)
        layout.addWidget(self.name, 0, 0)
        layout.addWidget(self.value_label, 0, 1, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.slider, 1, 0, 1, 2)
        self._moved(self.value())

    def value(self) -> int:
        return self.slider.value()

    def set_value(self, value: int) -> None:
        self._quiet = True
        self.slider.setValue(value)
        self._quiet = False

    def _moved(self, value: int) -> None:
        self.value_label.setText(self._show(value))
        if not self._quiet and not self.slider.isSliderDown():
            self.committed.emit(value)


class FlowLayout(QLayout):
    """Lays items out left to right and wraps them."""

    def __init__(self, spacing: int = 5):
        super().__init__()
        self._items, self._gap = [], spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect, move):
        x, y, height = rect.x(), rect.y(), 0
        for item in self._items:
            size = item.sizeHint()
            if x + size.width() > rect.right() + 1 and height:
                x, y, height = rect.x(), y + height + self._gap, 0
            if move:
                item.setGeometry(QRect(QPoint(x, y), size))
            x, height = x + size.width() + self._gap, max(height, size.height())
        return y + height - rect.y()


class ActionPicker(QWidget):
    """Searchable list of everything a key can be set to."""

    picked = Signal(bytes)

    def __init__(self, source=None):
        super().__init__()
        self._source = source or actions.GROUPS
        self._groups = list(self._source)
        self.search = QLineEdit(placeholderText="Search actions")
        self.search.setClearButtonEnabled(True)
        self.list = QListWidget()
        self.list.addItems(self._groups)
        self.list.setCurrentRow(0)
        self.list.setFixedWidth(160)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right = QVBoxLayout()
        fill(right, self.search, self.area)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        fill(layout, self.list, right)
        self.search.textChanged.connect(self._refresh)
        self.list.currentRowChanged.connect(self._group_chosen)
        self._refresh()

    def _group_chosen(self) -> None:
        if self.search.text():
            self.search.clear()  # refreshes through textChanged
        else:
            self._refresh()

    def _refresh(self) -> None:
        text = self.search.text().strip().lower()
        if text:
            items = [item for g in self._groups for item in self._source[g] if text in item[0].lower()]
        else:
            items = self._source[self._groups[max(0, self.list.currentRow())]]
        body = QWidget()
        body.setObjectName("page")
        body.setStyleSheet("QWidget#page { background: transparent; }")
        flow = FlowLayout()
        body.setLayout(flow)
        for text_, entry in items:
            flow.addWidget(button(text_, lambda e=entry: self.picked.emit(e), "action"))
        if not items:
            flow.addWidget(label("Nothing matches that search.", "muted"))
        self.area.setWidget(body)


class ActionButton(QPushButton):
    """Shows one assignment; opens a picker to change it."""

    changed = Signal(bytes)

    def __init__(self, source=None, namer=actions.name):
        super().__init__("Choose…")
        self.entry, self._source, self._namer = bytes(4), source, namer
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._open)

    def set_entry(self, entry: bytes) -> None:
        self.entry = bytes(entry)
        self.setText(self._namer(entry) if any(entry) else "Choose…")

    def _open(self) -> None:
        dialog = QDialog(self.window())
        dialog.setWindowTitle("Choose an action")
        dialog.resize(620, 360)
        picker = ActionPicker(self._source)
        QVBoxLayout(dialog).addWidget(picker)

        def picked(entry):
            self.set_entry(entry)
            dialog.accept()
            self.changed.emit(entry)
        picker.picked.connect(picked)
        dialog.exec()
