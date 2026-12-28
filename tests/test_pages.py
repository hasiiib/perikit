"""The general device page, the key tester, updates and asking for a model."""
import gc
import os
import sys
import tempfile
import time
import unittest
import weakref
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6
from PySide6.QtWidgets import QApplication

import test_brands
from fake_devices import FakeAK820, FakeAK820Pro, FakeHidpp, FakeRazer, FakeVia, node
from stray import Strays

from perikit import actions, ak820, logitech, razer, system, updates, via
from perikit.devices import Device
from perikit.storage import Preferences
from perikit.transport import AccessError
from perikit.ui.about import AboutDialog, AskDialog, Updater
from perikit.ui.device_page import KEYS, TEST, DevicePage
from perikit.ui.device_session import DeviceSession
from perikit.ui.tester import Tester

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


class Page(test_brands.Case):
    def setUp(self):
        super().setUp()
        self.session, self.messages = DeviceSession(), []
        self.session.message.connect(lambda text, kind: self.messages.append((kind, text)))
        self.page = DevicePage(self.session)
        self.page.resize(1080, 700)
        self.page.show()
        self.addCleanup(self.session.close)

    def wait(self, limit=5):
        end = time.monotonic() + limit
        while self.session.busy and time.monotonic() < end:
            app.processEvents()
            time.sleep(.001)
        app.processEvents()

    def open(self, opener, device=Device("1-1", "keyboard", "A device", "USB")):
        self.session.open(device, opener)
        self.wait()
        self.assertIsNotNone(self.session.driver, self.session.status)
        return self.session.driver

    def no_errors(self):
        self.assertEqual([m for m in self.messages if m[0] == "bad"], [])

    def visit_all(self):
        """Open each tab and use each control once with another value."""
        driver = self.session.driver
        for name in list(self.page._names):
            self.page.open_tab(name)
            app.processEvents()
        for tab in list(self.page.controls.values()):
            for view in tab.views:
                c = view.control
                if not driver.visible(c) or c.kind in ("action", "text"):
                    continue
                now = driver.values[c.key]
                value = {"range": lambda: c.low if now != c.low else c.low + c.step, "toggle": lambda: not now,
                         "colour": lambda: (0, 255, 0),
                         "choice": lambda: next((v for _, v in c.options if v != now), now)}[c.kind]()
                self.session.set_value(c.key, value)
                self.wait()
        self.no_errors()

    def test_ak820_pro(self):
        fake = FakeAK820Pro()
        driver = self.open(lambda: ak820.AK820Pro(node(0x0C45, 0x8009), "cable", fake, test_brands.nowait))
        self.assertEqual(list(self.page._names), [KEYS, "Lighting", "Macros", "Settings", TEST])
        caps, tab = ak820.SLOTS[57], ak820.SLOTS[43]
        for slot, usage in ((caps, 41), (tab, 42)):
            self.page.board.select([slot])
            self.page.editor.picker.picked.emit(actions.key(usage))
        self.assertNotIn(0x11, fake.stored)              # waits for Save
        self.assertEqual(self.page.editor.save.text(), "Save 2 changes")
        self.page.editor.save.click()
        self.wait()
        self.assertEqual((driver.layers[0].keys[caps], driver.layers[0].keys[tab]), (actions.key(41), actions.key(42)))
        self.assertEqual(self.page.editor.waiting, {})
        self.page.open_tab("Lighting")
        self.page.board.painted.emit(caps)
        self.page.painter.send.click()
        self.wait()
        self.assertEqual(driver.colours[caps], (255, 32, 32))
        self.visit_all()

    def test_ak820(self):
        self.open(lambda: ak820.AK820(node(0x320F, 0x505B), "ak820", FakeAK820(), test_brands.nowait))
        self.visit_all()

    def test_via(self):
        fake, driver = test_brands.ViaKeyboards.open(self)
        fake.queue.clear()
        driver = self.open(lambda: via.Via(driver.node, fake))
        self.page.editor.layer.changed.emit(1)
        self.page.editor.layer.set_value(1)
        slot = driver.places[0].slot
        self.page.board.select([slot])
        self.page.editor.picker.picked.emit(actions.key(41))
        self.wait()
        self.assertEqual(driver.layers[1].keys[slot], actions.key(41))
        self.visit_all()

    def test_mice(self):
        mouse = Device("1-1", "mouse", "Mouse", "USB")
        self.open(lambda: logitech.Logitech(node(0x046D, 0xC53F), 2, FakeHidpp()), mouse)
        self.assertEqual(list(self.page._names), ["Settings", TEST])
        self.visit_all()
        self.open(lambda: razer.Razer(node(0x1532, 0x84, (1, 2, 90)), FakeRazer(), test_brands.nowait), mouse)
        self.visit_all()

    def test_missing_permission(self):
        def refuse():
            raise AccessError("Linux does not let this app open the device yet.")
        self.session.open(Device("1-1", "keyboard", "Locked", "USB"), refuse)
        self.wait()
        self.assertFalse(self.page.allow.isHidden())
        allowed = []
        with mock.patch("perikit.system.allow", allowed.append):
            self.session._opener = lambda: razer.Razer(node(0x1532, 0x84, (1, 2, 90)), FakeRazer(), test_brands.nowait)
            self.page.allow.click()
            self.wait()
        self.assertEqual((len(allowed), self.page.empty.isHidden()), (1, True))

    def test_leaving_closes_the_device(self):
        fake = FakeRazer()
        self.open(lambda: razer.Razer(node(0x1532, 0x84, (1, 2, 90)), fake, test_brands.nowait))
        self.session.leave()
        self.session._pool.submit(lambda: None).result(2)
        self.assertTrue(fake.closed)


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class LaptopPage(test_brands.LinuxSystem):
    def test_laptop(self):
        page = Page("test_ak820")
        page.setUp()
        self.addCleanup(page.doCleanups)
        driver = page.open(lambda: system.Linux(test_brands.LAPTOP), test_brands.LAPTOP)
        self.assertEqual(list(page.page._names), [KEYS, "Lighting", "Settings", TEST])
        page.page.board.select([57])
        page.page.editor.picker.picked.emit(actions.key(224))
        page.page.editor.save.click()
        page.wait()
        self.assertEqual(driver.layers[0].keys[57], actions.key(224))
        page.visit_all()


