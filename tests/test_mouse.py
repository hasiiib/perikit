import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from fake_board import FakeMouse

from perikit import devices, mouse as m, naming, transport
from perikit.devices import Device
from perikit.transport import DeviceError


class Mouse(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMouse()
        self.mouse = self.fake.open()

    def test_reading(self):
        state = self.mouse.load()
        self.assertEqual((state.model.name, state.battery, state.charging), ("AJAZZ AJ039 V2", 80, True))
        self.assertEqual(state.settings.dpi, (400, 800, 1200, 1600, 2400, 3200))
        self.assertEqual(state.buttons[1], m.RIGHT)

    def test_write_keeps_hidden_fields_and_matches_the_vendor_layout(self):
        self.mouse.set_settings(m.replace(self.mouse.settings(), active=3, sleep=10))
        report = self.fake.written[0]
        self.assertEqual(report[:13].hex(), "f0" "0f" "01" "0a" "2f" "00000000" "00" "04" "06" "03")
        self.assertEqual(report[25:48], bytes(23))
        self.assertEqual(report[48:55], bytes([0, 1, 1, 6, 10, 0, 0x10]))

    def test_wheel_entries_survive_a_button_change(self):
        buttons = self.mouse.buttons()
        self.mouse.set_buttons([*buttons[:4], m.key(6, 1), buttons[5]])
        self.assertEqual(self.fake.keys[16:32], bytes([16, 1, 6, 0, 33, 85, 0, 0, 33, 56, 1, 0, 33, 56, 255, 0]))

    def test_ignored_write_is_reported(self):
        self.fake.ignore = True
        with self.assertRaisesRegex(DeviceError, "did not keep"):
            self.mouse.set_settings(m.replace(self.mouse.settings(), sleep=10))

    def test_bad_values_never_reach_the_mouse(self):
        good = self.mouse.settings()
        for values in ({"rate": 9}, {"count": 0}, {"active": 7}, {"dpi": (0,) * 6}, {"dpi": (50000,) * 6}, {"sleep": 101}):
            with self.assertRaises(ValueError, msg=values):
                self.mouse.set_settings(m.replace(good, **values))
        with self.assertRaises(ValueError):
            self.mouse.set_buttons([m.RIGHT] * 6)
        self.assertEqual(self.fake.written, [])

    def test_sleeping_silent_and_strange_mice(self):
        self.fake.asleep = True
        with self.assertRaisesRegex(DeviceError, "asleep"):
            self.mouse.settings()
        self.fake.asleep, self.fake.block = False, bytes([0, 9]) + self.fake.block[2:]
        with self.assertRaisesRegex(DeviceError, "does not understand"):
            self.mouse.settings()
        self.fake.silent = True
        with self.assertRaisesRegex(DeviceError, "did not answer"):
            self.mouse.battery()

    def test_unknown_mouse_only_shows_its_battery(self):
        state = FakeMouse(id="20270101000000-NEW").open().load()
        self.assertEqual((state.model, state.battery, state.settings), (None, 80, None))

    def test_every_model_and_action_fits(self):
        for model in m.MODELS.values():
            self.assertLessEqual(8 + 4 * len(model.buttons), 64)
            self.assertEqual(model.buttons[0][1], m.LEFT)
        for items in m.GROUPS.values():
            self.assertTrue(items)
            for name, entry in items:
                self.assertEqual(len(entry), 4)
        self.assertEqual(m.name(bytes([16, 3, 41, 0])), "L Ctrl + L Shift + Esc")


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class Finding(unittest.TestCase):
    """Uses a small copy of sysfs."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ("SYSFS",):
            self.patch(transport, name, self.root / "hidraw")
        for name, path in (("INPUTS", "input"), ("POWER", "power"), ("UDEV", "udev")):
            self.patch(devices, name, self.root / path)

    def patch(self, module, name, value):
        value.mkdir(exist_ok=True)
        patch = mock.patch.object(module, name, value)
        patch.start()
        self.addCleanup(patch.stop)

    def usb(self, port, interface, vendor, product, descriptor, number, name=""):
        hid = self.root / f"usb1/{port}/{port}:1.{interface}/0003:{vendor:04X}:{product:04X}.{number:04X}"
        hid.mkdir(parents=True)
        (self.root / f"usb1/{port}/product").write_text(name)
        (hid / "uevent").write_text(f"HID_ID=0003:{vendor:08X}:{product:08X}\n")
        (hid / "report_descriptor").write_bytes(bytes.fromhex(descriptor))
        node = self.root / f"hidraw/hidraw{number}"
        node.mkdir()
        (node / "device").symlink_to(hid)
        return hid

    def event(self, parent, number, bus, name, flag, phys="", uniq=""):
        real = parent / f"input/input{number}"
        (real / "id").mkdir(parents=True)
        for file, text in (("name", name), ("phys", phys), ("uniq", uniq), ("id/bustype", f"{bus:04x}")):
            (real / file).write_text(text)
        event = self.root / f"input/event{number}"
        event.mkdir()
        (event / "device").symlink_to(real)
        (event / "dev").write_text(f"13:{number}")
        (self.root / f"udev/c13:{number}").write_text(f"E:{flag}=1\n")

    def battery(self, parent, name, percent, status, scope=""):
        real = parent / "power_supply" / name
        real.mkdir(parents=True)
        for file, text in (("type", "Battery"), ("capacity", str(percent)), ("status", status), ("scope", scope)):
            (real / file).write_text(text)
        (self.root / "power" / name).symlink_to(real)

    def test_nodes_by_what_they_are_for(self):
        self.usb("1-1", 2, 0x3151, 0x502D, "06ffff0902a10109", 1)
        self.usb("1-1", 1, 0x3151, 0x502D, "050c0901a101c006ffff0901a10185", 2)
        self.usb("1-2", 2, 0x046D, 0xC52B, "06ffff0902a10109", 3)   # another vendor
        self.usb("1-3", 2, 0xA8A5, 0x2255, "05010601ff0910a10185f0", 4)
        self.usb("1-4", 2, 0xA8A4, 0x2255, "05010601ff0910a10185f0", 5)
        self.assertEqual(transport.keyboards(), {"1-1": {"control": "/dev/hidraw1", "input": "/dev/hidraw2"}})
        self.assertEqual(transport.find("9-9")["control"], "/dev/hidraw1")
        self.assertEqual(m.find(), ("1-4", "/dev/hidraw5", True))    # the cable wins

    def test_scan(self):
        keyboard = self.usb("1-1", 0, 0x3151, 0x502D, "00", 1, "Gaming Keyboard")
        self.event(keyboard, 1, 3, "Gaming Keyboard", "ID_INPUT_KEYBOARD")
        self.event(self.usb("1-1", 1, 0x3151, 0x502D, "00", 2, "Gaming Keyboard"), 2, 3, "Gaming Keyboard Mouse", "ID_INPUT_MOUSE")
        wireless = self.usb("1-2", 1, 0x046D, 0x4074, "00", 3, "Receiver")
        self.event(wireless, 3, 3, "Logitech G305", "ID_INPUT_MOUSE", "usb-0/input1:1")
        self.battery(wireless, "hidpp_battery_0", 55, "Discharging", "Device")
        self.event(self.root / "i8042", 4, 0x11, "AT Translated Set 2 keyboard", "ID_INPUT_KEYBOARD", "isa0060/serio0/input0")
        self.event(self.root / "wmi", 5, 0x19, "Hotkeys", "ID_INPUT_KEYBOARD")
        self.battery(self.root / "acpi", "BAT0", 90, "Charging")
        self.event(self.root / "uhid", 6, 5, "MX Keys", "ID_INPUT_KEYBOARD", "aa", "11:22:33:44:55:66")
        # A Bluetooth mouse with a keyboard part for its extra buttons, as the AJ039 V2 has.
        self.event(self.root / "uhid2", 7, 5, "AJAZZ BT-2 Keyboard", "ID_INPUT_KEYBOARD", "aa", "41:42:43:44:45:46")
        self.event(self.root / "uhid2", 8, 5, "AJAZZ BT-2 Mouse", "ID_INPUT_MOUSE", "aa", "41:42:43:44:45:46")
        text = "Device: x\n  serial:               11:22:33:44:55:66\n  percentage:          42%\n\n"
        about = {"41:42:43:44:45:46": "\tAlias: AJAZZ BT-2\n\tIcon: input-mouse\n"}

        def output(*command, **_options):
            return text if command[0] == "upower" else about.get(command[-1])
        devices._upower.cache_clear()
        with mock.patch.object(devices.shell, "output", output):
            found = {d.name: (d.kind, d.link, d.battery, d.charging) for d in devices.scan()}
        self.assertEqual(found, {
            "Gaming Keyboard": ("keyboard", "USB", None, False),
            "Logitech G305": ("mouse", "USB", 55, False),
            "MX Keys": ("keyboard", "Bluetooth", 42, False),
            "Laptop keyboard": ("keyboard", "Built in", None, False),      # the laptop has its own battery symbol
            "AJAZZ BT-2": ("mouse", "Bluetooth", None, False)})

    def test_mouse_behind_a_receiver_that_begins_with_a_keyboard(self):
        name = "HS6209 A4tech 2.4G Wireless Device"
        self.event(self.usb("1-3", 0, 0x09DA, 0x0025, "00", 1, name), 1, 3, name, "ID_INPUT_KEYBOARD")
        second = self.usb("1-3", 1, 0x09DA, 0x0025, "00", 2, name)
        self.event(second, 2, 3, name + " Mouse", "ID_INPUT_MOUSE")
        self.event(second, 3, 3, name + " System Control", "ID_INPUT_KEYBOARD")
        with mock.patch.object(devices.shell, "output", lambda *_c, **_o: None):
            device, = devices.scan()
        self.assertEqual((device.kind, device.sure), ("mouse", False))         # the same receiver comes with keyboards
        device = replace(device, vendor=0x09DA, product=0x0025)        # the kernel's own files have the numbers
        self.assertEqual(naming.best(device), ("A4Tech mouse", False))
        asked, = devices.as_told([device], {})
        self.assertTrue(asked.asks and asked.receiver)
        self.assertEqual(device.place, "09da:0025@1-3")
        told = devices.as_told([device], {device.place: devices.BOTH})
        self.assertEqual([d.kind for d in told], ["keyboard", "mouse"])
        self.assertEqual(len({d.key for d in told} | {d.address for d in told}), 4)
        self.assertEqual({d.place for d in told}, {device.place})

        second = replace(device, address="1-4.2")              # the same receiver again, with a keyboard
        mouse, keyboard = devices.as_told([device, second], {device.place: "mouse", second.place: "keyboard"})
        self.assertEqual((mouse.kind, keyboard.kind, mouse.asks, keyboard.asks), ("mouse", "keyboard", False, False))
        self.assertNotEqual(mouse.key, keyboard.key)           # names and models are not shared
        mouse, new = devices.as_told([device, second], {device.place: "mouse"})
        self.assertEqual((mouse.asks, new.asks), (False, True))
        for name, asks in (("2.4G Mouse", False), ("RK 2.4G Keyboard", False), ("2.4G Keyboard Mouse", True)):
            self.assertEqual(devices.as_told([replace(device, vendor=1, name=name)], {})[0].asks, asks, name)
        sure = replace(device, sure=True)
        self.assertEqual((sure.place, devices.as_told([sure], {})[0].asks), ("09da:0025", False))
        self.assertEqual(devices.as_told([sure], {sure.place: "keyboard"})[0].kind, "keyboard")

    def test_what_a_device_is(self):
        both, one = [(0, "keyboard"), (1, "mouse")], [(0, "keyboard"), (0, "mouse")]
        for parts, name, numbers, board, kind, sure in (
                (both, "Gaming Keyboard", (0x3151, 1), True, "keyboard", True),
                (both, "2.4G Wireless Receiver", (0x3151, 1), True, "keyboard", True),
                (both, "AJAZZ", (0xA8A5, 1), False, "mouse", False), (both, "AJAZZ", (0xA8A4, 1), False, "mouse", True),
                (both, "Gaming Mouse", (1, 1), False, "mouse", True), (both, "Gaming Keyboard", (1, 1), False, "keyboard", True),
                (both, "2.4G Keyboard Mouse", (1, 1), False, "both", False),
                (both, "2.4G Mouse", (1, 1), False, "mouse", False), (both, "RK 2.4G Keyboard", (1, 1), False, "keyboard", False),
                (both, "USB Receiver", (1, 1), False, "mouse", False), (one, "USB Receiver", (1, 1), False, "keyboard", False),
                (both, "Something", (1, 1), False, "keyboard", False),
                (both, "USB Receiver", (0x1532, 0x007B), False, "mouse", True),              # Razer Viper Ultimate
                (both, "Wireless Device", (0x09DA, 0x0025), False, "mouse", False),          # A4Tech uses it for both
                (both, "2.4G Dongle", (0x320F, 0x5088), False, "keyboard", False),
                ([(1, "keyboard")], "Optical Mouse", (1, 1), False, "keyboard", True)):
            self.assertEqual(devices.main_kind(parts, name, *numbers, board), (kind, sure), name)

    def test_names_that_tell_nothing(self):
        def best(name, link="USB", vendor=0x3151, kind="keyboard"):
            return naming.best(Device("a", kind, name, link, vendor=vendor))
        self.assertEqual(best("Gaming Keyboard"), ("Gaming Keyboard", False))
        self.assertEqual(best("USB Receiver", vendor=0x3434), ("Keychron keyboard", False))
        self.assertEqual(best("Keychron K3"), ("Keychron K3", True))
        with mock.patch.object(naming.storage, "BACKUPS", self.root):
            self.assertEqual(best("AJAZZ BT-2", "Bluetooth", 0, "mouse"), ("AJAZZ mouse", False))
            (self.root / f"first-connect-mouse-{m.TESTED}-20261228-133528.json").touch()
            self.assertEqual(best("AJAZZ BT-2", "Bluetooth", 0, "mouse"), ("AJAZZ AJ039 V2", True))
        self.assertIn("AJAZZ AJ039 V2", naming.mice())


if __name__ == "__main__":
    unittest.main()
