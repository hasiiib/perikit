"""Drivers of the other brands and of the operating system, against the devices in fake_devices.py."""
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_board import FakeBoard
from fake_devices import (FakeAK820, FakeAK820Pro, FakeAK820Radio, FakeClassic, FakeHidpp, FakeRazer, FakeReceiver, FakeVia,
                          node)
from perikit import actions, ak820, catalog, keycodes, logitech, packets as p, razer, shell, system, updates, via
from perikit.devices import Device
from perikit.driver import Control, Driver
from perikit.transport import DeviceError

A, CAPS = 9, 3


def nowait(_seconds):
    pass


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patch = mock.patch("perikit.storage.DATA", self.folder)
        patch.start()
        self.addCleanup(patch.stop)

    def check_values(self, driver):
        """Every control has a value it can show, and a place in the window."""
        for c in driver.controls:
            if c.kind == "action":
                continue
            value = driver.values[c.key]
            if c.kind == "range":
                self.assertTrue(c.low <= value <= c.high, (c.key, value))
            elif c.kind == "choice" and value is not None:
                self.assertIn(value, [v for _, v in c.options], c.key)


class Classic(Case):
    def test_everything_is_kept(self):
        fake = FakeClassic()
        board = fake.open()
        state = board.load()
        self.assertEqual((state.model.classic, state.rate, len(state.pictures)), (True, None, 1))
        board.set_keys(0, {CAPS: actions.key(41)})
        board.set_fn_keys(0, 0, {CAPS: actions.key(42)})
        self.assertEqual((fake.tables[0][CAPS], fake.fns[0][CAPS]), (actions.key(41), actions.key(42)))
        board.set_options(p.Options(mac=True))
        self.assertEqual(bytes(fake.flags), bytes([0x12, 7, 9]))       # the other options stay
        board.set_lighting(p.Lighting(4, 3, 2, 0, False, (1, 2, 3)))
        self.assertEqual(board.lighting(), p.Lighting(4, 3, 2, 0, False, (1, 2, 3)))
        board.set_picture(0, {A: (9, 8, 7)})
        self.assertEqual(bytes(fake.pictures[0][A * 3 : A * 3 + 3]), bytes([9, 8, 7]))
        board.set_profile(1)
        self.assertEqual(fake.profile, 1)
        board.set_macro(2, bytes([1, 0, 4, 0x9E, 4, 0x1E]))

    def test_firmware_that_takes_whole_tables_only(self):
        fake = FakeClassic(takes_single_keys=False)
        board = fake.open()
        before = list(fake.tables[0])
        board.set_keys(0, {CAPS: actions.key(41)})
        before[CAPS] = actions.key(41)
        self.assertEqual(fake.tables[0], before)

    def test_debounce_and_sleep(self):
        for fake in (FakeClassic(), FakeBoard()):
            board = fake.open()
            board.set_debounce(7)
            board.set_sleep((60, 120, 180, 240))
            self.assertEqual((board.debounce(), board.sleep()), (7, (60, 120, 180, 240)))

    def test_edge_light(self):
        board = FakeBoard().open()
        light = p.Lighting(2, 1, 4, 0, False, (5, 6, 7))
        board.set_edge(light)
        self.assertEqual(board.edge(), light)


class Wireless(Case):
    def test_keyboard_behind_a_receiver(self):
        for inner in (FakeBoard(), FakeClassic()):
            board = FakeReceiver(inner).open()
            self.assertTrue(board.wireless)
            state = board.load()
            self.assertEqual((state.model.id, state.battery), (inner.board_id, 63))
            board.set_keys(0, {CAPS: actions.key(41)})
            self.assertEqual(board.layer(0)[CAPS], actions.key(41))


