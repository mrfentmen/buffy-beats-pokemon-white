"""Offline tests for the ROM-evidenced read-only coverage catalog."""
import os
import struct
import unittest

import test_00_offline  # noqa: F401

import g5encounters
import g5graph
import g5rom
import g5mapcoverage as cov

HERE = os.path.dirname(os.path.abspath(__file__))


def grid_record(zone_id=1, exit_id=0, exit_type=0, pos_type=0):
    if pos_type == 0:
        return struct.pack("<HHBBH", zone_id, exit_id, 1, exit_type, 0) + \
            struct.pack("<hhhHHH", 24, 0, 40, 1, 1, 0)
    return struct.pack("<HHBBH", zone_id, exit_id, 1, exit_type, 1) + \
        struct.pack("<HHhHHH", 4, 10, -3, 1, 4, 0)


def source():
    return cov.Source("a/1/2/5", 367, 320, 100, "test record")


def make_narc(sizes):
    """Independent synthetic NARC with variable-size, zero-filled members."""
    members = [bytes(size) for size in sizes]
    spans = []
    start = 0
    for member in members:
        end = start + len(member)
        spans.append((start, end))
        start = end
    btaf = struct.pack("<I", len(members)) + b"".join(
        struct.pack("<II", start, end) for start, end in spans)

    def section(magic, payload):
        return magic + struct.pack("<I", len(payload) + 8) + payload

    header = bytearray(0x10)
    header[:4] = b"NARC"
    struct.pack_into("<H", header, 0x0E, 3)
    raw = bytes(header) + section(b"BTAF", btaf) + \
        section(b"BTNF", struct.pack("<I", 0)) + section(b"GMIF", b"".join(members))
    return raw, members, tuple(spans)


