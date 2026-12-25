import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5centers  # noqa: E402
import g5rom  # noqa: E402


def _event_member(npcs):
    end = 8 + len(npcs) * 0x24
    return struct.pack("<I4B", end - 4, 0, len(npcs), 0, 0) + b"".join(npcs)


def _npc(event_id=2100, x=3, z=3, y=0, move_code=0, limit_x=0, limit_z=0,
         event_flag=0, dir_header=1, pos_type=0):
    header = struct.pack(
        "<10HhhI", 7, 1, move_code, 0, event_flag, event_id, dir_header,
        0, 0, 0, limit_x, limit_z, pos_type,
    )
    if pos_type == 0:
        position = struct.pack("<HHi", x, z, y)
    else:
        position = struct.pack("<HHh", x, z, y)
    return header + position


def _permissions(w=8, h=8):
    return [{"w": w, "h": h, "blocked": bytearray(w * h), "terrain": [0] * (w * h)}]


class FakeGame:
    """Zone 7 deliberately uses eventDataId 3, not the zone number."""

    def __init__(self, npcs, permissions=None, matrix_w=1, matrix_h=1):
        self.zone = 7
        self.event_data_id = 3
        self.headers = bytearray(0x30 * (self.zone + 1))
        struct.pack_into("<H", self.headers, self.zone * 0x30 + 0x16, self.event_data_id)
        empty = _event_member([])
        self.zone_events = [empty for _ in range(self.zone + 1)]
        self.zone_events[self.event_data_id] = _event_member(npcs)
        self._permissions = _permissions() if permissions is None else permissions
        self.matrix_info = {
            "id": 0, "fmt": 0, "w": matrix_w, "h": matrix_h,
            "cells": tuple(0 for _ in range(matrix_w * matrix_h)), "zones": None,
        }

    def header(self, zone):
        if zone != self.zone:
            raise ValueError("unknown zone")
        base = zone * 0x30
        return {
            "matrix": struct.unpack_from("<H", self.headers, base + 4)[0],
            "entities": struct.unpack_from("<H", self.headers, base + 0x16)[0],
        }

    def zone_map(self, zone):
        return {
            "zone": zone, "header": self.header(zone), "matrix": self.matrix_info,
            "origin": (0, 0), "cell": (0, 0), "chunk": 0,
        }

    def permissions(self, chunk):
        if chunk != 0:
            raise ValueError("unknown chunk")
        return self._permissions


def _set_tile(game, x, z, blocked=None, terrain=None):
    section = game._permissions[0]
    index = z * section["w"] + x
    if blocked is not None:
        section["blocked"][index] = blocked
    if terrain is not None:
        section["terrain"][index] = terrain


