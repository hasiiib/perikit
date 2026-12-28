"""Main window: header, tabs, shared keyboard drawing and status line."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QMainWindow, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from .. import __version__, shapes
from . import theme
from .about import AboutDialog, AskDialog, Updater
from .board import Board
from .device_page import DevicePage
from .device_session import DeviceSession
from .devices_page import DevicesPage
from .live_light import LiveLights
from .macro_page import MacrosPage
from .mouse_page import MousePage
from .mouse_session import MouseSession
from .options import KEEP_NOTE, OptionsDialog
from .pages import AdvancedPage, KeysPage, LightingPage, SettingsPage, SwitchesPage, TestPage
from .session import Session
from .tray import Tray
from .widget import Widget
from .widgets import Choice, Title, button, label, restyle

APP = "Perikit"
TABS = (("Keys", KeysPage), ("Switches", SwitchesPage), ("Advanced", AdvancedPage),
        ("Lighting", LightingPage), ("Macros", MacrosPage), ("Settings", SettingsPage),
        ("Test", TestPage))
FULL_TRAVEL = 340  # drawn as a full key, in 0.01 mm
MAGNETIC_TABS = {"Switches", "Advanced"}
HOME, KEYBOARD, MOUSE, DEVICE = range(4)


class PageStack(QStackedWidget):
    """Ignores wrapped-text height, which would otherwise squeeze the keyboard drawing."""

    def hasHeightForWidth(self):
        return False


class MainWindow(QMainWindow):
    def __init__(self, session: Session | None = None, mouse: MouseSession | None = None,
                 home: DevicesPage | None = None, updater: Updater | None = None, tray: Tray | None = None):
        super().__init__()
        self.session = session = session or Session()
        self.mouse = mouse = mouse or MouseSession()
        self.device = DeviceSession()
        self.lights = LiveLights(session)
        self.updater = updater or Updater(session.preferences)
        self.tray = tray or Tray(session.preferences)
        self.widget = Widget(session.preferences)
        self._quitting = self._closed = False
        self.view = HOME
        self._deepest: dict[int, float] = {}
        self.setWindowTitle(APP)
        self.setWindowIcon(QIcon(str(theme.ICONS / "app.svg")))
        self.setStyleSheet(theme.STYLE)
        self.resize(1000, 640)
        self.setMinimumSize(1000, 600)
        self.board = Board()
        self.pages = {name: page(session, self.board) for name, page in TABS}
        self.stack = PageStack()
        for page in self.pages.values():
            self.stack.addWidget(page)

        self.tabs = Choice([(name, name) for name, _ in TABS], name="tab")
        self.tabs.changed.connect(self.open_tab)
        self.profile = Choice([(str(i + 1), i) for i in range(4)])
        self.profile.setToolTip("Profiles that the keyboard keeps in its memory")
        self.profile.changed.connect(self._profile)
        self.undo = button("Undo", session.undo, tip="Undo the last key or switch change (Ctrl+Z)")
        self.link = label("", "muted")
        self.status = label("", "status")

        header = QHBoxLayout()
        header.setSpacing(10)
        self.brand = Title()
        header.addWidget(button("‹ Devices", self.go_home, tip="All connected devices"))
        header.addWidget(self.brand)
        header.addWidget(self.tabs)
        header.addStretch(1)
        header.addWidget(self.undo)
        self.profile_text = label("Profile", "muted")
        header.addWidget(self.profile_text)
        header.addWidget(self.profile)
        footer = QHBoxLayout()
        footer.addWidget(self.status, 1)
        footer.addWidget(self.link)
        root = QWidget()
        root.setObjectName("page")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(10)
        layout.addLayout(header)
        # The keyboard gets half the height; the editor keeps what it needs.
        self.stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        layout.addWidget(self.board, 1)
        layout.addWidget(self.stack, 1)
        layout.addLayout(footer)
        self.home = home or DevicesPage(session, mouse)
        self.mouse_page = MousePage(mouse, self.home.name_for)
        self.screens = QStackedWidget()
        self.device_page = DevicePage(self.device, self.home.name_for, self.lights)
        self.pages["Lighting"].add_live(self.lights)
        for screen in (self.home, root, self.mouse_page, self.device_page):
            self.screens.addWidget(screen)
        self.setCentralWidget(self.screens)
        self.home.open_keyboard.connect(self._open_keyboard)
        self.home.open_mouse.connect(self._open_mouse)
        self.home.open_device.connect(self._open_device)
        self.home.about.connect(self.show_about)
        self.home.ask.connect(self.ask_for_model)
        self.home.ask_for.connect(self.ask_for_model)
        self.home.options.connect(self.show_options)
        self.home.told.connect(self._told)
        self.device_page.layout_wanted.connect(lambda device: device and self.home.choose_model(device))
        self.home.charged.connect(self.show_batteries)
        self.device.changed.connect(self._device_battery)
        self.device.loaded.connect(self._device_battery)
        self.tray.open_app.connect(self.wake)
        self.tray.open_device.connect(self._open_from_tray)
        self.tray.settings.connect(self._options_from_tray)
        self.tray.widget.connect(self._widget_on)
        self.tray.quit.connect(self.quit)
        self.widget.wanted.connect(self._widget_wish)
        self.mouse_page.back.connect(self.go_home)
        self.device_page.back.connect(self.go_home)
        self.updater.changed.connect(self._update_news)
        self.updater.quit_wanted.connect(self.quit)
        mouse.changed.connect(self._mouse_changed)

        QShortcut(QKeySequence.StandardKey.Undo, self, activated=session.undo)
        self.board.selection_changed.connect(lambda: self.page.refresh())
        self.board.painted.connect(self.pages["Lighting"].paint)
        session.changed.connect(self.refresh)
        session.loaded.connect(self._loaded)
        session.connection.connect(self._connection)
        session.message.connect(self._message)
        self.lights.message.connect(self._light_news)
        self._clear = QTimer(self, singleShot=True, interval=5000)
        self._clear.timeout.connect(lambda: self._message("", ""))
        self._frames = QTimer(self, interval=16)
        self._frames.timeout.connect(self._draw_travel)
        session.travel_changed.connect(self._travel)
        self.open_tab("Keys")

    @property
    def page(self):
        return self.stack.currentWidget()

    def start(self) -> None:
        for part in (self.session, self.mouse, self.updater, self.lights):
            part.start()
        self.home.start()
        self.show_batteries()

    # ----- tray and widget -----
    def show_batteries(self) -> None:
        charges = self.home.charges()
        self.tray.show(charges, self.widget.on)
        self.widget.show(charges)

    def wake(self, token: str = "") -> None:
        """Bring the window to the front, with the home screen when it was closed."""
        if token:
            os.environ["XDG_ACTIVATION_TOKEN"] = token       # Wayland lets only a fresh start take the focus
        if not self.isVisible():
            self._pace(False)
            self.go_home()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def _open_from_tray(self, address: str) -> None:
        self.wake()
        self.home._open(address)

    def _options_from_tray(self) -> None:
        self.wake()
        self.show_options()

    def _widget_on(self, on: bool) -> None:
        self.session.preferences.set("widget", on)
        self.show_batteries()

    def _widget_wish(self, wish: str) -> None:
        if wish == "open":
            self.wake()
        elif wish == "settings":
            self._options_from_tray()
        elif wish == "hide":
            self._widget_on(False)
        elif wish == "lock":
            self.session.preferences.set("widget_locked", not self.session.preferences.get("widget_locked", False))
            self.show_batteries()
        else:
            self.show_batteries()

    def _device_battery(self) -> None:
        driver, device = self.device.driver, self.device.device
        if driver and device:
            self.home.noticed(device.address, driver.battery, driver.charging)

    def show_options(self) -> None:
        if QApplication.activeModalWidget():
            return
        dialog = OptionsDialog(self.session.preferences, self.home, self)
        dialog.changed.connect(self._options_changed)
        dialog.exec()
        dialog.deleteLater()

    def _options_changed(self) -> None:
        self.home.refresh()
        self.refresh()
        self.show_batteries()

    def _pace(self, hidden: bool) -> None:
        self.session.pace(hidden)
        self.mouse.pace(hidden)

    def quit(self) -> None:
        self._quitting = True
        self.close()

    def ending(self, *_about) -> None:
        """The system wants to close the app for good, so the tray does not hold it back."""
        self._quitting = True

    # ----- screens -----
    def show_view(self, view: int) -> None:
        self.view = view
        if view != KEYBOARD:
            self.page.leave()
        if view != DEVICE:
            self.device_page.leave()
            self.device.leave()
            self.home.in_use = None
        self.refresh()

    def go_home(self) -> None:
        self.show_view(HOME)

    def _open_keyboard(self, address: str) -> None:
        self.view = KEYBOARD      # shown as soon as its state is there
        if address != self.home.active or not self.session.present:
            self.session.choose(address)
        self.pages["Settings"].computer.open(self.home.device(address))
        self.refresh()

    def _open_mouse(self) -> None:
        self.mouse_page.open_tab(0)
        self.mouse_page.computer.open(self.home.device(self.mouse.address))
        self.show_view(MOUSE)

    def _open_device(self, device, opener, why: str) -> None:
        """`why`: what is wrong with the device's own settings, if only the computer's can be shown."""
        self.home.in_use = device.address
        self.device_page.why = why
        self.device.open(device, opener)
        self.show_view(DEVICE)

    def _mouse_changed(self) -> None:
        if self.view == MOUSE and not self.mouse.address:
            self.show_view(HOME)
        elif self.view == MOUSE and self.mouse.state and not self.mouse.state.model:
            self.home._open(self.mouse.address)        # it could not be told apart while it was being read
        elif self.view == MOUSE:
            self.refresh()
        self._show_link()

    # ----- about and updates -----
    def show_about(self) -> None:
        dialog = AboutDialog(self.updater, self)
        dialog.ask.connect(lambda: (dialog.accept(), self.ask_for_model()))
        dialog.exec()
        dialog.deleteLater()

    def _told(self, device) -> None:
        """The user chose the model or the layout of a device: draw what is open again."""
        if self.view == DEVICE and self.device.device and self.device.device.key == device.key:
            self.device.reload()
        elif self.session.state and device.address == self.home.active:
            self._draw_board()
            self.refresh()

    def _draw_board(self) -> None:
        state, device = self.session.state, self.home.device(self.home.active)
        told = shapes.CHOSEN.get(device.key, {}) if device else {}
        self.board.set_model(state.model.id, state.factory.keys, bool(told.get("iso")))

    def ask_for_model(self, device=None) -> None:
        dialog = AskDialog(self.home.found, self, device, self.home.names(own=False))
        dialog.exec()
        dialog.deleteLater()

    def _update_news(self) -> None:
        release = self.updater.release
        if release and self.updater.kind == "good":
            self.home.show_banner(f"Perikit {release.version} is available. You have {__version__}.",
                                  "Update" if self.updater.can_install else "Open the download page", self.updater.update)
        elif release and self.updater.text:
            self.home.show_banner(self.updater.text)

    def _show_link(self) -> None:
        state, mouse = self.session.state, self.mouse.state
        if state:
            charge = (f"{self.home.name_for(self.mouse.address, mouse.model.name if mouse.model else 'Mouse')} {mouse.battery}%"
                      + (" charging" if mouse.charging else "") + "   ") if mouse and mouse.battery is not None else ""
            if state.battery is not None:
                charge += f"Keyboard {state.battery}%   "
            self.link.setText(f"{charge}● Connected" + (f" · {state.rate} Hz" if state.rate else ""))

    def open_tab(self, name: str) -> None:
        self.page.leave()
        self.tabs.set_value(name)
        self.stack.setCurrentWidget(self.pages[name])
        if not self.page.multi and len(self.board.selected) > 1:
            self.board.selected = self.board.selected[-1:]
        self.refresh()

    def refresh(self) -> None:
        state, page = self.session.state, self.page
        ready = {KEYBOARD: bool(state), MOUSE: bool(self.mouse.state)}.get(self.view, True)
        self.screens.setCurrentIndex(self.view if ready else HOME)
        if state:
            self.brand.setText(self.home.name_for(self.home.active, state.model.name))
        self.setWindowTitle(f"{self.brand.text()} · {APP}" if self.view == KEYBOARD and ready else APP)
        self.board.setVisible(page.shows_board)
        self.board.multi, self.board.painting = page.multi, page.painting
        self.board.selecting = page.selects
        self.board.set_caps(page.caps())
        self.profile.setEnabled(bool(state))
        self.profile.set_value(state.profile if state else None)
        self.undo.setEnabled(bool(state and self.session.undo_change))
        self._show_link()
        page.refresh()

    def _loaded(self) -> None:
        state = self.session.state
        self._draw_board()
        self.profile.limit(range(state.model.profiles))
        for part in (self.profile_text, self.profile):
            part.setVisible(state.model.profiles > 1)
        self.tabs.limit([tab for tab, _ in TABS if state.model.switches or tab not in MAGNETIC_TABS])
        if not state.model.switches and self.tabs.value() in MAGNETIC_TABS:
            self.open_tab("Keys")
        for page in self.pages.values():
            if hasattr(page, "loaded"):
                page.loaded()

    def _connection(self, ok: bool, text: str) -> None:
        if not ok:
            self.pages["Lighting"].connection_lost()
            if not self.session.present and self.view == KEYBOARD:
                self.view = HOME
            self.link.setText(text)
        self.home.show_status(text)
        self._show_link()
        self.link.setStyleSheet(f"color: {theme.GOOD if ok else theme.MUTED};")

    def _message(self, text: str, kind: str) -> None:
        self.status.setText(text)
        restyle(self.status, kind=kind)
        if kind == "good":
            self._clear.start()
        else:
            self._clear.stop()

    def _light_news(self, text: str, kind: str) -> None:
        self._message(text, kind)
        self.device_page._message(text, kind)

    def _profile(self, index: int) -> None:
        pictures, factory = self.session.state.pictures, self.session.state.factory

        def work(board):
            board.set_profile(index)
            return board.load(pictures)

        def done(state):
            state.factory = factory
            self.session.adopt(state)
            self.session.state, self.session.undo_change = state, None
            self.session.light_back()
        self.session.run(self.session.own_light(work), done, f"Profile {index + 1} is active")

    def _travel(self, on: bool) -> None:
        if on:
            self._frames.start()
        else:
            self._frames.stop()
            self.board.travel, self.board.peaks, self._deepest = {}, {}, {}
            self.board.update()

    def _draw_travel(self) -> None:
        reader = self.session.reader
        if reader is None:
            return
        if reader.error:
            self._message(reader.error, "bad")
            self.session.stop_travel()
            return
        values = {slot: depth / FULL_TRAVEL for slot, depth in list(reader.values.items()) if depth}
        if values != self.board.travel:
            self.board.travel = values
            for slot, depth in values.items():
                self._deepest[slot] = max(depth, self._deepest.get(slot, 0))
            self.board.peaks = {s: f"{d * FULL_TRAVEL / 100:.2f}" for s, d in self._deepest.items()}
            self.board.update()

    def closeEvent(self, event) -> None:
        preferences = self.session.preferences
        if self.tray.active and not self._quitting and preferences.get("keep_running", True):
            event.ignore()
            self.show_view(HOME)
            self.hide()
            self._pace(True)
            if not preferences.get("tray_told", False):
                preferences.set("tray_told", True)
                self.tray.say(*KEEP_NOTE)
            return
        super().closeEvent(event)
        if self._closed:
            return
        self._closed = True
        self.widget.close()
        self.tray.close()
        self.page.leave()
        self.lights.close()
        self.home.close_worker()
        self.session.close()
        self.mouse.close()
        self.device_page.leave()
        for part in (self.device, self.pages["Settings"].computer.session, self.mouse_page.computer.session):
            part.close()
        self.updater.close()
        QTimer.singleShot(0, QApplication.instance().quit)