class FailClosedDecoderTests(unittest.TestCase):
    def test_known_grid_connect_keeps_target_and_provenance(self):
        rec = grid_record(zone_id=397, exit_id=5, exit_type=1)
        entry = cov.decode_connect_record(rec, 320, 0, source())
        self.assertEqual((entry.status, entry.connect_class), (cov.SUPPORTED, "door"))
        self.assertEqual((entry.target_zone, entry.target_exit), (397, 5))
        self.assertIsNone(entry.blocker)
        self.assertEqual((entry.source.file_id, entry.source.member, entry.source.offset),
                         (367, 320, 100))

    def test_navigable_classes_and_unsupported_classes(self):
        cases = [
            (grid_record(exit_type=0), cov.SUPPORTED, "walk"),
            (grid_record(exit_type=5), cov.SUPPORTED, "walk"),
            (grid_record(exit_type=1), cov.SUPPORTED, "door"),
            (grid_record(exit_type=2), cov.SUPPORTED, "front"),
            (grid_record(pos_type=1), cov.UNSUPPORTED, "rail"),
            (grid_record(exit_id=g5graph.SPECIAL_EXIT_ID), cov.UNSUPPORTED, "special"),
            (grid_record(zone_id=g5graph.DISABLED_ID), cov.UNSUPPORTED, "disabled"),
            (grid_record(exit_id=g5graph.DISABLED_ID), cov.UNSUPPORTED, "disabled"),
            (grid_record(exit_type=99), cov.UNSUPPORTED, "fallback"),
        ]
        for rec, status, kind in cases:
            with self.subTest(kind=kind, exit_type=rec[5]):
                entry = cov.decode_connect_record(rec, 320, 0, source())
                self.assertEqual((entry.status, entry.connect_class), (status, kind))
                self.assertEqual(entry.source.file_id, 367)
                if status == cov.UNSUPPORTED:
                    self.assertIn(kind, entry.blocker)

    def test_truncated_and_invalid_records_fail_closed(self):
        for raw in (b"", grid_record()[:-1], grid_record() + b"\0"):
            with self.subTest(size=len(raw)):
                entry = cov.decode_connect_record(raw, 320, 0, source())
                self.assertEqual(entry.status, cov.BLOCKED)
                self.assertIsNone(entry.target_zone)
                self.assertIsNone(entry.target_exit)
                self.assertIn("0x14", entry.blocker)
        invalid = bytearray(grid_record())
        struct.pack_into("<H", invalid, 6, 2)  # posType 2 is not decoded
        entry = cov.decode_connect_record(bytes(invalid), 320, 0, source())
        self.assertEqual(entry.status, cov.BLOCKED)
        self.assertIn("invalid ConnectData", entry.blocker)

    def test_truncated_event_member_marks_blocked_section(self):
        headers = struct.pack("<H", 0) + bytes(g5graph.ZONE_HEADER_SIZE - 2)
        for member in (b"\0" * 4, b"\0\0\0\0\x01\0\0\0"):
            with self.subTest(size=len(member)):
                rows = cov.decode_zone_connects(headers, [member], 0, 367)
                self.assertEqual(len(rows), 1)
                self.assertEqual((rows[0].index, rows[0].status), (-1, cov.BLOCKED))
                self.assertEqual(rows[0].source.file_id, 367)
                self.assertIsNotNone(rows[0].blocker)

    def test_invalid_encounter_table_fails_closed(self):
        for headers, members in ((b"bad", []),
                                 (struct.pack("<H", 0) + bytes(0x2F), [b"\0" * 100])):
            with self.subTest(headers=len(headers)):
                entry = cov.decode_zone_encounter(headers, members, 0, 368)
                self.assertEqual(entry.status, cov.UNSUPPORTED)
                self.assertIsNone(entry.rates)
                self.assertIsNotNone(entry.blocker)

    def test_missing_rom_yields_blocked_catalog(self):
        catalog = cov.build_catalog(os.path.join(HERE, "no-such-white.nds"))
        self.assertEqual(catalog.status, cov.BLOCKED)
        self.assertEqual(catalog.summary()["scope_zones"], len(cov.SCOPE))
        self.assertEqual(catalog.lookup_zone(397).status, cov.UNKNOWN)

    def test_catalog_rows_are_immutable(self):
        catalog = cov.build_catalog(os.path.join(HERE, "no-such-white.nds"))
        with self.assertRaises(TypeError):
            catalog.zones[397] = None

    def test_variable_size_narc_spans_and_unknown_fallback(self):
        raw, members, spans = make_narc((0xE8, 0x3A0, 0xE8, 0x3A0, 0xE8))
        self.assertEqual(spans, (
            (0, 0xE8), (0xE8, 0x488), (0x488, 0x570),
            (0x570, 0x910), (0x910, 0x9F8),
        ))
        self.assertEqual(cov._narc_member_spans(raw), spans)
        headers = bytearray(3 * g5graph.ZONE_HEADER_SIZE)
        for zone, eid in enumerate((2, 3, 4)):
            struct.pack_into("<H", headers,
                             zone * g5graph.ZONE_HEADER_SIZE + g5encounters.ENCOUNT_ID_OFFSET,
                             eid)
        for zone, eid in enumerate((2, 3, 4)):
            with self.subTest(eid=eid):
                entry = cov.decode_zone_encounter(
                    headers, members, zone, 368, member_spans=spans)
                self.assertEqual(entry.status, cov.SUPPORTED)
                self.assertEqual(entry.source.offset, spans[eid][0])
                self.assertEqual(entry.member_size, len(members[eid]))
                self.assertIn("BTAF", entry.source.note)
                self.assertNotEqual(entry.source.offset, eid * 0xE8)
                fallback = cov.decode_zone_encounter(headers, members, zone, 368)
                self.assertEqual(fallback.status, entry.status)
                self.assertEqual(fallback.rates, entry.rates)
                self.assertEqual(fallback.member_size, entry.member_size)
                self.assertEqual(fallback.source.offset, cov.UNKNOWN)
                self.assertIn("UNKNOWN", fallback.source.note)
        mismatched = cov.decode_zone_encounter(
            headers, members, 0, 368, member_spans=spans[:-1])
        self.assertEqual(mismatched.status, cov.SUPPORTED)
        self.assertEqual(mismatched.source.offset, cov.UNKNOWN)

    def test_malformed_narc_span_evidence_fails_closed(self):
        raw, members, spans = make_narc((0xE8, 0x3A0, 0xE8))
        non_contiguous = bytearray(raw)
        struct.pack_into("<I", non_contiguous, 36, 1)  # BTAF member 1 start.
        cases = (
            b"not a NARC",
            raw[:20],
            raw[:-1],
            raw + b"\0",
            bytes(non_contiguous),
        )
        for candidate in cases:
            with self.subTest(size=len(candidate)):
                self.assertIsNone(cov._narc_member_spans(candidate))
        headers = bytearray(g5graph.ZONE_HEADER_SIZE)
        entry = cov.decode_zone_encounter(
            headers, members, 0, 368, member_spans=cov._narc_member_spans(raw[:-1]))
        self.assertEqual(entry.status, cov.SUPPORTED)
        self.assertEqual(entry.source.offset, cov.UNKNOWN)
        self.assertIsNone(cov._matching_member_spans(spans[:-1], members))


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class RomCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = cov.build_catalog()

    def test_catalog_counts_match_local_rom_evidence(self):
        self.assertEqual(self.catalog.status, cov.SUPPORTED)
        self.assertEqual(self.catalog.game_code, "IRAO")
        self.assertEqual(self.catalog.zone_count, 427)
        self.assertEqual(self.catalog.summary(), {
            "status": cov.SUPPORTED,
            "game_code": "IRAO",
            "scope_zones": 38,
            "zone_headers": 38,
            "named_zones": 34,
            "connect_records": 161,
            "navigable_edges": 110,
            "unsupported_connects": 51,
            "blocked_connect_sections": 0,
            "encounter_tables": 16,
            "no_encounter_tables": 22,
            "unsupported_encounters": 0,
        })

    def test_known_zones_carry_header_and_name_provenance(self):
        zone = self.catalog.lookup_zone(397)
        self.assertEqual((zone.status, zone.name), (cov.SUPPORTED, "Accumula Town"))
        self.assertEqual((zone.source.file_id, zone.source.member, zone.source.offset),
                         (254, 0, 397 * g5rom.HEADER_SIZE))
        self.assertEqual(self.catalog.lookup_zone(321).name, "Route 3")
        self.assertIsNone(self.catalog.lookup_zone(320).name)  # UNKNOWN, not guessed

    def test_known_connects_and_encounter_tables(self):
        connect = self.catalog.lookup_connect(320, 0)
        self.assertEqual((connect.status, connect.connect_class), (cov.SUPPORTED, "door"))
        self.assertEqual((connect.target_zone, connect.target_exit), (397, 5))
        self.assertEqual((connect.source.file_id, connect.source.member, connect.source.offset),
                         (367, 320, 100))
        targets = [c.target_zone for c in self.catalog.connects[389]]
        self.assertIn(396, targets)
        self.assertIn(392, targets)
        encounter = self.catalog.lookup_encounter(319)
        self.assertEqual((encounter.status, encounter.encounter_id), (cov.SUPPORTED, 78))
        self.assertEqual(encounter.rates, (8, 0, 1, 0, 0, 0, 0))
        self.assertEqual((encounter.source.file_id, encounter.source.member,
                          encounter.source.offset), (368, 78, 0x5C70))
        self.assertNotEqual(encounter.source.offset, 0x46B0)
        route_3 = self.catalog.lookup_encounter(321)
        self.assertEqual(route_3.encounter_id, 79)
        self.assertEqual(route_3.source.offset, 0x5D58)
        self.assertNotEqual(route_3.source.offset, 0x4798)
        self.assertEqual(self.catalog.lookup_encounter(397).status, cov.NO_TABLE)

    def test_encounter_offsets_match_independent_rom_btaf_goldens(self):
        rom = g5rom._Rom(g5rom.ROM_PATH)
        try:
            file_id = rom.path("a/1/2/6")
            raw = rom.file(file_id)
        finally:
            rom.f.close()
        self.assertEqual(file_id, 368)
        sections = {}
        position = 0x10
        for _ in range(struct.unpack_from("<H", raw, 0x0E)[0]):
            magic = raw[position:position + 4]
            size = struct.unpack_from("<I", raw, position + 4)[0]
            sections[magic] = raw[position + 8:position + size]
            position += size
        btaf, gmif = sections[b"BTAF"], sections[b"GMIF"]
        count = struct.unpack_from("<I", btaf, 0)[0]
        spans = tuple(struct.unpack_from("<II", btaf, 4 + 8 * index)
                      for index in range(count))
        golden = {
            2: (0x1D0, 0x570),       # Four rows before member 78.
            73: (0x5530, 0x58D0),   # Four rows immediately before the corridor.
            77: (0x5B88, 0x5C70),
            78: (0x5C70, 0x5D58),
            79: (0x5D58, 0x5E40),
            84: (0x61E0, 0x6580),   # Four rows after member 78.
            85: (0x6580, 0x6668),
            88: (0x6838, 0x6BD8),   # Another variable-size member after 78.
            89: (0x6BD8, 0x6CC0),
        }
        for index, expected in golden.items():
            with self.subTest(member=index):
                self.assertEqual(spans[index], expected)
        for index in (2, 73, 84, 88):
            start, end = spans[index]
            self.assertEqual(end - start, 0x3A0)
        members = g5rom.narc(raw)
        self.assertEqual(len(members), len(spans))
        for member, (start, end) in zip(members, spans):
            self.assertEqual(gmif[start:end], member)
        self.assertEqual(cov._narc_member_spans(raw), spans)
        self.assertEqual(self.catalog.lookup_encounter(319).source.offset, spans[78][0])
        self.assertEqual(self.catalog.lookup_encounter(321).source.offset, spans[79][0])

    def test_unknown_zone_connect_and_encounter_are_not_invented(self):
        for zone in (390, 9999, -1, "397"):
            with self.subTest(zone=zone):
                z = self.catalog.lookup_zone(zone)
                c = self.catalog.lookup_connect(zone, 0)
                e = self.catalog.lookup_encounter(zone)
                for entry in (z, c, e):
                    self.assertIn(entry.status, (cov.UNKNOWN, cov.BLOCKED))
                    self.assertIsNone(entry.source.file_id)
                    self.assertEqual(entry.source.offset, -1)
                    self.assertIsNotNone(entry.blocker)
        self.assertEqual(self.catalog.lookup_connect(397, 99).status, cov.UNKNOWN)
        self.assertEqual(self.catalog.lookup_connect(397, -1).status, cov.UNKNOWN)

    def test_unsupported_connects_stay_explicit_in_rom(self):
        castelia = self.catalog.connects[28]
        self.assertEqual(len(castelia), 20)
        self.assertTrue(all(c.status == cov.UNSUPPORTED and c.connect_class == "rail"
                            for c in castelia))
        victory_road = self.catalog.connects[214]
        self.assertEqual([c.connect_class for c in victory_road].count("disabled"), 1)
        self.assertEqual([c.connect_class for c in victory_road].count("rail"), 18)
        fallback = [c for c in self.catalog.connects[6] if c.connect_class == "fallback"]
        self.assertEqual(len(fallback), 1)
        for entry in (castelia[0], victory_road[0], fallback[0]):
            self.assertEqual(entry.status, cov.UNSUPPORTED)
            self.assertIn(entry.connect_class, entry.blocker)
            self.assertIsNotNone(entry.source.file_id)


if __name__ == "__main__":
    unittest.main()
