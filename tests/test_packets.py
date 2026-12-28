import unittest

import fake_board  # noqa: F401  (sets the import path)
from perikit import packets as p


class Framing(unittest.TestCase):
    def test_checksum_position(self):
        normal, led = p.packet(p.GET_ID), p.get_lighting()
        self.assertEqual((len(normal), normal[7]), (64, 0xFF - 0x8F))
        self.assertEqual((led[7], led[8]), (0, 0xFF - 0x87))

    def test_out_of_range_values_are_refused(self):
        for call in (lambda: p.get_keys(4, 0), lambda: p.set_key(0, 128, bytes(4)),
                     lambda: p.set_key(0, 0, bytes(3)), lambda: p.set_switch(0, 126, 1),
                     lambda: p.set_switch(p.MODE, 0, 256), lambda: p.set_switch(8, 0, 1),
                     lambda: p.set_macro(8, b"\1"), lambda: p.set_macro(0, b"\1" * 225),
                     lambda: p.set_rate(3000), lambda: p.set_options(p.Options(rt_stability=6)),
                     lambda: p.set_lighting(p.Lighting(rgb=(0, 0, 256)))):
            with self.assertRaises(ValueError):
                call()


class Lighting(unittest.TestCase):
    def test_round_trip(self):
        for light in (p.Lighting(4, 0, 3, 2, False, (1, 2, 3)), p.Lighting(2, 4, 0, 0, True, (9, 8, 7))):
            self.assertEqual(p.parse_lighting(p.set_lighting(light)), light)

    def test_speed_is_reversed_on_the_wire(self):
        self.assertEqual(p.set_lighting(p.Lighting(speed=4))[2], 0)

    def test_picture_pages(self):
        pages = p.set_picture(0, {0: (1, 2, 3), 125: (4, 5, 6)})
        self.assertEqual([(r[3], r[4], r[5]) for r in pages], [(i, 56, 0) for i in range(6)] + [(6, 42, 1)])
        self.assertEqual(pages[0][8:11], bytes([1, 2, 3]))
        self.assertEqual(pages[6][8 + 39:8 + 42], bytes([4, 5, 6]))


class Macros(unittest.TestCase):
    def test_only_used_pages_are_sent_and_last_commits(self):
        reports = p.set_macro(2, b"\1" * 100)
        self.assertEqual([(r[1], r[2], r[4]) for r in reports], [(2, 0, 0), (2, 1, 1)])

    def test_reads_go_through_slot_zero(self):
        self.assertEqual(p.get_macro(3, 1)[1:3], bytes([0, 13]))


class Dks(unittest.TestCase):
    def test_every_action_round_trips(self):
        for start in range(4):
            for end in range(start, 4):
                self.assertEqual(p.decode_dks(p.encode_dks((start, end))), (start, end))
        self.assertIsNone(p.decode_dks(p.encode_dks(None)))


class Travel(unittest.TestCase):
    def test_reports(self):
        self.assertEqual(p.parse_travel(bytes([5, 0x1B, 0x2C, 1, 14])), (14, 300))
        for bad in (b"", bytes([5, 0x1B, 0]), bytes([1, 0x1B, 0, 0, 0]), bytes([5, 0x1B, 0, 0, 200])):
            self.assertIsNone(p.parse_travel(bad))


if __name__ == "__main__":
    unittest.main()
