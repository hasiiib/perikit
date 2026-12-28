import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_board import FakeBoard, FakeMouse
import shiboken6
from PySide6.QtWidgets import QApplication, QPushButton

from stray import Strays

from perikit import actions, changes, macros, mouse as m, packets as p
from perikit.devices import Device
from perikit.defaults import KEY_ENTRIES
from perikit.storage import Preferences
from perikit.ui.about import AskDialog, Updater
from perikit.ui.devices_page import DevicesPage
from perikit.ui.mouse_session import MouseSession
from perikit.ui.session import Session
from perikit.ui.window import DEVICE, HOME, KEYBOARD, MOUSE, TABS, MainWindow

A, D, CAPS = 9, 21, 3
app = QApplication.instance() or QApplication([])


def setUpModule():
    global strays
    strays = Strays()


def tearDownModule():
    """The windows go before the application, as in the app itself."""
    strays.check()
    for widget in QApplication.topLevelWidgets():
        if shiboken6.isValid(widget) and widget.parent() is None and shiboken6.createdByPython(widget):
            shiboken6.delete(widget)       # not Qt's own popups: their owner deletes them once more


class Window(unittest.TestCase):
    keyboard, mouse_here = (2255,), True

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patch = mock.patch("perikit.storage.DATA", self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        self.fake, self.present, self.messages = FakeBoard(*self.keyboard), True, []
        self.rat = FakeMouse()
        self.session = Session(opener=self.fake.open, finder=lambda: {"control": "x"} if self.present else {},
                               preferences=Preferences(self.folder / "p.json"), backups=False)
        self.mouse = MouseSession(opener=self.rat.open, backups=False,
                                  finder=lambda: ("1-2", "y", self.rat.cable) if self.mouse_here else None)
        for session in (self.session, self.mouse):
            session.message.connect(lambda text, kind: self.messages.append((kind, text)))
        self.updater = Updater(self.session.preferences, lambda: None)
        self.window = MainWindow(self.session, self.mouse, DevicesPage(self.session, self.mouse, self.scan), self.updater)
        self.addCleanup(self.window.quit)
        self.window.show()
        self.window.start()
        self.wait(lambda: self.session.state and self.mouse.state and self.window.home.found)
        self.assertEqual(self.window.screens.currentIndex(), HOME)     # nothing opens by itself
        self.window.home._open("1-1")
        self.assertEqual(self.window.screens.currentIndex(), KEYBOARD)

    def scan(self):
        found = ([Device("1-1", "keyboard", "Gaming Keyboard", "USB")] if self.present else []) + [
            Device("1-2", "mouse", "AJAZZ MOUSE", "USB"),
            Device("serio0", "keyboard", "Laptop keyboard", "Built in", 77, True, 0x11, 1, 1)]
        return found, ["1-1"] if self.present else [], {}

    def wait(self, done=lambda: True, limit=5):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            app.processEvents()
            if done() and not self.session.busy and not self.mouse.busy:
                return
            time.sleep(.002)
        self.fail("timed out")

    def page(self, name):
        self.window.open_tab(name)
        return self.window.pages[name]

    def no_errors(self):
        self.assertEqual([m for m in self.messages if m[0] == "bad"], [])

    def test_every_tab_opens(self):
        for name, _ in TABS:
            self.page(name)
            self.wait()
        self.no_errors()

    def test_remap_and_undo(self):
        page = self.page("Keys")
        self.window.board.select([CAPS])
        page.picker.picked.emit(actions.key(41))
        self.wait()
        self.assertEqual(self.fake.keys[0, 0][CAPS], actions.key(41))
        self.session.undo()
        self.wait()
        self.assertEqual(self.fake.keys[0, 0][CAPS], KEY_ENTRIES[CAPS])
        self.no_errors()

    def test_last_fn_key_cannot_be_removed(self):
        page = self.page("Keys")
        slot = next(k.slot for k in self.window.board.keys if KEY_ENTRIES[k.slot] == actions.FN)
        self.window.board.select([slot])
        page.picker.picked.emit(actions.key(41))
        self.wait()
        self.assertEqual(self.fake.keys[0, 0][slot], actions.FN)

    def test_switch_settings_for_several_keys(self):
        page = self.page("Switches")
        self.window.board.select([A, D])
        page.actuation.slider.setValue(120)
        page.rapid.click()
        self.wait()
        columns = self.fake.columns[0]
        for slot in (A, D):
            self.assertEqual((columns[p.ACTUATION][slot], columns[p.MODE][slot]), (120, p.RAPID_TRIGGER))
        self.no_errors()

    def test_advanced_behaviours(self):
        page = self.page("Advanced")
        self.window.board.select([A])
        for kind in (p.MOD_TAP, p.TOGGLE, p.DKS, p.NORMAL, p.SNAP):
            page.kind.changed.emit(kind)
            page.save.click()
            self.wait()
            self.assertEqual(self.fake.columns[0][p.MODE][A], kind)
        self.assertEqual(changes.partner(self.session.state, A), D)
        self.no_errors()

    def test_lighting_and_per_key_colours(self):
        page = self.page("Lighting")
        page.effects[4].click()
        self.wait(lambda: self.fake.led[0] == 4)
        page.effects[p.PICTURE_MODE].click()
        self.wait(lambda: self.fake.led[0] == p.PICTURE_MODE)
        self.window.board.painted.emit(A)
        page.send.click()
        self.wait()
        self.assertEqual(bytes(self.fake.pictures[0][A * 3:A * 3 + 3]), bytes([255, 32, 32]))
        page.picture.changed.emit(3)
        self.wait(lambda: self.fake.led[3] >> 4 == 3)
        self.assertEqual(page.pictures, {})
        page._fill()
        page.send.click()
        self.wait()
        self.assertTrue(any(self.fake.pictures[3]))
        page.picture.changed.emit(0)
        self.wait(lambda: self.fake.led[3] >> 4 == 0)
        self.assertEqual(page.pictures, {A: (255, 32, 32)})
        self.no_errors()

    def test_macro_edit_record_and_save(self):
        page = self.page("Macros")
        page.list.setCurrentRow(1)
        self.assertFalse(page.save.isEnabled())
        page.record.click()
        page.recorded(4, True, 1.0)
        page.recorded(4, False, 1.05)
        page.record.click()
        page.repeat.setValue(3)
        page.save.click()
        self.wait()
        stored = macros.decode(self.fake.macros[256:512])
        self.assertEqual(stored, macros.Macro(3, (macros.Step(4, True, 50), macros.Step(4, False, 20))))
        self.no_errors()

    def test_settings(self):
        page = self.page("Settings")
        page.rate.changed.emit(1000)
        page.system.changed.emit(True)
        page.stability.slider.setValue(2)
        self.wait()
        self.assertEqual((self.fake.rate, self.fake.options), (3, bytes([1, 0, 0, 2])))
        self.no_errors()

    def test_fn_sets(self):
        page = self.page("Keys")
        page.layer.changed.emit("fn")
        page.layer.set_value("fn")
        page.fn_set.changed.emit(1)
        self.wait()
        self.window.board.select([CAPS])
        page.picker.picked.emit(actions.key(41))
        self.wait()
        self.assertEqual((self.fake.fn[0, 1][CAPS], self.fake.fn[0, 0][CAPS]), (actions.key(41), bytes(4)))
        self.no_errors()

    def test_presets(self):
        page = self.page("Switches")
        self.window.board.select([A])
        page._preset(50, True, 15)
        self.wait()
        self.assertEqual([self.fake.columns[0][c][A] for c in (0, 1, 2, 3, 7)], [50, 50, 15, 15, 128])

    def test_copy_profile(self):
        self.session.apply(changes.Change().key(0, CAPS, actions.key(41)).switch(p.ACTUATION, A, 90))
        page = self.page("Settings")
        page._ask = lambda *_: True
        page.copy_to.setCurrentIndex(page.copy_to.findData(2))
        with tempfile.TemporaryDirectory() as folder, mock.patch("perikit.storage.BACKUPS", Path(folder)):
            page._copy()
            self.wait()
            self.assertEqual(len(list(Path(folder).glob("profile-3-*.json"))), 1)
        self.assertEqual((self.fake.keys[2, 0][CAPS], self.fake.columns[2][0][A]), (actions.key(41), 90))
        self.assertEqual(self.fake.profile, 0)
        self.no_errors()

    def test_profile_switch(self):
        self.window.profile.changed.emit(2)
        self.wait()
        self.assertEqual((self.fake.profile, self.session.state.profile), (2, 2))

    def test_failed_write_shows_what_the_keyboard_holds(self):
        self.fake.ignore = {p.SET_KEYS}
        page = self.page("Keys")
        self.window.board.select([CAPS])
        page.picker.picked.emit(actions.key(41))
        self.wait()
        self.wait(lambda: self.session.state)
        self.assertEqual(self.session.state.layers[0][CAPS], KEY_ENTRIES[CAPS])
        self.assertTrue(any(kind == "bad" for kind, _ in self.messages))

    def test_unplug_and_replug(self):
        self.present = False
        self.session.check()
        self.wait()
        self.assertIsNone(self.session.state)
        self.assertEqual(self.window.screens.currentIndex(), HOME)
        for name, _ in TABS:
            self.page(name)
        self.present = True
        self.session.check()
        self.wait(lambda: self.session.state)
        self.assertEqual(self.window.screens.currentIndex(), HOME)
        self.no_errors()

    # ----- devices and mouse -----
    def cards(self):
        self.window.home.rescan()
        self.wait(lambda: not self.window.home._worker.busy)
        return {address: card for address, card in self.window.home._shown}

    def test_device_list(self):
        cards = self.cards()
        self.assertEqual([c["name"] for c in cards.values()],
                         ["AJAZZ AK680 MAX HE", "AJAZZ AJ039 V2", "Laptop keyboard"])
        self.assertEqual([(c["battery"], c["charging"]) for c in cards.values()],
                         [(None, False), (80, True), (77, True)])
        self.assertTrue(all(c["sure"] for c in cards.values()))

    def test_one_page_has_everything(self):
        page = self.window.pages["Settings"]
        self.window.open_tab("Settings")
        self.wait(lambda: not page.computer.session.busy)
        self.window.open_tab("Test")
        tester = self.window.pages["Test"].tester
        self.assertTrue(tester._running)
        self.window.home._open("1-2")
        self.assertFalse(tester._running)
        self.window.mouse_page.open_tab(1)
        self.assertTrue(self.window.mouse_page.tester._running)
        self.window.home._open("serio0")
        self.assertFalse(self.window.mouse_page.tester._running)
        self.assertEqual(self.window.screens.currentIndex(), DEVICE)
        self.wait(lambda: not self.window.device.busy and not self.window.mouse_page.computer.session.busy)
        self.no_errors()

    def test_a_keyboard_that_cannot_be_read(self):
        self.window.go_home()
        self.session.state = None
        self.window.home._status = "This keyboard is not in the model list yet (board 9)."
        self.window.home._open("1-1")
        self.wait(lambda: self.window.device.driver)
        self.assertEqual(self.window.screens.currentIndex(), DEVICE)
        self.assertIn("board 9", self.window.device_page.status.text())

    def test_moving_between_screens(self):
        self.assertEqual(self.window.screens.currentIndex(), KEYBOARD)
        self.window.go_home()
        self.session.reload()
        self.wait()
        self.assertEqual(self.window.screens.currentIndex(), HOME)   # stays where the user went
        self.window.home._open("1-2")
        self.assertEqual(self.window.screens.currentIndex(), MOUSE)
        self.mouse_here = False
        self.mouse.check()
        self.assertEqual(self.window.screens.currentIndex(), HOME)
        self.window.home._open("1-1")
        self.assertEqual(self.window.screens.currentIndex(), KEYBOARD)

    def test_only_what_the_model_has(self):
        state, settings = self.session.state, self.window.pages["Settings"]
        rates = [b for b in settings.rate.findChildren(QPushButton) if not b.isHidden()]
        self.assertEqual(rates[0].text(), "8K" if state.model.fast else "1K")
        for profiles, fast, count in ((1, False, 4), (4, True, 7)):
            state.model, state.rate = m.replace(state.model, profiles=profiles, fast=fast), 1000
            self.window._loaded()
            self.window.refresh()
            settings.refresh()
            self.assertEqual(sum(not b.isHidden() for b in settings.rate.findChildren(QPushButton)), count)
            for part in (self.window.profile, self.window.profile_text, settings.copy_row):
                self.assertEqual(part.isHidden(), profiles == 1)

    def test_mouse_settings(self):
        self.window.show_view(MOUSE)
        page = self.window.mouse_page
        page.levels[0].slider.setValue(20)
        page.levels[2].chosen.emit(2)
        self.assertTrue(page.count_row.isHidden())
        page.wheel.changed.emit(1)
        page.wake.changed.emit(0)
        page.sleep.slider.setValue(12)
        page.light.activated.emit(6)
        self.wait()
        kept = m.parse_settings(bytes(9) + self.rat.block + bytes(9))
        self.assertEqual(kept, m.Settings(light=6, active=3, dpi=(1000, 800, 1200, 1600, 2400, 3200),
                                          reverse_wheel=1, sensor=1, debounce=6, sleep=12, wake_light=0))
        self.assertTrue(page.rate.isHidden())             # the cable has one rate only
        page.actions[4].changed.emit(m.key(6, 1))
        self.wait()
        self.assertEqual(self.rat.keys[16:20], bytes([16, 1, 6, 0]))
        page._ask = lambda: True
        page._factory()
        self.wait()
        self.assertEqual(self.mouse.state.buttons, [own for _, own in m.MODELS[m.TESTED].buttons])
        self.assertEqual((self.mouse.state.settings.debounce, self.mouse.state.settings.count), (6, 6))
        self.no_errors()

    def test_mouse_write_that_did_not_stick(self):
        self.rat.ignore = True
        self.window.show_view(MOUSE)
        self.window.mouse_page.wheel.changed.emit(1)
        self.wait(lambda: self.mouse.state and any(kind == "bad" for kind, _ in self.messages))
        self.assertEqual(self.mouse.state.settings.reverse_wheel, 0)

    def test_dpi_button_and_battery_are_followed(self):
        block = bytearray(self.rat.block)
        block[3], self.rat.charge = 5, 19
        self.rat.block = bytes(block)
        self.mouse._refresh(True)
        self.wait()
        self.assertEqual((self.mouse.state.settings.active, self.mouse.state.battery), (5, 19))


class OtherKeyboard(Window):
    """The same checks on a plain, non-magnetic board of the family."""

    keyboard = (2296, 0x306, False)

    def test_only_what_the_model_has(self):
        shown = [name for i, (name, _) in enumerate(TABS)
                 if not self.window.tabs._group.button(i).isHidden()]
        self.assertEqual(shown, ["Keys", "Lighting", "Macros", "Settings", "Test"])
        self.assertGreater(len(self.window.board.keys), 60)
        self.assertFalse(self.session.state.factory.known)

    def test_every_tab_opens(self):
        for name in ("Keys", "Lighting", "Macros", "Settings"):
            self.page(name)
            self.wait()
        self.no_errors()

    test_switch_settings_for_several_keys = test_advanced_behaviours = test_presets = None
    test_copy_profile = test_unplug_and_replug = test_device_list = None


if __name__ == "__main__":
    unittest.main()
