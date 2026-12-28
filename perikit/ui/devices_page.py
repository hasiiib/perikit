"""Start screen: every keyboard, mouse and touchpad, with battery and what can be set up."""
from __future__ import annotations

import re
import time
from dataclasses import replace

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QProgressBar, QScrollArea, QVBoxLayout, QWidget,
)

from .. import catalog, devices, models, naming, shapes, system, transport, via
from ..keyboard import Keyboard
from ..transport import AccessError, DeviceError
from . import theme
from . import mouse_session
from .model_dialog import ALL, KINDS, NONE, TALL_ENTER, ModelDialog
from .mouse_session import MouseSession
from .session import READING, WAITING, Session, Worker
from .which import Which
from .widgets import Choice, battery_bar, button, label, panel, row

SECTIONS = (("New: choose what it is", lambda d: d.asks),
            ("Keyboards", lambda d: not d.asks and d.kind == "keyboard" and d.link != "Built in"),
            ("Mice and touchpads", lambda d: not d.asks and d.kind != "keyboard" and d.link != "Built in"),
            ("This computer", lambda d: d.link == "Built in"))


LOOK_MS, HIDDEN_MS, PEEK_SECONDS = 2000, 30_000, 600


def scan() -> tuple[list, list, dict]:
    """The devices, the keyboards of the ROYUAN platform, and the drivers for the others."""
    found = devices.scan()
    return found, list(transport.keyboards()), catalog.openers(found)


