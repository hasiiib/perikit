"""The drawing of a keyboard follows its model, or what the user says it is."""
import sys
import unittest
from dataclasses import replace
from unittest import mock

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QPushButton

import test_brands
import test_desktop
from stray import Strays
from fake_board import FakeBoard
from fake_devices import FakeVia, node
from perikit import actions, layout, models, naming, shapes, system, via
from perikit.defaults import KEY_ENTRIES
from perikit.devices import Device
from perikit.transport import DeviceError
from perikit.ui.model_dialog import ALL, NONE, TALL_ENTER, ModelDialog

K2 = Device("aa:bb", "keyboard", "Keychron K2", "Bluetooth", bus=5, vendor=0x05AC, product=0x024F)


def forget():
    for store in (shapes.CHOSEN, models.CHOSEN, models.UNKNOWN, via.CHOSEN):
        store.clear()


class Case(unittest.TestCase):
    def setUp(self):
        forget()
        self.addCleanup(forget)
        for name, value in (("iso_here", lambda: False), ("laptop_size", lambda: "laptop")):
            patch = mock.patch.object(shapes, name, value)
            patch.start()
            self.addCleanup(patch.stop)


def overlaps(keys) -> list:
    return [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:]
            if a.x < b.x + b.w - 1 and b.x < a.x + a.w - 1 and a.y < b.y + b.h - 1 and b.y < a.y + a.h - 1]


class Sizes(Case):
    def test_usual_sizes(self):
        for size, count in (("full", 104), ("96", 100), ("tkl", 87), ("75", 82), ("65", 68), ("60", 61), ("laptop", 79),
                            ("laptop-pad", 96)):
            for keys, more in ((shapes.standard(size), 0), (shapes.iso(shapes.standard(size)), 1)):
                usages = [k.usage for k in keys if k.usage]
                self.assertEqual(len(keys), count + more, size)
                self.assertEqual(len(set(usages)), len(usages), size)
                self.assertEqual(overlaps(keys), [], size)
                self.assertTrue(set(usages) - {50} <= set(system.KEYS), size)
            if "laptop" not in size:
                self.assertEqual(shapes.size_of(shapes.standard(size)), size)

    def test_names_tell_the_size(self):
        for name, size in {"Keychron K2": "75", "Keychron K2 Bluetooth Keyboard": "75", "Royal Kludge RK61": "60", "RK68": "65",
                           "Logitech G915": "full", "Logitech G915 TKL": "tkl", "Akko 3098B": "96", "AJAZZ AK680 MAX HE": "65",
                           "Razer BlackWidow V3 Mini": "65", "HP 87 key": "tkl", "Gaming Keyboard": "", "USB DEVICE": "", "VGN A75": "75",
                           "Keychron Q11 ANSI Knob": ""}.items():
            self.assertEqual(shapes.size_for(name), size, name)

    def test_laptops(self):
        with mock.patch.object(shapes, "laptop_size", self.real):
            for model, width, size in (("ASUS TUF Gaming F15 FX506LH", 34, "laptop-pad"), ("FX506LH", 0, "laptop-pad"),
                                       ("GA401IV", 0, "laptop"), ("ROG Strix G513QM", 34, "laptop"), ("XPS 15 9520", 34, "laptop"),
                                       ("IdeaPad 14", 31, "laptop"), ("HP Pavilion 15", 0, "laptop-pad"), ("MacBook", 0, "laptop"),
                                       ("", 0, "laptop")):
                self.assertEqual(shapes.laptop_size(model, width), size, model)

    real = staticmethod(shapes.laptop_size)


class Drawings(Case):
    def test_every_board_with_a_drawing_gets_all_its_keys(self):
        boards = {index: board for board, index in shapes._table()["boards"].items()}       # one for each drawing
        for index, board in boards.items():
            drawn, table = shapes._drawing(index), [bytes(4)] * 128
            rest = iter([s for s in range(1, 126) if s not in {k.slot for k in drawn}])
            slots = [k.slot if k.slot >= 0 else next(rest, None) for k in drawn]
            for slot, key in zip(slots, drawn):
                if slot is not None:
                    table[slot] = key.entry
            places = layout.places(int(board), table)
            self.assertEqual(len({p.slot for p in places}), len(places))
            self.assertGreaterEqual(len(places), .95 * len(drawn), models.lookup(int(board)).name)

    def test_a_key_that_was_changed_before_stays_in_the_drawing(self):
        table = list(KEY_ENTRIES)
        table[3] = actions.key(224)                       # Caps Lock was made a Ctrl key by another app
        places = {p.slot: p for p in layout.places(999999, table)}
        self.assertEqual((len(places), places[3].w), (68, 72))

    def test_tall_enter(self):
        table = list(KEY_ENTRIES)
        table[10] = actions.key(100)
        plain, tall = layout.places(2255, table), {p.slot: p for p in layout.places(2255, table, True)}
        self.assertNotIn(10, {p.slot for p in plain})
        self.assertIn(10, tall)
        self.assertGreater(tall[81].h, 80)
        self.assertEqual(overlaps(list(tall.values())), [])

    def test_a_drawing_of_another_keyboard_is_not_used(self):
        few = [actions.key(4 + i) if 6 < i < 20 else bytes(4) for i in range(128)]
        self.assertEqual(len(layout.places(2268, few)), 13)

    def test_pressed_keys_find_their_place(self):
        places = layout.places(2255, KEY_ENTRIES)
        shown = layout.by_usage(places, dict(enumerate(KEY_ENTRIES)))
        self.assertEqual(len({p.slot for p in shown}), len(places))
        self.assertTrue({4, 40, 44, 82} <= {p.slot for p in shown})