class CenterGeometryTests(unittest.TestCase):
    def direct_game(self, **npc_args):
        game = FakeGame([_npc(x=3, z=3, **npc_args)])
        for tile in ((3, 2), (2, 3), (4, 3)):
            _set_tile(game, *tile, blocked=1)
        return game

    def derive(self, game, arrival=(3, 7), event_ids={2100}, static_move_codes=(0,), height=0):
        return g5centers.derive_profiles(
            game, 7, arrival, healing_event_ids=event_ids,
            static_move_codes=static_move_codes, arrival_height=height,
        )

    def test_direct_geometry_uses_header_event_id_and_free_npc_occupancy(self):
        # dir_header=3 is deliberately inconsistent with the geometric facing.
        result = self.derive(self.direct_game(dir_header=3))
        self.assertTrue(result["ok"], result["blockers"])
        self.assertEqual(result["caller_event_ids"], [2100])
        self.assertEqual(len(result["profiles"]), 1)
        profile = result["profiles"][0]
        self.assertEqual(profile["kind"], "direct")
        self.assertEqual(profile["nurse_tile"], (3, 3))
        self.assertEqual(profile["front_tile"], (3, 3))
        self.assertIsNone(profile["counter_tile"])
        self.assertEqual(profile["approach_tile"], (3, 4))
        self.assertEqual(profile["facing"], "up")
        self.assertEqual(profile["path"], [(3, 7), (3, 6), (3, 5), (3, 4)])
        self.assertEqual(profile["dir_header"], 3)
        self.assertFalse(profile["dir_header_used_as_facing"])
        self.assertEqual(profile["spawn_gate"],
                         {"event_flag": 0, "required": False, "eligible": True, "value": 0})

    def test_counter_geometry_requires_blocked_d4_and_one_tile_beyond(self):
        game = FakeGame([_npc(x=3, z=2)])
        _set_tile(game, 3, 3, blocked=1, terrain=0xD4)
        for tile in ((3, 1), (2, 2), (4, 2)):
            _set_tile(game, *tile, blocked=1)
        result = self.derive(game)
        self.assertTrue(result["ok"], result["blockers"])
        profile = result["profiles"][0]
        self.assertEqual(profile["kind"], "counter")
        self.assertEqual(profile["nurse_tile"], (3, 2))
        self.assertEqual(profile["front_tile"], (3, 3))
        self.assertEqual(profile["counter_tile"], (3, 3))
        self.assertEqual(profile["approach_tile"], (3, 4))
        self.assertEqual(profile["facing"], "up")
        self.assertEqual(profile["path"], [(3, 7), (3, 6), (3, 5), (3, 4)])

    def test_multiple_valid_approaches_return_blockers_not_a_guess(self):
        game = FakeGame([_npc(x=3, z=3)])
        _set_tile(game, 3, 3, blocked=1, terrain=1)
        _set_tile(game, 3, 2, blocked=1)
        _set_tile(game, 3, 4, blocked=1)
        result = self.derive(game, arrival=(0, 3))
        self.assertFalse(result["ok"])
        self.assertEqual(result["profiles"], [])
        ambiguous = [b for b in result["blockers"] if b["code"] == "AMBIGUOUS_APPROACHES"]
        self.assertEqual(len(ambiguous), 1)
        candidates = ambiguous[0]["candidates"]
        self.assertEqual(len(candidates), 2)
        self.assertEqual(
            {(c["approach_tile"], c["facing"]) for c in candidates},
            {((2, 3), "right"), ((4, 3), "left")},
        )

    def test_moving_or_unproven_static_npcs_are_skipped_with_blockers(self):
        cases = (
            ("unproven move code", {"move_code": 15}, (0,), "MOVE_EVIDENCE"),
            ("x movement", {"limit_x": 1}, (0,), "MOVING_NPC"),
            ("z movement", {"limit_z": 1}, (0,), "MOVING_NPC"),
        )
        for name, npc_args, static_codes, expected in cases:
            with self.subTest(name=name):
                result = self.derive(self.direct_game(**npc_args), static_move_codes=static_codes)
                self.assertFalse(result["ok"])
                self.assertEqual(result["profiles"], [])
                self.assertIn(expected, {b["code"] for b in result["blockers"]})

    def test_unreachable_approach_is_not_a_profile(self):
        game = self.direct_game()
        for x in range(8):
            _set_tile(game, x, 2, blocked=1)
        result = self.derive(game, arrival=(0, 0))
        self.assertFalse(result["ok"])
        self.assertEqual(result["profiles"], [])
        self.assertIn("NO_VALID_APPROACH", {b["code"] for b in result["blockers"]})
        self.assertEqual(len(result["rejected"]), 1)
        self.assertEqual(result["rejected"][0]["code"], "UNREACHABLE")
        self.assertEqual(result["rejected"][0]["approach_tile"], (3, 4))

    def test_bfs_does_not_walk_through_selected_static_npc(self):
        game = FakeGame([_npc(x=3, z=3)])
        for x in range(8):
            if x != 3:
                _set_tile(game, x, 3, blocked=1)
        _set_tile(game, 3, 4, blocked=1)
        # Only the far-side direct approach (3,2), facing down, remains geometric.
        result = self.derive(game, arrival=(3, 7))
        self.assertFalse(result["ok"])
        self.assertEqual(result["profiles"], [])
        self.assertEqual(len(result["rejected"]), 1)
        self.assertEqual(result["rejected"][0]["approach_tile"], (3, 2))
        self.assertEqual(result["rejected"][0]["facing"], "down")
        self.assertEqual(result["rejected"][0]["code"], "UNREACHABLE")

    def test_incomplete_or_ambiguous_collision_fails_closed(self):
        missing_section = self.direct_game()
        missing_section._permissions = []

        missing_terrain = self.direct_game()
        del missing_terrain._permissions[0]["terrain"]

        multiple_sections = self.direct_game()
        multiple_sections._permissions = multiple_sections._permissions * 2

        multi_cell = self.direct_game()
        multi_cell.matrix_info.update(w=2, h=1, cells=(0, 0))

        for name, game in (
            ("missing section", missing_section),
            ("missing terrain", missing_terrain),
            ("multiple height sections", multiple_sections),
            ("multi-cell fmt-0", multi_cell),
        ):
            with self.subTest(name=name):
                result = self.derive(game)
                self.assertFalse(result["ok"])
                self.assertEqual(result["profiles"], [])
                self.assertIn("INCOMPLETE_COLLISION", {b["code"] for b in result["blockers"]})

        unknown_zone = g5centers.derive_profiles(
            self.direct_game(), 8, (3, 7), healing_event_ids={2100},
            static_move_codes=(0,), arrival_height=0,
        )
        self.assertFalse(unknown_zone["ok"])
        self.assertIn("INCOMPLETE_COLLISION", {b["code"] for b in unknown_zone["blockers"]})

    def test_height_gate_and_matched_c_truncation(self):
        missing = self.derive(self.direct_game(), height=None)
        self.assertIn("HEIGHT_EVIDENCE", {b["code"] for b in missing["blockers"]})
        self.assertEqual(missing["profiles"], [])

        mismatch = self.derive(self.direct_game(), height=1)
        self.assertIn("HEIGHT_MISMATCH", {b["code"] for b in mismatch["blockers"]})
        self.assertEqual(mismatch["profiles"], [])

        # C (0x18000 >> 4) / 4096 truncates to 1; rounding would incorrectly give 2.
        truncated = self.derive(self.direct_game(y=0x18000), height=1)
        self.assertTrue(truncated["ok"], truncated["blockers"])
        self.assertEqual(truncated["profiles"][0]["npc_height"], 1)
        self.assertEqual(truncated["profiles"][0]["npc_height_fx"], 0x18000)

    def test_fx_height_arithmetic_shift_precedes_c_division(self):
        cases = (
            (-131072, -2),  # exact multiple
            (-65536, -1),   # exact multiple
            (-65535, -1),
            (-65521, -1),
            (-65520, 0),
            (-1, 0),
            (0, 0),
            (1, 0),
            (65535, 0),
            (65536, 1),     # exact multiple
            (131072, 2),    # exact multiple
            (0x18000, 1),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(g5centers._fx_height(raw), expected)

        # Exercise raw NPC decoding too, not only the arithmetic helper.
        for raw, expected in ((-65535, -1), (-65521, -1), (-65520, 0)):
            with self.subTest(npc_raw=raw):
                result = self.derive(self.direct_game(y=raw), height=expected)
                self.assertTrue(result["ok"], result["blockers"])
                self.assertEqual(result["profiles"][0]["npc_height"], expected)
                self.assertEqual(result["profiles"][0]["npc_height_fx"], raw)

    def test_nonzero_spawn_gate_is_recorded_but_not_evaluated(self):
        result = self.derive(self.direct_game(event_flag=77))
        self.assertFalse(result["ok"])
        self.assertEqual(result["profiles"], [])
        gate_blockers = [b for b in result["blockers"] if b["code"] == "SPAWN_GATE"]
        self.assertEqual(len(gate_blockers), 1)
        self.assertEqual(gate_blockers[0]["spawn_gate"],
                         {"event_flag": 77, "required": True, "eligible": None, "value": None})

    def test_healing_ids_are_explicit_and_2100_has_no_default_meaning(self):
        game = self.direct_game()
        with self.assertRaises(TypeError):
            g5centers.derive_profiles(game, 7, (3, 7), static_move_codes=(0,), arrival_height=0)

        empty = self.derive(game, event_ids=set())
        self.assertIn("INVALID_ARGUMENT", {b["code"] for b in empty["blockers"]})

        wrong_id = self.derive(game, event_ids={9999})
        self.assertFalse(wrong_id["ok"])
        self.assertEqual(wrong_id["profiles"], [])
        self.assertIn("NO_MATCHING_NPC", {b["code"] for b in wrong_id["blockers"]})


class CenterRomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = g5rom.load()

    def test_zone_398_raw_npc_counter_approach_arrival_and_bfs_evidence(self):
        header = self.game.headers[398 * 0x30:399 * 0x30]
        event_data_id = struct.unpack_from("<H", header, 0x16)[0]
        self.assertEqual(event_data_id, 398)
        raw_events = self.game.zone_events[event_data_id]
        self.assertEqual(list(raw_events[4:8]), [3, 10, 1, 1])
        npc_offset = 8 + raw_events[4] * 0x14
        records = [raw_events[npc_offset + i * 0x24:npc_offset + (i + 1) * 0x24]
                   for i in range(raw_events[5])]
        matching = [r for r in records if struct.unpack_from("<H", r, 0x0A)[0] == 2100]
        self.assertEqual(len(matching), 1)
        values = struct.unpack_from("<10HhhI", matching[0], 0)
        self.assertEqual(values, (1, 78, 15, 0, 0, 2100, 1, 0, 0, 0, 0, 0, 0))
        self.assertEqual(struct.unpack_from("<HHi", matching[0], 0x1C), (7, 10, 0))

        raw_map = self.game.chunks[489]
        self.assertEqual(raw_map[:2], b"WB")
        section = struct.unpack_from("<I", raw_map, 8)[0]
        self.assertEqual(section, 0x8E2C)
        expected_tiles = {
            (7, 10): (0, 0x80),   # nurse; free terrain, static occupancy is separate
            (7, 11): (0xD4, 1),  # blocked counter
            (7, 12): (0, 0x80),  # free approach
            (7, 19): (0, 0x80),  # free explicit arrival
        }
        for (x, z), expected in expected_tiles.items():
            with self.subTest(tile=(x, z)):
                tile = section + 4 + (z * 32 + x) * 8
                self.assertEqual(struct.unpack_from("<HH", raw_map, tile + 4), expected)

        nurse, counter, approach, arrival = (7, 10), (7, 11), (7, 12), (7, 19)
        # Decreasing z from approach -> counter -> nurse is the player's up facing.
        self.assertEqual((approach[0], approach[1] - 1), counter)
        self.assertEqual((counter[0], counter[1] - 1), nurse)
        self.assertEqual(g5rom.path(398, arrival, approach),
                         [(7, 19), (7, 18), (7, 17), (7, 16),
                          (7, 15), (7, 14), (7, 13), (7, 12)])
        for alternative in ((6, 10), (8, 10), (7, 11), (7, 9)):
            with self.subTest(unreachable=alternative):
                self.assertIsNone(g5rom.path(398, arrival, alternative))

    def test_zone_398_profile_fails_closed_without_static_move_evidence(self):
        result = g5centers.derive_profiles(
            self.game, 398, (7, 19), healing_event_ids={2100}, arrival_height=0,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["profiles"], [])
        self.assertEqual(len(result["blockers"]), 1)
        blocker = result["blockers"][0]
        self.assertEqual(blocker["code"], "MOVE_EVIDENCE")
        self.assertEqual(blocker["event_id"], 2100)
        self.assertEqual(blocker["move_code"], 15)


if __name__ == "__main__":
    unittest.main()
