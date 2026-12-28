"""What a device is, by its number, its name and what it sends."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fake_devices import node

from perikit import catalog, charge, devices, known, naming, razer, shapes, system, which
from perikit.devices import Device
from perikit.transport import DeviceError


class Table(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(known.entry(0x1532, 0x007B), known.Entry("mouse", "Razer Viper Ultimate", (), known.entry(0x1532, 0x007B).receiver))
        self.assertEqual(known.entry(0x09DA, 0x0025).kind, "")          # A4Tech sells both with this receiver
        self.assertIsNone(known.entry(0x1234, 0x5678))
        self.assertEqual((known.brand(0x09DA), known.brand(0x1234)), ("A4Tech", ""))

    def test_every_row_can_be_read(self):
        for number in known._table()["ids"]:
            row = known.entry(int(number[:4], 16), int(number[4:], 16))
            self.assertIn(row.kind, ("keyboard", "mouse", "both", ""))
            self.assertFalse(row.name and row.maybe, number)
            self.assertTrue(all(name == name.strip() and len(name) > 3 for name in (row.name, *row.maybe) if name), number)

    def test_models_of_the_brands_people_buy(self):
        boards, mice = shapes.names(), set(naming.mice())
        for name in ("A4Tech FBX51C", "Rapoo V500 Pro", "Fantech MAXFIT61 MK857", "Royal Kludge RK61", "Redragon K552", "Aula F75"):
            self.assertIn(name, boards)
        self.assertGreater(len(boards), 4000)
        self.assertGreater(len(mice), 1200)
        self.assertEqual(boards["A4Tech FBX51C"][0], "65")

    def test_naming(self):
        def best(name, vendor, product, kind="mouse"):
            return naming.best(Device("1-1", kind, name, "USB", vendor=vendor, product=product))
        self.assertEqual(best("USB Receiver", 0x1532, 0x007B), ("Razer Viper Ultimate", True))
        self.assertEqual(best("HS6209 A4tech 2.4G Wireless Device", 0x09DA, 0x0025), ("A4Tech mouse", False))
        self.assertEqual(best("FBX51C Keyboard", 0x09DA, 1, "keyboard"), ("A4Tech FBX51C", True))

    def test_limits_of_razer_mice(self):
        self.assertEqual(known.razer(0x007B)[0], 20000)
        self.assertEqual(known.razer(0x00B6), (35000, False))
        self.assertTrue(known.razer(0x0091)[1])                         # Viper 8K
        self.assertEqual(known.razer(0xFFFF), (20000, False))


class Sent(unittest.TestCase):
    def feed(self, evidence, steps, start=1000):
        for step in steps:
            start += step
            evidence.tick(start)
        return start

    def test_a_mouse_that_moves(self):
        evidence = which.Evidence()
        self.feed(evidence, [0, 40, 55, 50, 57, 48, 30, 52, 55, 44, 50, 40, 51])       # measured on a 1000 Hz receiver
        self.assertEqual(evidence.kind, "mouse")

    def test_a_receiver_at_rest(self):
        evidence = which.Evidence()
        now = self.feed(evidence, ([0] * 9 + [1]) * 300)               # it says now and then that it is there
        self.assertEqual(evidence.kind, "")
        for i in range(60):                                            # and somebody types on another keyboard
            now = self.feed(evidence, [0, 0, int(i % 6 == 0)], now)
            evidence.key(now)
        self.assertEqual(evidence.kind, "")

    def test_a_keyboard(self):
        evidence = which.Evidence()
        now = 50
        for _ in range(8):
            now = self.feed(evidence, [0, 0, 1], now)
            evidence.key(now)
        self.assertEqual(evidence.kind, "keyboard")
        self.feed(evidence, [50] * 20, now)
        self.assertEqual(evidence.kind, "both")

    def test_another_device_on_the_port(self):
        evidence = which.Evidence()
        self.feed(evidence, [50] * 20)
        self.feed(evidence, [0, 0], 5)
        self.assertEqual(evidence.kind, "")

    def test_the_kernel_counts(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(which, "USB", Path(folder)):
            (Path(folder) / "1-3").mkdir()
            (Path(folder) / "1-3/urbnum").write_text("4242\n")
            self.assertEqual((which.count("1-3"), which.count("1-3:mouse"), which.count("1-9")), (4242, 4242, None))

    def test_windows(self):
        for path, numbers in ((r"\\?\HID#VID_09DA&PID_0025&MI_01#7&1#{378de44c}", "09da:0025"),
                              (r"\\?\HID#{00001812-0000-1000-8000-00805f9b34fb}_Dev_VID&0109da_PID&a050_REV&0001#a", "09da:a050"),
                              (r"\\?\HID#INT33D5&Col01#3", "")):
            self.assertEqual(which.numbers(path), numbers)
        reports = which.Reports()
        for code in (0x41, 0x42, 0xAD, 1, 0x41):
            reports.key(code)
        self.assertEqual(reports.kind, "")
        for code in (0x43, 0x0D):
            reports.key(code)
        self.assertEqual(reports.kind, "keyboard")
        for _ in range(8):
            reports.move()
        self.assertEqual(reports.kind, "both")


class Watching(unittest.TestCase):
    """The part in the window: it says once what it saw, and stops when nothing is uncertain."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication, QMainWindow
        self.app = QApplication.instance() or QApplication(["test"])
        self.window = QMainWindow()
        self.window.show()
        self.addCleanup(self.window.close)
        self.counts, self.found = {"1-3": 100, "1-4": 5}, []
        from perikit.ui import which as ui
        for target, value in ((which.__name__ + ".count", self.counts.get), (ui.__name__ + ".WORKS", True), (ui.__name__ + ".transport.LINUX", True)):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.which = ui.Which(lambda: self.window)
        self.addCleanup(self.which.stop)
        self.which.found.connect(lambda *what: self.found.append(what))
        self.dongle = Device("1-3", "mouse", "2.4G Wireless Device", "USB", vendor=0x09DA, product=0x25, sure=False)
        self.other = Device("1-4", "keyboard", "Keyboard", "USB", vendor=1, product=1)

    def press(self, sender: str):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        self.counts[sender] += 1
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            self.app.sendEvent(self.window.windowHandle(), QKeyEvent(kind, Qt.Key.Key_F14, Qt.KeyboardModifier.NoModifier))
        self.which._tick()
        self.which._tick()

    def test_a_dongle_that_moves(self):
        self.which.watch([self.dongle], [self.other])
        for _ in range(20):
            self.counts["1-3"] += 50
            self.which._tick()
        self.assertEqual(self.found, [("1-3", "mouse")])

    def test_a_dongle_that_types(self):
        self.which.watch([self.dongle], [self.other])
        self.which._tick()
        for _ in range(9):
            self.press("1-4")                       # the other keyboard
        self.assertEqual(self.found, [])
        for _ in range(9):
            self.press("1-3")
        self.assertEqual(self.found, [("1-3", "keyboard")])
        self.which.watch([], [self.other])
        self.assertFalse(self.which._timer.isActive())

    def test_a_hidden_window_does_not_watch(self):
        self.window.hide()
        self.which.watch([self.dongle], [])
        self.assertFalse(self.which._timer.isActive())


