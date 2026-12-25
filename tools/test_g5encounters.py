import collections
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5battlekind as battle
import g5encounters as enc
import g5events as events
import g5rom


def make_block(flags=0):
    raw = bytearray(enc.ENCOUNTER_BLOCK_SIZE)
    raw[:7] = bytes(range(7))
    raw[7] = flags
    return raw


def put_slot(raw, method, slot, species, form, min_level, max_level, row=0):
    start = enc.METHODS[method][1]
    offset = row * enc.ENCOUNTER_BLOCK_SIZE + 8 + 4 * (start + slot)
    struct.pack_into("<HBB", raw, offset,
                     (form << enc.FORM_SHIFT) | species, min_level, max_level)


def make_headers(*encounter_ids):
    raw = bytearray(len(encounter_ids) * enc.ZONE_HEADER_SIZE)
    for zone, encounter_id in enumerate(encounter_ids):
        offset = zone * enc.ZONE_HEADER_SIZE
        struct.pack_into("<H", raw, offset + enc.ENCOUNT_ID_OFFSET, encounter_id)
        # A misleading place-name lane must not affect encounter resolution.
        struct.pack_into("<H", raw, offset + 0x1A, zone)
    return raw


def npc_raw(event_type=1, event_id=3001, event_flag=0, direction=0,
            range_raw=4, pos_type=0):
    raw = struct.pack(
        "<10HhhI", 1, 2, 3, event_type, event_flag, event_id, direction,
        range_raw, 0, 0, 0, 0, pos_type)
    if pos_type == 0:
        return raw + struct.pack("<HHi", 10, 20, 0)
    return raw + struct.pack("<HHhH", 4, 5, -2, 0)


def make_npc(**kwargs):
    return events.decode_npc(npc_raw(**kwargs))


def set_flag(raw, flag_id, value=1):
    offset = events.EVENT_FLAG_OFFSET + (flag_id >> 3)
    mask = 1 << (flag_id % 8)
    if value:
        raw[offset] |= mask
    else:
        raw[offset] &= ~mask


