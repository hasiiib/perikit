"""The editor panels under the keyboard drawing."""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QMessageBox,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from pathlib import Path

from .. import actions, changes, macros as macro_codec, packets as p
from ..layout import by_usage
from ..storage import BACKUPS, backup_path, export_state, import_state
from .board import Board, Cap
from .device_page import ComputerPanel
from .live_light import LiveLights, LivePanel
from .session import Session
from .tester import Tester
from .widgets import ActionButton, ActionPicker, Choice, ColourRow, FlowLayout, ValueSlider, button, label, panel, row


class Page(QWidget):
    """One tab. `shows_board` pages share the keyboard drawing above them."""

    shows_board = True
    multi = False
    painting = False
    selects = True

    def __init__(self, session: Session, board: Board):
        super().__init__()
        self.session, self.board = session, board
        self.body = QHBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(12)

    @property
    def state(self):
        return self.session.state

    def caps(self) -> dict[int, Cap]:
        return {k.slot: Cap(k.label) for k in self.board.keys}

    def refresh(self) -> None:
        """Show the current state and selection."""

    def leave(self) -> None:
        """Called when another tab opens."""

    def key_label(self, slot: int) -> str:
        return self.board.by_slot[slot].label

    def slots_of(self, *usages: int) -> list[int]:
        """Where these keys sit on this model."""
        keys = self.state.factory.keys if self.state else []
        return [k.slot for u in usages for k in self.board.keys if keys and keys[k.slot] == actions.key(u)]


def millimetres(counts: int, per_mm: int = 100) -> str:
    return f"{counts / per_mm:.2f} mm"


class KeysPage(Page):
    def __init__(self, session, board):
        super().__init__(session, board)
        self.layer = Choice([("Base layer", "base"), ("Fn layer", "fn")])
        self.layer.set_value("base")
        self.layer.changed.connect(lambda _v: self.window().refresh())
        self.fn_set = Choice([(f"Fn set {i + 1}", i) for i in range(p.FN_SETS)])
        self.fn_set.setToolTip("The keyboard stores two Fn layers. Pick the one in use.")
        self.fn_set.changed.connect(lambda i: session.set_options(fn_profile=i))
        self.title, self.now = label("", "heading", True), label("", "muted", True)
        self.reset = button("Reset this key", self._reset)
        self.reset_all = button("Reset layer", self._reset_all)
        left = panel(self.layer, self.fn_set, self.title, self.now, None, row(self.reset, self.reset_all))
        left.setFixedWidth(270)
        self.picker = ActionPicker()
        self.picker.picked.connect(self._assign)

        names = [(actions.USAGES[u], u) for u in actions.USAGES]
        self.combo_mod = QComboBox()
        self.combo_key = QComboBox()
        for usage in actions.MODIFIERS:
            self.combo_mod.addItem(actions.USAGES[usage], usage)
        self.combo_mod2 = QComboBox()
        self.combo_mod2.addItem("No second modifier", 0)
        for usage in actions.MODIFIERS:
            self.combo_mod2.addItem(actions.USAGES[usage], usage)
        for name, usage in names:
            if usage not in actions.MODIFIERS:
                self.combo_key.addItem(name, usage)
        self.combo_set = button("Set combination", self._assign_combo)
        combo = row(label("Combination", "muted"), self.combo_mod, self.combo_mod2, self.combo_key,
                    self.combo_set, None)
        self.body.addWidget(left)
        self.body.addWidget(panel(self.picker, combo), 1)

    @property
    def on_fn(self) -> bool:
        return self.layer.value() == "fn"

    def _entries(self):
        return self.state.fn if self.on_fn else self.state.layers[0]

    def _factory(self):
        factory = self.state.factory
        return factory.fn.get(int(self.state.options.mac), self.state.fn) if self.on_fn else factory.keys

    def caps(self):
        if not self.state:
            return super().caps()
        entries, factory = self._entries(), self._factory()
        out = {}
        for key in self.board.keys:
            entry = entries[key.slot]
            changed = entry != factory[key.slot]
            if self.on_fn:
                out[key.slot] = Cap(key.label, actions.short(entry, True), changed)
            elif changed:
                out[key.slot] = Cap(key.label, actions.short(entry), True)
            else:
                out[key.slot] = Cap(key.label)
        return out

    def refresh(self):
        slot = self.board.selected[-1] if self.board.selected else None
        ready = bool(self.state) and slot is not None
        self.picker.setEnabled(ready)
        self.combo_set.setEnabled(ready)
        self.reset.setEnabled(ready)
        self.reset_all.setEnabled(bool(self.state))
        # The older boards have one Fn layer per profile instead of numbered sets.
        self.fn_set.setVisible(self.on_fn and not (self.state and self.state.model.classic))
        self.fn_set.set_value(self.state.options.fn_profile if self.state else None)
        if not ready:
            self.title.setText("Select a key")
            self.now.setText("Click a key above, then choose what it does.")
            return
        entry = self._entries()[slot]
        self.title.setText(f"{'Fn + ' if self.on_fn else ''}{self.key_label(slot)}")
        text = f"Now: {actions.name(entry, self.on_fn)}"
        if not self.on_fn and changes.kind(self.state, slot) not in (p.NORMAL, p.SNAP):
            text += "\nThis key has an advanced behaviour. Edit it in Advanced."
            self.picker.setEnabled(False)
            self.combo_set.setEnabled(False)
            self.reset.setEnabled(False)
        self.now.setText(text)

    def _change(self, slot, entry) -> changes.Change:
        return changes.Change(fn={slot: entry}) if self.on_fn else changes.Change().key(0, slot, entry)

    def _assign(self, entry: bytes):
        if not self.board.selected or not self.state:
            return
        slot = self.board.selected[-1]
        base = list(self.state.layers[0])
        base[slot] = entry
        if not self.on_fn and actions.FN not in [base[k.slot] for k in self.board.keys]:
            self.session.message.emit("Keep at least one Fn key, or the Fn layer becomes unreachable.", "bad")
            return
        self.session.apply(self._change(slot, entry), f"{self.key_label(slot)} is now {actions.name(entry, self.on_fn)}")

    def _assign_combo(self):
        first, second, key = (box.currentData() for box in (self.combo_mod, self.combo_mod2, self.combo_key))
        if second and second != first:
            self._assign(actions.combo(first, second, key))
        else:
            self._assign(actions.combo(first, key))

    def _reset(self):
        self._assign(self._factory()[self.board.selected[-1]])

    def _reset_all(self):
        name = "Fn layer" if self.on_fn else "base layer"
        factory = self._factory()
        if self.on_fn:
            change = changes.Change(fn=dict(enumerate(factory[:126])))
        else:
            change = changes.Change()
            for slot in range(126):
                if changes.kind(self.state, slot) in (p.NORMAL, p.SNAP):
                    change.key(0, slot, factory[slot])
        self.session.apply(change, f"The {name} is back to factory keys")