class FakeReceiver:
    def __init__(self, answers):
        self.answers, self.queue, self.asked = answers, [b"old news"], []

    def write(self, data):
        self.asked.append(bytes(data))
        self.queue += self.answers.get(bytes(data[:2]), [])

    def read(self, timeout):
        if self.queue:
            return self.queue.pop(0)
        time.sleep(min(timeout, .005))
        return None

    def close(self): pass


def compx(*body):
    report = bytes([8, *body]).ljust(16, b"\0")
    return report + bytes([charge.checksum(report)])


class Battery(unittest.TestCase):
    def test_compx(self):
        receiver = node(0x3554, 0xF58A, (0xFF02, 2), interface=1)
        fake = FakeReceiver({b"\x08\x03": [b"\x08\x03noise", compx(3, 0, 0, 0, 1, 1)], b"\x08\x04": [compx(4, 0, 0, 0, 2, 83, 1)]})
        self.assertEqual(charge.Charge(receiver, fake).peek(), (83, True))
        self.assertEqual(fake.asked[0].hex(), "080300000000000000000000000000004a")
        self.assertTrue(all(len(question) == 17 for question in fake.asked))
        asleep = FakeReceiver({b"\x08\x03": [compx(3, 0, 0, 0, 1, 0)]})
        with self.assertRaisesRegex(DeviceError, "asleep"):
            charge.Charge(receiver, asleep).peek()

    def test_small_receivers(self):
        receiver = node(0x1EA7, 0x0064, (0xFFB5, 1), interface=1)
        fake = FakeReceiver({b"\xb5\x05": [bytes.fromhex("b505940401026400")]})
        self.assertEqual(charge.Charge(receiver, fake).peek(), (100, False))
        with self.assertRaisesRegex(DeviceError, "did not answer"):
            with mock.patch("time.monotonic", iter(range(100)).__next__):
                charge.Charge(receiver, FakeReceiver({})).peek()

    def test_which_devices_are_asked(self):
        def found(*nodes):
            with mock.patch("perikit.charge.nodes", lambda: list(nodes)):
                return charge.find()
        self.assertTrue(found(node(0x3554, 0xF58A, (0xFF02, 2))))
        self.assertFalse(found(node(0x3554, 0xF58A, (0xFF02, 1)), node(0x1234, 1, (0xFF02, 2)), node(0x1234, 1, (0xFFB5, 1))))
        self.assertFalse(catalog.Opener(lambda: None, True, settings=False).settings)