class DevicesPage(QWidget):
    open_keyboard = Signal(str)
    open_mouse = Signal()
    open_device = Signal(object, object, str)      # device, function that opens its driver
    about = Signal()
    ask = Signal()
    ask_for = Signal(object)                  # device
    options = Signal()
    charged = Signal()                        # a battery or a name changed
    told = Signal(object)                     # device whose model or layout the user chose

    def __init__(self, session: Session, mouse: MouseSession, scanner=scan, asker=Keyboard.open):
        super().__init__()
        self.setObjectName("page")
        self.session, self.mouse = session, mouse
        self._scanner, self._asker = scanner, asker
        self._scan: list[devices.Device] = []
        self._found: list[devices.Device] = []
        self._boards: list[str] = []
        self._openers: dict = {}
        self._peeked: dict[str, tuple] = {}   # address -> (percent, charging), when next to ask
        self._closed: set[str] = set()        # devices whose battery the system does not let this app read yet
        self._models: dict[str, str] = {}     # address -> model of a keyboard that is not the active one
        self._charges: list[devices.Charge] = []
        self._said: set[str] = set()          # receivers the user sorted since they were connected
        self.which = Which(self.window, self)
        self.which.found.connect(self._showed)
        self._use_choices()
        self.in_use = None                    # address of the device that is open on its own page
        self._shown, self._status, self._scanned = None, WAITING, False
        self.title, self.detail = label("Your devices", "start"), label("", "muted", True)
        self.info = button("ⓘ", self.about.emit, "round", "About and updates")
        self.info.setAccessibleName("About and updates")
        self.gear = button("⚙", self.options.emit, "round", "Settings: tray, widget, names and starting")
        self.gear.setAccessibleName("Settings")
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setFixedHeight(3)
        logo = QLabel()
        logo.setPixmap(QIcon(str(theme.ICONS / "app.svg")).pixmap(QSize(26, 26)))
        self.banner = QWidget()
        self.banner.hide()
        self.banner_text = label("", "", True)
        self.banner_button = button("Update", None, "primary")
        frame = panel(self.banner_text, self.banner_button, horizontal=True)
        frame.setObjectName("banner")
        frame.layout().setStretch(0, 1)
        inside = QVBoxLayout(self.banner)
        inside.setContentsMargins(0, 8, 0, 0)
        inside.addWidget(frame)
        self.cards = QVBoxLayout()
        self.cards.setSpacing(8)
        column = QWidget()
        column.setObjectName("page")
        column.setMaximumWidth(760)
        inner = QVBoxLayout(column)
        inner.setContentsMargins(20, 14, 20, 16)
        inner.setSpacing(6)
        inner.addLayout(row(logo, label("Perikit", "brand"), None, self.gear, self.info))
        inner.addWidget(self.banner)
        inner.addSpacing(6)
        for widget in (self.title, self.detail, self.busy):
            inner.addWidget(widget)
        inner.addLayout(self.cards)
        inner.addStretch(1)
        inner.addLayout(row(None, label("Is your device missing, or can it do more than shown here?", "muted"),
                            button("Ask for a model", self.ask.emit, "action"), None))
        area = QScrollArea()
        area.setWidgetResizable(True)
        host = QWidget()
        host.setObjectName("page")
        centre = QHBoxLayout(host)
        centre.setContentsMargins(0, 0, 0, 0)
        centre.addStretch(1)
        centre.addWidget(column, 20)
        centre.addStretch(1)
        area.setWidget(host)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(area)
        self._worker = Worker("devices")
        self._timer = QTimer(self, interval=LOOK_MS)
        self._timer.timeout.connect(self.rescan)
        session.changed.connect(self.refresh)
        mouse.changed.connect(self.refresh)
        self.refresh()

    def close_worker(self) -> None:
        self._timer.stop()
        self.which.stop()
        self._worker._pool.shutdown(wait=True)

    def start(self) -> None:
        """Look for devices, also while the window is not open."""
        self._timer.start(LOOK_MS if self.isVisible() else HIDDEN_MS)
        self.rescan()

    def showEvent(self, event) -> None:
        self._timer.start(LOOK_MS)
        self.rescan()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        if self._timer.isActive():
            self._timer.start(HIDDEN_MS)      # the tray and the widget still need the batteries
        super().hideEvent(event)

    def _told(self) -> list:
        return [replace(d, asks=d.asks and not self._speaks(d)) for d in
                devices.as_told(self._scan, self.session.preferences.get("kinds", {}))]

    def _speaks(self, device) -> bool:
        """Its own driver knows what it is, or is finding out."""
        return device.address == self.mouse.address or self._has_settings(device.address)

    def _showed(self, address: str, kind: str) -> None:
        """A receiver whose name says nothing has sent keys or movements."""
        device = next((d for d in self._scan if d.address == address), None)
        if device and address not in self._said and self.kind_of(device) not in (kind, devices.BOTH):
            self._keep_kind(device, kind)

    def _watch(self) -> None:
        here = {d.address for d in self._scan}
        self._said &= here                    # another device may be behind the next receiver in this port
        unknown = [d for d in self._scan if not d.sure and d.address not in self._said and not (d.address == self.mouse.address and self.mouse.state)]
        self.which.watch(unknown, [d for d in self._scan if d not in unknown])

    def set_kind(self, device, kind: str) -> None:
        """The user knows better what a device is."""
        self._said.add(device.address.removesuffix(":mouse"))
        self._watch()
        self._keep_kind(device, kind)

    def _keep_kind(self, device, kind: str) -> None:
        self.session.preferences.set("kinds", {**self.session.preferences.get("kinds", {}), device.place: kind})
        self._found = self._told()
        self.refresh()

    def kind_of(self, device) -> str:
        """As the user would choose it; empty if nobody knows yet."""
        return self.session.preferences.get("kinds", {}).get(device.place) or ("" if device.asks else device.kind)

    def _choices(self, device) -> str | None:
        """The kind to mark on the card of a device that may be something else, or nothing if it is certain."""
        confirmed = device.address == self.mouse.address and self.mouse.state or self._has_settings(device.address)
        return None if device.sure or confirmed else self.kind_of(device)

    def rescan(self) -> None:
        if self._worker.busy:
            return

        def done(result):
            self._scan, self._boards, self._openers = result
            self._watch()
            self._found = self._told()
            if not self._scanned:
                self._worker._submit(shapes.names, lambda _names: None, lambda _error: None)      # ready when it is asked for
            self._scanned = True
            self.refresh()

        def work():
            result = self._scanner()
            self._peek(result[0], result[2])
            self._identify(result[1])
            return result
        self._worker._submit(work, done, self.detail.setText)

    def _peek(self, found, openers) -> None:
        """Now and then, ask devices for a battery level the system does not know."""
        now = time.monotonic()
        for device in found:
            opener, (known, due) = openers.get(device.address), self._peeked.get(device.address, ((None, False), 0))
            if device.battery is not None or not getattr(opener, "battery", False) or now < due or device.address == self.in_use:
                continue
            try:
                driver = opener()
                try:
                    known = driver.peek()
                finally:
                    driver.close()
                self._closed.discard(device.address)
            except AccessError:
                self._closed.add(device.address)
            except (DeviceError, OSError):
                pass                          # asleep; the last known level stays
            self._peeked[device.address] = known, now + PEEK_SECONDS

    def _identify(self, boards) -> None:
        """Ask each further keyboard of the ROYUAN platform for its model, once per connection."""
        self._models = {address: name for address, name in self._models.items() if address in boards}
        for address in boards:
            if address not in self._models and address != (self.session.address or boards[0]):
                self._models[address] = ""
                try:
                    board = self._asker(address)
                    self._models[address] = board.model.name
                    board.close()
                except (DeviceError, OSError):
                    continue

    def noticed(self, address: str, percent: int | None, charging: bool) -> None:
        """The device's own page has read its battery."""
        if percent is not None:
            self._peeked[address] = (percent, charging), time.monotonic() + PEEK_SECONDS
            self.refresh()

    def charges(self) -> list[devices.Charge]:
        """Wireless devices with a known battery level."""
        return self._charges

    def names(self, own: bool = True) -> dict[str, str]:
        """Device key -> the name it brings itself, or the one on its card."""
        return {d.key: self._describe(d)["own" if own else "name"] for d in self._found}

    def name_for(self, address: str, else_name: str) -> str:
        """What the page of a device is called: as on its card, or what its driver found out if the card only guesses."""
        device = self.device(address)
        card = self._describe(device) if device else None
        if card and not card["sure"] and else_name == device.name:
            return card["name"]
        return (card["name"] if card and card["sure"] else else_name).removeprefix("AJAZZ ")

    @property
    def found(self) -> list[devices.Device]:
        return self._found

    def show_status(self, text: str) -> None:
        self._status = text
        self.refresh()

    def show_banner(self, text: str, action: str = "", on_click=None) -> None:
        self.banner_text.setText(text)
        self.banner_button.setText(action)
        self.banner_button.setVisible(bool(action))
        if on_click:
            try:
                self.banner_button.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            self.banner_button.clicked.connect(lambda _=False: on_click())
        self.banner.setVisible(bool(text))

    # ----- cards -----
    @property
    def active(self) -> str | None:
        chosen = self.session.address
        return chosen if chosen in self._boards else next(iter(self._boards), None)

    def _describe(self, device) -> dict:
        """The card with the name the user gave the device."""
        out = self._card_of(device)
        if device.address in self._models and self._models[device.address]:
            out.update(name=self._models[device.address], sure=True)
        if chosen := shapes.CHOSEN.get(device.key, {}).get("model"):
            out.update(name=chosen, sure=True)
        out["own"] = out["name"]
        if self.session.preferences.get("names", {}).get(device.key):
            out["sure"] = True
        out["name"] = self.session.preferences.get("names", {}).get(device.key) or out["name"]
        if out["battery"] is None and device.address in self._peeked:
            out["battery"], out["charging"] = self._peeked[device.address][0]
        if device.link == "Bluetooth" and out["battery"] is None and not out["note"]:
            out["note"] = "No battery level over Bluetooth. Connect its receiver or cable to see it."
        return out

    def _card_of(self, device) -> dict:
        """What one card says and offers."""
        name, sure = naming.best(device)
        remembered = self.session.preferences.get("models", {}).get(device.key)
        failed = device.address in self._boards and self._status not in (READING, WAITING)
        if not sure and remembered and not failed:
            name, sure = remembered, True
        out = {"icon": device.kind, "name": name, "sure": sure, "text": device.link, "battery": device.battery,
               "charging": device.charging, "allow": False, "note": "", "kind": self._choices(device)}
        if device.asks:
            maker = naming.brand(device.vendor)
            alike = [d.address for d in self._found if d.asks and d.place.partition("@")[0] == device.place.partition("@")[0]]
            number = f" {alike.index(device.address) + 1}" if len(alike) > 1 and device.address in alike else ""
            port = re.fullmatch(r"\d+-([\d.]+)", device.address)
            out.update(icon="receiver" if device.receiver else device.kind,
                       name=" ".join(filter(None, (maker, "2.4G receiver"))) + number if device.receiver else device.name + number,
                       text=f"{device.link} port {port[1]}" if port else device.link,
                       note="Its maker uses the same receiver for keyboards and mice. What is it?" if device.receiver
                       else "It does not say what it is. Please choose.")
        if device.link == "Built in":
            out["icon"] = "laptop" if device.kind == "keyboard" else device.kind
        if device.kind == "keyboard" and device.address in self._boards:
            state = self.session.state
            if device.address != self.active:
                pass                       # it is read when it is opened
            elif state:
                rate = f" · {state.rate} Hz" if state.rate else ""
                self._remember(device, state.model.name)
                out.update(name=state.model.name, sure=True, text=f"{device.link}{rate} · profile {state.profile + 1}")
                if state.battery is not None:
                    out.update(battery=state.battery, text=out["text"].replace(device.link, "Wireless receiver", 1))
                if not state.model.tested:
                    out["note"] = "Supported by its protocol, not tested on this model."
            elif self._status == READING:
                out["text"] += " · reading…"
            elif self._status != WAITING:
                out.update(note=self._status, allow=self.session.denied)
        elif device.address == self.mouse.address:
            state = self.mouse.state
            if state:
                out.update(battery=state.battery, charging=state.charging,
                           text="USB cable" if state.cable else "Wireless receiver",
                           name=state.model.name if state.model else name)
                if state.model:
                    out["sure"] = True
                    if state.settings:
                        out["text"] += f" · {state.settings.dpi[state.settings.active - 1]} DPI"
                else:
                    out["note"] = "Shows its battery; its own settings are not supported yet."
            else:
                out.update(note=self.mouse.status, allow=self.mouse.denied)
        elif device.address in self._openers:
            told = getattr(self._openers[device.address], "name", "")
            if not sure and told:
                out.update(name=told, sure=True)
            if device.address in self._closed and device.battery is None and not self._has_settings(device.address):
                out.update(note="Its battery level can be shown once access is allowed.", allow=True)
        return out

    def _remember(self, device, name: str) -> None:
        """Next time the model is shown before the keyboard has answered."""
        models = self.session.preferences.get("models", {})
        if models.get(device.key) != name:
            self.session.preferences.set("models", {**models, device.key: name})

    def refresh(self) -> None:
        self.busy.setVisible(not self._scanned)
        self.detail.setText("Looking for keyboards and mice…" if not self._scanned else
                            "Click a device to set it up." if self._found else
                            "Nothing found. Connect a keyboard or mouse, or its wireless receiver.")
        cards = [(d.address, self._describe(d)) for d in self._found]
        charges = [devices.Charge(d.key, d.address, c["name"], d.kind, c["battery"], c["charging"])
                   for d, (_, c) in zip(self._found, cards) if c["battery"] is not None and d.link != "Built in"]
        if charges != self._charges:
            self._charges = charges
            self.charged.emit()
        if cards == self._shown:
            return
        self._shown = cards
        while self.cards.count():
            old = self.cards.takeAt(0).widget()
            old.hide()                         # it goes a moment later; until then it would lie under the new cards
            old.deleteLater()
        for title, belongs in SECTIONS:
            here = [(d, card) for d, (_, card) in zip(self._found, cards) if belongs(d)]
            if here:
                self.cards.addWidget(label(title, "section"))
            for device, card in here:
                self.cards.addWidget(self._card(device, card))

    def _card(self, device, card: dict) -> QWidget:
        icon = QLabel()
        icon.setPixmap(QIcon(str(theme.ICONS / f"{card['icon']}.svg")).pixmap(QSize(34, 34)))
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(label(card["name"], "heading"))
        texts.addWidget(label(card["text"], "muted"))
        if card["note"]:
            texts.addWidget(label(card["note"], "muted", True))
        frame = Card(card["name"], None if device.asks else lambda: self._open(device.address))
        layout = frame.layout()
        layout.addWidget(icon)
        layout.addLayout(texts, 1)
        if card["battery"] is not None:
            layout.addWidget(battery_bar(card["battery"], card["charging"]))
        if card["kind"] is not None:
            pick = Choice([(text.partition(",")[0], kind) for text, kind in KINDS])
            pick.set_value(card["kind"])
            pick.setAccessibleName(f"What {card['name']} is")
            pick.changed.connect(lambda kind: self.set_kind(device, kind))
            layout.addWidget(pick)
        if device.asks:
            pass                               # its model comes after its kind
        elif not card["sure"]:
            layout.addWidget(button("Choose model…", lambda: self.choose_model(device), "action",
                                    "This device does not say which model it is. Search it in the list, or type its name"))
        elif device.kind != "touchpad":
            more = button("⋯", lambda: self.choose_model(device), "more", "Model and layout")
            more.setAccessibleName(f"Model and layout of {card['name']}")
            layout.addWidget(more)
        if card["allow"]:
            layout.addWidget(button("Allow access…", lambda: self._allow(device), "primary", "Asks for your password once"))
        if not device.asks:
            layout.addWidget(button("›", lambda: self._open(device.address), "go", f"Set up {card['name']}"))
        return frame

    # ----- the model the user chose -----
    def _use_choices(self) -> None:
        """Hand the user's choices to the parts that draw and open keyboards."""
        get = self.session.preferences.get
        for store, told in ((shapes.CHOSEN, get("told", {})), (via.CHOSEN, get("told_via", {})),
                            (models.CHOSEN, {int(board): like for board, like in get("told_boards", {}).items()})):
            store.clear()
            store.update(told)

    def _drawing(self, device) -> int:
        """What can be chosen about the drawing: nothing, if the keyboard describes itself."""
        if device.kind != "keyboard":
            return ALL if self.kind_of(device) != "mouse" else NONE
        if device.address in self._boards and not self._failed(device.address):
            return TALL_ENTER
        return NONE if getattr(self._openers.get(device.address), "name", "") else ALL

    def choose_model(self, device) -> None:
        card, kind = self._describe(device), self.kind_of(device)
        dialog = ModelDialog(device, naming.best(device)[0] if device.link != "Built in" else card["own"], self.window(),
                             kind if device.link != "Built in" else "", self._drawing(device), card["own"] if card["sure"] else "")
        if dialog.exec():
            self._tell(device, {} if dialog.forgotten else dialog.told)
            if not dialog.forgotten and dialog.kind.value() not in (None, kind):
                self.set_kind(device, dialog.kind.value())
            self.refresh()
            self.told.emit(device)
        elif dialog.asked:
            self.ask_for.emit(device)
        dialog.deleteLater()

    def _tell(self, device, told: dict) -> None:
        """Keep what the user said, and use it to open a keyboard whose number is not listed."""
        preferences, key = self.session.preferences, device.key
        before = preferences.get("told", {})
        names = preferences.get("names", {})
        if told.get("model") and names.get(key) in shapes.names():      # a model chosen here in an earlier version
            preferences.set("names", {k: v for k, v in names.items() if k != key})
        preferences.set("told", {k: v for k, v in before.items() if k != key} | ({key: told} if told else {}))
        source = shapes.names().get(told.get("model", ""), ("", ""))[1]
        ident = f"{device.vendor:04x}:{device.product:04x}"
        others = {k: v for k, v in preferences.get("told_via", {}).items() if k != ident}
        preferences.set("told_via", others | ({ident: source[4:]} if source.startswith("via:") else {}))
        path = transport.find(device.address).get(transport.CONTROL) if device.address in self._boards else None
        board = models.UNKNOWN.get(path) or next((b for b in models.CHOSEN if self._is_board(device, b)), None)
        if board:
            others = {k: v for k, v in preferences.get("told_boards", {}).items() if k != str(board)}
            preferences.set("told_boards", others | ({str(board): int(source[6:])} if source.startswith("board:") else {}))
        self._use_choices()
        if board:
            self._models.pop(device.address, None)
            if device.address == self.active:
                self.session.open_again()
        self.rescan()

    def _is_board(self, device, board: int) -> bool:
        state = self.session.state
        return bool(state) and device.address == self.active and state.model.id == board

    def device(self, address: str | None):
        return next((d for d in self._found if d.address == address), None)      # it may just have been unplugged

    def _open(self, address: str) -> None:
        """One page for each device: its own settings, and what the computer adds. Without the first, the second is left."""
        device = self.device(address)
        if device is None:
            self.refresh()
        elif address == self.mouse.address and (
                self.mouse.state.model if self.mouse.state else self.mouse.status == mouse_session.READING):
            self.open_mouse.emit()
        elif address in self._boards and not self._failed(address):
            self.open_keyboard.emit(address)
        elif self._has_settings(address):
            opener = self._openers[address]
            self.open_device.emit(device, lambda: system.Together(opener(), device), "")
        else:
            why = self._status if address in self._boards else self.mouse.status if address == self.mouse.address else ""
            card = self._describe(device)
            device = replace(device, battery=card["battery"], charging=card["charging"])
            self.open_device.emit(device, lambda: system.open_system(device), why)

    def _has_settings(self, address: str) -> bool:
        return address in self._openers and getattr(self._openers[address], "settings", True)

    def _failed(self, address: str) -> bool:
        """The keyboard is there but could not be read."""
        return address == self.active and not self.session.state and self._status not in (READING, WAITING)

    def _allow(self, device) -> None:
        def done(_result):
            self._models.clear()
            self._peeked.clear()
            self.session.try_again()
            self.mouse.try_again()
        self._worker._submit(lambda: system.allow(device), done, lambda error: self.show_banner(error))


class Card(QWidget):
    """A device in the list; the whole card is clickable."""

    def __init__(self, name: str, on_click):
        super().__init__()
        self._frame = panel(horizontal=True, spacing=14, margins=12)
        self._on_click = on_click
        self.setAccessibleName(name)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self._frame)
        if on_click:
            self._frame.setProperty("click", True)

    def layout(self):
        return self._frame.layout()

    def mouseReleaseEvent(self, event) -> None:
        if self._on_click and self.rect().contains(event.position().toPoint()):
            self._on_click()