# name, tip, (actuation, rapid trigger, sensitivity)
PRESETS = (("Fast", "0.5 mm, Rapid Trigger 0.15 mm", (50, True, 15)),
           ("Gaming", "1.2 mm, Rapid Trigger 0.3 mm", (120, True, 30)),
           ("Typing", "2 mm, no Rapid Trigger", (200, False, 50)))


class SwitchesPage(Page):
    multi = True

    def __init__(self, session, board):
        super().__init__(session, board)
        self.title, self.hint = label("", "heading"), label("", "muted", True)
        pick = row(button("All", lambda: board.select(k.slot for k in board.keys)),
                   button("WASD", lambda: board.select(self.slots_of(26, 4, 22, 7))),
                   button("None", lambda: board.select([])), None)
        presets = [button(name, lambda v=values: self._preset(*v), tip=tip) for name, tip, values in PRESETS]
        self.presets = QWidget()
        inner = row(*presets, None)
        inner.setContentsMargins(0, 0, 0, 0)
        self.presets.setLayout(inner)
        self.live = QCheckBox("Show live travel")
        self.live.setToolTip("Test keys: shows how far each key is pressed, in mm")
        self.live.toggled.connect(self._live)
        self.reset = button("Reset to factory", self._reset)
        left = panel(self.title, self.hint, pick, label("Presets", "muted"), self.presets, None, self.live, self.reset)
        left.setFixedWidth(270)

        def show(v):
            return millimetres(v)
        self.actuation = ValueSlider("Actuation point", 10, 330, show, 5, "How deep a key must go to register")
        self.separate = QCheckBox("Separate release point")
        self.release = ValueSlider("Release point", 10, 330, show, 5, "How far a key must rise to release")
        self.dead = ValueSlider("Bottom dead zone", 0, 250, show, 5, "Ignores movement near the bottom")
        self.rapid = QCheckBox("Rapid Trigger")
        self.rapid.setToolTip("Keys register and release as soon as they change direction")
        self.rt_press = ValueSlider("Press sensitivity", 1, 200, show, 1, "Travel down needed to press again")
        self.rt_release = ValueSlider("Release sensitivity", 1, 200, show, 1, "Travel up needed to release")
        self.sliders = (self.actuation, self.release, self.dead, self.rt_press, self.rt_release)
        for slider in self.sliders:
            slider.committed.connect(self._save)
        for box in (self.separate, self.rapid):
            box.clicked.connect(self._save)
        self.travel_box = panel(self.actuation, self.separate, self.release, self.dead, None)
        self.rapid_box = panel(self.rapid, label("Re-presses the moment a key moves down again, "
                                                 "without returning to the actuation point.", "muted", True),
                               self.rt_press, self.rt_release, None)
        self.body.addWidget(left)
        self.body.addWidget(self.travel_box, 1)
        self.body.addWidget(self.rapid_box, 1)
        session.travel_changed.connect(self._live_state)

    def caps(self):
        if not self.state:
            return super().caps()
        s, usual = self.state.switches, self.state.factory.switches[p.ACTUATION]
        out = {}
        for key in self.board.keys:
            text = f"{s[p.ACTUATION][key.slot] / 100:.2f}".rstrip("0").rstrip(".")
            fast = bool(s[p.MODE][key.slot] & p.RAPID_TRIGGER)
            out[key.slot] = Cap(key.label, f"{text} RT" if fast else text,
                                fast or s[p.ACTUATION][key.slot] != usual[key.slot])
        return out

    def refresh(self):
        slots = self.board.selected
        ready = bool(self.state and slots)
        for box in (self.travel_box, self.rapid_box, self.reset, self.presets):
            box.setEnabled(ready)
        self.live.setEnabled(bool(self.state))
        if not ready:
            self.title.setText("Select keys")
            self.hint.setText("Click a key, drag over several, or Ctrl-click to add more.")
            return
        self.title.setText(self.key_label(slots[0]) if len(slots) == 1 else f"{len(slots)} keys")
        s, slot = self.state.switches, slots[-1]
        mixed = any(len({s[c][k] for k in slots}) > 1 for c in (p.ACTUATION, p.RELEASE, p.RT_PRESS,
                                                                p.RT_RELEASE, p.DEAD_ZONE))
        self.hint.setText("These keys differ. A change here sets them all." if mixed
                          else "Changes save as you make them.")
        actuation, release = s[p.ACTUATION][slot], s[p.RELEASE][slot]
        rapid = bool(s[p.MODE][slot] & p.RAPID_TRIGGER)
        self.actuation.set_value(actuation)
        self.separate.setChecked(release < actuation and not rapid)
        self.release.set_value(min(release, actuation))
        self.dead.set_value(s[p.DEAD_ZONE][slot])
        self.rapid.setChecked(rapid)
        self.rt_press.set_value(s[p.RT_PRESS][slot])
        self.rt_release.set_value(s[p.RT_RELEASE][slot])
        self.separate.setEnabled(not rapid)
        self.release.setEnabled(self.separate.isChecked())
        self.rt_press.setEnabled(rapid)
        self.rt_release.setEnabled(rapid)

    def _save(self, _value=None):
        if not self.state or not self.board.selected:
            return
        rapid = self.rapid.isChecked()
        separate = self.separate.isChecked() and not rapid
        release = self.release.value()
        if separate and release >= self.actuation.value():
            release = max(10, self.actuation.value() - 20)
        self.session.apply(changes.set_travel(
            self.state, self.board.selected, actuation=self.actuation.value(),
            release=release if separate else None, rapid=rapid, rt_press=self.rt_press.value(),
            rt_release=self.rt_release.value(), dead_zone=self.dead.value()))

    def _preset(self, actuation, rapid, step):
        dead = self.state.switches[p.DEAD_ZONE][self.board.selected[-1]]
        self.session.apply(changes.set_travel(
            self.state, self.board.selected, actuation=actuation, release=None, rapid=rapid,
            rt_press=step, rt_release=step, dead_zone=dead))

    def _reset(self):
        self.session.apply(changes.reset_travel(self.state, self.board.selected), "Back to factory travel")

    def _live(self, on: bool):
        self.session.start_travel() if on else self.session.stop_travel()

    def _live_state(self, on: bool):
        self.live.blockSignals(True)
        self.live.setChecked(on)
        self.live.blockSignals(False)

    def leave(self):
        self.session.stop_travel()


