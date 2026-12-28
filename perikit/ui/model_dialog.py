"""Asks which model a device is: search it in the list, see its layout, or choose the layout by hand."""
from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .. import devices, naming, shapes, system
from .board import Board
from .widgets import Choice, button, label, row

KINDS = (("Keyboard", "keyboard"), ("Mouse", "mouse"), ("Both, with one receiver", devices.BOTH))
SHOWN = 80                                     # more than anyone scrolls through; typing narrows them down
NONE, TALL_ENTER, ALL = range(3)               # what the user may change about the drawing


class ModelDialog(QDialog):
    def __init__(self, device, own: str, parent=None, kind: str = "", drawing: int = ALL, known: str = ""):
        super().__init__(parent)
        self.device, self.drawing = device, drawing
        self.asked = self.forgotten = False
        told = shapes.CHOSEN.get(device.key, {})
        self._maybe = frozenset(naming.maybe(device))
        self._tall = told.get("iso")           # None: as this computer's keyboard layout suggests
        self.kind = Choice(KINDS)
        self.kind.set_value(kind or None)
        self.kind.changed.connect(lambda _k: self._search())
        self.setWindowTitle("Which model is it?")
        self.setFixedWidth(560)
        self._found = known if known in shapes.names() and not told.get("model") else ""      # Perikit knows it without help
        self.field = QLineEdit(told.get("model") or self._found, placeholderText="Search, for example Keychron K2 or RK61")
        self.field.setMaxLength(60)
        self.field.setClearButtonEnabled(True)
        self.field.setAccessibleName("Model")
        self.list = QListWidget()
        self.list.setFixedHeight(150)
        self.list.setAccessibleName("Known models")
        self.list.currentItemChanged.connect(self._picked)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        self._wait = QTimer(self, singleShot=True, interval=120)
        self._wait.timeout.connect(self._search)
        self.field.textEdited.connect(lambda _t: self._wait.start())
        self.size = QComboBox()
        self.size.setAccessibleName("Layout")
        self.size.addItem("As the model", "")
        for size, (text, *_rest) in shapes.SIZES.items():
            self.size.addItem(text, size)
        self.size.setCurrentIndex(max(0, self.size.findData(told.get("size", ""))))
        self.size.currentIndexChanged.connect(lambda _i: self._draw())
        self.tall = QCheckBox("Tall Enter (ISO)")
        self.tall.setToolTip("Keyboards made for many European languages: a tall Enter and one more key beside the left Shift")
        self.tall.clicked.connect(self._tall_clicked)
        self.board = Board()
        self.board.selecting = False
        self.board.setMinimumSize(400, 0)
        self.board.setFixedHeight(180)
        self.board.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.board.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.board.setAccessibleName("Preview of the layout")
        self.size_label = label("Layout", "muted")
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(label("Which model is it?", "heading"))
        layout.addWidget(label(f"It calls itself “{own}”. The model is printed on the bottom or the box. "
                               "Is it not in the list? Type its name yourself."
                               + (" The first ones share its number." if self._maybe else ""), "muted", True))
        layout.addWidget(self.field)
        layout.addWidget(self.list)
        if kind:
            layout.addLayout(row(label("It is a", "muted"), self.kind, None))
        layout.addLayout(row(self.size_label, self.size, self.tall, None))
        layout.addWidget(self.board)
        self.forget = button("Detect it again", self._forget, tip="Forgets what you chose here")
        self.save = button("Save", self.accept, "primary")
        self.save.setDefault(True)
        layout.addLayout(row(button("Ask to add this model…", self._ask), self.forget, None, button("Cancel", self.reject), self.save))
        self.forget.setVisible(bool(told))                 # after it has a parent, or it would open a window
        self._search()

    # ----- what the user chose -----
    @property
    def is_keyboard(self) -> bool:
        return (self.kind.value() or self.device.kind) != "mouse"

    @property
    def model(self) -> str:
        """The name as the list writes it, or as the user does."""
        text = self.field.text().strip()
        return self._known.get(text.lower(), text)

    @property
    def told(self) -> dict:
        out = {"model": "" if self.model == self._found else self.model}
        if self.is_keyboard and self.drawing == ALL:
            out["size"] = self.size.currentData()
        if self.is_keyboard and self.drawing and self._tall is not None:
            out["iso"] = self._tall
        return {name: value for name, value in out.items() if value or name == "iso"}

    # ----- the list -----
    def _search(self) -> None:
        known = shapes.names()
        names = {name: shapes.SIZES[size][0].partition(",")[0] if size else "" for name, (size, _) in known.items()} \
            if self.is_keyboard else dict.fromkeys(naming.mice(), "")
        self._known = {name.lower(): name for name in names}
        words = self.field.text().lower().split()
        found = [name for name in names if all(word in name.lower() for word in words)]
        found.sort(key=lambda name: (          # names that start like the last word; without a word, the best known brands
            name not in self._maybe,
            not any(part.startswith(words[-1]) for part in name.lower().split()) if words else bool(known.get(name, ("", ""))[1]),
            name.lower()))
        with QSignalBlocker(self.list):
            self.list.clear()
            for name in found[:SHOWN]:
                item = QListWidgetItem(name + (f"   ·   {names[name]}" if names[name] and self.drawing else ""))
                item.setData(Qt.ItemDataRole.UserRole, name)
                self.list.addItem(item)
                if name == self.model:
                    self.list.setCurrentItem(item)
            if not found:
                item = QListWidgetItem("Not in the list. You can still save this name" + (
                    " and choose the layout below." if self.drawing == ALL and self.is_keyboard else "."))
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(item)
        self._draw()

    def _picked(self, item, _before=None) -> None:
        if item and (name := item.data(Qt.ItemDataRole.UserRole)):
            self.field.setText(name)
            self._draw()

    # ----- the drawing -----
    def _tall_clicked(self, on: bool) -> None:
        self._tall = on
        self._draw()

    def _draw(self) -> None:
        shown = self.is_keyboard and bool(self.drawing)
        for widget in (self.tall, self.board):
            widget.setVisible(shown)
        for widget in (self.size_label, self.size):
            widget.setVisible(shown and self.drawing == ALL)
        if shown:
            keys, by = shapes.for_device(self.device, {**self.told, "model": self.model})
            if not self.size.currentData():
                self.size.setItemText(0, "As the model" if by else "Not known, please choose")
            self.tall.setChecked(any(k.usage == 100 for k in keys))
            self.board.set_places(system.keyboard_places(keys))
        self.setFixedHeight(self.layout().totalHeightForWidth(self.width()))

    def _forget(self) -> None:
        self.forgotten = True
        self.accept()

    def _ask(self) -> None:
        self.asked = True
        self.reject()