class ViaKeyboards(Case):
    def open(self):
        fake = FakeVia()
        rows = next((ident, r) for ident, r in via._table()["boards"].items()
                    if r[0][0] == 3 and any(i == "qmk_rgblight" or i == "qmk_rgb_matrix"
                                            for i in via._table()["menus"][r[0][5]] if isinstance(i, str)))
        vendor, product = (int(x, 16) for x in rows[0].split(":"))
        fake.rows, fake.cols = rows[1][0][2], rows[1][0][3]
        driver = via.Via(node(vendor, product, (via.PAGE, via.USAGE)), fake)
        driver.load()
        return fake, driver

    def test_keys_layers_and_macros(self):
        fake, driver = self.open()
        self.assertEqual(len(driver.layers), 4)
        self.assertEqual({p.slot for p in driver.places}, set(driver.layers[0].own))
        slot = driver.places[0].slot
        for entry in (actions.key(41), actions.combo(224, 6), bytes([3, 0, 0xE9, 0]), driver.actions["Layers"][1][1],
                      driver.actions["Tap / hold"][0][1], bytes(4)):
            driver.set_keys(1, {slot: entry})
            self.assertEqual(driver.layers[1].keys[slot], entry)
            self.assertTrue(driver.key_name(entry))
        driver.set_value("macro1", "Hello!")
        self.assertTrue(fake.macros.startswith(b"hi\0Hello!\0"))
        with self.assertRaises(ValueError):
            driver.set_value("macro0", "x" * 300)
        self.check_values(driver)

    def test_reset_goes_back_to_the_first_state_seen(self):
        fake, driver = self.open()
        slot = driver.places[0].slot
        driver.set_keys(0, {slot: actions.key(41)})
        again = via.Via(driver.node, fake)
        again.load()
        self.assertEqual((again.layers[0].keys[slot], again.layers[0].own[slot]), (actions.key(41), actions.key(4)))

    def test_lighting_is_sent_and_saved(self):
        fake, driver = self.open()
        light = [c for c in driver.controls if c.kind == "range" and c.tab == "Lighting"]
        self.assertTrue(light)
        driver.set_value(light[0].key, 33)
        self.assertIn([33], fake.light.values())
        self.assertEqual(fake.saved, 1)


class Logitech(Case):
    def open(self, fake, index=2):
        driver = logitech.Logitech(node(0x046D, 0xC53F, (0xFF00, 2)), index, fake)
        driver.load()
        return driver

    def test_settings_and_battery(self):
        fake = FakeHidpp()
        driver = self.open(fake, None)       # finds the device number by itself
        self.assertEqual((driver.name, driver.kind, driver.battery, driver.charging), ("Logitech G304 Wireless", "mouse", 72, True))
        self.check_values(driver)
        for key, value in (("dpi", 1600), ("rate", 2), ("wheel_reverse", True), ("ratchet", 1), ("threshold", 30)):
            driver.set_value(key, value)
        self.assertEqual((fake.dpi, fake.rate, fake.wheel, fake.shift, fake.mode), (1600, 2, 4, [1, 30], 2))

    def test_settings_come_back_after_a_restart(self):
        self.open(FakeHidpp()).set_value("dpi", 2400)
        fresh = FakeHidpp()
        self.assertEqual((self.open(fresh).values["dpi"], fresh.dpi), (2400, 2400))

    def test_asleep(self):
        fake = FakeHidpp()
        fake.asleep = True
        with self.assertRaisesRegex(DeviceError, "asleep"):
            self.open(fake)


class Razer(Case):
    def test_only_what_the_device_answers(self):
        fake = FakeRazer()
        driver = razer.Razer(node(0x1532, 0x0084, (1, 2, 90), name="Razer DeathAdder"), fake, nowait)
        driver.load()
        self.assertEqual((driver.battery, driver.charging), (80, True))
        self.assertEqual([c.key for c in driver.controls], ["idle", "dpi", "rate", "level4", "effect4", "colour4"])
        self.check_values(driver)
        for key, value in (("dpi", 3200), ("rate", 1), ("level4", 100), ("effect4", 1), ("colour4", (1, 2, 3)), ("idle", 10)):
            driver.set_value(key, value)
        self.assertEqual((fake.dpi, fake.rate, fake.level, fake.idle), (3200, 1, 255, 600))
        self.assertEqual(fake.effect, [1, 0, 0, 1, 1, 2, 3])