EVENTS = ("First point down", "Full press", "Leaving full press", "First point up")


class AdvancedPage(Page):
    KINDS = ((p.NORMAL, "Normal", "One key, one action."),
             (p.MOD_TAP, "Mod-Tap", "Tap for one action, hold for another."),
             (p.TOGGLE, "Toggle", "Press once to hold the key down, press again to let go."),
             (p.DKS, "DKS", "Up to four actions at different depths of one press."),
             (p.SNAP, "Snap Tap", "Pairs two keys. The one pressed last wins, as with A and D."))

    def __init__(self, session, board):
        super().__init__(session, board)
        self._shown = None
        self.title, self.now = label("", "heading"), label("", "muted", True)
        self.kind = Choice([(name, k) for k, name, _ in self.KINDS])
        self.kind.changed.connect(self._kind_chosen)
        self.help = label("", "muted", True)
        self.save = button("Save to key", self._save, "primary")
        left = panel(self.title, self.now, None, self.save)
        left.setFixedWidth(270)

        self.hold, self.tap = ActionButton(), ActionButton()
        self.tap_time = ValueSlider("Hold after", 5, 100, lambda v: f"{v * 10} ms")
        mod = QWidget()
        grid = QGridLayout(mod)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(label("Tap"), 0, 0)
        grid.addWidget(self.tap, 0, 1)
        grid.addWidget(label("Hold"), 1, 0)
        grid.addWidget(self.hold, 1, 1)
        grid.addWidget(self.tap_time, 2, 0, 1, 2)
        grid.setColumnStretch(2, 1)
        grid.setRowStretch(3, 1)

        self.toggled = ActionButton()
        self.repeat = QCheckBox("Repeat the key while it is on")
        toggle = QWidget()
        box = QVBoxLayout(toggle)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(row(label("Key"), self.toggled, None))
        box.addWidget(self.repeat)
        box.addStretch(1)

        dks = QWidget()
        grid = QGridLayout(dks)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(5)
        for column, text in enumerate(("Action", "Starts at", "Ends at")):
            grid.addWidget(label(text, "muted"), 0, column)
        self.dks_rows = []
        for i in range(4):
            entry, start, end = ActionButton(), QComboBox(), QComboBox()
            start.addItems(EVENTS)
            end.addItems(("Tap only", *EVENTS[1:]))
            for column, widget in enumerate((entry, start, end)):
                grid.addWidget(widget, i + 1, column)
            self.dks_rows.append((entry, start, end))
        self.first_point = ValueSlider("First point", 10, 200, millimetres, 5)
        grid.addWidget(self.first_point, 5, 0, 1, 3)
        grid.setRowStretch(6, 1)

        self.partner = QComboBox()
        snap = QWidget()
        box = QVBoxLayout(snap)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(row(label("Pair with"), self.partner, None))
        box.addStretch(1)

        self.stack = QStackedWidget()
        self._index = {}
        for value, widget in ((p.NORMAL, QWidget()), (p.MOD_TAP, mod), (p.TOGGLE, toggle),
                              (p.DKS, dks), (p.SNAP, snap)):
            self._index[value] = self.stack.addWidget(widget)
        self.editor = panel(row(self.kind, None), self.help, self.stack)
        self.body.addWidget(left)
        self.body.addWidget(self.editor, 1)

    def loaded(self):
        self._shown = None
        self.partner.clear()
        for key in self.board.keys:
            self.partner.addItem(key.label if key.label not in ("Shift", "Ctrl", "Alt")
                                 else actions.name(self.state.factory.keys[key.slot]), key.slot)

    def caps(self):
        if not self.state:
            return super().caps()
        names = {p.MOD_TAP: "Tap", p.TOGGLE: "Toggle", p.TOGGLE_REPEAT: "Toggle", p.DKS: "DKS"}
        out = {}
        for key in self.board.keys:
            other = changes.partner(self.state, key.slot)
            if other in self.board.by_slot:
                note = f"↔ {self.key_label(other)}"
            else:
                note = names.get(changes.kind(self.state, key.slot), "")
            out[key.slot] = Cap(key.label, note, bool(note))
        return out

    def refresh(self):
        slot = self.board.selected[-1] if self.board.selected else None
        ready = bool(self.state) and slot is not None
        self.editor.setEnabled(ready)
        self.save.setEnabled(ready)
        if not ready:
            self._shown = None
            self.title.setText("Select a key")
            self.now.setText("Give one key several jobs, or make two keys work as a pair.")
            return
        stored = changes.kind(self.state, slot)
        stored = p.TOGGLE if stored == p.TOGGLE_REPEAT else stored
        self.title.setText(self.key_label(slot))
        self.now.setText("Now: " + next((n for k, n, _ in self.KINDS if k == stored), "Unknown"))
        layers, switches = self.state.layers, self.state.switches
        signature = (slot, switches[p.MODE][slot], switches[p.PARTNER][slot], switches[p.TAP_TIME][slot],
                     switches[p.DKS_FIRST][slot], tuple(layer[slot] for layer in layers), self.state.dks.get(slot))
        if signature == self._shown:
            return  # keep unsaved edits when something else changed
        self._shown = signature
        own = self.state.factory.keys[slot]
        base = layers[0][slot]
        self.tap.set_entry(layers[1][slot] if stored == p.MOD_TAP else base)
        self.hold.set_entry(base if stored == p.MOD_TAP else actions.key(224))
        self.tap_time.set_value((switches[p.TAP_TIME][slot] if stored == p.MOD_TAP else 0) or 20)
        self.toggled.set_entry(base)
        self.repeat.setChecked(changes.kind(self.state, slot) == p.TOGGLE_REPEAT)
        saved = self.state.dks.get(slot, bytes(4)) if stored == p.DKS else bytes(4)
        for i, (entry, start, end) in enumerate(self.dks_rows):
            if stored == p.DKS:
                entry.set_entry(layers[i][slot])
                when = p.decode_dks(saved[i]) or (0, 3)
            else:
                entry.set_entry(own if i == 0 else bytes(4))
                when = (0, 3) if i == 0 else (1, 1)
            start.setCurrentIndex(when[0])
            end.setCurrentIndex(0 if when[0] == when[1] else when[1])
        self.first_point.set_value(switches[p.DKS_FIRST][slot])
        other = changes.partner(self.state, slot)
        if other is None:          # A with D, W with S, everything else with D
            pairs = {4: 7, 7: 4, 26: 22, 22: 26}
            other = next(iter(self.slots_of(pairs.get(own[2], 7) if not own[0] else 7)), None)
        self.partner.setCurrentIndex(max(0, self.partner.findData(other)))
        self._show_kind(stored)

    def _show_kind(self, value):
        self.kind.set_value(value)
        self.stack.setCurrentIndex(self._index.get(value, 0))
        self.help.setText(next((h for k, _, h in self.KINDS if k == value), ""))

    def _kind_chosen(self, value):
        self._show_kind(value)

    def _save(self):
        slot, chosen, state = self.board.selected[-1], self.kind.value(), self.state
        try:
            if chosen == p.MOD_TAP:
                change = changes.make_mod_tap(state, slot, self.hold.entry, self.tap.entry,
                                              self.tap_time.value() * 10)
            elif chosen == p.TOGGLE:
                change = changes.make_toggle(state, slot, self.toggled.entry, self.repeat.isChecked())
            elif chosen == p.DKS:
                rows = []
                for entry, start, end in self.dks_rows:
                    begin = start.currentIndex()
                    finish = end.currentIndex() or begin
                    if finish < begin:
                        raise ValueError("An action cannot end before it starts.")
                    rows.append((entry.entry, (begin, finish)))
                change = changes.make_dks(state, slot, rows, self.first_point.value())
            elif chosen == p.SNAP:
                change = changes.make_snap(state, slot, self.partner.currentData())
            else:
                change = changes.make_normal(state, slot)
        except ValueError as exc:
            self.session.message.emit(str(exc), "bad")
            return
        self.session.apply(change)