class WildEncounterTests(unittest.TestCase):
    def test_methods_rates_slots_and_bitfield_boundaries(self):
        raw = make_block(0x82)
        for method, (label, _start, _count) in enumerate(enc.METHODS):
            put_slot(raw, method, 0, 100 + method, method, 10 + method, 20 + method)
        put_slot(raw, 0, 1, 0x7FF, 0x1F, 0, 255)
        put_slot(raw, 0, 2, 5, 0, 9, 4)  # The game clamps a reversed range; preserve it.
        result = enc.decode_encounter_member(raw)
        self.assertEqual(result["status"], "supported")
        self.assertTrue(result["supported"])
        self.assertIsNone(result["blocker"])
        table = result["value"]
        self.assertEqual(table["rates"], {
            label: index for index, (label, _start, _count) in enumerate(enc.METHODS)
        })
        self.assertEqual((table["effect_kind"], table["enabled_bit"]), (2, True))
        self.assertEqual(list(table["methods"]), [m[0] for m in enc.METHODS])
        for method, (label, _start, count) in enumerate(enc.METHODS):
            slots = table["methods"][label]
            self.assertEqual(len(slots), count)
            self.assertEqual(slots[0], {
                "slot": 0, "species": 100 + method, "form": method,
                "min_level": 10 + method, "max_level": 20 + method,
            })
        self.assertEqual(table["methods"]["grass"][1], {
            "slot": 1, "species": 0x7FF, "form": 0x1F,
            "min_level": 0, "max_level": 255,
        })
        self.assertEqual(table["methods"]["grass"][2]["min_level"], 9)
        self.assertEqual(table["methods"]["grass"][2]["max_level"], 4)
        self.assertEqual(table["methods"]["grass"][3], {
            "slot": 3, "species": 0, "form": 0, "min_level": 0, "max_level": 0,
        })

    def test_member_size_and_season_boundaries(self):
        one = make_block()
        put_slot(one, 0, 0, 111, 0, 1, 1)
        for season in (-1, 0, 4, 99):
            with self.subTest(single_season=season):
                result = enc.decode_encounter_member(one, season)
                self.assertEqual(result["status"], "supported")
                self.assertEqual(result["value"]["season_index"], 0)

        rows = []
        for species in (111, 222, 333, 444):
            row = make_block()
            put_slot(row, 0, 0, species, 0, 1, 1)
            rows.append(row)
        four = b"".join(rows)
        for season, species in enumerate((111, 222, 333, 444)):
            with self.subTest(season=season):
                result = enc.decode_encounter_member(four, season)
                self.assertEqual(result["status"], "supported")
                self.assertEqual(result["value"]["row_count"], 4)
                self.assertEqual(result["value"]["season_index"], season)
                self.assertEqual(result["value"]["methods"]["grass"][0]["species"], species)
        for season in (-1, 4, True, 1.0, None):
            with self.subTest(invalid_season=season):
                result = enc.decode_encounter_member(four, season)
                self.assertEqual(result["status"], "unsupported")
                self.assertIsNone(result["value"])
                self.assertIn("season", result["blocker"])
        for size in (0, 1, 231, 233, 456, 929):
            with self.subTest(size=size):
                result = enc.decode_encounter_member(bytes(size))
                self.assertEqual(result["status"], "unsupported")
                self.assertIn("member size", result["blocker"])
        for raw in (None, 123):
            with self.subTest(raw=raw):
                self.assertEqual(enc.decode_encounter_member(raw)["status"], "unsupported")
        self.assertEqual(enc.decode_encounter_member(make_block(3))["status"], "unsupported")
        self.assertIn("effectKind", enc.decode_encounter_member(make_block(0x83))["blocker"])
        self.assertTrue(enc.decode_encounter_member(make_block(0x80))["value"]["enabled_bit"])

    def test_zone_resolution_uses_full_encounter_id_not_place_name(self):
        members = [make_block(), make_block()]
        put_slot(members[1], 0, 0, 506, 0, 4, 4)
        headers = make_headers(1, 0xFFFF, 2, 0xE001)
        result = enc.zone_encounter(headers, members, 0)
        self.assertEqual(result["status"], "supported")
        self.assertEqual(result["encounter_id"], 1)
        self.assertEqual(result["value"]["methods"]["grass"][0]["species"], 506)
        self.assertEqual(enc.zone_encounter(headers, members, 1)["status"], "no_table")
        for zone in (2, 3):
            with self.subTest(out_of_range_zone=zone):
                result = enc.zone_encounter(headers, members, zone)
                self.assertEqual(result["status"], "unsupported")
                self.assertIn("outside", result["blocker"])
        for zone in (-1, 4, True):
            with self.subTest(invalid_zone=zone):
                self.assertEqual(enc.zone_encounter(headers, members, zone)["status"],
                                 "unsupported")
        self.assertEqual(enc.zone_encounter(b"bad", members, 0)["status"], "unsupported")
        self.assertEqual(enc.zone_encounter(headers, None, 0)["status"], "unsupported")

    def test_zone_selected_member_malformed_forms_fail_closed(self):
        headers = make_headers(0, 1, 0xFFFF)
        for malformed, blocker in ((b"bad", "member size"),
                                   (None, "bytes-like"), (123, "bytes-like")):
            with self.subTest(malformed=malformed):
                members = [make_block(), malformed, make_block()]
                result = enc.zone_encounter(headers, members, 1)
                self.assertEqual(result["status"], "unsupported")
                self.assertFalse(result["supported"])
                self.assertIsNone(result["value"])
                self.assertEqual((result["zone"], result["encounter_id"]), (1, 1))
                self.assertIn(blocker, result["blocker"])
        sentinel = enc.zone_encounter(headers, [make_block(), b"bad", make_block()], 2)
        self.assertEqual(sentinel["status"], "no_table")
        self.assertEqual(sentinel["encounter_id"], 0xFFFF)
        self.assertIsNone(sentinel["value"])


B_EFFECT = 0x02210000
B_MAIN = 0x02212000
B_SETUP = 0x02214000
B_CORE = 0x02216000
B_AUX = 0x02218000
B_INPUT = 0x0221A000
B_TRAINERS = 0x0221C000
B_SERVER = 0x0221E000
B_PLAYER = 0x02220000


class BattleFixtureRam:
    def __init__(self):
        self.data = bytearray(battle.RAM_SIZE)

    def write(self, address, fmt, *values):
        struct.pack_into("<" + fmt, self.data, address - battle.RAM_BASE, *values)

    def bytes(self, address, size):
        offset = address - battle.RAM_BASE
        if offset < 0 or size < 0 or offset + size > len(self.data):
            raise ValueError("bad synthetic read %x/%x" % (address, size))
        return bytes(self.data[offset:offset + size])


