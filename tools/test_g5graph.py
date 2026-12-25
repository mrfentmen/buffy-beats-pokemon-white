import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5graph as g
import g5rom


def grid_record(zone_id=1, exit_id=0, exit_dir=1, exit_type=0,
                area=(24, 0, 40, 1, 1, 0)):
    return struct.pack("<HHBBH", zone_id, exit_id, exit_dir, exit_type, 0) + \
        struct.pack("<hhhHHH", *area)


def rail_record(zone_id=1, exit_id=0, exit_dir=1, exit_type=0,
                area=(4, 10, -3, 1, 4, 0)):
    return struct.pack("<HHBBH", zone_id, exit_id, exit_dir, exit_type, 1) + \
        struct.pack("<HHhHHH", *area)


def event_member(*connects, bg=0, npc=0, position=0):
    raw = struct.pack("<I4B", 0, bg, npc, len(connects), position)
    raw += bytes(bg * g.BG_EVENT_SIZE + npc * g.NPC_SIZE)
    raw += b"".join(connects)
    raw += bytes(position * 0x16)
    return raw


def headers_for(*event_data_ids):
    headers = bytearray(len(event_data_ids) * g.ZONE_HEADER_SIZE)
    for zone, event_data_id in enumerate(event_data_ids):
        struct.pack_into("<H", headers, zone * g.ZONE_HEADER_SIZE + g.EVENT_DATA_ID_OFFSET,
                         event_data_id)
    return bytes(headers)


def fx_tile(x, z, height=0):
    """Center of a tile in the FX32 representation used by ConnectData."""
    return ((x * 16 + 8) << 12, height << 12, (z * 16 + 8) << 12)


class ConnectParsingTests(unittest.TestCase):
    def test_event_data_id_selects_member_instead_of_zone_id(self):
        headers = headers_for(1, 0)
        members = [
            event_member(grid_record(zone_id=90, exit_id=3), bg=1, npc=1),
            event_member(grid_record(zone_id=91, exit_id=4)),
        ]
        self.assertEqual(g.zone_event_member(headers, members, 0), (1, members[1]))
        self.assertEqual(g.zone_event_member(headers, members, 1), (0, members[0]))
        self.assertEqual(g.zone_connects(headers, members, 0)[0]["zone_id"], 91)
        self.assertEqual(g.zone_connects(headers, members, 1)[0]["zone_id"], 90)
        with self.assertRaises(ValueError):
            g.zone_event_member(headers, members, 2)
        with self.assertRaises(ValueError):
            g.zone_event_member(headers_for(2), members, 0)

    def test_grid_and_rail_records_keep_signed_union_fields(self):
        grid = g.decode_connect(grid_record(
            zone_id=12, exit_id=3, exit_dir=4, exit_type=1,
            area=(-8, -16, 24, 2, 3, 7)))
        self.assertEqual(grid["area"], {
            "kind": "grid", "x": -8, "y": -16, "z": 24,
            "size_x": 2, "size_z": 3, "spare": 7,
        })
        self.assertEqual(grid["class"], "door")
        rail = g.decode_connect(rail_record(
            zone_id=12, exit_id=3, exit_dir=2, exit_type=4,
            area=(4, 10, -3, 2, 5, 2)))
        self.assertEqual(rail["area"], {
            "kind": "rail", "rail_index": 4, "line_grid": 10,
            "width_grid": -3, "line_size": 2, "width_size": 5, "flip_mode": 2,
        })
        self.assertEqual(rail["class"], "rail")
        for raw in (grid_record()[:-1], grid_record() + b"\0"):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                g.decode_connect(raw)
        invalid = bytearray(grid_record())
        struct.pack_into("<H", invalid, 6, 2)
        with self.assertRaises(ValueError):
            g.decode_connect(invalid)
        with self.assertRaises(ValueError):
            g.zone_connects(headers_for(0), [event_member(grid_record())[:-1]], 0)

    def test_walk_door_special_disabled_fallback_and_rail_classes(self):
        cases = [
            (grid_record(exit_type=0), "walk"),
            (grid_record(exit_type=5), "walk"),
            (grid_record(exit_type=6), "walk"),
            (grid_record(exit_type=1), "door"),
            (grid_record(exit_type=2), "front"),
            (grid_record(exit_type=3), "front"),
            (grid_record(exit_type=4), "front"),
            (grid_record(exit_id=g.SPECIAL_EXIT_ID), "special"),
            (grid_record(zone_id=g.DISABLED_ID), "disabled"),
            (grid_record(exit_id=g.DISABLED_ID), "disabled"),
            (grid_record(exit_type=99), "fallback"),
            (rail_record(exit_type=0), "rail"),
        ]
        for raw, expected in cases:
            with self.subTest(expected=expected, raw=raw.hex()):
                self.assertEqual(g.classify_connect(raw), expected)

    def test_intra_zone_connects_are_retained_and_resolve(self):
        headers = headers_for(0)
        members = [event_member(
            grid_record(zone_id=0, exit_id=1, area=(24, 0, 24, 1, 1, 0)),
            grid_record(zone_id=0, exit_id=0, area=(40, 0, 40, 1, 1, 0)),
        )]
        connects = g.zone_connects(headers, members, 0)
        self.assertEqual(len(connects), 2)
        self.assertEqual([c["zone_id"] for c in connects], [0, 0])
        result = g.resolve_arrival(headers, members, 0, 0, (0, 0, 0))
        self.assertEqual(result["kind"], "grid")
        self.assertEqual(result["target_zone"], 0)
        self.assertEqual(result["arrival"]["tile"], (2, 2))