EFFECTS = (("Off", 0, ()), ("Static", 1, ()), ("Breathing", 2, ()), ("Spectrum", 3, ()),
           ("Wave", 4, ("Right", "Left", "Down", "Up")), ("Ripple", 5, ()), ("Raindrop", 6, ()),
           ("Snake", 7, ("Zigzag", "Spiral")), ("Key press", 8, ()), ("Converge", 9, ()),
           ("Sine wave", 10, ()), ("Kaleidoscope", 11, ("Outward", "Inward")),
           ("Line wave", 12, ("Right", "Left")), ("Laser", 14, ()),
           ("Circle wave", 15, ("Counter-clockwise", "Clockwise")), ("Dazzle", 16, ()),
           ("Rainfall", 17, ()), ("Meteor", 18, ()), ("Press to dim", 19, ()), ("Per key", 13, ()))


class LightingPage(Page):
    selects = False
    lights: LiveLights | None = None

    def __init__(self, session, board):
        super().__init__(session, board)
        self.pictures: dict[int, tuple[int, int, int]] = {}
        self._dirty, self.index = False, 0
        flow_host = QWidget()
        flow = FlowLayout()
        flow_host.setLayout(flow)
        self.effects = {}
        for name, mode, _options in (*EFFECTS, ("Effect 23", 23, ()), ("Effect 24", 24, ())):
            item = button(name, lambda m=mode: self._effect(m), "action")
            item.setCheckable(True)
            self.effects[mode] = item
            flow.addWidget(item)
        self.direction = QComboBox()
        self.direction.activated.connect(lambda i: self._set(option=i))
        self.direction_row = QWidget()
        inner = row(label("Direction"), self.direction, None)
        inner.setContentsMargins(0, 0, 0, 0)
        self.direction_row.setLayout(inner)
        self.top = 4               # highest brightness of this model
        self.brightness = ValueSlider("Brightness", 0, 4, lambda v: f"{v * 100 // self.top}%")
        self.speed = ValueSlider("Speed", 0, 4, lambda v: str(v + 1))
        self.brightness.committed.connect(lambda v: self._set(brightness=v))
        self.speed.committed.connect(lambda v: self._set(speed=v))
        self.rainbow = QCheckBox("Rainbow colours")
        self.rainbow.clicked.connect(lambda on: self._set(rainbow=on))
        self.colours = ColourRow()
        self.colours.picked.connect(self._colour)
        self.picture = Choice([(str(i + 1), i) for i in range(p.PICTURES)])
        self.picture.changed.connect(self._show_picture)
        self.picture_row = QWidget()
        inner = row(label("Picture"), self.picture, None)
        inner.setContentsMargins(0, 0, 0, 0)
        self.picture_row.setLayout(inner)
        self.paint_hint = label("Pick a colour, then click or drag over keys.", "muted", True)
        self.send = button("Send to keyboard", self._send, "primary")
        self.fill = button("Fill all", self._fill)
        self.clear = button("Clear", self._clear)
        self.paint_row = QWidget()
        inner = row(self.send, self.fill, self.clear, None)
        inner.setContentsMargins(0, 0, 0, 0)
        self.paint_row.setLayout(inner)
        self.controls = panel(self.brightness, self.speed, self.picture_row, self.colours, self.rainbow, self.paint_hint,
                              self.paint_row, None)
        self.views = QStackedWidget()
        own = QWidget()
        sides = QHBoxLayout(own)
        sides.setContentsMargins(0, 0, 0, 0)
        sides.setSpacing(12)
        sides.addWidget(panel(label("Effect", "heading"), flow_host, self.direction_row, None), 1)
        sides.addWidget(self.controls, 1)
        self.views.addWidget(own)
        self.source = Choice((("Effects of the keyboard", 0), ("Live from this computer", 1)))
        self.source.set_value(0)
        self.source.changed.connect(self.show_source)
        self.source.hide()
        column = QVBoxLayout()
        column.setSpacing(8)
        column.addWidget(self.source, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(self.views, 1)
        self.body.addLayout(column)
        self.brush = (255, 32, 32)
        self._pending = QTimer(self, singleShot=True, interval=120)
        self._pending.timeout.connect(self._flush)
        self._wanted: p.Lighting | None = None

    def add_live(self, lights: LiveLights) -> None:
        self.lights = lights
        self.live = LivePanel(lights, lambda: lights.board_key, bars=True,
                              note="The keyboard only shows this light and does not store it. Without a cable it uses more battery.")
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.live)
        self.views.addWidget(area)

    def show_source(self, index: int) -> None:
        self.source.set_value(index)
        self.views.setCurrentIndex(index)
        self.window().refresh()

    @property
    def shows_board(self):
        return self.views.currentIndex() == 0

    @property
    def painting(self):
        return bool(self.state) and self.light.mode == p.PICTURE_MODE and self.shows_board

    @property
    def light(self) -> p.Lighting:
        return self._wanted or self.state.lighting

    def loaded(self):
        model = self.state.model
        for mode, item in self.effects.items():
            item.setVisible(mode in (0, p.PICTURE_MODE) or (mode in model.effects if model.effects else mode < 23))
        self.top = model.brightness
        self.brightness.slider.setMaximum(self.top)
        self._take_picture(self.light.option if self.light.mode == p.PICTURE_MODE else 0)
        if self.lights:
            possible = self.lights.possible()
            self.source.setVisible(possible)
            playing = possible and bool(self.lights.look(self.lights.board_key).effect)
            self.source.set_value(int(playing))
            self.views.setCurrentIndex(int(playing))
            self.live.refresh()

    def _take_picture(self, index: int):
        """Edit a copy of what the keyboard holds."""
        self.index = min(index, len(self.state.pictures) - 1)
        self.pictures = dict(self.state.pictures[self.index])
        self._dirty = False

    def _show_picture(self, index: int):
        self._take_picture(index)
        self._set(option=index)

    def caps(self):
        caps = super().caps()
        if self.state and self.painting:
            for slot, cap in caps.items():
                cap.colour = self.pictures.get(slot, (12, 13, 16))
        elif self.state and self.light.mode == 1 and not self.light.rainbow and self.light.brightness:
            strength = .35 + .65 * min(1, self.light.brightness / self.state.model.brightness)
            for cap in caps.values():
                cap.colour = tuple(round(c * strength) for c in self.light.rgb)
        return caps

    def refresh(self):
        self.setEnabled(bool(self.state))
        if not self.state:
            return
        light, painting = self.light, self.painting
        for mode, item in self.effects.items():
            item.setChecked(mode == light.mode)
        options = next((o for _, m, o in EFFECTS if m == light.mode), ())
        self.direction_row.setVisible(bool(options))
        if options:
            self.direction.clear()
            self.direction.addItems(options)
            self.direction.setCurrentIndex(min(light.option, len(options) - 1))
        self.brightness.set_value(light.brightness)
        self.brightness.setVisible(light.mode != 0)
        self.speed.set_value(light.speed)
        self.speed.setVisible(light.mode not in (0, 1, p.PICTURE_MODE))
        self.rainbow.setChecked(light.rainbow)
        self.rainbow.setVisible(light.mode not in (0, 3, p.PICTURE_MODE))
        self.paint_hint.setVisible(painting)
        self.paint_row.setVisible(painting)
        self.picture_row.setVisible(painting and len(self.state.pictures) > 1)
        self.picture.set_value(self.index)
        self.send.setEnabled(self._dirty)
        self.colours.set_colour(self.brush if painting else light.rgb)

    def _set(self, **values):
        """Preview at once, send the newest value shortly after."""
        if not self.state:
            return
        self._wanted = replace(self.light, **values)
        self._pending.start()
        self.window().refresh()

    def _flush(self):
        wanted = self._wanted
        if wanted is None or not self.state:
            self._wanted = None
            return

        def done(_result):
            self.state.lighting = wanted
            if self._wanted is wanted:
                self._wanted = None
        if self.lights:
            self.lights.stop(self.lights.board_key)
        self.session.run(lambda board: board.set_lighting(wanted), done, "Lighting saved")

    def connection_lost(self):
        self._wanted = None

    def _effect(self, mode):
        self._set(mode=mode, option=self.index if mode == p.PICTURE_MODE else 0)

    def _colour(self, rgb):
        if self.painting:
            self.brush = rgb
            self.refresh()
        else:
            self._set(rgb=rgb, rainbow=False)

    def paint(self, slot: int):
        self.pictures[slot] = self.brush
        self._dirty = True
        self.window().refresh()

    def _fill(self):
        for key in self.board.keys:
            self.pictures[key.slot] = self.brush
        self._dirty = True
        self.window().refresh()

    def _clear(self):
        self.pictures = {}
        self._dirty = True
        self.window().refresh()

    def _send(self):
        colours, index, state = dict(self.pictures), self.index, self.state

        def done(_result):
            state.pictures[index] = colours
            if self.index == index:
                self._dirty = self.pictures != colours
        self.send.setEnabled(False)
        self.session.run(lambda board: board.set_picture(index, colours), done, f"Picture {index + 1} saved")


