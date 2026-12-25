import copy
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5events
import g5rom
import g5trainerdata as td


def make_record(party_type=0, battle_type=0, count=1, class_id=2):
    raw = bytearray(td.TRAINER_RECORD_SIZE)
    raw[:4] = bytes((party_type, class_id, battle_type, count))
    struct.pack_into("<4H", raw, 4, 0x11, 0x22, 0x33, 0x44)
    struct.pack_into("<I", raw, 0x0C, 0x55667788)
    raw[0x10] = 1
    raw[0x11] = 30
    struct.pack_into("<H", raw, 0x12, 0x123)
    return bytes(raw)


def make_party(party_type=0, count=1):
    stride = td.PARTY_STRIDES[party_type]
    raw = bytearray(stride * count)
    for slot in range(count):
        offset = slot * stride
        struct.pack_into("<BBHHH", raw, offset, 0x20 + slot, 0x30 + slot,
                         10 + slot, 500 + slot, slot)
        if party_type in (2, 3):
            struct.pack_into("<H", raw, offset + 8, 0x123 + slot)
        if party_type in (1, 3):
            move_offset = offset + (10 if party_type == 3 else 8)
            struct.pack_into("<4H", raw, move_offset,
                             1 + slot * 10, 2 + slot * 10,
                             3 + slot * 10, 4 + slot * 10)
    return bytes(raw)


def expected_party(count=1):
    return tuple((500 + slot, slot, 10 + slot) for slot in range(count))


def make_script(opcode=td.START_TRAINER_BATTLE, args=(1, 0, 0)):
    raw = bytearray(8 + 2 * len(args))
    struct.pack_into("<I", raw, 0, 2)  # Entry zero starts at offset 6.
    struct.pack_into("<H", raw, 4, 0xFD13)
    struct.pack_into("<H", raw, 6, opcode)
    struct.pack_into("<%dH" % len(args), raw, 8, *args)
    return bytes(raw)


def make_event_member():
    raw = bytearray(44)
    struct.pack_into("<I", raw, 0, 40)
    raw[4:8] = bytes((0, 1, 0, 0))
    npc = bytearray(g5events.NPC_SIZE)
    struct.pack_into("<10HhhI", npc, 0,
                     1, 2, 3, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0)
    struct.pack_into("<HHi", npc, 0x1C, 10, 20, 0)
    raw[8:8 + g5events.NPC_SIZE] = npc
    return bytes(raw)


def make_inputs():
    headers = bytearray(g5events.ZONE_HEADER_SIZE)
    struct.pack_into("<H", headers, 0x06, 0)
    struct.pack_into("<H", headers, g5events.EVENT_DATA_ID_OFFSET, 0)
    return {
        "records": [bytes(td.NULL_RECORD_SIZE), make_record()],
        "parties": [bytes(td.NULL_PARTY_SIZE), make_party()],
        "scripts": [make_script()],
        "headers": bytes(headers),
        "event_members": [make_event_member()],
    }


def make_spec():
    return {
        "key": "synthetic", "name": "Synthetic", "role": "gym_leader",
        "required": True, "trainer_id": 1, "party": expected_party(),
        "party_type": 0, "file": 0, "offset": 6,
        "opcode": td.START_TRAINER_BATTLE, "args": (1, 0, 0),
        "zone": 0, "event": ("npc", 0, 1), "entry": 0,
        "entry_offset": 6, "version_proof": False,
    }


def build_catalog(inputs, specs=None, double_specs=()):
    return td.TrainerCatalog(
        inputs["records"], inputs["parties"], inputs["scripts"],
        inputs["headers"], inputs["event_members"],
        {"500": "Testmon"},
        {"1": {"name": "Move1"}, "2": {"name": "Move2"},
         "3": {"name": "Move3"}, "4": {"name": "Move4"}},
        {"291": "Test Item"},
        specs=(make_spec(),) if specs is None else specs,
        double_specs=double_specs)