class OffsetAndArrivalTests(unittest.TestCase):
    def test_grid_offset_uses_c_truncating_division(self):
        connect = g.decode_connect(grid_record(
            exit_dir=1, area=(100, 0, 0, 4, 1, 0)))
        # (92 - 100) / 16 is zero in C, not -1 as Python // would give.
        self.assertEqual(g.connect_exit_offset(connect, (92 << 12, 0, 0)), 0x40)
        self.assertEqual(g.connect_exit_offset(connect, (124 << 12, 0, 0)), 0x41)

    def test_one_by_one_arrival_and_negative_fx_conversion(self):
        connect = g.decode_connect(grid_record(
            exit_dir=4, area=(24, 0, 40, 1, 1, 0)))
        info = g.connect_exit_offset(connect, (0, 0, 0))
        self.assertEqual(info, 0x310)
        arrival = g.arrival_tile(connect, info)
        self.assertEqual(arrival["kind"], "grid")
        self.assertEqual(arrival["tile"], (1, 2))
        negative = g.decode_connect(grid_record(area=(-8, 0, -8, 1, 1, 0)))
        # FLDMMDL_InitPosition uses (fx >> 4) / 4096, truncating to zero.
        self.assertEqual(g.arrival_tile(negative, 0)["tile"], (0, 0))

    def test_opposite_direction_mirror_and_rail_flip(self):
        for info, player_dir in ((0x030, 3), (0x130, 2),
                                 (0x330, 0), (0x230, 1)):
            with self.subTest(info=hex(info), player_dir=player_dir):
                self.assertEqual(g.calc_exit_offset(info, player_dir, 0, 0, 3), 2)
        self.assertEqual(g.calc_exit_offset(0x230, 3, 0, 0, 3), 0)
        self.assertEqual(g.calc_exit_offset(0x230, 3, 1, 0, 3), 2)
        self.assertEqual(g.calc_exit_offset(0x230, 3, 1, 1, 3), 0)
        self.assertEqual(g.calc_exit_offset(0x230, 3, 1, 2, 3), 2)
        self.assertEqual(g.calc_exit_offset(0x230, 3, 1, 3, 3), 0)

    def test_size_recenter_and_clamp(self):
        vectors = [
            ((0x110, 1, 0, 0, 3), 1),  # one -> three, even recenter
            ((0x110, 1, 0, 0, 4), 1),  # odd difference, even arrival
            ((0x130, 1, 0, 0, 2), 0),  # lower clamp
            ((0x232, 3, 0, 0, 1), 0),  # upper clamp after recenter
            ((0x23F, 3, 0, 0, 2), 1),  # explicit upper clamp
            ((0x01F, 3, 0, 0, 1), 0),  # mirror can make a negative offset
        ]
        for args, expected in vectors:
            with self.subTest(args=args):
                self.assertEqual(g.calc_exit_offset(*args), expected)
        destination = g.decode_connect(grid_record(
            exit_dir=1, area=(24, 0, 40, 3, 1, 0)))
        self.assertEqual(g.arrival_tile(destination, 0x010)["tile"], (2, 2))

    def test_rail_offset_and_arrival_stay_rail(self):
        connect = g.decode_connect(rail_record(
            exit_dir=2, area=(4, 10, -3, 1, 4, 0)))
        position = {"rail_index": 4, "line_grid": 10, "width_grid": -1}
        self.assertEqual(g.connect_exit_offset(connect, position), 0x142)
        arrival = g.arrival_tile(connect, 0x142)
        self.assertEqual(arrival, {
            "kind": "rail", "tile": None, "rail_index": 4,
            "line_grid": 10, "width_grid": -1, "dir": 2,
        })
        flipped = g.decode_connect(rail_record(
            exit_dir=2, area=(4, 10, -3, 1, 4, 1)))
        self.assertEqual(g.connect_exit_offset(flipped, position), 0x141)
        line = g.decode_connect(rail_record(
            exit_dir=1, area=(4, 10, -3, 3, 1, 0)))
        line_position = {"rail_index": 4, "line_grid": 11, "width_grid": -3}
        self.assertEqual(g.connect_exit_offset(line, line_position), 0x31)
        self.assertEqual(g.arrival_tile(line, 0x31)["line_grid"], 11)
        single = g.decode_connect(rail_record(area=(4, 10, -3, 1, 1, 0)))
        self.assertEqual(g.connect_exit_offset(single, line_position), 0x10)
        self.assertEqual(g.arrival_tile(single, 0x10)["width_grid"], -3)

    def test_special_disabled_and_fallback_arrivals_are_explicit(self):
        special = g.decode_connect(grid_record(exit_id=g.SPECIAL_EXIT_ID))
        self.assertEqual(g.arrival_tile(special, 0)["kind"], "special")
        self.assertIsNone(g.arrival_tile(special, 0)["tile"])
        disabled = g.decode_connect(grid_record(zone_id=g.DISABLED_ID))
        self.assertEqual(g.arrival_tile(disabled, 0)["kind"], "disabled")
        fallback = g.arrival_tile(None, 0)
        self.assertEqual(fallback["kind"], "fallback")
        self.assertIsNone(fallback["tile"])

        headers = headers_for(0, 0)
        members = [
            event_member(grid_record(zone_id=1, exit_id=4)),
            event_member(grid_record(zone_id=0, exit_id=0)),
        ]
        result = g.resolve_arrival(headers, members, 0, 0, (0, 0, 0))
        self.assertEqual(result["kind"], "fallback")
        self.assertEqual(result["target_zone"], 1)
        self.assertIn("zone start", result["arrival"]["reason"])


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class RomGoldenTests(unittest.TestCase):
    """ROM bytes only; trigger facing and height windows remain unverified."""

    @classmethod
    def setUpClass(cls):
        cls.rom = g5rom._Rom()
        cls.headers = g5rom.narc(cls.rom.file(g5rom.FILE_HEADERS))[0]
        cls.members = g5rom.narc(cls.rom.file(cls.rom.path("a/1/2/5")))

    @classmethod
    def tearDownClass(cls):
        cls.rom.f.close()

    def assert_crossing(self, result, source_zone, source_connect, target_zone,
                        target_exit, exit_info, tile):
        """Check both connect ids and the complete offline crossing result."""
        self.assertEqual(result["source_zone"], source_zone)
        self.assertEqual(result["connect_index"], source_connect)
        self.assertEqual(result["target_zone"], target_zone)
        self.assertEqual(result["target_exit"], target_exit)
        self.assertEqual(result["exit_info"], exit_info)
        self.assertEqual(result["kind"], "grid")
        self.assertEqual(result["arrival"]["kind"], "grid")
        self.assertEqual(result["arrival"]["zone_id"], target_zone)
        self.assertEqual(result["arrival"]["connect_index"], target_exit)
        self.assertEqual(result["arrival"]["tile"], tile)

    def test_zone_320_to_397_golden(self):
        source = g.zone_connects(self.headers, self.members, 320)[0]
        self.assertEqual(source["index"], 0)
        self.assertEqual((source["zone_id"], source["exit_id"], source["class"]),
                         (397, 5, "door"))
        expected = ((4, 0x230, (768, 647)),
                    (5, 0x231, (768, 648)),
                    (6, 0x232, (768, 649)))
        for source_z, info, tile in expected:
            with self.subTest(source_z=source_z):
                result = g.resolve_arrival(self.headers, self.members, 320, 0,
                                           fx_tile(15, source_z))
                self.assert_crossing(result, 320, 0, 397, 5, info, tile)

    def test_zone_397_to_320_reverse_golden(self):
        for offset in range(3):
            forward_source = (15, 4 + offset)
            with self.subTest(forward_source=forward_source):
                forward = g.resolve_arrival(self.headers, self.members, 320, 0,
                                            fx_tile(*forward_source))
                reverse_source = forward["arrival"]["tile"]
                self.assertEqual(reverse_source, (768, 647 + offset))
                result = g.resolve_arrival(self.headers, self.members, 397, 5,
                                           fx_tile(*reverse_source))
                self.assert_crossing(result, 397, 5, 320, 0,
                                     0x330 + offset, forward_source)
                self.assertEqual(result["arrival"]["tile"], forward_source)

    def test_rom_one_by_one_recenter_golden(self):
        # 397's one-cell center door recenters onto 398's three-cell exit.
        forward_source = (796, 657)
        result = g.resolve_arrival(self.headers, self.members, 397, 0,
                                   fx_tile(*forward_source))
        self.assert_crossing(result, 397, 0, 398, 0, 0x110, (7, 19))
        reverse_source = result["arrival"]["tile"]
        self.assertEqual(reverse_source, (7, 19))
        reverse = g.resolve_arrival(self.headers, self.members, 398, 0,
                                    fx_tile(*reverse_source))
        self.assert_crossing(reverse, 398, 0, 397, 0, 0x31, forward_source)
        self.assertEqual(reverse["arrival"]["tile"], forward_source)

    def test_zone_319_320_round_trip_golden(self):
        # Reciprocal ROM records: 319[0] -> 320/1 and 320[1] -> 319[0].
        sources319 = g.zone_connects(self.headers, self.members, 319)
        sources320 = g.zone_connects(self.headers, self.members, 320)
        self.assertEqual((sources319[0]["index"], sources319[0]["exit_id"]), (0, 1))
        self.assertEqual((sources320[1]["index"], sources320[1]["exit_id"]), (1, 0))
        self.assertEqual(
            tuple(sources319[0]["area"][key] for key in ("x", "y", "z", "size_x", "size_z")),
            (12184, 0, 10360, 1, 3))
        self.assertEqual(
            tuple(sources320[1]["area"][key] for key in ("x", "y", "z", "size_x", "size_z")),
            (24, 0, 72, 1, 3))
        for offset in range(3):
            forward_source = (761, 647 + offset)
            with self.subTest(forward_source=forward_source):
                forward = g.resolve_arrival(self.headers, self.members, 319, 0,
                                            fx_tile(*forward_source))
                forward_tile = (1, 4 + offset)
                self.assert_crossing(forward, 319, 0, 320, 1,
                                     0x230 + offset, forward_tile)

                # Use the actual forward arrival as the reverse source.  The
                # left-facing front tile is (0,z), while door type 1 uses the
                # player tile (1,z) for this source connect's C offset.
                reverse_source = forward["arrival"]["tile"]
                self.assertEqual(reverse_source, forward_tile)
                self.assertEqual((reverse_source[0] - 1, reverse_source[1]),
                                 (0, 4 + offset))
                reverse = g.resolve_arrival(self.headers, self.members, 320, 1,
                                            fx_tile(*reverse_source))
                self.assert_crossing(reverse, 320, 1, 319, 0,
                                     0x330 + offset, forward_source)
                self.assertEqual(reverse["arrival"]["tile"], forward_source)

    def test_rom_connect_inventory_including_intra_zone(self):
        total = rail = disabled = intra = 0
        for zone in range(len(self.headers) // g.ZONE_HEADER_SIZE):
            connects = g.zone_connects(self.headers, self.members, zone)
            total += len(connects)
            rail += sum(c["pos_type"] == 1 for c in connects)
            disabled += sum(g.classify_connect(c) == "disabled" for c in connects)
            intra += sum(c["zone_id"] == zone for c in connects)
        self.assertEqual((total, rail, disabled, intra), (886, 77, 6, 31))


if __name__ == "__main__":
    unittest.main()
