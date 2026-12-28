"""Tray, battery card, app settings, and one running copy."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QCheckBox, QLineEdit

from fake_board import FakeBoard, FakeMouse
from perikit import desktop
from perikit.devices import Charge, Device
from perikit.storage import Preferences
from perikit.transport import DeviceError
from perikit.ui.about import Updater
from perikit.ui.devices_page import DevicesPage
from perikit.ui.model_dialog import ModelDialog
from perikit.ui.mouse_session import MouseSession
from perikit.ui.options import PAGES, OptionsDialog
from perikit.ui.session import READING, Session
from perikit.ui.tray import APP, Tray, battery_icon
from perikit.ui.widget import STYLES, Card, Widget, look_of
from perikit.ui.window import HOME, MOUSE, MainWindow

app = QApplication.instance() or QApplication([])
app.setQuitOnLastWindowClosed(False)
MOUSE_1 = Charge("a8a5:2255", "1-2", "AJ039", "mouse", 64)
KEYS_1 = Charge("aa:bb", "aa:bb", "Keychron K3", "keyboard", 18)


def tearDownModule():
    for widget in QApplication.topLevelWidgets():
        if shiboken6.isValid(widget) and widget.parent() is None and shiboken6.createdByPython(widget):
            shiboken6.delete(widget)       # not Qt's own popups: their owner deletes them once more


class FakeIcon(QObject):
    activated = Signal(object)

    def __init__(self):
        super().__init__()
        self.tip, self.visible, self.said, self.menu = "", False, [], None

    def setIcon(self, icon): self.picture = icon
    def icon(self): return self.picture
    def setToolTip(self, tip): self.tip = tip
    def setContextMenu(self, menu): self.menu = menu
    def show(self): self.visible = True
    def hide(self): self.visible = False
    def showMessage(self, title, _text, icon, _time): self.said.append(title); assert not icon.isNull()


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.preferences = Preferences(self.folder / "p.json")
        patch = mock.patch("perikit.storage.DATA", self.folder)
        patch.start()
        self.addCleanup(patch.stop)

    def tray(self):
        tray = Tray(self.preferences, FakeIcon, lambda: True)
        self.addCleanup(tray.close)
        return tray


class Icons(Case):
    def test_one_icon_for_each_device_with_its_name(self):
        tray = self.tray()
        tray.show([MOUSE_1, KEYS_1])
        self.assertEqual({k: i.tip for k, i in tray.icons.items()}, {"a8a5:2255": "AJ039: 64%", "aa:bb": "Keychron K3: 18%"})
        self.assertEqual([a.text() for a in tray.icons["aa:bb"].menu.actions() if a.text()],
                         ["Keychron K3: 18%", "AJ039: 64%", "Open Perikit", "Desktop widget", "Settings…", "Quit"])
        self.preferences.set("tray_hidden", ["aa:bb"])
        tray.show([MOUSE_1, KEYS_1])
        self.assertEqual(list(tray.icons), ["a8a5:2255"])

    def test_only_the_lowest(self):
        self.preferences.set("tray_icons", "one")
        tray = self.tray()
        tray.show([MOUSE_1, KEYS_1])
        self.assertEqual([i.tip for i in tray.icons.values()], ["AJ039: 64%\nKeychron K3: 18%"])

    def test_app_icon_without_batteries_and_none_when_off(self):
        tray = self.tray()
        tray.show([])
        self.assertEqual((list(tray.icons), tray.icons[APP].tip), ([APP], "Perikit"))
        self.preferences.set("tray", False)
        tray.show([MOUSE_1])
        self.assertFalse(tray.active)

    def test_says_low_and_full_once(self):
        tray = self.tray()

        def said():
            return [title for icon in tray.icons.values() for title in icon.said]
        low, full = Charge("k", "k", "Mouse", "mouse", 20), Charge("k", "k", "Mouse", "mouse", 100, True)
        for charge in (low, Charge("k", "k", "Mouse", "mouse", 19)):
            tray.show([charge])
        self.assertEqual(said(), ["Mouse is at 20%"])
        for charge in (Charge("k", "k", "Mouse", "mouse", 90, True), full, full):
            tray.show([charge])
        self.assertEqual(said(), ["Mouse is at 20%", "Mouse is fully charged"])

    def test_pictures(self):
        images = {bytes(battery_icon(p, c, look).pixmap(22, 22).toImage().constBits())
                  for p, c in ((100, False), (64, False), (9, False), (64, True)) for look in ("number", "battery")}
        self.assertEqual(len(images), 8)


class CardOnTheDesktop(Case):
    def test_shows_chosen_devices_and_goes_away(self):
        widget = Widget(self.preferences)
        self.addCleanup(widget.close)
        widget.show([MOUSE_1, KEYS_1])
        self.assertIsNone(widget.card)
        self.preferences.set("widget", True)
        widget.show([MOUSE_1, KEYS_1])
        both = widget.card.height()
        self.preferences.set("widget_hidden", ["aa:bb"])
        widget.show([MOUSE_1, KEYS_1])
        self.assertEqual(widget.card.charges, [MOUSE_1])
        self.assertLess(widget.card.height(), both)
        self.assertEqual(widget.card.toolTip(), "AJ039: 64%")
        widget._moved(40, 50)
        self.assertEqual(self.preferences.get("widget_place", []), [40, 50])
        self.preferences.set("widget", False)
        widget.show([MOUSE_1])
        self.assertIsNone(widget.card)

    def test_every_look_can_be_drawn(self):
        card = Card()
        flags = ("icon", "name", "number", "meter", "line", "own_bar")
        for style in STYLES:
            for bits in range(1 << len(flags)):
                look = {**look_of(self.preferences), "style": style, "colours": ("own", "light", "system", "dark")[bits % 4],
                        **{flag: bool(bits >> i & 1) for i, flag in enumerate(flags)}}
                for charges in ([], [MOUSE_1], [MOUSE_1, KEYS_1]):
                    card.update_card(charges, look)
                    self.assertFalse(card.grab().isNull())
                    self.assertGreater(min(card.width(), card.height()), 20)
        card.update_card([MOUSE_1], {"back": "junk", "colours": "own", "top": True})        # from an edited or older file
        self.assertFalse(card.grab().isNull())

    def test_corner_until_it_is_dragged(self):
        widget = Widget(self.preferences)
        self.addCleanup(widget.close)
        self.preferences.set("widget", True)
        self.preferences.set("widget_corner", "bottom-right")
        widget.show([MOUSE_1])
        first = widget.card.pos()
        widget.show([MOUSE_1, KEYS_1])
        self.assertLess(widget.card.y(), first.y())                    # it grows away from the corner
        widget.card._settled()
        self.assertEqual(self.preferences.get("widget_corner", ""), "bottom-right")
        widget.card._dragged = True
        widget.card._settled()
        self.assertEqual(self.preferences.get("widget_corner", ""), "")

    def test_comes_back_from_a_screen_that_is_gone(self):
        card, screen = Card(), QApplication.primaryScreen().geometry()
        for corner in ("", "top-left", "bottom-right", "nonsense"):
            for place in ([90000, 90000], [], [1]):
                card.look = {"place": place, "corner": corner}
                self.assertTrue(screen.contains(card._start()))
        shiboken6.delete(card)

    @unittest.skipUnless(sys.platform.startswith("linux"), "the second process is used on Linux only")
    def test_second_process_ends_with_the_app(self):
        root = str(Path(__file__).parents[1])
        data = {"charges": [vars(MOUSE_1)], "look": {"size": "small", "opacity": 90, "colours": "light", "top": True, "place": [], "low": 20}}
        done = subprocess.run([sys.executable, "-m", "perikit", "--widget"], input=json.dumps(data) + "\n", cwd=root,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, "Traceback" in done.stderr), (0, False), done.stderr)


class OneCopy(Case):
    def test_second_start_shows_the_first(self):
        opened, left = [], threading.Event()
        with mock.patch.object(desktop, "_address", lambda: str(self.folder / "s") if sys.platform != "win32" else r"\\.\pipe\perikit-test"):
            self.assertFalse(desktop.hand_over())
            door = desktop.Door(opened.append, left.set)
            with mock.patch.dict(os.environ, {"XDG_ACTIVATION_TOKEN": "abc"}):
                self.assertTrue(desktop.hand_over())
            for _ in range(300):                 # the answer comes just before the window
                if opened:
                    break
                time.sleep(.01)
            self.assertEqual(opened, ["abc"])
            # A newer version takes over: the first copy ends.
            threading.Thread(target=lambda: (left.wait(3), door.close()), daemon=True).start()
            with mock.patch.object(desktop, "_knock", side_effect=lambda text, real=desktop._knock: real(text.replace("show 1", "show 9"))):
                self.assertFalse(desktop.hand_over())
            self.assertTrue(left.is_set())

    @unittest.skipIf(sys.platform == "win32", "this would write to the registry")
    def test_start_with_the_computer(self):
        with mock.patch.object(desktop, "_autostart", lambda: self.folder / "autostart/perikit.desktop"), \
                mock.patch("sys.executable", '/opt/my "apps"/perikit'):
            desktop.start_with_computer(True)
            self.assertTrue(desktop.starts_with_computer())
            text = desktop._autostart().read_bytes()
            self.assertIn(b"--hidden", text)
            desktop.start_with_computer(False)
            self.assertFalse(desktop.starts_with_computer())

    def test_gnome_names(self):
        calls = []
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.folder)}), \
                mock.patch("perikit.shell.output", return_value="['a@b', 'c@d']"), \
                mock.patch("perikit.shell.run", lambda *command: calls.append(command[-1])):
            desktop.show_hover_names(True)
            self.assertTrue(desktop.hover_names())
            self.assertEqual(calls, [str(["a@b", "c@d", desktop.HOVER])])
            desktop.show_hover_names(False)
            self.assertFalse(desktop.hover_names())


class FakeDriver:
    percent, opened = 55, 0

    def __init__(self):
        FakeDriver.opened += 1

    def peek(self):
        if self.percent is None:
            raise DeviceError("asleep")
        return self.percent, False

    def close(self):
        pass


class WholeApp(Case):
    def setUp(self):
        super().setUp()
        FakeDriver.percent, FakeDriver.opened = 55, 0
        board, rat = FakeBoard(2255), FakeMouse()
        opener = mock.Mock(side_effect=FakeDriver, battery=True)
        found = [Device("1-1", "keyboard", "Gaming Keyboard", "USB", vendor=0x3151, product=0x502D),
                 Device("1-2", "mouse", "AJAZZ MOUSE", "USB", vendor=0xA8A4, product=0x2255),
                 Device("1-3", "mouse", "Razer Viper", "USB", vendor=0x1532, product=0x7A)]
        self.session = Session(opener=board.open, finder=lambda: {"control": "x"}, preferences=self.preferences, backups=False)
        self.mouse = MouseSession(opener=rat.open, backups=False, finder=lambda: ("1-2", "y", True))
        self.home = DevicesPage(self.session, self.mouse, lambda: (found, ["1-1"], {"1-3": opener}))
        self.window = MainWindow(self.session, self.mouse, self.home, Updater(self.preferences, lambda: None), self.tray())
        self.addCleanup(self.window.quit)
        self.window.start()
        self.window.show()
        self.wait(lambda: self.session.state and self.mouse.state and len(self.home.charges()) == 2)

    def wait(self, done, limit=5):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            app.processEvents()
            if done() and not self.home._worker.busy:
                return
            time.sleep(.002)
        self.fail("timed out")

    def test_batteries_reach_the_tray(self):
        self.assertEqual(sorted(i.tip for i in self.window.tray.icons.values()), ["AJAZZ AJ039 V2: 80%, charging", "Razer Viper: 55%"])
        FakeDriver.percent = None
        self.home.rescan()
        self.wait(lambda: True)
        self.assertEqual(FakeDriver.opened, 1)             # not asked again so soon
        self.home._peeked["1-3"] = (55, False), 0
        self.home.rescan()
        self.wait(lambda: FakeDriver.opened == 2)
        self.assertEqual(len(self.home.charges()), 2)      # asleep: the last level stays

    def test_closing_keeps_the_tray(self):
        self.window.close()
        self.assertFalse(self.window.isVisible())
        self.assertTrue(self.window.tray.active)
        self.assertEqual([t for i in self.window.tray.icons.values() for t in i.said], ["Perikit is still here"])
        self.assertIsNotNone(self.session.state)
        self.window.tray.open_device.emit("1-2")
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.window.screens.currentIndex(), MOUSE)
        self.window.close()
        self.window.wake()
        self.assertEqual(self.window.screens.currentIndex(), HOME)
        self.window.quit()
        self.assertFalse(self.window.tray.active)

    def test_closing_ends_the_app_if_wanted(self):
        self.preferences.set("keep_running", False)
        self.window.close()
        self.assertTrue(self.window._closed)

    def test_names_and_choices(self):
        dialog = OptionsDialog(self.preferences, self.home, self.window)
        dialog.changed.connect(self.window._options_changed)
        for name in PAGES:
            dialog.open_page(name)
        field = next(f for f in dialog.findChildren(QLineEdit) if f.placeholderText() == "Razer Viper")
        field.setText("Office mouse")
        field.editingFinished.emit()
        self.assertEqual([c.name for c in self.home.charges()], ["AJAZZ AJ039 V2", "Office mouse"])
        box = next(b for b in dialog.findChildren(QCheckBox) if b.accessibleName() == "Razer Viper in the tray")
        box.setChecked(False)
        self.assertEqual(list(self.window.tray.icons), ["a8a4:2255"])
        self.window.tray.widget.emit(True)
        self.assertEqual([c.name for c in self.window.widget.card.charges], ["AJAZZ AJ039 V2", "Office mouse"])
        self.window._widget_wish("hide")
        self.assertIsNone(self.window.widget.card)
        shiboken6.delete(dialog)

    def test_pages_use_the_name_of_the_card(self):
        self.home._open("1-1")
        self.assertEqual(self.window.brand.text(), "AK680 MAX HE")
        self.preferences.set("names", {self.home.found[0].key: "Work keys", self.home.found[1].key: "Work mouse"})
        self.window._options_changed()
        self.assertEqual(self.window.brand.text(), "Work keys")
        self.assertIn("Work mouse 80%", self.window.link.text())
        self.assertEqual(self.home.name_for("1-9", "AJAZZ AK820"), "AK820")         # unplugged a moment ago

    def test_model_is_known_before_the_keyboard_answers(self):
        self.assertEqual(self.preferences.get("models", {}), {"3151:502d": "AJAZZ AK680 MAX HE"})
        self.session.state = None
        self.home._status = READING
        card = self.home._describe(self.home.found[0])
        self.assertEqual((card["name"], card["sure"]), ("AJAZZ AK680 MAX HE", True))
        self.home._status = "This keyboard is not in the model list yet (board 9)."
        card = self.home._describe(self.home.found[0])
        self.assertEqual((card["name"], card["sure"], card["note"]), ("Gaming Keyboard", False, self.home._status))

    def test_further_keyboards_tell_their_model(self):
        asked = []

        def ask(address):
            asked.append(address)
            return mock.Mock(model=mock.Mock())
        self.home._asker = ask
        for _ in range(2):
            self.home._identify(["1-1", "1-9"])
        self.assertEqual(asked, ["1-9"])
        self.home._identify(["1-1"])
        self.assertEqual(self.home._models, {})

    def test_naming_a_device(self):
        with mock.patch.object(ModelDialog, "exec", lambda dialog: dialog.field.setText("AJAZZ AK680 V2") or 1):
            self.home.choose_model(self.home.found[0])
        self.assertEqual(self.home._describe(self.home.found[0])["name"], "AJAZZ AK680 V2")

    def test_a_card_whose_device_is_gone(self):
        self.home._open("7-7")
        self.assertEqual(self.window.screens.currentIndex(), HOME)


if __name__ == "__main__":
    unittest.main()