class System(Case):
    def load(self, device):
        driver = system.System(device)
        driver._target = lambda entry: "x"
        driver.load()
        return driver

    def test_the_model_decides(self):
        self.assertEqual(len(self.load(K2).places), 82)
        self.assertEqual(len(self.load(replace(K2, name="Gaming Keyboard")).places), 104)
        self.assertEqual(len(self.load(test_brands.LAPTOP).places), 79)

    def test_the_user_decides(self):
        device = replace(K2, name="Gaming Keyboard")
        shapes.CHOSEN[device.key] = {"model": "AJAZZ AK680 MAX HE"}
        self.assertEqual(len(self.load(device).places), 68)
        shapes.CHOSEN[device.key] = {"model": "Unheard of", "size": "tkl", "iso": True}
        driver = self.load(device)
        self.assertEqual(len(driver.places), 88)
        if sys.platform != "win32":                        # Windows knows both keys by one number
            self.assertEqual(driver.layers[0].own[50], actions.key(49))
        self.assertIn(89, driver.layers[0].own)            # keys outside the drawing keep their changes

    def test_a_name_from_the_bluetooth_list(self):
        keys, by = shapes.for_device(replace(K2, name="MX Keys", vendor=0x046D))
        self.assertEqual((len(keys), by), (104, "model"))
        keys, _ = shapes.for_device(K2, {"model": "Keychron Q5 ISO"})
        self.assertIn(100, {k.usage for k in keys})


class Unlisted(Case):
    def test_a_royuan_board_that_is_like_another(self):
        fake = FakeBoard(54321)
        with self.assertRaisesRegex(DeviceError, "board 54321"):
            fake.open()
        models.CHOSEN[54321] = 2268
        board = fake.open()
        self.assertEqual((board.model.id, board.model.name, board.model.tested), (54321, models.lookup(2268).name, False))

    def test_a_via_keyboard_that_is_like_another(self):
        ident, rows = next(iter(via._table()["boards"].items()))
        unknown = node(0x1234, 0x5678, (via.PAGE, via.USAGE), name="Board")
        self.assertEqual(via.listed(unknown), "")
        via.CHOSEN["1234:5678"] = ident
        self.assertEqual(via.listed(unknown), rows[0][1])
        driver = via.Via(unknown, FakeVia())
        driver.load()
        self.assertEqual((driver.name, len(driver.places)), (rows[0][1], len(via._table()["layouts"][rows[0][4]])))


class Dialog(Case):
    def make(self, device=K2, **options):
        dialog = ModelDialog(device, "Gaming Keyboard", None, "keyboard", **options)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def names(self, dialog):
        return [dialog.list.item(i).text().split("   ·")[0] for i in range(dialog.list.count())]

    def test_search_and_choose(self):
        dialog = self.make(replace(K2, name="Gaming Keyboard"))
        self.assertEqual((len(dialog.board.keys), dialog.told), (104, {}))
        dialog.field.setText("ak680 he")
        dialog._search()
        self.assertIn("AJAZZ AK680 MAX HE", self.names(dialog))
        dialog.list.setCurrentRow(self.names(dialog).index("AJAZZ AK680 MAX HE"))
        self.assertEqual((dialog.told, len(dialog.board.keys)), ({"model": "AJAZZ AK680 MAX HE"}, 68))
        dialog.size.setCurrentIndex(dialog.size.findData("60"))
        dialog.tall.click()
        self.assertEqual(dialog.told, {"model": "AJAZZ AK680 MAX HE", "size": "60", "iso": True})
        self.assertEqual(len(dialog.board.keys), 62)

    def test_a_name_that_is_not_listed(self):
        dialog = self.make()
        dialog.field.setText("My own board")
        dialog._search()
        self.assertIn("Not in the list", dialog.list.item(0).text())
        self.assertEqual((dialog.told, dialog.size.itemText(0)), ({"model": "My own board"}, "Not known, please choose"))

    def test_models_with_the_same_number_come_first(self):
        shared = replace(K2, link="USB", vendor=0x3151, product=0x502D)
        maybe = naming.maybe(shared)
        self.assertTrue(maybe)
        dialog = self.make(shared)
        self.assertEqual(set(self.names(dialog)[:len(maybe)]), set(maybe))

    def test_mice_have_no_layout(self):
        dialog = self.make(drawing=NONE)
        dialog.kind.set_value("mouse")
        dialog._search()
        self.assertIn("AJAZZ AJ039 V2", self.names(dialog))
        self.assertTrue(dialog.board.isHidden() and dialog.size.isHidden())

    def test_a_model_perikit_knows_is_not_stored(self):
        dialog = self.make(drawing=TALL_ENTER, known="AJAZZ AK680 MAX HE")
        self.assertEqual((dialog.told, len(dialog.board.keys), dialog.size.isHidden()), ({}, 68, True))


