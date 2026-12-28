import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from fake_board import FakeBoard
from perikit import actions, changes, layout, macros, models, packets as p
from perikit.defaults import KEY_ENTRIES
from perikit.transport import DeviceError, Hidraw

A, S, D = 9, 15, 21


class Base(unittest.TestCase):
    def setUp(self):
        self.fake = FakeBoard()
        self.board = self.fake.open()

    def apply(self, change, state):
        change = change.trimmed(state)
        change.send(self.board, state)
        change.update(state)


class Reading(Base):
    def test_load(self):
        state = self.board.load()
        self.assertEqual((state.firmware, state.rate, state.profile), ("3.06", 4000, 0))
        self.assertEqual(state.layers[0], list(KEY_ENTRIES))
        self.assertEqual(state.lighting.rgb, (117, 5, 140))
        self.assertEqual(state.switches[p.ACTUATION][A], 200)

    def test_loading_sends_no_write(self):
        self.board.load()
        for slot in range(p.MACRO_SLOTS):
            self.board.macro(slot)
        self.assertTrue(all(report[0] & 0x80 for report in self.fake.sent))

    def test_other_models_are_refused(self):
        with self.assertRaisesRegex(DeviceError, "not in the model list"):
            FakeBoard(board_id=1234).open()


@unittest.skipUnless(sys.platform == "linux", "Linux only")
class Sharing(unittest.TestCase):
    def test_only_one_program_at_a_time(self):
        with tempfile.NamedTemporaryFile() as node:
            first = Hidraw(node.name)
            with self.assertRaisesRegex(DeviceError, "in use"):
                Hidraw(node.name)
            first.close()
            Hidraw(node.name).close()


class Writing(Base):
    def test_ignored_writes_are_reported(self):
        cases = {
            p.SET_KEYS: lambda: self.board.set_keys(0, {3: actions.key(5)}),
            p.SET_FN: lambda: self.board.set_fn_keys(0, 0, {3: actions.key(5)}),
            p.SET_SWITCH: lambda: self.board.set_switches({p.ACTUATION: {A: 90}}),
            p.SET_LED: lambda: self.board.set_lighting(p.Lighting(5)),
            p.SET_PROFILE: lambda: self.board.set_profile(2),
            p.SET_RATE: lambda: self.board.set_rate(1000),
            p.SET_OPTIONS: lambda: self.board.set_options(p.Options(tap_guard=True)),
            p.SET_PICTURE: lambda: self.board.set_picture(2, {9: (1, 2, 3)}),
            p.SET_MACRO: lambda: self.board.set_macro(1, macros.encode(macros.Macro(1, macros.type_text("x")))),
        }
        for opcode, call in cases.items():
            with self.subTest(opcode=hex(opcode)):
                self.fake.ignore = {opcode}
                with self.assertRaisesRegex(DeviceError, "did not keep"):
                    call()
                self.fake.ignore = set()
                call()

    def test_profiles_are_separate(self):
        self.board.set_profile(2)
        self.board.set_keys(2, {3: actions.key(5)})
        self.board.set_switches({p.ACTUATION: {A: 90}})
        self.board.set_profile(0)
        state = self.board.load()
        self.assertEqual((state.layers[0][3], state.switches[p.ACTUATION][A]), (KEY_ENTRIES[3], 200))

    def test_macros_do_not_touch_neighbours(self):
        first = self.board.macro(0)
        blobs = {s: macros.encode(macros.Macro(s, macros.type_text("abc" * s))) for s in range(1, 8)}
        for slot, blob in blobs.items():
            self.board.set_macro(slot, blob)
        for slot, blob in blobs.items():
            self.assertEqual(macros.decode(self.board.macro(slot)), macros.decode(blob))
        self.assertEqual(self.board.macro(0), first)

    def test_factory_restore(self):
        state = self.board.load()
        self.apply(changes.make_snap(state, A, D), state)
        self.apply(changes.make_mod_tap(state, 3, actions.key(224), actions.key(41), 200), state)
        self.board.write_state(self.board.factory_state(state), state)
        fresh = FakeBoard()
        self.assertEqual((self.fake.keys, self.fake.columns, self.fake.fn), (fresh.keys, fresh.columns, fresh.fn))