def make_battle_fixture(competitor=0, multi_mode=0, trainer_ids=None):
    """Independent typed chain for the public wild/trainer classifier."""
    ram = BattleFixtureRam()
    write = ram.write
    trainer_ids = trainer_ids or {}
    rule = 1 if multi_mode else 0
    write(battle.BATTLE_EFFECT_GLOBAL, "I", B_EFFECT)
    write(B_EFFECT + battle.EFFECT_MODE_OFFSET, "I", rule)
    write(B_EFFECT + battle.EFFECT_COMPETITOR_OFFSET, "I", competitor)
    write(B_EFFECT + battle.EFFECT_MULTI_OFFSET, "I", int(bool(multi_mode)))
    write(B_EFFECT + battle.EFFECT_BATTLE_OFFSET, "I", B_MAIN)
    write(B_MAIN + battle.MAIN_SETUP_OFFSET, "I", B_SETUP)
    write(B_MAIN + battle.MAIN_CORE_OFFSET, "I", B_CORE)
    write(B_MAIN + battle.MAIN_SERVER_OFFSET, "I", B_SERVER)
    write(B_MAIN + battle.MAIN_OUTCOME_OFFSET, "I", battle.MAIN_OUTCOME_PENDING)
    write(B_MAIN + battle.MAIN_ESCAPED_IDS_OFFSET, "4B",
          *([battle.CLIENT_ID_NONE] * 4))
    write(B_MAIN + battle.MAIN_TRAINERS_OFFSET, "I", B_PLAYER)
    write(B_SETUP + battle.SETUP_COMPETITOR_OFFSET, "I", competitor)
    write(B_SETUP + battle.SETUP_RULE_OFFSET, "I", rule)
    write(B_SETUP + battle.SETUP_MULTI_MODE_OFFSET, "B", multi_mode)
    write(B_SETUP + battle.SETUP_OUTCOME_OFFSET, "I", 1)
    write(B_SETUP + battle.SETUP_RESULT_VALUE_OFFSET, "B", battle.RESULT_VALUE_NO_CAPTURE)
    write(B_CORE + battle.CORE_CONTEXT_OFFSET, "I", B_MAIN)
    write(B_CORE + battle.CORE_AUX_OFFSET, "I", B_AUX)
    write(B_AUX + battle.AUX_CORE_OFFSET, "I", B_CORE)
    write(B_AUX + battle.AUX_MAIN_OFFSET, "I", B_MAIN)
    write(B_AUX + battle.AUX_INPUT_OFFSET, "I", B_INPUT)
    write(B_INPUT + battle.INPUT_SCREEN_OFFSET, "i", 1)
    write(B_SERVER + battle.SERVER_HANDLER_OFFSET, "I",
          battle.BTL_SERVER_STEP_SELECT_COMMANDS | 1)
    write(B_SERVER + battle.SERVER_MAIN_OFFSET, "I", B_MAIN)
    for slot, (trainer_id, trainer_kind) in trainer_ids.items():
        address = B_TRAINERS + slot * 0x100
        write(B_SETUP + battle.SETUP_TRAINER_DATA_OFFSET + slot * 4, "I", address)
        write(address + battle.TRAINER_ID_OFFSET, "I", trainer_id)
        write(address + battle.TRAINER_TYPE_OFFSET, "I", trainer_kind)
        main_slot = B_MAIN + battle.MAIN_TRAINERS_OFFSET + slot * battle.MAIN_TRAINER_SLOT_SIZE
        write(main_slot + battle.MAIN_TRAINER_TYPE_OFFSET, "H", trainer_kind)
        write(main_slot + battle.MAIN_TRAINER_ID_OFFSET, "H", trainer_id)
    return ram


class PublicBattleClassifierFixtureTests(unittest.TestCase):
    def test_supported_wild_and_trainer_with_required_slots(self):
        wild = battle.classify_battle(make_battle_fixture())
        self.assertEqual(wild["result"], "wild")
        self.assertTrue(wild["supported"])
        self.assertIsNone(wild["trainer_id"])
        self.assertEqual(wild["outcome_status"], "pending")
        self.assertFalse(wild["scripted_event_used"])

        layouts = (
            (0, {1: (123, 45)}),
            (1, {1: (11, 21), 2: (12, 22), 3: (13, 23)}),
            (4, {1: (11, 21), 3: (13, 23)}),
        )
        for multi_mode, trainer_ids in layouts:
            with self.subTest(multi_mode=multi_mode):
                result = battle.classify_battle(make_battle_fixture(
                    competitor=1, multi_mode=multi_mode, trainer_ids=trainer_ids))
                self.assertEqual(result["result"], "trainer")
                self.assertTrue(result["supported"])
                self.assertEqual(result["trainer_ids"], {
                    slot: values[0] for slot, values in trainer_ids.items()})
                self.assertEqual(result["outcome_status"], "pending")
                self.assertFalse(result["scripted_event_used"])

    def test_missing_required_trainer_slots_fail_closed(self):
        cases = ((0, {}, 1), (1, {1: (11, 21)}, 2), (4, {1: (11, 21)}, 3))
        for multi_mode, trainer_ids, required_slot in cases:
            with self.subTest(multi_mode=multi_mode, required_slot=required_slot):
                result = battle.classify_battle(make_battle_fixture(
                    competitor=1, multi_mode=multi_mode, trainer_ids=trainer_ids))
                self.assertEqual(result["result"], "unsupported")
                self.assertFalse(result["supported"])
                self.assertIn("required slot %d" % required_slot, result["blocker"])