class AK820(Case):
    def test_cable(self):
        fake = FakeAK820Pro(bad_sums=1)       # the first upload is damaged and must be repeated
        n = node(0x0C45, 0x8009, (0xFF13, 1))
        driver = ak820.AK820Pro(n, "cable", fake, nowait)
        driver.load()
        self.check_values(driver)
        caps = ak820.SLOTS[57]
        driver.set_keys(0, {caps: actions.key(41)})
        self.assertEqual(fake.stored[0x11][caps * 4 : caps * 4 + 4], bytes([2, 0, 41, 0]))
        self.assertEqual((len(fake.stored[0x11]), fake.stored[0x11][-2:]), (576, b"\xaa\x55"))
        driver.set_value("macro0", "Hi")
        self.assertEqual(int.from_bytes(fake.stored[0x15][400:402], "little"), 12)
        self.assertEqual(fake.stored[0x11][caps * 4 + 2], 41)          # macros and keys travel together
        for key, value in (("effect", 1), ("rainbow", False), ("colour", (1, 2, 3)), ("sleep", 3), ("lock_win", True)):
            driver.set_value(key, value)
        self.assertEqual(fake.stored[0x13][:16], bytes([1, 1, 2, 3, 0, 0, 0, 0, 0, 5, 3, 0, 0, 0, 0xAA, 0x55]))
        self.assertEqual(fake.stored[0x17][:9], bytes([0, 1, 1, 0, 0, 0, 3, 0, 2]))
        driver.set_colours({caps: (9, 9, 9)})
        self.assertEqual(fake.stored[0x23][caps * 4 : caps * 4 + 4], bytes([caps, 9, 9, 9]))
        driver.set_value("clock", None)
        again = ak820.AK820Pro(n, "cable", FakeAK820Pro(), nowait)     # it cannot be read, so the app remembers
        again.load()
        self.assertEqual((again.layers[0].keys, again.values, again.colours), (driver.layers[0].keys, driver.values, driver.colours))

    def test_receiver(self):
        fake = FakeAK820Radio()
        driver = ak820.AK820Pro(node(0x0C45, 0xFDFD, (0xFF60, 0x61), interface=3), "receiver", fake, nowait)
        driver.load()
        self.assertEqual(driver.battery, 55)
        caps = ak820.SLOTS[57]
        driver.set_keys(1, {caps: actions.key(41)})
        self.assertEqual(fake.stored[0x12][caps * 4 : caps * 4 + 4], bytes([2, 0, 41, 0]))
        driver.set_value("effect", 8)
        self.assertEqual((fake.stored[5][0], len(fake.stored[5])), (8, 16))

    def test_evision(self):
        fake = FakeAK820()
        driver = ak820.AK820(node(0x320F, 0x505B, (0xFF1C, 0x92)), "ak820", fake, nowait)
        driver.load()
        self.check_values(driver)
        self.assertEqual((driver.values["effect"], driver.values["colour"], driver.values["rate"]), (6, (10, 20, 30), 3))
        self.assertEqual(driver.layers[0].keys, driver.layers[0].own)
        caps = ak820.SLOTS[57]
        for entry in (actions.key(41), actions.key(225), actions.combo(224, 6), bytes([3, 0, 0x92, 1]), bytes([1, 0, 0xF1, 0])):
            driver.set_keys(0, {caps: entry})
            fresh = ak820.AK820(driver.node, "ak820", fake, nowait)
            fresh.load()
            self.assertEqual(fresh.layers[0].keys[caps], entry)
        driver.set_value("brightness", 1)
        self.assertEqual((fake.config[2], fake.config[10]), (1, 0x77))   # unknown bytes stay
        driver.set_colours({caps: (1, 2, 3)})
        self.assertEqual(fake.config[1], 20)
        fake.refuse = True
        with self.assertRaisesRegex(DeviceError, "refused"):
            driver.set_value("nkro", True)


