"""Live light: effects, sound and screen, the lamps of laptops, and the way back to the own light."""
import json
import math
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from fake_board import FakeBoard
import shiboken6
from PySide6.QtWidgets import QApplication

from perikit import bus, lamps, live, loopback, packets as p, senses
from perikit.storage import Preferences
from perikit.transport import AccessError, DeviceError
from perikit.ui.live_light import LAPTOP, PLAIN, LiveLights, LivePanel
from perikit.ui.session import Session

app = QApplication.instance() or QApplication([])


def tearDownModule():
    for widget in QApplication.topLevelWidgets():
        if shiboken6.isValid(widget) and widget.parent() is None and shiboken6.createdByPython(widget):
            shiboken6.delete(widget)


def tone(hertz, count=senses.WINDOW, loud=0.5):
    return [loud * math.sin(2 * math.pi * hertz * i / senses.RATE) for i in range(count)]


class Source:
    """Stands in for the screen or the sound."""

    problem, ready = "", True

    def __init__(self):
        self.colour, self.hearing, self.on = (0.0, 1.0, 1.0), senses.Hearing(), False

    def start(self): self.on = True
    def stop(self): self.on = False


class Calm:
    """A computer nobody left."""

    away, heat, load, charge = 0, 90, 1.0, 0.5

    def ask(self, what, every=0): return getattr(self, what)
    def close(self): pass


class Lamp(live.Light):
    def __init__(self, bad=None):
        self.seen, self.bars_seen, self.bad = [], [], bad

    def show(self, rgb):
        if self.bad:
            raise self.bad
        self.seen.append(rgb)

    def show_bars(self, levels): self.bars_seen.append(levels)