class RecordDecoderTests(unittest.TestCase):
    def test_valid_party_types_fields_and_offsets(self):
        for party_type in range(4):
            with self.subTest(party_type=party_type):
                row = td.decode_trainer_record(
                    1, make_record(party_type=party_type, count=2),
                    make_party(party_type=party_type, count=2),
                    {"500": "Testmon", "501": "Testmon2"},
                    {str(move): {"name": "Move%d" % move} for move in range(1, 15)},
                    {"291": "Test Item", "292": "Test Item 2"})
                self.assertTrue(row["supported"])
                self.assertEqual(row["party_layout"], td.PARTY_LAYOUTS[party_type])
                self.assertEqual(row["battle_type_label"], "single")
                self.assertEqual(row["source"]["record"]["size"], 0x14)
                self.assertEqual(row["source"]["party"]["size"],
                                 2 * td.PARTY_STRIDES[party_type])
                self.assertEqual([mon["offset"] for mon in row["party"]],
                                 [0, td.PARTY_STRIDES[party_type]])
                self.assertEqual([mon["species_name"] for mon in row["party"]],
                                 ["Testmon", "Testmon2"])
                for slot, mon in enumerate(row["party"]):
                    self.assertEqual(mon["ability_flags"], 0x30 + slot)
                    self.assertEqual(mon["form"], slot)
                    if party_type in (2, 3):
                        self.assertEqual(mon["item"], 0x123 + slot)
                        self.assertEqual(mon["item_name"],
                                         "Test Item" if slot == 0 else "Test Item 2")
                    else:
                        self.assertEqual(mon["item"], td.UNKNOWN)
                        self.assertEqual(mon["item_name"], td.UNKNOWN)
                    if party_type in (1, 3):
                        self.assertEqual(mon["moves"],
                                         [1 + slot * 10, 2 + slot * 10,
                                          3 + slot * 10, 4 + slot * 10])
                        self.assertEqual(mon["move_names"][0],
                                         "Move%d" % (1 + slot * 10))
                    else:
                        self.assertEqual(mon["moves"], td.UNKNOWN)
                        self.assertEqual(mon["move_names"], td.UNKNOWN)
                for field in td.UNKNOWN_FIELDS:
                    self.assertEqual(row[field], td.UNKNOWN, field)

    def test_malformed_and_truncated_records_fail_closed(self):
        valid_record = make_record()
        valid_party = make_party()
        cases = (
            (0, valid_record, valid_party),
            (-1, valid_record, valid_party),
            (True, valid_record, valid_party),
            (1.0, valid_record, valid_party),
            (1, None, valid_party),
            (1, b"", valid_party),
            (1, valid_record[:-1], valid_party),
            (1, valid_record + b"x", valid_party),
            (1, valid_record, None),
            (1, valid_record, valid_party[:-1]),
            (1, valid_record, valid_party + b"x"),
            (1, make_record(party_type=4), valid_party),
            (1, make_record(battle_type=4), valid_party),
            (1, make_record(count=0), b""),
            (1, make_record(count=7), valid_party),
        )
        for trainer_id, record, party in cases:
            with self.subTest(trainer_id=trainer_id, record_size=len(record) if record else None,
                              party_size=len(party) if party else None):
                with self.assertRaises(td.EvidenceError):
                    td.decode_trainer_record(trainer_id, record, party)

    def test_null_sentinel_and_archive_count_mismatch_fail_closed(self):
        inputs = make_inputs()
        with self.assertRaisesRegex(td.EvidenceError, "null trainer"):
            td.TrainerCatalog([bytes(td.NULL_RECORD_SIZE - 1)] + inputs["records"][1:],
                              inputs["parties"], inputs["scripts"], inputs["headers"],
                              inputs["event_members"], specs=(make_spec(),), double_specs=())
        with self.assertRaisesRegex(td.EvidenceError, "counts differ"):
            td.TrainerCatalog(inputs["records"], inputs["parties"][:-1],
                              inputs["scripts"], inputs["headers"],
                              inputs["event_members"], specs=(make_spec(),), double_specs=())