class Tables(unittest.TestCase):
    def test_every_board_has_a_name(self):
        self.assertTrue(all(isinstance(row[1], str) and row[1] for rows in via._table()["boards"].values() for row in rows))


class Choosing(Case):
    def test_the_right_driver_for_each_device(self):
        listed = next(iter(via._table()["boards"]))
        vendor, product = (int(x, 16) for x in listed.split(":"))
        nodes = [("1-1", 0x0C45, 0x8009, 0xFF13, 1), ("1-2", 0x046D, 0xC53F, 0xFF00, 2), ("1-3", 0x1532, 0x84, 1, 2),
                 ("1-4", vendor, product, 0xFF60, 0x61), ("1-5", 0x320F, 0x505B, 0xFF1C, 0x92)]
        found = [replaced(node(v, d, (page, usage, 90 if v == 0x1532 else 0)), address) for address, v, d, page, usage in nodes]
        names = [("1-1", "keyboard"), ("1-2:3", "mouse"), ("1-3", "mouse"), ("1-4", "keyboard"), ("1-5", "keyboard"), ("1-6", "mouse")]
        with mock.patch("perikit.ak820.nodes", lambda: found), mock.patch("perikit.logitech.nodes", lambda: found), \
                mock.patch("perikit.razer.nodes", lambda: found), mock.patch("perikit.via.nodes", lambda: found), \
                mock.patch("perikit.ak820.open_device"), mock.patch("perikit.logitech.open_device"), \
                mock.patch("perikit.razer.open_device"), mock.patch("perikit.via.open_device"):
            openers = catalog.openers([Device(a, k, "x", "USB") for a, k in names])
            drivers = {address: opener() for address, opener in openers.items()}
        self.assertEqual({a: type(d).__name__ for a, d in drivers.items()},
                         {"1-1": "AK820Pro", "1-2:3": "Logitech", "1-3": "Razer", "1-4": "Via", "1-5": "AK820"})
        self.assertEqual(drivers["1-2:3"].index, 3)
        self.assertEqual([a for a, o in openers.items() if o.battery], ["1-2:3", "1-3"])


def replaced(n, address):
    from dataclasses import replace
    return replace(n, address=address)