class SettingsPage(Page):
    shows_board = False

    def __init__(self, session, board):
        super().__init__(session, board)
        self.rate = Choice([(f"{hz // 1000}K" if hz >= 1000 else str(hz), hz) for hz in p.RATES.values()])
        self.rate.changed.connect(self._rate)
        self.system = Choice([("Windows / Linux", False), ("Mac", True)])
        self.system.changed.connect(lambda mac: session.set_options(mac=mac))
        self.guard = QCheckBox("Ignore accidental touches")
        self.guard.clicked.connect(lambda on: session.set_options(tap_guard=on))
        self.stability = ValueSlider("Rapid Trigger stability", 0, 5, lambda v: f"{v * 25} ms" if v else "Off")
        self.stability.committed.connect(lambda v: session.set_options(rt_stability=v))
        self.debounce = ValueSlider("Key response (debounce)", 1, 10, lambda v: f"{v} ms", 1,
                                    "Lower is faster. Raise it if keys register twice.")
        self.debounce.committed.connect(self._debounce)
        self.sleep = ValueSlider("Sleep when wireless, after", 0, 60, lambda v: f"{v} min" if v else "Never")
        self.sleep.committed.connect(self._sleep)
        self.edge = QComboBox()
        self.edge.addItems(p.EDGE_EFFECTS)
        self.edge.activated.connect(lambda i: self._edge(mode=i))
        self.edge_level = ValueSlider("Edge brightness", 0, 4, lambda v: f"{v * 25}%")
        self.edge_level.committed.connect(lambda v: self._edge(brightness=v))
        self.edge_colour = ColourRow()
        self.edge_colour.picked.connect(lambda rgb: self._edge(rgb=rgb, rainbow=False))
        self.edge_row = QWidget()
        inner = QVBoxLayout(self.edge_row)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addLayout(row(label("Edge light"), self.edge, None))
        inner.addWidget(self.edge_level)
        inner.addWidget(self.edge_colour)
        self.info = label("", "muted", True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.rate_box = QWidget()
        inner = QVBoxLayout(self.rate_box)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(label("Polling rate", "heading"))
        inner.addLayout(row(self.rate, None))
        inner.addWidget(label("How many times per second the keyboard reports. The keyboard may reconnect "
                              "for a moment.", "muted", True))
        self.device = panel(
            self.rate_box, label("System", "heading"), row(self.system, None), self.guard, self.stability,
            self.debounce, self.sleep, self.edge_row, None, self.info)
        self.copy_to = QComboBox()
        self.copy_button = button("Copy…", self._copy)
        self.copy_row = QWidget()
        inner = QVBoxLayout(self.copy_row)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.addWidget(label("Copy profile", "heading"))
        inner.addLayout(row(label("Copy the active profile's keys and switches to"), self.copy_to, self.copy_button, None))
        self.factory_help = label("", "muted", True)
        self.factory_button = button("", self._factory)
        self.files = panel(
            label("Profile files", "heading"),
            label("A file holds the active profile's keys, Fn layer, switches, lighting, pictures and all macros.",
                  "muted", True),
            row(button("Export…", self._export), button("Import…", self._import), None),
            label("A copy of your original settings was saved the first time this app connected. "
                  f"You can import it from {str(BACKUPS).replace(str(Path.home()), '~')}.", "muted", True),
            self.copy_row,
            label("Factory settings", "heading"),
            self.factory_help, row(self.factory_button, None), None)
        self.computer = ComputerPanel(session.message.emit)
        left = QVBoxLayout()
        left.setSpacing(12)
        left.addWidget(self.device, 1)
        left.addWidget(self.computer)
        host = QWidget()
        host.setObjectName("page")
        columns = QHBoxLayout(host)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(12)
        columns.addLayout(left, 1)
        columns.addWidget(self.files, 1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(host)
        self.body.addWidget(area)

    def refresh(self):
        self.setEnabled(bool(self.state))
        if not self.state:
            self.info.setText("No keyboard connected")
            return
        s = self.state
        self.rate.set_value(s.rate)
        self.system.set_value(s.options.mac)
        for widget in (self.guard, self.stability):
            widget.setVisible(s.model.switches)
        self.rate_box.setVisible(s.rate is not None)
        self.rate.limit([hz for hz in p.RATES.values() if hz <= 1000 or s.model.fast or hz <= (s.rate or 0)])
        self.debounce.setVisible(s.debounce is not None)
        self.debounce.set_value(s.debounce or 1)
        self.sleep.setVisible(s.sleep is not None)
        self.sleep.set_value(round(s.sleep[1] / 60) if s.sleep else 0)
        self.edge_row.setVisible(s.edge is not None)
        if s.edge:
            self.edge.setCurrentIndex(s.edge.mode)
            self.edge_level.set_value(s.edge.brightness)
            self.edge_colour.set_colour(s.edge.rgb)
        self.factory_help.setText(
            "Resets the active profile's keys, Fn layer and switches. Lighting and macros stay. "
            "A backup is saved first." if s.factory.known else
            "Puts back the keys, Fn layer and switches this app read when it first saw this keyboard. "
            "A backup is saved first.")
        self.factory_button.setText("Restore factory settings…" if s.factory.known else "Restore first settings…")
        self.guard.setChecked(s.options.tap_guard)
        self.stability.set_value(s.options.rt_stability)
        if self.copy_to.property("from") != f"{s.model.id}/{s.profile}":
            self.copy_to.setProperty("from", f"{s.model.id}/{s.profile}")
            self.copy_to.clear()
            for i in range(s.model.profiles):
                if i != s.profile:
                    self.copy_to.addItem(f"Profile {i + 1}", i)
        self.copy_row.setVisible(s.model.profiles > 1)
        self.info.setText(f"{s.model.name} · board {s.model.id} · firmware {s.firmware}"
                          + ("" if s.model.tested else "\nThis model shares the protocol but has not been tested."))

    def _rate(self, hz):
        def done(_result):
            self.state.rate = hz
        self.session.run(lambda board: board.set_rate(hz), done, f"Polling rate is {hz} Hz")

    def _debounce(self, value):
        state = self.state
        self.session.run(lambda board: board.set_debounce(value), lambda _r: setattr(state, "debounce", value))

    def _sleep(self, minutes):
        """Both radios get the same time; deep sleep keeps its distance from it."""
        state, seconds = self.state, minutes * 60
        later = [max(0, deep - light) for light, deep in zip(state.sleep[:2], state.sleep[2:])]
        wanted = (seconds, seconds, *(min(0xFFFF, seconds + extra) if seconds else 0 for extra in later))
        self.session.run(lambda board: board.set_sleep(wanted), lambda _r: setattr(state, "sleep", wanted))

    def _edge(self, **values):
        state, wanted = self.state, replace(self.state.edge, **values)
        self.session.run(lambda board: board.set_edge(wanted), lambda _r: setattr(state, "edge", wanted), "Edge light saved")

    def _export(self):
        name, _ = QFileDialog.getSaveFileName(self, "Export profile", str(Path.home() / "keyboard-profile.json"),
                                              "Profile (*.json)")
        if name:
            try:
                export_state(Path(name), self.state, self.session.macros)
                self.session.message.emit(f"Exported to {name}", "good")
            except OSError as exc:
                self.session.message.emit(f"Could not write the file: {exc.strerror}", "bad")

    def _import(self):
        start = BACKUPS if BACKUPS.is_dir() else Path.home()
        name, _ = QFileDialog.getOpenFileName(self, "Import profile", str(start), "Profile (*.json)")
        if not name:
            return
        try:
            target, macros = import_state(Path(name), self.state)
        except ValueError as exc:
            self.session.message.emit(str(exc), "bad")
            return
        if self._ask("Import this profile?", f"It replaces profile {self.state.profile + 1} and the "
                     "macros on the keyboard. A backup is saved first."):
            self._write(target, macros, "Profile imported")

    def _copy(self):
        source, index = self.state, self.copy_to.currentData()
        if self._ask(f"Copy to profile {index + 1}?", f"This replaces the keys and switches of profile "
                     f"{index + 1}. A backup of it is saved first."):
            def work(board):
                board.copy_profile(source, index, lambda old: export_state(
                    backup_path(f"profile-{index + 1}-before-copy"), old, {}))
            self.session.run(self.session.own_light(work), lambda _r: self.session.light_back(), f"Copied to profile {index + 1}")

    def _factory(self):
        if self._ask("Restore settings?", f"This resets keys, Fn layer and switches of profile "
                     f"{self.state.profile + 1}. A backup is saved first."):
            def target(board):
                return board.factory_state(self.state)
            self._write(target, {}, "Settings restored")

    def _write(self, target, macros, text):
        current, old_macros = self.state, dict(self.session.macros)

        def work(board):
            export_state(backup_path("before-change"), current, old_macros)
            wanted = target(board) if callable(target) else target
            board.write_state(wanted, current)
            for slot, blob in macros.items():
                if macro_codec.decode(blob) != macro_codec.decode(old_macros.get(slot, b"")):
                    board.set_macro(slot, blob if blob.strip(b"\xff\0") else bytes(p.MACRO_BYTES))
        self.session.run(self.session.own_light(work), lambda _r: self.session.reload(), text)

    def _ask(self, title, text) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, title, QMessageBox.StandardButton.Cancel, self)
        box.setInformativeText(text)
        go = box.addButton(title.rstrip("?").split()[0], QMessageBox.ButtonRole.AcceptRole)
        box.exec()
        return box.clickedButton() is go


class TestPage(Page):
    shows_board = False

    def __init__(self, session, board):
        super().__init__(session, board)
        self.tester = Tester("keyboard")
        self.body.addWidget(self.tester)

    def showEvent(self, event) -> None:
        if self.session.state:               # what each key sends now, on the drawing of this model
            now = dict(enumerate(self.session.state.layers[0]))
            self.tester.set_places(by_usage(self.board.places, now))
        self.tester.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.tester.stop()
        super().hideEvent(event)

    def leave(self) -> None:
        self.tester.stop()