class LayoutTests(unittest.TestCase):
    def test_proven_local_layouts_distinguish_field_and_setup_rule(self):
        cases = (
            ((0, 0, 1, 0), "single", 0, 0, {1: 1}),
            ((1, 0, 2, 0), "double", 1, 0, {1: 2}),
            ((2, 0, 3, 0), "triple", 2, 0, {1: 3}),
            ((3, 0, 4, 0), "rotation", 3, 0, {1: 4}),
            ((0, 0, 1, 2), "tag", 1, 4, {1: 1, 3: 2}),
            ((1, 9, 1, 2), "multi", 1, 3, {2: 9, 1: 1, 3: 2}),
        )
        for args, label, setup_rule, multi_mode, slots in cases:
            with self.subTest(args=args):
                result = td.decode_trainer_layout(*args)
                self.assertTrue(result["supported"])
                self.assertEqual(result["status"], td.SUPPORTED)
                self.assertIsNone(result["blocker"])
                self.assertEqual(result["field_rule"], args[0])
                self.assertEqual(result["layout"], label)
                self.assertEqual(result["rule"], setup_rule)
                self.assertEqual(result["setup_rule"], setup_rule)
                self.assertEqual(result["multi_mode"], multi_mode)
                self.assertEqual(result["trainer_slots"], slots)
                self.assertEqual(result["required_slots"], tuple(sorted(slots)))

    def test_unsupported_double_and_malformed_layouts_fail_closed(self):
        cases = (
            (0, 9, 1, 0), (1, 0, 1, 2), (1, 9, 1, 0),
            (2, 9, 1, 0), (2, 0, 1, 2),
            (3, 9, 1, 0), (3, 0, 1, 2), (4, 0, 1, 0),
            (0, 0, 0, 0), (0, 0, 0xFFFF, 0),
            (True, 0, 1, 0), (-1, 0, 1, 0), (0, 0, 1, 0x10000),
        )
        for args in cases:
            with self.subTest(args=args):
                result = td.decode_trainer_layout(*args)
                self.assertFalse(result["supported"])
                self.assertEqual(result["status"], td.UNSUPPORTED)
                self.assertTrue(result["blocker"])
                self.assertEqual(result["field_rule"], args[0])
                self.assertEqual(result["layout"], td.UNKNOWN)
                self.assertEqual(result["rule"], td.UNKNOWN)
                self.assertEqual(result["setup_rule"], td.UNKNOWN)
                self.assertEqual(result["multi_mode"], td.UNKNOWN)
                self.assertEqual(result["trainer_slots"], {})

    def test_shared_gate_blocks_unproven_modes_and_slot_contradictions(self):
        for multi_mode in (1, 2):
            with self.subTest(multi_mode=multi_mode):
                result = td.validate_setup_layout(1, multi_mode, {1: 2, 2: 3, 3: 4})
                self.assertEqual(result["status"], td.BLOCKED)
                self.assertFalse(result["supported"])
                self.assertEqual(result["layout"], td.UNKNOWN)
                self.assertIn("UNKNOWN/BLOCKED", result["blocker"])

        valid = td.validate_setup_layout(1, 4, {1: 1, 3: 2})
        self.assertEqual(valid["status"], td.SUPPORTED)
        self.assertEqual(valid["layout"], "tag")
        self.assertEqual(valid["required_slots"], (1, 3))

        cases = (
            (0, 4, {1: 1, 3: 2}),
            (1, 4, {1: 1}),
            (1, 4, {1: 1, 2: 9, 3: 2}),
            (1, 3, {1: 1, 3: 2}),
            (1, 3, {0: 7, 1: 1, 2: 9, 3: 2}),
            (0, 0, {1: 1, 2: 2}),
            (1, 4, []),
            (1, 4, {1: True, 3: 2}),
            (1, 4, {1: 1, 4: 2}),
        )
        for rule, multi_mode, slots in cases:
            with self.subTest(rule=rule, multi_mode=multi_mode, slots=slots):
                result = td.validate_setup_layout(rule, multi_mode, slots)
                self.assertEqual(result["status"], td.UNSUPPORTED)
                self.assertFalse(result["supported"])
                self.assertTrue(result["blocker"])