class Home(test_desktop.WholeApp):
    """The choice reaches the card, the page and the file with the settings."""

    def choose(self, **what):
        def answer(dialog):
            dialog.forgotten = what.get("forget", False)
            dialog.field.setText(what.get("model", ""))
            dialog._tall = what.get("iso")
            return 1
        with mock.patch.object(ModelDialog, "exec", answer):
            self.home.choose_model(self.home.found[0])

    def test_choice(self):
        self.addCleanup(forget)
        key = self.home.found[0].key
        self.assertEqual(self.home._drawing(self.home.found[0]), TALL_ENTER)
        self.choose(model="Akko 3098B", iso=True)
        self.assertEqual(self.preferences.get("told", {})[key], {"model": "Akko 3098B", "iso": True})
        self.assertEqual(self.home._describe(self.home.found[0])["name"], "Akko 3098B")
        self.assertEqual(self.preferences.get("told_boards", {}), {})      # the keyboard itself said which board it is
        self.choose(forget=True)
        self.assertEqual((self.preferences.get("told", {}), shapes.CHOSEN), ({}, {}))
        self.assertEqual(self.home._describe(self.home.found[0])["name"], "AJAZZ AK680 MAX HE")

    def test_receivers_that_ask(self):
        """Two receivers with the same number: each is asked for, and each keeps its own answer."""
        one = Device("1-3", "mouse", "A4tech 2.4G Wireless Device", "USB", vendor=0x09DA, product=0x0025, sure=False)
        found = [one, replace(one, address="1-4")]
        self.home._scanner = lambda: (list(found), [], {})

        def look():
            self.home.rescan()
            self.wait(lambda: not self.home._worker.busy)
            return {d.address: self.home._describe(d) for d in self.home.found}

        def buttons(text):
            app = QApplication.instance()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            return [b for b in self.home.findChildren(QPushButton) if b.text() == text]
        cards = look()
        self.assertEqual([c["name"] for c in cards.values()], ["A4Tech 2.4G receiver 1", "A4Tech 2.4G receiver 2"])
        self.assertEqual([c["text"] for c in cards.values()], ["USB port 3", "USB port 4"])
        self.assertEqual((len(buttons("Mouse")), len(buttons("Keyboard")), len(buttons("›"))), (2, 2, 0))
        buttons("Keyboard")[1].click()
        self.assertEqual([(d.address, d.kind, d.asks) for d in self.home.found], [("1-3", "mouse", True), ("1-4", "keyboard", False)])
        self.home._showed("1-4", "mouse")                      # the user knows better
        buttons("Mouse")[0].click()
        self.assertEqual([(d.kind, d.asks) for d in self.home.found], [("mouse", False), ("keyboard", False)])
        self.assertEqual((len(buttons("Mouse")), len(buttons("›"))), (2, 2))         # it can still be changed
        self.assertEqual(self.preferences.get("kinds", {}), {"09da:0025@1-3": "mouse", "09da:0025@1-4": "keyboard"})
        found.pop(0)
        look()
        found.insert(0, one)                                   # another receiver in the port of the mouse
        look()
        self.home._showed("1-3", "keyboard")                   # and it types
        self.assertEqual([d.kind for d in self.home.found], ["keyboard", "keyboard"])
        buttons("Both")[0].click()
        self.assertEqual(sorted(d.address for d in self.home.found), ["1-3", "1-3:mouse", "1-4"])

    def test_a_board_that_is_not_listed(self):
        self.addCleanup(forget)
        fake = FakeBoard(54321)
        self.session._opener = fake.open
        with mock.patch("perikit.transport.find", lambda _address: {"control": ""}):
            self.session.open_again()
            self.wait(lambda: "board 54321" in self.home._status)
            device = self.home.found[0]
            self.assertEqual((self.home._describe(device)["sure"], self.home._drawing(device)), (False, ALL))
            self.choose(model="Attack Shark X65HE")
            self.wait(lambda: self.session.state)
        self.assertIn(self.preferences.get("told_boards", {})["54321"], models.names())
        self.assertEqual((self.session.state.model.id, self.session.state.model.name), (54321, "Attack Shark X65HE"))
        self.home._open("1-1")
        self.assertGreater(len(self.window.board.keys), 60)
        for tab in ("Keys", "Test"):
            self.window.open_tab(tab)
        self.assertEqual(len(self.window.pages["Test"].tester.board.keys), len(self.window.board.keys))


for _name in [n for n in dir(Home) if n.startswith("test_") and n not in vars(Home)]:
    setattr(Home, _name, None)


def setUpModule():
    global strays
    strays = Strays()


def tearDownModule():
    strays.check()
    test_desktop.tearDownModule()


if __name__ == "__main__":
    unittest.main()