LAPTOP = Device("serio0", "keyboard", "Laptop keyboard", "Built in", 77, False, 0x11, 1, 1)


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class LinuxSystem(Case):
    def setUp(self):
        super().setUp()
        self.file = self.folder / "etc/udev/hwdb.d/90-perikit.hwdb"
        self.file.parent.mkdir(parents=True)
        for target, value in (("perikit.system.HWDB", self.file), ("perikit.shell.as_root", lambda _s, text="": self.file.write_text(text)),
                              ("perikit.shell.output", self.gsettings), ("perikit.lamps.LEDS", self.folder / "leds"),
                              ("perikit.shapes.iso_here", lambda: False), ("perikit.shapes.laptop_size", lambda: "laptop")):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.dict("os.environ", XDG_CURRENT_DESKTOP="ubuntu:GNOME")
        patch.start()
        self.addCleanup(patch.stop)
        self.stored = {"delay": "uint32 500", "repeat": "true", "repeat-interval": "uint32 30", "speed": "0.25",
                       "accel-profile": "'default'"}
        light = self.folder / "leds/asus::kbd_backlight"
        light.mkdir(parents=True)
        for name, text in (("brightness", "1"), ("max_brightness", "3"), ("kbd_rgb_mode", "")):
            (light / name).write_text(text)
        self.light = light

    def gsettings(self, *command, timeout=5):
        if command[1] == "list-recursively":
            return "\n".join(f"{command[2]} {k} {v}" for k, v in self.stored.items())
        if command[1] == "set":
            old = self.stored[command[3]]
            self.stored[command[3]] = f"uint32 {command[4]}" if old.startswith("uint32") else f"'{command[4]}'" if "'" in old else command[4]
        return self.stored[command[3]]

    def open(self, device):
        driver = system.Linux(device)
        driver.load()
        return driver

    def test_laptop_keys(self):
        driver = self.open(LAPTOP)
        driver.set_keys(0, {57: actions.key(224), 70: bytes([3, 0, 0xE9, 0]), 73: bytes(4)})
        driver.set_keys(0, {70: actions.key(70)})
        text = self.file.read_text()
        self.assertIn("evdev:input:b0011v0001p0001*\n KEYBOARD_KEY_3a=leftctrl\n KEYBOARD_KEY_b7=sysrq\n KEYBOARD_KEY_d2=unknown", text)
        mouse = self.open(Device("1-2", "mouse", "Mouse", "USB", None, False, 3, 0x046D, 0xC077))
        mouse.set_keys(0, {3: bytes([1, 0, 0xF2, 0])})
        self.assertIn(" KEYBOARD_KEY_90004=btn_middle", self.file.read_text())
        self.assertIn(" KEYBOARD_KEY_3a=leftctrl", self.file.read_text())          # the other device stays
        self.assertEqual(self.open(LAPTOP).layers[0].keys, driver.layers[0].keys)
        with self.assertRaisesRegex(DeviceError, "left click"):
            mouse.set_keys(0, {0: bytes(4)})

    @unittest.skipUnless(shutil.which("systemd-hwdb"), "needs systemd")
    def test_systemd_understands_the_file(self):
        self.open(LAPTOP).set_keys(0, {57: actions.key(224)})
        subprocess.run(["systemd-hwdb", "update", "--strict", "--root", str(self.folder)], check=True)
        found = subprocess.run(["systemd-hwdb", "query", "--root", str(self.folder), "evdev:input:b0011v0001p0001eAB41-e0"],
                               capture_output=True, text=True).stdout
        self.assertEqual(found.strip(), "KEYBOARD_KEY_3a=leftctrl")

    def test_backlight_and_typing(self):
        driver = self.open(LAPTOP)
        self.check_values(driver)
        for key, value in (("backlight", 3), ("rgb_mode", 1), ("rgb_colour", (1, 2, 3)), ("delay", 300), ("repeat", False)):
            driver.set_value(key, value)
        self.assertEqual((self.light / "brightness").read_text(), "3")
        self.assertEqual((self.light / "kbd_rgb_mode").read_text(), "1 1 1 2 3 1")
        self.assertEqual((self.stored["delay"], self.stored["repeat"]), ("uint32 300", "false"))
        self.assertEqual(self.open(LAPTOP).values["rgb_colour"], (1, 2, 3))

    def test_together_with_the_device(self):
        class Own(Driver):
            kind, link = "mouse", "Wireless receiver"

            def load(self):
                self.controls, self.values = [Control("speed", "Resolution", "range"), Control("wheel_reverse", "", "toggle")], {
                    "speed": 5, "wheel_reverse": False}

            def set_value(self, key, value):
                self.values[key] = value
        self.stored["natural-scroll"] = "false"
        device = Device("1-2", "mouse", "Mouse", "USB", None, False, 3, 0x046D, 0xC077)
        both = system.Together(Own(), device)
        both.load()
        self.assertEqual([c.key for c in both.controls], ["speed", "wheel_reverse", "computer:speed", "computer:accel-profile"])
        both.set_value("speed", 9)
        both.set_value("computer:speed", 50)
        self.assertEqual((both.values["speed"], both.values["computer:speed"], self.stored["speed"]), (9, 50, "0.50"))
        self.assertEqual((both.link, len(both.places), both.layers[0].name), ("Wireless receiver", 5, "Buttons"))
        both.set_keys(0, {3: bytes([1, 0, 0xF2, 0])})
        self.assertIn(" KEYBOARD_KEY_90004=btn_middle", self.file.read_text())

    def test_pointer(self):
        driver = self.open(Device("1-2", "mouse", "Mouse", "USB"))
        self.assertEqual(driver.values["speed"], 25)
        driver.set_value("speed", -40)
        driver.set_value("accel-profile", "flat")
        self.assertEqual((self.stored["speed"], self.stored["accel-profile"]), ("-0.40", "'flat'"))

    def test_access_rule(self):
        got = {}
        rules, own = self.folder / "70.rules", self.folder / "71.rules"
        with mock.patch("perikit.system.RULES", rules), mock.patch("perikit.system.OWN_RULES", own), \
                mock.patch("perikit.shell.as_root", lambda script, text: got.update(script=script, text=text)):
            for product in (0x1234, 0x1234, 0x5678):
                system.allow(Device("1-1", "keyboard", "x", "USB", vendor=0xABCD, product=product))
                script = got["script"].split("udevadm")[0]
                subprocess.run(["/bin/sh", "-c", script], input=got["text"], text=True, check=True)
        self.assertEqual(rules.read_text().strip(), Path(system.__file__).with_name("devices.rules").read_text().strip())
        self.assertEqual(own.read_text().count('ATTRS{idProduct}=="1234"'), 1)
        self.assertIn('ATTRS{idVendor}=="abcd", ATTRS{idProduct}=="5678", TAG+="uaccess"', own.read_text())