class FastMouse:
    def __init__(self):
        self.rate, self.stores = 8, []

    def send_feature(self, data):
        call, args = tuple(data[6:8]), data[8:]
        answer = {(0, 0x81): [1, 0], (4, 0x85): [1, 0x06, 0x40, 0x06, 0x40], (0, 0xC0): [0, self.rate]}.get(call)
        if call == (0, 0x40):
            self.stores.append(args[0])
            self.rate, answer = args[1], []
        self.reply = bytes([2 if answer is not None else 5]) + bytes(data[1:8]) + bytes(answer or []).ljust(82, b"\0")

    def get_feature(self, _size): return self.reply


class Razer(unittest.TestCase):
    def test_8000_reports_per_second(self):
        fake = FastMouse()
        mouse = razer.Razer(node(0x1532, 0x0091, (1, 2, 90), name="Razer Viper 8K"), fake, lambda _s: None)
        mouse.load()
        rate = next(c for c in mouse.controls if c.key == "rate")
        self.assertEqual((mouse.values["rate"], rate.options[-1][0]), (8, "8000 Hz"))
        mouse.set_value("rate", 1)
        self.assertEqual((fake.rate, fake.stores), (1, [0, 1]))
        self.assertEqual(next(c for c in mouse.controls if c.key == "dpi").high, known.razer(0x0091)[0])


@unittest.skipUnless(sys.platform.startswith("linux"), "reads Linux files")
class Buttons(unittest.TestCase):
    """Only buttons and settings the device has are offered."""

    def test_mouse(self):
        device = Device("1-1", "mouse", "Mouse", "USB", vendor=1, product=2)
        for bits, there in (((0b111 << 0x110,), [0, 1, 2]), ((0b11111 << 0x110, 0), [0, 1, 2, 3, 4]), ((), [0, 1, 2, 3, 4])):
            with mock.patch.object(system, "inputs", lambda _d, _w: list(bits)), mock.patch.object(system.Linux, "_sections", lambda _s=None: {}):
                self.assertEqual(system.Linux(device)._buttons(), there)
        changed = {system.Linux(device)._match: {"90004": "unknown"}}       # it was switched off, so the kernel does not list it
        with mock.patch.object(system, "inputs", lambda _d, _w: [0b111 << 0x110]), \
                mock.patch.object(system.Linux, "_sections", lambda _s=None: changed):
            self.assertEqual(system.Linux(device)._buttons(), [0, 1, 2, 3])
        self.assertEqual([p.slot for p in system.mouse_places([0, 1, 4])], [0, 1, 4])


if __name__ == "__main__":
    unittest.main()