class CatalogTests(unittest.TestCase):
    def test_valid_catalog_and_fail_closed_lookup(self):
        catalog = build_catalog(make_inputs())
        self.assertEqual(catalog.counts["single_battles"], 1)
        self.assertEqual(catalog.counts["catalog_trainer_ids"], 1)
        result = catalog.lookup("synthetic")
        self.assertTrue(result["supported"])
        self.assertEqual(result["value"]["name"], "Synthetic")
        self.assertEqual(result["value"]["layout"]["trainer_slots"], {1: 1})
        by_id = catalog.lookup_id(1)
        self.assertTrue(by_id["supported"])
        self.assertEqual(by_id["value"]["battle_keys"], ("synthetic",))
        for key in ("missing", "cress", None, [], 1):
            with self.subTest(key=key):
                blocked = catalog.lookup(key)
                self.assertFalse(blocked["supported"])
                self.assertIsNone(blocked["value"])
                self.assertTrue(blocked["blocker"])
        for trainer_id in (0, 2, True, "1", None):
            with self.subTest(trainer_id=trainer_id):
                blocked = catalog.lookup_id(trainer_id)
                self.assertFalse(blocked["supported"])
                self.assertIsNone(blocked["value"])

    def test_public_lookup_missing_evidence_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_rom = os.path.join(tmp, "missing.nds")
            missing_data = os.path.join(tmp, "missing.json")
            for function, key in ((td.lookup, "cress"), (td.lookup_id, 13)):
                with self.subTest(function=function.__name__):
                    result = function(key, missing_rom, missing_data)
                    self.assertFalse(result["supported"])
                    self.assertIsNone(result["value"])
                    self.assertIn("catalog unavailable", result["blocker"])

    def test_duplicate_and_conflicting_ids_are_rejected(self):
        base = make_spec()
        with self.assertRaisesRegex(td.EvidenceError, "duplicate catalog key"):
            td.validate_specs((base, dict(base)))
        duplicate = dict(base, key="other")
        with self.assertRaisesRegex(td.EvidenceError, "duplicate trainer ID 1"):
            td.validate_specs((base, duplicate))
        conflict = dict(base, key="other", party=((999, 0, 99),))
        with self.assertRaisesRegex(td.EvidenceError, "conflicting trainer ID 1"):
            td.validate_specs((base, conflict))
        with self.assertRaisesRegex(td.EvidenceError, "conflicting trainer ID 1"):
            build_catalog(make_inputs(), specs=(base, conflict))

    def test_script_zone_and_record_mutations_fail_closed(self):
        for target in ("script", "header", "event", "record"):
            with self.subTest(target=target):
                inputs = make_inputs()
                if target == "script":
                    raw = bytearray(inputs["scripts"][0])
                    raw[8] = 2
                    inputs["scripts"][0] = bytes(raw)
                elif target == "header":
                    raw = bytearray(inputs["headers"])
                    struct.pack_into("<H", raw, 0x06, 1)
                    inputs["headers"] = bytes(raw)
                elif target == "event":
                    raw = bytearray(inputs["event_members"][0])
                    struct.pack_into("<H", raw, 8 + 10, 2)
                    inputs["event_members"][0] = bytes(raw)
                else:
                    inputs["records"][1] = inputs["records"][1][:-1]
                with self.assertRaises(td.EvidenceError):
                    build_catalog(inputs)

    def test_script_id_conflict_and_unsupported_double_are_rejected(self):
        inputs = make_inputs()
        conflict = make_spec()
        conflict["args"] = (2, 0, 0)
        inputs["scripts"] = [make_script(args=(2, 0, 0))]
        with self.assertRaisesRegex(td.EvidenceError, "conflicts with record ID"):
            build_catalog(inputs, specs=(conflict,))

        inputs = make_inputs()
        inputs["scripts"] = [make_script(td.START_MULTI_TRAINER_BATTLE, (1, 0, 0, 0))]
        double = {
            "key": "bad_double", "name": "Bad double", "role": "required_double",
            "required": True, "zone": 0, "file": 0, "event": ("npc", 0, 1),
            "entry": 0, "entry_offset": 6, "enemy_group": td.UNKNOWN,
            "variants": ({"key": "bad_variant", "offset": 6,
                          "args": (1, 0, 0, 0)},),
        }
        with self.assertRaisesRegex(td.EvidenceError, "unsupported double layout"):
            build_catalog(inputs, specs=(), double_specs=(double,))
        double["variants"] = ({"key": "bad_options", "offset": 6,
                               "args": (1, 1, 1, 1)},)
        with self.assertRaisesRegex(td.EvidenceError, "unproven options"):
            build_catalog(inputs, specs=(), double_specs=(double,))


