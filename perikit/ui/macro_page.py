"""Macro list, recorder and step editor."""
from __future__ import annotations

import time
from dataclasses import replace

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QHeaderView, QInputDialog, QLineEdit, QListWidget, QSpinBox,
    QTableWidget, QTableWidgetItem,
)

from .. import actions, macros as codec, packets as p
from ..keycodes import usage_of
from .pages import Page
from .widgets import button, label, panel, row


class MacrosPage(Page):
    shows_board = False

    def __init__(self, session, board):
        super().__init__(session, board)
        self.drafts: dict[int, codec.Macro] = {}
        self._recording, self._last, self._held = False, 0.0, set()
        self.list = QListWidget()
        for _ in range(p.MACRO_SLOTS):
            self.list.addItem("")
        self.list.setCurrentRow(0)
        self.list.currentRowChanged.connect(lambda _i: (self._stop(), self.refresh()))
        left = panel(label("Macros", "heading"), self.list,
                     label("Assign a macro in Keys, under Macros.", "muted", True))
        left.setFixedWidth(230)

        self.name = QLineEdit(placeholderText="Name this macro")
        self.name.setMaxLength(30)
        self.name.editingFinished.connect(self._rename)
        self.repeat = QSpinBox(minimum=1, maximum=65535, prefix="Play ", suffix=" ×")
        self.repeat.setFixedWidth(110)
        self.repeat.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.repeat.valueChanged.connect(lambda v: self._edit(replace(self.macro, repeat=v)))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Key", "Event", "Then wait (ms)"])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.itemChanged.connect(self._cell_changed)
        self.record = button("Record", self._toggle_record)
        self.record.setCheckable(True)
        self.key_box = QComboBox()
        for usage, text in (*actions.USAGES.items(), *codec.MOUSE.items()):
            self.key_box.addItem(text, usage)
        self.size = label("", "muted")
        self.save = button("Save to keyboard", self._save, "primary")
        tools = row(self.record, button("Type text…", self._type_text), self.key_box,
                    button("Add key", self._add), button("Remove", self._remove, tip="Remove selected steps"),
                    button("Set all waits…", self._waits), None)
        self.editor = panel(row(self.name, self.repeat), tools, self.table,
                            row(self.size, None, button("Clear", lambda: self._edit(codec.Macro())), self.save))
        self.body.addWidget(left)
        self.body.addWidget(self.editor, 1)

    @property
    def slot(self) -> int:
        return max(0, self.list.currentRow())

    def stored(self, slot: int) -> codec.Macro:
        return codec.decode(self.session.macros.get(slot, b""))

    @property
    def macro(self) -> codec.Macro:
        return self.drafts.get(self.slot, self.stored(self.slot))

    def loaded(self):
        self.drafts = {s: m for s, m in self.drafts.items() if m != self.stored(s)}

    def refresh(self):
        self.setEnabled(bool(self.state))
        names = self.session.preferences.get("macro_names", {})
        for slot in range(p.MACRO_SLOTS):
            count = len(self.drafts.get(slot, self.stored(slot)).steps)
            text = f"M{slot + 1}  {names.get(str(slot)) or ('Empty' if not count else f'{count} steps')}"
            self.list.item(slot).setText(text + (" •" if slot in self.drafts else ""))
        macro = self.macro
        if not self.name.hasFocus():
            self.name.setText(str(names.get(str(self.slot), "")))
        for widget in (self.repeat, self.table):
            widget.blockSignals(True)
        self.repeat.setValue(macro.repeat)
        self.table.setRowCount(len(macro.steps))
        for i, step in enumerate(macro.steps):
            for column, text in enumerate((step.label, "Press" if step.pressed else "Release", str(step.delay))):
                item = QTableWidgetItem(text)
                if column < 2:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(i, column, item)
        for widget in (self.repeat, self.table):
            widget.blockSignals(False)
        self.size.setText("Recording. Press keys, then click Stop." if self._recording else
                          f"{len(macro.steps)} steps" if macro.steps else
                          "Record keys, type text, or add keys one by one.")
        self.save.setEnabled(self.slot in self.drafts and not self._recording)

    def _edit(self, macro: codec.Macro):
        if not self.state:
            return
        if macro == self.stored(self.slot):
            self.drafts.pop(self.slot, None)
        else:
            self.drafts[self.slot] = macro
        self.refresh()

    def _cell_changed(self, item):
        steps = list(self.macro.steps)
        text = item.text().strip()
        if item.column() == 2 and text.isdigit() and int(text) <= 65535:
            steps[item.row()] = replace(steps[item.row()], delay=int(text))
            self._edit(replace(self.macro, steps=tuple(steps)))
        else:
            self.session.message.emit("Waits are whole numbers from 0 to 65535.", "bad")
            self.refresh()

    def _add(self):
        code = self.key_box.currentData()
        new = (codec.Step(code, True), codec.Step(code, False))
        self._edit(replace(self.macro, steps=self.macro.steps + new))
        self.table.scrollToBottom()

    def _remove(self):
        rows = {index.row() for index in self.table.selectedIndexes()}
        self._edit(replace(self.macro, steps=tuple(s for i, s in enumerate(self.macro.steps) if i not in rows)))

    def _type_text(self):
        text, ok = QInputDialog.getText(self, "Type text", "Text the macro should type (US layout):")
        if ok and text:
            try:
                self._edit(replace(self.macro, steps=self.macro.steps + codec.type_text(text)))
            except ValueError as exc:
                self.session.message.emit(str(exc), "bad")

    def _waits(self):
        value, ok = QInputDialog.getInt(self, "Set all waits", "Milliseconds after every step:", 20, 0, 65535)
        if ok:
            self._edit(codec.with_delay(self.macro, value))

    def _rename(self):
        names = dict(self.session.preferences.get("macro_names", {}))
        text = self.name.text().strip()
        if names.get(str(self.slot), "") != text:
            names[str(self.slot)] = text
            self.session.preferences.set("macro_names", names)
            self.refresh()

    def _save(self):
        slot, macro = self.slot, self.macro
        try:
            blob = codec.encode(macro)
        except ValueError as exc:
            self.session.message.emit(str(exc), "bad")
            return

        def done(_result):
            self.session.macros[slot] = blob
            if self.drafts.get(slot) == macro:
                self.drafts.pop(slot)
        self.save.setEnabled(False)
        self.session.run(lambda board: board.set_macro(slot, blob), done, f"M{slot + 1} saved")

    # ----- recording -----
    def _toggle_record(self):
        if self._recording:
            self._stop()
        else:
            self._recording, self._last, self._held = True, 0.0, set()
            self.record.setText("Stop")
            self.record.setChecked(True)
            QApplication.instance().installEventFilter(self)
            self._edit(replace(self.macro, steps=()))

    def _stop(self):
        if not self._recording:
            return
        self._recording = False
        QApplication.instance().removeEventFilter(self)
        self.record.setText("Record")
        self.record.setChecked(False)
        steps = self.macro.steps + tuple(codec.Step(code, False) for code in sorted(self._held))
        self._held = set()
        self._edit(replace(self.macro, steps=steps))

    def eventFilter(self, _watched, event):
        if not self._recording or event.type() not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease,
                                                       QEvent.Type.ShortcutOverride):
            return False
        if event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if not event.isAutoRepeat():
            code = usage_of(event.nativeScanCode(), event.nativeVirtualKey())
            if code is not None:
                self.recorded(code, event.type() == QEvent.Type.KeyPress)
        return True

    def recorded(self, code: int, pressed: bool, now: float | None = None):
        now = time.monotonic() if now is None else now
        if pressed == (code in self._held):
            return  # the same event delivered to a second widget
        (self._held.add if pressed else self._held.discard)(code)
        steps = list(self.macro.steps)
        if steps:
            steps[-1] = replace(steps[-1], delay=max(1, min(65535, round((now - self._last) * 1000))))
        self._last = now
        self._edit(replace(self.macro, steps=(*steps, codec.Step(code, pressed))))
        self.table.scrollToBottom()

    def leave(self):
        self._stop()