class TrainerClassificationTests(unittest.TestCase):
    def setUp(self):
        self.work = bytearray(events.EVENT_WORK_SIZE)

    def classify(self, npc, count=616, work=None, block_id=events.EVENT_WORK_BLOCK):
        return enc.classify_trainer(npc, self.work if work is None else work, count, block_id)

    def test_normalized_event_types(self):
        for event_type in (4, 5, 6, 7, 8, 11, 12, 13):
            with self.subTest(event_type=event_type):
                self.assertEqual(enc.normalize_event_type(event_type), 1)
        for event_type in (0, 2, 3, 9, 10, 14, 0xFFFF):
            with self.subTest(event_type=event_type):
                self.assertEqual(enc.normalize_event_type(event_type), event_type)

    def test_facing_eye_spawn_and_defeat_flags_are_distinct(self):
        npc = make_npc(event_type=4, event_id=3001, event_flag=1, direction=0, range_raw=4)
        result = self.classify(npc)
        self.assertEqual(result["status"], "supported")
        self.assertEqual(result["class"], "trainer_eye")
        self.assertEqual(result["normalized_event_type"], 1)
        self.assertTrue(result["eye_candidate"])
        self.assertTrue(result["eye_active"])
        self.assertEqual((result["direction"], result["direction_label"]), (0, "up"))
        self.assertEqual(result["scan_directions"], (0,))
        self.assertEqual(result["range"], 4)
        self.assertEqual((result["trainer_id"], result["defeat_flag"]), (1, 1421))
        self.assertTrue(result["trainer_id_valid"])
        self.assertTrue(result["defeat_valid"])
        self.assertEqual(result["defeated"], 0)
        self.assertTrue(result["spawn_flag_required"])
        self.assertTrue(result["spawn_flag_valid"])
        self.assertEqual(result["spawn_flag_value"], 0)
        self.assertTrue(result["spawn_eligible"])
        self.assertNotEqual(result["event_flag"], result["defeat_flag"])

        set_flag(self.work, 1, 1)  # Suppress spawn without setting defeat.
        suppressed = self.classify(npc)
        self.assertEqual(suppressed["spawn_flag_value"], 1)
        self.assertFalse(suppressed["spawn_eligible"])
        self.assertFalse(suppressed["eye_active"])
        self.assertTrue(suppressed["defeat_valid"])
        self.assertEqual(suppressed["defeated"], 0)

        set_flag(self.work, 1, 0)
        set_flag(self.work, 1421, 1)  # Defeat without suppressing spawn.
        defeated = self.classify(npc)
        self.assertEqual(defeated["class"], "trainer_eye")
        self.assertTrue(defeated["eye_candidate"])
        self.assertTrue(defeated["spawn_eligible"])
        self.assertFalse(defeated["eye_active"])
        self.assertEqual(defeated["defeated"], 1)
        secondary = self.classify(make_npc(event_id=5001))
        self.assertEqual((secondary["trainer_id"], secondary["defeat_flag"]), (1, 1421))
        self.assertFalse(secondary["spawn_flag_required"])
        self.assertEqual(secondary["spawn_flag_value"], 0)
        self.assertTrue(secondary["spawn_eligible"])
        self.assertFalse(secondary["eye_active"])

    def test_spawn_sentinel_zero_and_unreadable_flags(self):
        sentinel = self.classify(
            make_npc(event_type=0, event_id=0xFFFF,
                     event_flag=events.EVENT_FLAG_MAX + 1), work=False)
        self.assertEqual(sentinel["class"], "other")
        self.assertFalse(sentinel["spawn_flag_required"])
        self.assertTrue(sentinel["spawn_flag_valid"])
        self.assertIsNone(sentinel["spawn_flag_value"])
        self.assertTrue(sentinel["spawn_eligible"])

        zero = self.classify(make_npc(event_type=0, event_id=6, event_flag=0), work=False)
        self.assertEqual(zero["class"], "other")
        self.assertFalse(zero["spawn_flag_required"])
        self.assertTrue(zero["spawn_flag_valid"])
        self.assertEqual(zero["spawn_flag_value"], 0)
        self.assertTrue(zero["spawn_eligible"])

        zero_eye = self.classify(make_npc(event_id=3001, event_flag=0), work=False)
        self.assertEqual(zero_eye["status"], "unsupported")
        self.assertTrue(zero_eye["spawn_flag_valid"])
        self.assertTrue(zero_eye["spawn_eligible"])
        self.assertIn("defeat flag", zero_eye["blocker"])
        self.assertIsNone(zero_eye["eye_active"])

        cases = ((1, False, events.EVENT_WORK_BLOCK),
                 (events.EVENT_FLAG_MAX + 1, self.work, events.EVENT_WORK_BLOCK),
                 (1, self.work, 0x2C))
        for flag, work, block_id in cases:
            with self.subTest(flag=flag, block_id=block_id, work=bool(work)):
                result = self.classify(make_npc(event_flag=flag), work=work, block_id=block_id)
                self.assertEqual(result["status"], "unsupported")
                self.assertTrue(result["spawn_flag_required"])
                self.assertFalse(result["spawn_flag_valid"])
                self.assertIsNone(result["spawn_flag_value"])
                self.assertIsNone(result["spawn_eligible"])
                self.assertIsNone(result["eye_active"])
                self.assertIn("spawn flag", result["blocker"])

    def test_all_directions_and_signed_range_boundaries(self):
        result = self.classify(make_npc(event_type=2, direction=99, range_raw=1))
        self.assertEqual(result["class"], "trainer_eye")
        self.assertEqual(result["sight_kind"], "all_directions")
        self.assertIsNone(result["direction"])
        self.assertEqual(result["scan_directions"], (0, 1, 2, 3))
        self.assertEqual(result["dir_header"], 99)
        for range_raw, signed, class_name in (
                (0, 0, "scripted"), (0xFFFF, -1, "scripted"),
                (0x8000, -32768, "scripted"), (1, 1, "trainer_eye"),
                (0x7FFF, 32767, "trainer_eye")):
            with self.subTest(range_raw=range_raw):
                result = self.classify(make_npc(event_type=2, range_raw=range_raw))
                self.assertEqual(result["class"], class_name)
                self.assertEqual(result["range"], signed)
                if class_name == "scripted":
                    self.assertFalse(result["eye_candidate"])
                    self.assertIn("script body", result["blocker"])
        invalid = self.classify(make_npc(event_type=1, direction=4, range_raw=0))
        self.assertEqual(invalid["status"], "unsupported")
        self.assertIn("dir_header", invalid["blocker"])

    def test_scripted_and_other_stay_distinct(self):
        for npc in (make_npc(event_type=10, event_id=3418, range_raw=4),
                    make_npc(event_type=1, event_id=3015, range_raw=0)):
            with self.subTest(event_id=npc["event_id"]):
                result = self.classify(npc)
                self.assertEqual(result["status"], "supported")
                self.assertEqual(result["class"], "scripted")
                self.assertFalse(result["eye_candidate"])
                self.assertFalse(result["eye_active"])
                self.assertTrue(result["trainer_id_valid"])
                self.assertIn("script body", result["blocker"])
        for event_id in (6, 10397):
            with self.subTest(other_event_id=event_id):
                result = self.classify(make_npc(event_type=0, event_id=event_id),
                                       work=False)
                self.assertEqual(result["class"], "other")
                self.assertFalse(result["eye_candidate"])
                self.assertFalse(result["trainer_id_valid"])

    def test_invalid_ids_counts_and_defeat_reads_fail_closed(self):
        for event_id in (6, 2999, 3000, 3616, 5616, 0xFFFF):
            with self.subTest(event_id=event_id):
                result = self.classify(make_npc(event_id=event_id, range_raw=1))
                self.assertEqual(result["status"], "unsupported")
                self.assertIsNone(result["eye_candidate"])
        for event_id in (3615, 5615):
            with self.subTest(last_trainer_event_id=event_id):
                result = self.classify(make_npc(event_id=event_id, range_raw=1))
                self.assertEqual(result["class"], "trainer_eye")
                self.assertEqual(result["trainer_id"], 615)
        for count in (True, 1.0, None, 0, 1, -1):
            with self.subTest(count=count):
                result = self.classify(make_npc(range_raw=1), count=count)
                self.assertEqual(result["status"], "unsupported")
                self.assertIn("trainer_count", result["blocker"])
        for work, block_id in ((False, events.EVENT_WORK_BLOCK),
                               (bytes(events.EVENT_WORK_SIZE - 1), events.EVENT_WORK_BLOCK),
                               (bytes(events.EVENT_WORK_SIZE), 0x2C)):
            with self.subTest(work_size=len(work) if work else None, block_id=block_id):
                result = self.classify(make_npc(range_raw=1), work=work, block_id=block_id)
                self.assertEqual(result["status"], "unsupported")
                self.assertIn("defeat flag", result["blocker"])

    def test_raw_npc_and_malformed_npc_boundaries(self):
        result = self.classify(npc_raw(event_type=11, event_id=3263, direction=1, range_raw=3))
        self.assertEqual(result["class"], "trainer_eye")
        self.assertEqual(result["normalized_event_type"], 1)
        self.assertEqual(result["trainer_id"], 263)
        bad_pos = bytearray(npc_raw())
        struct.pack_into("<I", bad_pos, 0x18, 2)
        bad_npcs = (npc_raw()[:-1], bytes(bad_pos), {}, {"event_type": True},
                    {"event_type": 1, "event_id": 3001, "event_flag": 0,
                     "dir_header": 0, "params": []})
        for npc in bad_npcs:
            with self.subTest(npc_type=type(npc).__name__):
                result = self.classify(npc)
                self.assertEqual(result["status"], "unsupported")
                self.assertEqual(result["class"], "unsupported")


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class RomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rom = g5rom._Rom()
        if cls.rom.game_code != "IRAO":
            cls.rom.f.close()
            raise unittest.SkipTest("golden values require Pokémon White (IRAO)")
        cls.headers = g5rom.narc(cls.rom.file(g5rom.FILE_HEADERS))[0]
        cls.encounters = g5rom.narc(cls.rom.file(cls.rom.path("a/1/2/6")))
        cls.event_members = g5rom.narc(cls.rom.file(cls.rom.path("a/1/2/5")))
        cls.trainers = g5rom.narc(cls.rom.file(cls.rom.path("a/0/9/2")))
        cls.work = bytes(events.EVENT_WORK_SIZE)
        cls.set_work = bytes((0xFF,)) * events.EVENT_WORK_SIZE

    @classmethod
    def tearDownClass(cls):
        cls.rom.f.close()

    def test_every_rom_member_and_slot_matches_independent_unpack(self):
        self.assertEqual(len(self.encounters), 112)
        self.assertEqual(collections.Counter(map(len, self.encounters)), {232: 100, 928: 12})
        decoded_rows = 0
        for member, raw in enumerate(self.encounters):
            row_count = len(raw) // enc.ENCOUNTER_BLOCK_SIZE
            for season in range(row_count):
                with self.subTest(member=member, season=season):
                    result = enc.decode_encounter_member(raw, season)
                    self.assertEqual(result["status"], "supported")
                    table = result["value"]
                    decoded_rows += 1
                    base = season * enc.ENCOUNTER_BLOCK_SIZE
                    proven_layout = (
                        ("grass", 0, 12), ("double_grass", 12, 12),
                        ("shaking_grass", 24, 12), ("surf", 36, 5),
                        ("rippling_water", 41, 5), ("fishing", 46, 5),
                        ("rippling_fishing", 51, 5),
                    )
                    for label, start, count in proven_layout:
                        self.assertEqual(len(table["methods"][label]), count)
                        for index in range(count):
                            species_form, minimum, maximum = struct.unpack_from(
                                "<HBB", raw, base + 8 + 4 * (start + index))
                            self.assertEqual(table["methods"][label][index], {
                                "slot": index,
                                "species": species_form & 0x7FF,
                                "form": species_form >> 11,
                                "min_level": minimum,
                                "max_level": maximum,
                            })
        self.assertEqual(decoded_rows, 148)

    def test_every_zone_link_and_sentinel(self):
        linked = set()
        no_table = 0
        for zone in range(len(self.headers) // enc.ZONE_HEADER_SIZE):
            encounter_id = struct.unpack_from(
                "<H", self.headers, zone * enc.ZONE_HEADER_SIZE + enc.ENCOUNT_ID_OFFSET)[0]
            result = enc.zone_encounter(self.headers, self.encounters, zone)
            if encounter_id == 0xFFFF:
                no_table += 1
                self.assertEqual(result["status"], "no_table")
            else:
                linked.add(encounter_id)
                self.assertEqual(result["status"], "supported")
                self.assertEqual(result["encounter_id"], encounter_id)
                self.assertEqual(result["value"]["member_size"], len(self.encounters[encounter_id]))
        self.assertEqual((len(linked), no_table), (112, 315))
        self.assertEqual(linked, set(range(112)))
        self.assertEqual(enc.zone_encounter(self.headers, self.encounters, 317)["encounter_id"], 77)
        self.assertEqual(enc.zone_encounter(self.headers, self.encounters, 319)["encounter_id"], 78)
        self.assertEqual(enc.zone_encounter(self.headers, self.encounters, 321)["encounter_id"], 79)
        self.assertEqual(enc.zone_encounter(self.headers, self.encounters, 291)["status"], "no_table")

    def test_route2_water_and_form_goldens(self):
        route2 = enc.zone_encounter(self.headers, self.encounters, 319)["value"]
        self.assertEqual(list(route2["rates"].values()), [8, 0, 1, 0, 0, 0, 0])
        self.assertEqual(
            [(s["species"], s["form"], s["min_level"], s["max_level"])
             for s in route2["methods"]["grass"]],
            [(504, 0, 4, 4), (506, 0, 4, 4), (504, 0, 5, 5), (506, 0, 5, 5),
             (509, 0, 4, 4), (509, 0, 5, 5), (504, 0, 6, 6), (506, 0, 6, 6),
             (504, 0, 7, 7), (506, 0, 7, 7), (504, 0, 7, 7), (506, 0, 7, 7)])
        self.assertEqual(
            [(s["species"], s["min_level"]) for s in route2["methods"]["shaking_grass"]],
            [(531, level) for level in (4, 4, 5, 5, 6, 7, 7, 7, 7, 7, 7, 7)])
        water = enc.decode_encounter_member(self.encounters[0])["value"]["methods"]
        self.assertEqual(water["surf"][0], {
            "slot": 0, "species": 550, "form": 1, "min_level": 5, "max_level": 15})
        self.assertEqual(water["rippling_water"][0], {
            "slot": 0, "species": 550, "form": 0, "min_level": 5, "max_level": 20})
        self.assertEqual(water["fishing"][1], {
            "slot": 1, "species": 550, "form": 1, "min_level": 35, "max_level": 55})
        self.assertEqual(water["rippling_fishing"][2], {
            "slot": 2, "species": 119, "form": 0, "min_level": 35, "max_level": 70})

    def test_four_row_golden_preserves_season_indices_and_forms(self):
        raw = self.encounters[48]
        expectations = (
            (0, 0, 520, 0, 30),
            (1, 1, 585, 1, 31),
            (2, 1, 585, 2, 31),
            (3, 0, 582, 0, 31),
        )
        for season, slot, species, form, level in expectations:
            with self.subTest(season=season):
                table = enc.decode_encounter_member(raw, season)["value"]
                self.assertEqual(table["season_index"], season)
                self.assertEqual(table["methods"]["grass"][slot], {
                    "slot": slot, "species": species, "form": form,
                    "min_level": level, "max_level": level,
                })
        row3 = enc.decode_encounter_member(raw, 3)["value"]
        self.assertEqual(row3["methods"]["grass"][5]["species"], 613)
        self.assertEqual(row3["methods"]["double_grass"][1], {
            "slot": 1, "species": 586, "form": 3, "min_level": 34, "max_level": 34})

    def test_every_rom_npc_classification_coverage(self):
        counts = collections.Counter()
        total = 0
        for zone in range(len(self.headers) // enc.ZONE_HEADER_SIZE):
            _event_id, raw = events.zone_event_member(self.headers, self.event_members, zone)
            for npc in events.decode_zone_events(raw)["npcs"]:
                result = enc.classify_trainer(npc, self.work, len(self.trainers))
                counts["class:" + result["class"]] += 1
                counts["active"] += result["eye_active"] is True
                counts["spawn_valid"] += result["spawn_flag_valid"] is True
                counts["spawn_eligible"] += result["spawn_eligible"] is True
                counts["spawn_flag_zero"] += npc["event_flag"] == 0
                counts["defeat_valid"] += result["defeat_valid"] is True
                total += 1
                self.assertTrue(result["spawn_flag_valid"])
                self.assertTrue(result["spawn_eligible"])
                if result["class"] == "trainer_eye":
                    self.assertTrue(result["eye_candidate"])
                    self.assertTrue(result["defeat_valid"])
                elif result["class"] == "scripted":
                    self.assertFalse(result["eye_candidate"])
                elif result["class"] == "unsupported":
                    self.assertIsNone(result["eye_candidate"])
                    self.assertTrue(result["blocker"])
        self.assertEqual(total, 2257)
        self.assertEqual(counts, {
            "class:other": 1896, "class:scripted": 95,
            "class:trainer_eye": 260, "class:unsupported": 6,
            "active": 260, "spawn_valid": 2257, "spawn_eligible": 2257,
            "spawn_flag_zero": 1313, "defeat_valid": 355,
        })

    def test_every_rom_npc_with_all_flags_set_coverage(self):
        counts = collections.Counter()
        for zone in range(len(self.headers) // enc.ZONE_HEADER_SIZE):
            _event_id, raw = events.zone_event_member(self.headers, self.event_members, zone)
            for npc in events.decode_zone_events(raw)["npcs"]:
                result = enc.classify_trainer(npc, self.set_work, len(self.trainers))
                counts["class:" + result["class"]] += 1
                counts["active"] += result["eye_active"] is True
                counts["spawn_valid"] += result["spawn_flag_valid"] is True
                counts["spawn_eligible"] += result["spawn_eligible"] is True
                counts["spawn_ineligible"] += result["spawn_eligible"] is False
                counts["spawn_invalid"] += result["spawn_eligible"] is None
                counts["spawn_flag_zero"] += npc["event_flag"] == 0
                counts["defeat_valid"] += result["defeat_valid"] is True
                counts["defeated"] += result["defeated"] == 1
        self.assertEqual(counts, {
            "class:other": 1896, "class:scripted": 95,
            "class:trainer_eye": 260, "class:unsupported": 6,
            "active": 0, "spawn_valid": 2257, "spawn_eligible": 1313,
            "spawn_ineligible": 944, "spawn_invalid": 0, "spawn_flag_zero": 1313,
            "defeat_valid": 355, "defeated": 355,
        })

    def test_rom_spawn_flag_blocks_eye_without_defeat(self):
        def npc_in_zone(zone, event_id):
            _member, raw = events.zone_event_member(self.headers, self.event_members, zone)
            return next(n for n in events.decode_zone_events(raw)["npcs"]
                        if n["event_id"] == event_id)

        npc = npc_in_zone(161, 3221)
        clear = enc.classify_trainer(npc, self.work, len(self.trainers))
        self.assertTrue(clear["eye_active"])
        self.assertEqual((npc["event_flag"], clear["defeat_flag"]), (590, 1641))
        self.assertEqual(clear["spawn_flag_value"], 0)
        self.assertTrue(clear["spawn_eligible"])
        self.assertEqual(clear["defeated"], 0)

        work = bytearray(self.work)
        set_flag(work, 590, 1)
        suppressed = enc.classify_trainer(npc, work, len(self.trainers))
        self.assertFalse(suppressed["eye_active"])
        self.assertEqual(suppressed["spawn_flag_value"], 1)
        self.assertFalse(suppressed["spawn_eligible"])
        self.assertTrue(suppressed["defeat_valid"])
        self.assertEqual(suppressed["defeated"], 0)

        set_flag(work, 590, 0)
        set_flag(work, 1641, 1)
        defeated = enc.classify_trainer(npc, work, len(self.trainers))
        self.assertFalse(defeated["eye_active"])
        self.assertTrue(defeated["spawn_eligible"])
        self.assertEqual(defeated["defeated"], 1)

        route2 = enc.classify_trainer(npc_in_zone(319, 3001), self.set_work,
                                      len(self.trainers))
        self.assertEqual(route2["spawn_flag_value"], 0)
        self.assertTrue(route2["spawn_eligible"])
        self.assertEqual(route2["defeated"], 1)
        self.assertFalse(route2["eye_active"])

    def test_trainer_goldens_and_defeated_boundary(self):
        def npc_in_zone(zone, event_id):
            _member, raw = events.zone_event_member(self.headers, self.event_members, zone)
            return next(n for n in events.decode_zone_events(raw)["npcs"]
                        if n["event_id"] == event_id)

        route2 = enc.classify_trainer(npc_in_zone(319, 3001), self.work, len(self.trainers))
        self.assertEqual(route2["class"], "trainer_eye")
        self.assertEqual((route2["direction"], route2["direction_label"]), (1, "down"))
        self.assertEqual((route2["range"], route2["trainer_id"], route2["defeat_flag"]),
                         (4, 1, 1421))
        self.assertTrue(route2["eye_active"])
        scripted = enc.classify_trainer(npc_in_zone(321, 3015), self.work, len(self.trainers))
        self.assertEqual((scripted["class"], scripted["range"], scripted["trainer_id"]),
                         ("scripted", 0, 15))
        non_eye = enc.classify_trainer(npc_in_zone(153, 3418), self.work, len(self.trainers))
        self.assertEqual((non_eye["class"], non_eye["normalized_event_type"]), ("scripted", 10))
        bad = enc.classify_trainer(npc_in_zone(33, 6), self.work, len(self.trainers))
        self.assertEqual(bad["status"], "unsupported")
        self.assertIn("non-trainer eventId 6", bad["blocker"])

        work = bytearray(self.work)
        set_flag(work, 1421, 1)
        defeated = enc.classify_trainer(npc_in_zone(319, 3001), work, len(self.trainers))
        self.assertEqual(defeated["class"], "trainer_eye")
        self.assertFalse(defeated["eye_active"])
        self.assertEqual(defeated["defeated"], 1)


if __name__ == "__main__":
    unittest.main()