class Behaviours(Base):
    def test_undo_restores_everything(self):
        state = self.board.load()
        before = (dict(self.fake.keys), {k: dict(v) for k, v in self.fake.columns.items()})
        before = repr(before)
        key = actions.key
        edits = [
            lambda: changes.make_mod_tap(state, A, key(224), key(4), 200),
            lambda: changes.make_toggle(state, A, key(4), True),
            lambda: changes.make_dks(state, A, [(key(4), (0, 3)), (key(5), (1, 1))] + [(bytes(4), None)] * 2, 60),
            lambda: changes.make_snap(state, A, D),
            lambda: changes.set_travel(state, [A, S, D], actuation=120, release=100, rapid=True,
                                       rt_press=10, rt_release=15, dead_zone=0),
        ]
        for edit in edits:
            change = edit().trimmed(state)
            undo = change.inverse(state)
            self.apply(change, state)
            loaded = self.board.load()
            self.assertEqual((loaded.layers, loaded.switches), (state.layers, state.switches))
            self.apply(undo, state)
            self.assertEqual(repr((dict(self.fake.keys), self.fake.columns)), before)

    def test_new_snap_pair_frees_the_old_partner(self):
        state = self.board.load()
        self.apply(changes.make_snap(state, A, D), state)
        self.apply(changes.make_snap(state, A, S), state)
        self.assertEqual([changes.partner(state, s) for s in (A, S, D)], [S, A, None])
        self.assertEqual(changes.kind(state, D), p.NORMAL)

    def test_rapid_trigger_survives_a_behaviour_change(self):
        state = self.board.load()
        self.apply(changes.set_travel(state, [A], actuation=120, release=None, rapid=True,
                                      rt_press=10, rt_release=10, dead_zone=0), state)
        self.apply(changes.make_toggle(state, A, actions.key(4), False), state)
        self.assertEqual(state.switches[p.MODE][A], p.RAPID_TRIGGER | p.TOGGLE)

    def test_snap_refuses_the_same_key_and_busy_keys(self):
        state = self.board.load()
        with self.assertRaises(ValueError):
            changes.make_snap(state, A, A)
        self.apply(changes.make_toggle(state, D, actions.key(7), False), state)
        with self.assertRaises(ValueError):
            changes.make_snap(state, A, D)

    def test_options_round_trip(self):
        options = replace(self.board.options(), mac=True, rt_stability=3)
        self.board.set_options(options)
        self.assertEqual(self.board.options(), options)


class OtherModels(unittest.TestCase):
    def test_travel_is_shown_in_hundredths_on_every_firmware(self):
        for firmware, per_mm in ((0x206, 10), (0x306, 100), (0x501, 200)):
            fake = FakeBoard(2268, firmware)
            fake.columns[0][p.ACTUATION] = [2 * per_mm] * 128
            board = fake.open()
            self.assertEqual(board.load().switches[p.ACTUATION][9], 200)
            board.set_switches({p.ACTUATION: {9: 150}, p.MODE: {9: 128}})
            self.assertEqual(fake.columns[0][p.ACTUATION][9], per_mm * 3 // 2)
            self.assertEqual(fake.columns[0][p.MODE][9], 128)
            self.assertEqual(board.load().switches[p.ACTUATION][9], 150)

    def test_swapped_light_codes(self):
        fake = FakeBoard(2247)
        board = fake.open()
        self.assertTrue(board.model.swapped_light)
        for rainbow, code in ((True, 7), (False, 8)):
            light = p.Lighting(mode=4, rainbow=rainbow, rgb=(1, 2, 3))
            board.set_lighting(light)
            self.assertEqual(fake.led[3] & 15, code)
            self.assertEqual(board.lighting().rainbow, rainbow)

    def test_boards_that_replay_old_answers_are_refused(self):
        fake = FakeBoard(2268)
        fake.ignore = {p.GET_PROFILE}
        with self.assertRaisesRegex(DeviceError, "different protocol"):
            fake.open()

    def test_plain_boards_and_their_macros(self):
        fake = FakeBoard(2296, magnetic=False)
        board = fake.open()
        state = board.load()
        self.assertEqual((state.switches, state.dks), ({}, {}))
        board.set_macro(3, bytes([1, 0, 4, 0x9E, 4, 0x1E]))
        self.assertEqual(board.macro(3)[:6], bytes([1, 0, 4, 0x9E, 4, 0x1E]))

    def test_every_listed_model_loads(self):
        table = json.loads((Path(models.__file__).parent / "models.json").read_text(encoding="utf-8"))["boards"]
        self.assertGreater(len(table), 1000)
        for board in table:
            model = models.lookup(int(board))
            self.assertTrue(model.name and 1 <= model.profiles <= 4)

    def test_drawing_from_the_key_table_matches_the_measured_one(self):
        real = {k.slot: k for k in layout.places(2255, KEY_ENTRIES)}
        for drawn, near in ((layout._derived(KEY_ENTRIES), 24), (layout.places(999999, KEY_ENTRIES), 3)):
            drawn = {k.slot: k for k in drawn}
            self.assertEqual(set(real), set(drawn))
            self.assertLess(max(abs(real[s].x - drawn[s].x) for s in real), near)


if __name__ == "__main__":
    unittest.main()