ROM_SINGLE_GOLDENS = {
    "cress": ("Cress", 13, "gym_leader", 14, 0x982, 7, 4, 2356,
              ((506, 0, 12), (515, 0, 14)), (13,)),
    "lenora": ("Lenora", 21, "gym_leader", 38, 0xC8, 19, 2, 20,
               ((507, 0, 18), (505, 0, 20)), (21,)),
    "burgh": ("Burgh", 22, "gym_leader", 58, 0x249, 29, 20, 465,
              ((544, 0, 21), (557, 0, 21), (542, 0, 23)), (22,)),
    "elesa": ("Elesa", 23, "gym_leader", 126, 0x19A, 63, 1, 255,
              ((587, 0, 25), (587, 0, 25), (523, 0, 27)), (23,)),
    "clay": ("Clay", 24, "gym_leader", 194, 0x9F, 97, 1, 112,
             ((552, 0, 29), (536, 0, 29), (530, 0, 31)), (24,)),
    "skyla": ("Skyla", 25, "gym_leader", 216, 0x1F2, 108, 5, 451,
              ((528, 0, 33), (521, 0, 33), (581, 0, 35)), (25,)),
    "brycen": ("Brycen", 131, "gym_leader", 228, 0x69, 114, 1, 58,
               ((583, 0, 37), (615, 0, 37), (614, 0, 39)), (131,)),
    "iris": ("Iris", 133, "gym_leader", 242, 0xBD, 121, 1, 113,
             ((611, 0, 41), (621, 0, 41), (612, 0, 43)), (132, 133)),
    "shauntal": ("Shauntal", 228, "elite_four", 280, 0xD2, 140, 1, 142,
                 ((563, 0, 48), (593, 0, 48), (623, 0, 48), (609, 0, 50)), (228,)),
    "marshal": ("Marshal", 229, "elite_four", 284, 0xE2, 142, 1, 158,
                ((538, 0, 48), (539, 0, 48), (534, 0, 48), (620, 0, 50)), (229,)),
    "grimsley": ("Grimsley", 230, "elite_four", 282, 0xE2, 141, 1, 158,
                 ((560, 0, 48), (510, 0, 48), (553, 0, 48), (625, 0, 50)), (230,)),
    "caitlin": ("Caitlin", 231, "elite_four", 286, 0xD4, 143, 1, 142,
                ((579, 0, 48), (518, 0, 48), (561, 0, 48), (576, 0, 50)), (231,)),
    "n_final": ("N", 586, "final_n", 556, 0x973, 278, td.UNKNOWN, 2350,
                ((643, 0, 52), (565, 0, 50), (584, 0, 50),
                 (567, 0, 50), (571, 0, 50), (601, 0, 50)), (586,)),
    "ghetsis": ("Ghetsis", 232, "final_ghetsis", 556, 0x1186, 278, 16, 4183,
                ((563, 0, 52), (626, 0, 52), (537, 0, 52),
                 (625, 0, 52), (604, 0, 52), (635, 0, 54)), (232,)),
    "n_accumula": ("N", 64, "early_n", 794, 0xCE4, 397, 15, 1664,
                   ((509, 0, 7),), (2, 64)),
}