for name in [n for n in dir(LaptopPage) if n.startswith("test_") and n != "test_laptop"]:
    setattr(LaptopPage, name, None)


class Testing(unittest.TestCase):
    def test_counts_and_double_presses(self):
        tester = Tester("keyboard")
        for at in (1.0, 1.5, 1.52):
            tester.pressed(4, at)
            tester.released(4)
        self.assertEqual((tester.counts[4], tester.fast[4]), (3, 1))
        self.assertIn("A (1×)", tester.warning.text())
        tester.reset()
        self.assertEqual(tester.warning.text(), "")

    def test_buttons_do_not_keep_their_page_alive(self):
        # A page that outlives its last user is deleted twice when the app ends, which crashes.
        for make in (lambda: Tester("keyboard"), lambda: Tester("mouse"), lambda: AskDialog([])):
            page = make()
            gone, name = weakref.ref(page), type(page).__name__
            del page
            gc.collect()
            self.assertIsNone(gone(), name)


class News(unittest.TestCase):
    release = updates.Release("9.0.0", "https://github.com/x", file="f", url="https://github.com/x/f", size=3, sha256="0")

    def make(self, check):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        updater = Updater(Preferences(Path(folder.name) / "p.json"), check)
        self.addCleanup(updater.close)
        return updater

    def wait(self, updater):
        end = time.monotonic() + 5
        while updater._worker.busy and time.monotonic() < end:
            app.processEvents()

    def test_checks_by_itself_unless_turned_off(self):
        calls = []
        updater = self.make(lambda: calls.append(1) or self.release)
        updater.start()
        self.wait(updater)
        self.assertEqual((len(calls), updater.release), (1, self.release))
        updater.set_automatic(False)
        updater.start()
        self.assertEqual(len(calls), 1)
        self.assertFalse(Preferences(updater.preferences.path).get("auto_update", True))

    def test_update_installs_and_quits(self):
        updater, quits = self.make(lambda: self.release), []
        updater.quit_wanted.connect(lambda: quits.append(1))
        updater.check()
        self.wait(updater)
        dialog = AboutDialog(updater)
        self.assertEqual(dialog.install.text(), "Open the download page")      # this copy was not installed
        with mock.patch("perikit.updates.packaged", lambda: True), mock.patch("perikit.updates.download", lambda r: Path("file")), \
                mock.patch("perikit.updates.install") as install:
            updater.update()
            self.wait(updater)
        install.assert_called_once_with(Path("file"))
        self.assertEqual(quits, [1])

    def test_mail_for_a_model(self):
        dialog = AskDialog([Device("1-1", "keyboard", "Gaming Keyboard", "USB", vendor=0x3151, product=0x502D)],
                           names={"3151:502d": "AJAZZ AK680 MAX HE"})
        dialog.model.setText("AJAZZ AK99 & more")
        url = dialog.url()
        self.assertTrue(url.startswith("mailto:hasiibur.rahmaan@gmail.com?subject="))
        self.assertEqual(url.count("&"), 1)
        text = unquote(url)
        self.assertIn("USB id: 3151:502d", text)
        self.assertIn("Model: AJAZZ AK99 & more", text)


if __name__ == "__main__":
    unittest.main()