def wait(check, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if check():
            return
        time.sleep(.005)
    raise AssertionError("took too long")


class Effects(unittest.TestCase):
    def test_every_effect_gives_colours(self):
        for effect in live.EFFECTS:
            if effect.group == live.PLAY:
                for speed in (1, 10):
                    look, seen = live.Look(effect.key, speed=speed), set()
                    for i in range(3000):
                        rgb = live.played(look, i / 50)
                        self.assertTrue(len(rgb) == 3 and all(isinstance(c, int) and 0 <= c <= 255 for c in rgb), (effect.key, rgb))
                        seen.add(rgb)
                    self.assertTrue(len(seen) > 1 or effect.key == "steady", effect.key)

    def test_nothing_flashes_more_than_three_times_a_second(self):
        for effect in live.EFFECTS:
            if effect.group != live.PLAY:
                continue
            look = live.Look(effect.key, speed=10, colour=(255, 255, 255), second=(255, 255, 255))
            light = [sum(live.played(look, i / 50)) / 765 for i in range(50 * 60)]
            marks, low, high, up = [], light[0], light[0], False
            for i, now in enumerate(light):             # a flash: up by a tenth of full light, then down again
                low, high = min(low, now), max(high, now)
                if not up and now - low > .1:
                    up, high = True, now
                    marks.append(i)
                elif up and high - now > .1:
                    up, low = False, now
            worst = max((sum(a <= m < a + 50 for m in marks) for a in marks), default=0)
            self.assertLessEqual(worst, 3, effect.key)

    def test_followed_numbers(self):
        self.assertGreater(live.by_heat(35)[2], 200)
        self.assertEqual(live.by_heat(95), (255, 0, 0))
        self.assertGreater(live.scale(0)[1], live.scale(0)[0])
        for quarter in range(24 * 4 + 1):
            self.assertGreater(max(live.by_clock(quarter / 4)), 50)

    def test_looks_from_an_edited_file(self):
        self.assertEqual(live.Look.load(None), live.Look())
        self.assertEqual(live.Look.load({"effect": "gone", "colour": [1, 2], "speed": "fast", "sense": -4}), live.Look())
        look = live.Look("fire", (1, 2, 3), speed=9)
        self.assertEqual(live.Look.load(json.loads(json.dumps(look.save()))), look)


class Senses(unittest.TestCase):
    def test_pitches(self):
        for hertz, where in ((90, range(0, 4)), (900, range(5, 11)), (5000, range(13, 16))):
            levels = senses.bands(tone(hertz))
            self.assertIn(levels.index(max(levels)), where, hertz)
        self.assertLess(max(senses.bands([0.0] * senses.WINDOW)), 1e-9)

    def test_quiet_and_loud_music_look_the_same(self):
        out = []
        for loud in (0.05, 0.8):
            hearing = senses.Hearing()
            for i in range(400):
                hearing.feed(tone(400, loud=loud), i * .04)
            out.append(hearing.loudness)
        self.assertAlmostEqual(*out, delta=0.1)
        hearing.feed([0.0] * senses.WINDOW, 17)
        for i in range(40):
            hearing.fade(18 + i * .04)
        self.assertLess(hearing.loudness, 0.05)

    def test_beats(self):
        hearing = senses.Hearing()
        for i in range(250):                    # ten seconds, two beats in each
            hearing.feed(tone(80, loud=0.7 if i % 12 < 3 else 0.02), i * .04)
        self.assertTrue(15 <= hearing.beat <= 22, hearing.beat)

    def test_screen_colour(self):
        grey, red = bytes([90, 90, 90]) * 100, bytes([255, 0, 0]) * 44
        h, s, _v = senses.screen_colour(grey + red)
        self.assertTrue(min(h, 1 - h) < .02 and s > .5)         # the lively part wins
        self.assertEqual(senses.screen_colour(bytes(432)), (0, 0, 0))
        self.assertEqual(live.Follower().screen(senses.screen_colour(bytes([0, 0, 255]) * 144), live.Look("screen"), 1)[:2], (0, 0))

    def test_sound_formats_of_windows(self):
        floats = b"".join(__import__("struct").pack("<ff", .5, -.1) for _ in range(9))
        self.assertEqual([round(v, 3) for v in loopback.to_mono(floats, 2, 4, True, 3)], [.2, .2, .2])
        self.assertEqual(loopback.to_mono(b"\x00\x40" * 6, 2, 2, False, 3), [.5])
        self.assertEqual(loopback.to_mono(b"\xff\x00\x40" * 6, 2, 3, False, 3), [.5])
        self.assertEqual(loopback.to_mono(b"\xff\xff\x00\x40" * 6, 2, 4, False, 3), [.5])

    def test_a_missing_program_is_explained(self):
        class Gone(senses.Source):
            def work(self):
                for _ in self._pipe(["/nonexistent/recorder"], 4, "Install the recorder."):
                    pass

        class Silent(senses.Source):
            def work(self):
                for _ in self._pipe([__import__("sys").executable, "-c", ""], 4, "It ended."):
                    pass
        for make, text in ((Gone, "Install the recorder."), (Silent, "It ended.")):
            source = make("x")
            source.start()
            source.join(10)
            self.assertEqual(source.problem, text)

    def test_the_computer_answers_or_says_none(self):
        computer = senses.Computer()
        for what in ("heat", "load", "charge", "away"):
            value = computer.ask(what)
            self.assertTrue(value is None or value >= 0, what)
        self.assertIsNotNone(computer.ask("load"))
        computer.close()


class Messages(unittest.TestCase):
    def test_round_trip(self):
        kind, value = "a{sv}(uosh)aas", None
        out = bytearray()
        options = {"types": ("u", 1), "multiple": ("b", False), "restore_token": ("s", "ä"), "size": ("(ii)", (-3, 4))}
        for part, value in zip(bus.split(kind), (options, (7, "/a/b", "text", 2), [["a", "bc"], []])):
            bus.pack(part, value, out)
        at, back = 0, []
        for part in bus.split(kind):
            value, at = bus.unpack(part, bytes(out), at)
            back.append(value)
        self.assertEqual(back, [{"types": 1, "multiple": False, "restore_token": "ä", "size": (-3, 4)}, (7, "/a/b", "text", 2),
                                [["a", "bc"], []]])
        self.assertEqual(at, len(out))

    def test_no_bus(self):
        with mock.patch.dict(os.environ, DBUS_SESSION_BUS_ADDRESS="tcp:host=x"), self.assertRaises(DeviceError):
            bus.Bus()


class Player(unittest.TestCase):
    def player(self, computer=None):
        self.sources = []

        def make():
            self.sources.append(Source())
            return self.sources[-1]
        player = live.Player(make, make, computer or Calm())
        self.addCleanup(player.close)
        return player

    def test_plays_changes_and_stops(self):
        player, lamp = self.player(), Lamp()
        player.play("a", lamp, live.Look("rainbow", speed=10))
        wait(lambda: len(lamp.seen) > 5)
        player.play("a", lamp, live.Look("steady", (10, 20, 30)))
        wait(lambda: lamp.seen[-1] == (10, 20, 30))
        player.play("a", lamp, live.Look("steady", (10, 20, 30), strength=50))
        wait(lambda: lamp.seen[-1] == (5, 10, 15))
        player.drop("a")
        count = len(lamp.seen)
        time.sleep(.1)
        self.assertEqual(len(lamp.seen), count)
        wait(lambda: player._thread is None)              # nothing runs while nothing plays
        player.play("a", lamp, live.Look("steady", (1, 2, 3)))
        wait(lambda: lamp.seen[-1] == (1, 2, 3))

    def test_a_colour_is_repeated(self):
        player, lamp = self.player(), Lamp()
        player.REPEAT = 0.1
        player.play("a", lamp, live.Look("steady", (4, 5, 6)))
        wait(lambda: lamp.seen == [(4, 5, 6)] * 3)

    def test_senses_only_run_while_needed(self):
        player, lamp, other = self.player(), Lamp(), Lamp()
        other.bars = True
        player.play("a", lamp, live.Look("screen"))
        wait(lambda: lamp.seen and lamp.seen[-1][0] > 200 and lamp.seen[-1][1] < 20)
        player.play("a", lamp, live.Look("pulse"))
        player.play("b", other, live.Look("bars"))
        wait(lambda: len(self.sources) == 2 and not self.sources[0].on and len(other.bars_seen) > 2)
        self.assertEqual(len(other.bars_seen[-1]), 16)
        self.sources[1].problem = "No sound."
        self.assertEqual((player.problem("a"), player.waiting("a")), ("No sound.", False))
        player.again()
        wait(lambda: len(self.sources) == 3)
        player.drop("a")
        player.drop("b")
        wait(lambda: not self.sources[2].on)

    def test_dark_while_nobody_is_here(self):
        calm = Calm()
        player, lamp = self.player(calm), Lamp()
        player.away_after = 1
        player.play("a", lamp, live.Look("steady", (9, 9, 9)))
        wait(lambda: lamp.seen and set(lamp.seen) == {(9, 9, 9)})
        calm.away = 61
        wait(lambda: lamp.seen[-1] == (0, 0, 0))
        calm.away = 0
        wait(lambda: lamp.seen[-1] == (9, 9, 9))

    def test_a_light_that_fails_does_not_stop_the_others(self):
        player, good, gone, bug = self.player(), Lamp(), Lamp(DeviceError("unplugged")), Lamp(KeyError("x"))
        for key, lamp in (("gone", gone), ("bug", bug), ("good", good)):
            player.play(key, lamp, live.Look("rainbow", speed=10))
        wait(lambda: {"gone", "bug"} <= player.failed.keys())
        self.assertEqual(player.problem("gone"), "unplugged")
        self.assertIn("Unexpected", player.problem("bug"))
        count = len(good.seen)
        wait(lambda: len(good.seen) > count + 3)

    def test_numbers_of_the_computer(self):
        player, seen = self.player(), {}
        for effect in ("heat", "load", "charge", "clock"):
            seen[effect] = Lamp()
            player.play(effect, seen[effect], live.Look(effect))
        wait(lambda: all(lamp.seen for lamp in seen.values()))
        self.assertGreater(seen["heat"].seen[0][0], 200)
        self.assertGreater(seen["load"].seen[0][0], 200)


class Lamps(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        for target, value in (("perikit.lamps.LEDS", self.folder), ("perikit.storage.DATA", self.folder / "data")):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lamps.forget)

    def led(self, **files):
        path = self.folder / "asus_kbd_backlight"
        path.mkdir()
        for name, text in {"brightness": "1", "max_brightness": "3", **files}.items():
            (path / name).write_text(text)
        return path

    def test_colours_that_are_not_stored(self):
        path = self.led(kbd_rgb_mode="", kbd_rgb_state="")
        lamp = lamps.Led(path)
        lamp.show((1, 2, 3))
        self.assertEqual((path / "kbd_rgb_mode").read_text(), "0 0 1 2 3 0")         # 0: only for now
        lamp.saved.update(mode=1, colour=[9, 8, 7], speed=2)
        lamp.apply()
        self.assertEqual((path / "kbd_rgb_mode").read_text(), "1 1 9 8 7 2")         # 1: to stay
        lamp.show((0, 0, 0))
        lamp.restore()
        self.assertEqual((path / "kbd_rgb_mode").read_text(), "0 1 9 8 7 2")
        lamp.saved["sleep"] = True
        lamp.set_states()
        self.assertEqual((path / "kbd_rgb_state").read_text(), "1 1 1 1 0")

    def test_kernel_colours(self):
        path = self.led(multi_intensity="", multi_index="green red blue")
        lamps.Led(path).show((1, 2, 3))
        self.assertEqual((path / "multi_intensity").read_text(), "2 1 3")

    def test_light_without_colours(self):
        path = self.led()
        lamp = lamps.Led(path)
        self.assertFalse(lamp.colour)
        for rgb, level in (((255, 0, 0), "3"), ((0, 90, 0), "1"), ((0, 0, 0), "0")):
            lamp.show(rgb)
            self.assertEqual((path / "brightness").read_text(), level)
        lamp.restore()
        self.assertEqual((path / "brightness").read_text(), "1")

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root may write everything")
    def test_without_permission(self):
        path = self.led(kbd_rgb_mode="")
        (path / "kbd_rgb_mode").chmod(0o444)
        with self.assertRaises(AccessError):
            lamps.Led(path).show((1, 2, 3))

    def test_asus_on_windows(self):
        class Fake:
            COLOUR, COLOUR_NEW, COLOUR_WORKS = lamps.Acpi.COLOUR, lamps.Acpi.COLOUR_NEW, True

            def __init__(self): self.sent = []
            def read(self, device): return 0
            def write(self, device, data):
                self.sent.append((device, data))
                return self.COLOUR_WORKS or device != lamps.Acpi.COLOUR
            def close(self): pass
        fake = Fake()
        lamp = lamps.Tuf(fake)
        lamp.show((1, 2, 3))
        lamp.saved.update(mode=2)
        lamp.apply()
        lamp.set_level(2)
        self.assertEqual(fake.sent, [(0x100056, bytes([0xB3, 0, 1, 2, 3, 0])), (0x100056, bytes([0xB4, 2, 255, 255, 255, 1])),
                                     (0x50021, bytes([0x82, 0, 0, 0]))])
        fake.COLOUR_WORKS, fake.sent = False, []
        lamp.show((1, 2, 3))
        self.assertEqual([d for d, _ in fake.sent], [0x100056, 0x10005A, 0x10005A])
        lamp.set_states()
        self.assertEqual(fake.sent[-1], (0x100057, bytes([0xBD, 1, 0x0F, 0])))
        self.assertEqual(lamps.Acpi.request(0x53564544, 0x50021, b"\x82\0\0\0"), b"DEVS\x08\0\0\0\x21\0\x05\0\x82\0\0\0")

    def test_asus_rog(self):
        class Fake:
            def __init__(self): self.sent = []
            def send_numbered(self, report): self.sent.append(report)
            def close(self): pass
        fake = Fake()
        lamp = lamps.Aura(device=fake)
        lamp.show((1, 2, 3))
        lamp.show((4, 5, 6))
        self.assertEqual([r[:12].hex() for r in fake.sent], ["5dbc01" + "00" * 9, "5dbc01010000000000010203", "5dbc01010000000000040506"])
        lamp.saved.update(mode=1, colour=[1, 2, 3], second=[4, 5, 6], speed=2)
        lamp.apply()
        self.assertEqual(fake.sent[3][:13].hex(), "5db3000101" + "0203f50001040506")
        self.assertEqual([r[1] for r in fake.sent[4:]], [0xB5, 0xB4])


class Keyboards(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        patch = mock.patch("perikit.storage.DATA", self.folder)
        patch.start()
        self.addCleanup(patch.stop)
        self.fake, self.said = FakeBoard(), []
        self.own = bytes(self.fake.led)
        self.lamp = mock.Mock(colour=True, top=3, **{"level.return_value": 0})
        self.preferences = Preferences(self.folder / "p.json")
        self.connect()
        self.addCleanup(self.leave)

    def connect(self):
        self.session = Session(opener=self.fake.open, finder=lambda: {"control": "x"}, preferences=self.preferences, backups=False)
        self.lights = LiveLights(self.session, live.Player(Source, Source, Calm()), lambda: self.lamp)
        self.lights.message.connect(lambda text, _kind: self.said.append(text))
        self.session.start()
        self.lights.start()
        self.open = True
        wait(lambda: self.session.state)

    def leave(self):
        if self.open:
            self.open = False
            self.lights.close()
            self.session.close()

    def frames(self, kind=p.SHOW_COLOUR):
        return sum(r[0] == kind for r in self.fake.sent)

    def test_live_and_back(self):
        key = self.lights.board_key
        self.lights.set(key, effect="rainbow", speed=10)
        wait(lambda: self.frames() > 3)
        self.assertEqual(self.fake.led[0], p.FROM_SCREEN)
        self.assertEqual(self.session.state.lighting, p.parse_lighting(b"\x87" + self.own))      # what the window shows
        self.lights.set(key, effect="bars")
        wait(lambda: self.frames(p.SHOW_BARS) > 3)
        self.assertEqual(self.fake.led[0], p.MUSIC_BARS)
        self.lights.set(key, effect="")
        wait(lambda: self.fake.led == self.own)
        count = len(self.fake.sent)
        time.sleep(.15)
        self.assertLess(len(self.fake.sent) - count, 3)

    def test_modes_are_stored_once(self):
        """Each change of the mode is kept in the keyboard's memory, which wears; colours are not."""
        key = self.lights.board_key
        for value in range(1, 11):
            self.lights.set(key, effect="rainbow", speed=value, strength=value * 10)
        wait(lambda: self.frames() > 5)
        self.assertLessEqual(sum(r[0] == p.SET_LED for r in self.fake.sent), 10)
        before = sum(r[0] == p.SET_LED for r in self.fake.sent)
        for value in range(1, 11):
            self.lights.set(key, speed=value)
        wait(lambda: not self.session.busy)
        self.assertEqual(sum(r[0] == p.SET_LED for r in self.fake.sent), before)

    def test_own_light_at_the_end_and_live_at_the_next_start(self):
        self.lights.set(self.lights.board_key, effect="fire")
        wait(lambda: self.frames() > 2)
        self.leave()
        self.assertEqual(self.fake.led, self.own)
        self.connect()
        wait(lambda: self.fake.led[0] == p.FROM_SCREEN)

    def test_after_a_crash(self):
        self.lights.set(self.lights.board_key, effect="fire")
        wait(lambda: self.frames() > 2)
        stuck = bytes(self.fake.led)
        self.leave()
        self.fake.led = stuck                              # as if the app had not come to its end
        self.connect()
        self.assertEqual(self.session.state.lighting.mode, 1)
        self.lights.set(self.lights.board_key, effect="")
        wait(lambda: self.fake.led == self.own)

    def test_off_before_it_began(self):
        for effect in ("fire", "bars"):
            self.lights.set(self.lights.board_key, effect=effect)
            self.lights.set(self.lights.board_key, effect="")
            wait(lambda: not self.session.busy)
            wait(lambda: self.fake.led == self.own and not self.session._board.live)

    def test_a_keyboard_that_cannot(self):
        self.fake.ignore = {p.SET_LED}
        self.lights.set(self.lights.board_key, effect="fire")
        wait(lambda: self.said)
        self.assertEqual(self.lights.look(self.lights.board_key).effect, "")

    def test_laptop(self):
        self.lights.set(LAPTOP, effect="steady", colour=(7, 8, 9))
        wait(lambda: self.lamp.show.call_args == mock.call((7, 8, 9)))
        wait(lambda: self.lamp.set_level.call_args == mock.call(2))        # it was off
        self.lights.together(True, LAPTOP)
        wait(lambda: self.frames())
        self.assertEqual(self.lights.look(self.lights.board_key).colour, (7, 8, 9))
        self.lights.set(self.lights.board_key, effect="")
        wait(lambda: self.lamp.restore.called and self.fake.led == self.own)

    def test_permission(self):
        with mock.patch("perikit.lamps.writable", lambda: False):
            self.lights.set(LAPTOP, effect="steady")
            wait(lambda: self.lights.denied)
        panel = LivePanel(self.lights, lambda: LAPTOP)
        self.assertFalse(panel.allow.isHidden())
        self.assertEqual(self.lights.look(LAPTOP).effect, "steady")        # it starts once it is allowed
        with mock.patch("perikit.system.allow_lights", lambda: None):
            panel.allow.click()
            wait(lambda: self.lamp.show.called)

    def test_panel(self):
        with mock.patch("perikit.senses.can", lambda _what: True):
            panel = LivePanel(self.lights, lambda: self.lights.board_key, bars=True)
            self.assertEqual(set(panel.effects), set(live.BY_KEY))
            self.assertEqual(set(LivePanel(self.lights, lambda: LAPTOP, plain=True).effects), PLAIN)
        for effect in live.EFFECTS:
            panel.effects[effect.key].click()
            self.assertEqual(self.lights.look(self.lights.board_key).effect, effect.key)
            for name in ("colour", "second", "speed", "sense"):
                self.assertEqual(not getattr(panel, name).isHidden(), name in effect.uses, (effect.key, name))
        panel.off.click()
        wait(lambda: self.fake.led == self.own)


class Reports(unittest.TestCase):
    def test_bars(self):
        levels = list(range(7)) + [0] * 9
        self.assertEqual(p.show_bars(levels)[8:24], bytes(levels))
        self.assertEqual(p.show_bars(levels, True)[:9], bytes([0x0D, 0x10, 0x32, 0x54, 0x05, 0, 0, 0, 0]))
        self.assertEqual(p.show_colour((1, 2, 3))[:8], bytes([0x0E, 1, 2, 3, 0, 0, 0, 0xFF - 0x14]))
        for wrong in ([7] * 16, [1] * 15):
            with self.assertRaises(ValueError):
                p.show_bars(wrong)


if __name__ == "__main__":
    unittest.main()