class OtherSystems(Case):
    def test_windows_scancode_map(self):
        changes = {0x3A: 0x1D, 0xE05B: 0}
        self.assertEqual(system.unpack_scancodes(system.pack_scancodes(changes)), changes)
        self.assertEqual(system.pack_scancodes({0x3A: 0x1D}).hex(), "0000000000000000020000001d003a0000000000")

    def test_mac_keys(self):
        ran = []
        with mock.patch("perikit.system.AGENT", self.folder / "keys.plist"), \
                mock.patch("perikit.shell.output", lambda *c, **_k: ran.append(c) or ""):
            driver = system.Mac(Device("a", "keyboard", "Keyboard", "USB", vendor=0x5AC, product=0x250))
            driver.load()
            driver.set_keys(0, {57: actions.key(224), 70: bytes([3, 0, 0xE9, 0]), 73: bytes(4)})
            self.assertIn("hidutil", ran[-1][0])
            again = system.Mac(driver.device)
            again.load()
            self.assertEqual(again.layers[0].keys, driver.layers[0].keys)
            driver.set_keys(0, {s: driver.layers[0].own[s] for s in (57, 70, 73)})
            self.assertEqual(driver._stored(), {})

    def test_key_codes(self):
        self.assertEqual(keycodes.usage_of(66, 0, "linux"), 57)
        self.assertEqual(keycodes.usage_of(0x11D, 0, "win32"), 228)
        self.assertEqual(keycodes.usage_of(0, 57, "darwin"), 57)


class Updates(Case):
    def reply(self, tag, data=b"installer", digest=None):
        name = updates.FILES.get(sys.platform, "Perikit-Linux.run")
        body = {"tag_name": tag, "html_url": "https://github.com/x", "assets": [
            {"name": name, "browser_download_url": "https://github.com/x/" + name, "size": len(data),
             "digest": "sha256:" + (digest or hashlib.sha256(data).hexdigest())}]}
        return lambda url, timeout=0: io.BytesIO(data if url.endswith(name) else json.dumps(body).encode())

    def test_only_newer_versions(self):
        self.assertIsNone(updates.latest(self.reply("v1.0.0")))
        self.assertEqual(updates.latest(self.reply("v1.10.0")).version, "1.10.0")
        self.assertGreater(updates.number("1.10.0"), updates.number("v1.9"))

    def test_the_download_is_checked(self):
        opened = self.reply("v9.0.0")
        path = updates.download(updates.latest(opened), open_url=opened)
        self.assertEqual(path.read_bytes(), b"installer")
        updates.clean()
        self.assertFalse(path.parent.exists())
        opened = self.reply("v9.0.0", digest="0" * 64)
        with self.assertRaisesRegex(DeviceError, "damaged"):
            updates.download(updates.latest(opened), open_url=opened)

    def test_offline(self):
        def fail(*_a):
            raise OSError
        with self.assertRaisesRegex(DeviceError, "online"):
            updates.latest(fail)


if __name__ == "__main__":
    unittest.main()