@unittest.skipUnless(os.path.exists(td.ROM_PATH), "local White ROM is required")
class RomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = td.load_catalog()
        cls.names = td._read_names(td.GEN5DATA_PATH)
        cls.rom = g5rom._Rom()
        if cls.rom.game_code != "IRAO":
            cls.rom.f.close()
            raise unittest.SkipTest("golden values require Pokémon White IRAO")
        cls.records = g5rom.narc(cls.rom.file(cls.rom.path(td.TRAINER_ARCHIVE)))
        cls.parties = g5rom.narc(cls.rom.file(cls.rom.path(td.PARTY_ARCHIVE)))
        cls.scripts = g5rom.narc(cls.rom.file(cls.rom.path(td.SCRIPT_ARCHIVE)))
        cls.headers = g5rom.narc(cls.rom.file(g5rom.FILE_HEADERS))[0]
        cls.event_members = g5rom.narc(cls.rom.file(cls.rom.path(td.EVENT_ARCHIVE)))

    @classmethod
    def tearDownClass(cls):
        cls.rom.f.close()

    def build_rom_catalog(self, records=None, scripts=None):
        return td.TrainerCatalog(
            self.records if records is None else records,
            self.parties,
            self.scripts if scripts is None else scripts,
            self.headers, self.event_members, *self.names)

    def test_archive_and_catalog_counts(self):
        counts = self.catalog.counts
        self.assertEqual(counts["archive_members"], 616)
        self.assertEqual(counts["real_records"], 615)
        self.assertEqual(counts["single_battles"], 15)
        self.assertEqual(counts["gym_leaders"], 8)
        self.assertEqual(counts["elite_four"], 4)
        self.assertEqual(counts["double_families"], 2)
        self.assertEqual(counts["double_variants"], 6)
        self.assertEqual(counts["catalog_trainer_ids"], 25)
        self.assertEqual(counts["party_types"], {0: 546, 1: 42, 2: 20, 3: 7})
        self.assertEqual(counts["battle_types"], {0: 574, 1: 26, 2: 7, 3: 8})
        self.assertEqual(len(self.catalog.all()), 17)

    def test_every_known_single_party_and_source_golden(self):
        self.assertEqual(set(ROM_SINGLE_GOLDENS), {
            "cress", "lenora", "burgh", "elesa", "clay", "skyla", "brycen", "iris",
            "shauntal", "marshal", "grimsley", "caitlin", "n_final", "ghetsis",
            "n_accumula",
        })
        for key, golden in ROM_SINGLE_GOLDENS.items():
            (name, trainer_id, role, file_id, offset, zone, event_id,
             entry_offset, party, candidates) = golden
            with self.subTest(key=key):
                result = self.catalog.lookup(key)
                self.assertTrue(result["supported"], result["blocker"])
                row = result["value"]
                self.assertEqual(row["name"], name)
                self.assertEqual(row["trainer_id"], trainer_id)
                self.assertEqual(row["role"], role)
                self.assertTrue(row["required"])
                self.assertEqual(row["party_type"], 1)
                self.assertEqual(row["battle_type"], 0)
                self.assertEqual(tuple((mon["species"], mon["form"], mon["level"])
                                       for mon in row["party"]), party)
                self.assertEqual(row["party_candidate_ids"], candidates)
                self.assertEqual(row["layout"]["layout"], "single")
                self.assertEqual(row["layout"]["field_rule"], 0)
                self.assertEqual(row["layout"]["rule"], 0)
                self.assertEqual(row["layout"]["setup_rule"], 0)
                self.assertEqual(row["layout"]["multi_mode"], 0)
                self.assertEqual(row["layout"]["trainer_slots"], {1: trainer_id})
                source = row["source"]
                self.assertEqual(source["instruction"]["file"], file_id)
                self.assertEqual(source["instruction"]["offset"], offset)
                self.assertEqual(source["instruction"]["opcode"],
                                 td.START_TRAINER_BATTLE)
                self.assertEqual(source["instruction"]["operands"], (trainer_id, 0, 0))
                self.assertEqual(source["zone"], zone)
                self.assertEqual(source["event_id"], event_id)
                self.assertEqual(source["entry_offset"], entry_offset)
                self.assertEqual(source["record"]["member"], trainer_id)
                self.assertEqual(source["party"]["member"], trainer_id)
                for field in ("class_name", "gender", "words", "word0c",
                              "defeat_flag", "live_flag", "ram_address", "live_presence"):
                    self.assertEqual(row[field], td.UNKNOWN, field)
                self.assertFalse(row.get("live_ready", False))

    def test_iris_white_version_proof_and_alternates_fail_closed(self):
        row = self.catalog.lookup("iris")["value"]
        proof = row["source"]["version_proof"]
        self.assertEqual(proof["white_version_id"], 20)
        self.assertEqual(proof["black_version_id"], 21)
        self.assertEqual(proof["compare_constant"], 21)
        self.assertEqual(proof["fallthrough_offset"], 0x9C)
        self.assertEqual(proof["branch_target"], 0x203)
        self.assertEqual(proof["white_call_offset"], 0xBD)
        self.assertEqual(proof["black_call_offset"], 0x224)
        self.assertEqual(proof["selected_trainer_id"], 133)
        self.assertEqual(proof["alternate_trainer_id"], 132)
        self.assertEqual(row["party_candidate_ids"], (132, 133))
        for alternate in (2, 132, 587, 616):
            with self.subTest(alternate=alternate):
                self.assertFalse(self.catalog.lookup_id(alternate)["supported"])

    def test_required_double_variants_and_layout_goldens(self):
        expected = {
            "wellspring_cave": (324, 648, 6, "Team Plasma Grunts", (
                (0x24D, (56, 62, 63, 0)), (0x2B6, (57, 62, 63, 0)),
                (0x30C, (58, 62, 63, 0)))),
            "route5": (329, 658, 111, "Preschoolers", (
                (0x463, (90, 401, 402, 0)), (0x486, (91, 401, 402, 0)),
                (0x496, (92, 401, 402, 0)))),
        }
        for key, (zone, file_id, entry_offset, enemy_group, variants) in expected.items():
            with self.subTest(key=key):
                result = self.catalog.lookup(key)
                self.assertTrue(result["supported"], result["blocker"])
                row = result["value"]
                self.assertEqual(row["zone"], zone)
                self.assertEqual(row["role"], "required_double")
                self.assertEqual(len(row["variants"]), 3)
                for variant, (offset, args) in zip(row["variants"], variants):
                    ally, enemy1, enemy2, options = args
                    self.assertEqual(variant["ally_name"], "Cheren")
                    self.assertEqual(variant["ally_trainer_id"], ally)
                    self.assertEqual(variant["enemy_trainer_ids"], (enemy1, enemy2))
                    self.assertEqual(variant["enemy_group"], enemy_group)
                    self.assertEqual(variant["individual_enemy_names"], td.UNKNOWN)
                    layout = variant["layout"]
                    self.assertTrue(layout["supported"])
                    self.assertEqual(layout["layout"], "multi")
                    self.assertEqual(layout["field_rule"], 1)
                    self.assertEqual(layout["rule"], 1)
                    self.assertEqual(layout["setup_rule"], 1)
                    self.assertEqual(layout["multi_mode"], 3)
                    self.assertEqual(layout["trainer_slots"],
                                     {2: ally, 1: enemy1, 3: enemy2})
                    source = variant["source"]
                    self.assertEqual(source["entry_offset"], entry_offset)
                    self.assertEqual(source["instruction"]["file"], file_id)
                    self.assertEqual(source["instruction"]["offset"], offset)
                    self.assertEqual(source["instruction"]["opcode"],
                                     td.START_MULTI_TRAINER_BATTLE)
                    self.assertEqual(source["instruction"]["operands"], args)
                for field in ("defeat_flag", "live_flag", "ram_address", "live_presence"):
                    self.assertEqual(row[field], td.UNKNOWN)
        participant = self.catalog.lookup_id(62)
        self.assertTrue(participant["supported"])
        self.assertEqual(set(participant["value"]["battle_keys"]),
                         {"wellspring_cave", "wellspring_56",
                          "wellspring_57", "wellspring_58"})

    def test_rom_record_and_script_mutations_fail_closed(self):
        records = list(self.records)
        records[13] = records[13][:-1]
        with self.assertRaisesRegex(td.EvidenceError, "malformed"):
            self.build_rom_catalog(records=records)

        scripts = list(self.scripts)
        raw = bytearray(scripts[14])
        raw[0x982 + 2] ^= 1
        scripts[14] = bytes(raw)
        with self.assertRaisesRegex(td.EvidenceError, "script mismatch"):
            self.build_rom_catalog(scripts=scripts)

        scripts = list(self.scripts)
        raw = bytearray(scripts[242])
        raw[0x8F] = td.WHITE_VERSION_ID
        scripts[242] = bytes(raw)
        with self.assertRaisesRegex(td.EvidenceError, "Iris version branch"):
            self.build_rom_catalog(scripts=scripts)


if __name__ == "__main__":
    unittest.main()
