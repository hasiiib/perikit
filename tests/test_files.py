import json
import tempfile
import unittest
from pathlib import Path

from fake_board import FakeBoard
from perikit import actions, changes, macros, packets as p
from perikit.storage import Preferences, export_state, first_seen, import_state


class MacroFormat(unittest.TestCase):
    def test_round_trip_with_long_and_zero_waits(self):
        steps = (macros.Step(4, True, 0), macros.Step(4, False, 127), macros.Step(0xF0, True, 128),
                 macros.Step(0xF0, False, 65535))
        macro = macros.Macro(3, steps)
        self.assertEqual(macros.decode(macros.encode(macro)), macro)

    def test_empty_and_erased_slots(self):
        for blob in (bytes(256), b"\xff" * 256, b""):
            self.assertEqual(macros.decode(blob), macros.Macro())

    def test_too_long(self):
        with self.assertRaisesRegex(ValueError, "too long"):
            macros.encode(macros.Macro(1, macros.type_text("a" * 60)))

    def test_typing(self):
        self.assertEqual([(s.code, s.pressed) for s in macros.type_text("A!")],
                         [(225, True), (4, True), (4, False), (225, False),
                          (225, True), (30, True), (30, False), (225, False)])
        with self.assertRaises(ValueError):
            macros.type_text("é")


class ProfileFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "profile.json"
        self.fake = FakeBoard()
        self.board = self.fake.open()

    def test_export_import(self):
        state = self.board.load()
        change = changes.make_mod_tap(state, 9, actions.key(224), actions.key(4), 200)
        change.send(self.board, state)
        self.board.set_lighting(p.Lighting(5, 1, 2, 0, True, (1, 2, 3)))
        self.board.set_picture(4, {9: (1, 2, 3)})
        saved = self.board.load()
        export_state(self.path, saved, {0: self.board.macro(0)})
        other = FakeBoard()
        board = other.open()
        current = board.load()
        target, blobs = import_state(self.path, current)
        board.write_state(target, current)
        self.assertEqual(board.load(), saved)
        self.assertEqual(blobs, {0: self.board.macro(0)})

    def test_files_of_another_model_are_refused(self):
        export_state(self.path, FakeBoard(2268).open().load(), {})
        with self.assertRaisesRegex(ValueError, "another keyboard"):
            import_state(self.path, self.board.load())

    def test_first_seen_settings_never_change(self):
        fake = FakeBoard(2268)
        board, folder = fake.open(), self.path.parent
        first = first_seen(board.load(), folder)
        board.set_keys(0, {9: actions.key(41)})
        board.set_options(p.Options(mac=True))
        again = first_seen(board.load(), folder)
        self.assertEqual((again.keys, again.switches), (first.keys, first.switches))
        self.assertEqual((sorted(first.fn), sorted(again.fn)), ([0], [0, 1]))
        (folder / "2268.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "damaged"):
            first_seen(board.load(), folder)

    def test_damaged_files_are_refused(self):
        state = self.board.load()
        export_state(self.path, state, {})
        good = json.loads(self.path.read_text())
        broken = [None, [], {}, {**good, "version": 2}, {**good, "layers": good["layers"][:3]},
                  {**good, "fn": "00"}, {**good, "switches": {"0": [1] * 128}},
                  {**good, "lighting": {**good["lighting"], "mode": 99}},
                  {**good, "macros": {"9": "01" * 256}}, {**good, "dks": {"3": "00"}}, {**good, "pictures": [{}]},
                  {**good, "pictures": [{"200": "010203"}] * 5}]
        for data in broken:
            self.path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                import_state(self.path, state)

    def test_preferences_survive_a_damaged_file(self):
        self.path.write_text("{oops")
        preferences = Preferences(self.path)
        self.assertEqual(preferences.get("macro_names", {}), {})
        preferences.set("macro_names", {"0": "Hello"})
        self.assertEqual(Preferences(self.path).get("macro_names", {}), {"0": "Hello"})


if __name__ == "__main__":
    unittest.main()
