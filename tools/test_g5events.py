import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5events as e
import g5rom


def npc_record(pos_type=0):
    raw = struct.pack(
        "<10HhhI", 1, 2, 3, 4, 77, 3000, 5, 6, 7, 8, -9, 10, pos_type)
    if pos_type == 0:
        return raw + struct.pack("<HHi", 0xFFFF, 2, -123456)
    return raw + struct.pack("<HHhH", 4, 5, -2, 0)


def trigger_record(pos_type=0):
    raw = struct.pack("<5H", 0x1234, 0x5678, 0x4000, 6, pos_type)
    if pos_type == 0:
        return raw + struct.pack("<HHHHhH", 10, 20, 3, 4, -2, 0)
    return raw + struct.pack("<HHhHHH", 4, 24, -5, 1, 8, 0)


def trainer_record(party_type=0, party_count=1, battle_type=0):
    raw = bytearray(e.TRAINER_RECORD_SIZE)
    raw[:4] = bytes((party_type, 2, battle_type, party_count))
    struct.pack_into("<4H", raw, 4, 1, 2, 3, 4)
    struct.pack_into("<I", raw, 0x0C, 0x12345678)
    raw[0x10], raw[0x11] = 1, 9
    struct.pack_into("<H", raw, 0x12, 0x1234)
    return bytes(raw)


def party_entry(party_type):
    raw = struct.pack("<BBHHH", 250, 0x12, 100, 649, 2)
    if party_type in (2, 3):
        raw += struct.pack("<H", 0x1234)
    if party_type in (1, 3):
        raw += struct.pack("<4H", 1, 2, 3, 4)
    return raw


class ZoneEventTests(unittest.TestCase):
    def test_member_selection_uses_header_event_data_id(self):
        headers = bytearray(2 * e.ZONE_HEADER_SIZE)
        struct.pack_into("<H", headers, e.EVENT_DATA_ID_OFFSET, 1)
        struct.pack_into("<H", headers, e.ZONE_HEADER_SIZE + e.EVENT_DATA_ID_OFFSET, 0)
        members = [b"zero", b"one"]
        self.assertEqual(e.zone_event_member(headers, members, 0), (1, b"one"))
        self.assertEqual(e.zone_event_member(headers, members, 1), (0, b"zero"))
        for zone in (-1, 2, True):
            with self.subTest(zone=zone), self.assertRaises(ValueError):
                e.zone_event_member(headers, members, zone)
        struct.pack_into("<H", headers, e.EVENT_DATA_ID_OFFSET, 2)
        with self.assertRaises(ValueError):
            e.zone_event_member(headers, members, 0)
        with self.assertRaises(ValueError):
            e.zone_event_member(b"bad", members, 0)

    def test_npc_grid_and_rail_unions(self):
        grid = e.decode_npc(npc_record(0))
        self.assertEqual(grid["event_flag"], 77)
        self.assertEqual(grid["event_id"], 3000)
        self.assertEqual(grid["params"], [6, 7, 8])
        self.assertEqual((grid["move_limit_x"], grid["move_limit_z"]), (-9, 10))
        self.assertEqual(grid["position"], {
            "kind": "grid", "x": 0xFFFF, "z": 2, "y": -123456,
        })
        rail = e.decode_npc(npc_record(1))
        self.assertEqual(rail["position"], {
            "kind": "rail", "rail_index": 4, "line_grid": 5, "width_grid": -2,
        })
        for raw in (npc_record(0)[:-1], npc_record(0) + b"\0", npc_record(2)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                e.decode_npc(raw)

    def test_position_trigger_unions_and_work_gate(self):
        grid = e.decode_position_trigger(trigger_record(0))
        self.assertEqual(
            (grid["script_id"], grid["work_value"], grid["work_id"], grid["check_type"]),
            (0x1234, 0x5678, 0x4000, 6),
        )
        for work_id, valid in ((0, True), (6, False), (e.EVENT_WORK_MAX, True),
                               (e.EVENT_WORK_MAX + 1, False)):
            raw = bytearray(trigger_record(0))
            struct.pack_into("<H", raw, 4, work_id)
            self.assertEqual(e.decode_position_trigger(raw)["work_id_valid"], valid)
        self.assertEqual(grid["position"], {
            "kind": "grid", "x": 10, "z": 20, "size_x": 3, "size_z": 4, "y": -2, "spare": 0,
        })
        rail = e.decode_position_trigger(trigger_record(1))
        self.assertEqual(rail["position"], {
            "kind": "rail", "rail_index": 4, "line_grid": 24, "width_grid": -5,
            "line_size": 1, "width_size": 8, "spare": 0,
        })
        for raw in (trigger_record(0)[:-1], trigger_record(0) + b"\0", trigger_record(2)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                e.decode_position_trigger(raw)

    def test_zone_section_offsets_trailing_data_and_truncation(self):
        raw = bytearray(struct.pack("<I4B", 0, 1, 1, 1, 1))
        raw += bytes(e.BG_EVENT_SIZE) + npc_record(0) + bytes(e.CONNECT_SIZE)
        raw += trigger_record(1) + b"script"
        section_end = len(raw) - len(b"script")
        struct.pack_into("<I", raw, 0, section_end - 4)
        decoded = e.decode_zone_events(raw)
        self.assertEqual(decoded["init_offset"], section_end - 4)
        self.assertEqual(decoded["counts"], {"bg": 1, "npc": 1, "connect": 1, "position": 1})
        self.assertEqual(len(decoded["npcs"]), 1)
        self.assertEqual(decoded["triggers"][0]["position"]["kind"], "rail")
        self.assertEqual(decoded["special_scripts"], b"script")
        with self.assertRaises(ValueError):
            e.decode_zone_events(raw[:12])
        with self.assertRaises(ValueError):
            e.decode_zone_events(b"bad")
        bad_offset = bytearray(raw)
        struct.pack_into("<I", bad_offset, 0, 0)
        with self.assertRaises(ValueError):
            e.decode_zone_events(bad_offset)


class TrainerTests(unittest.TestCase):
    def test_all_party_types_use_variable_size_entries(self):
        for party_type, stride in enumerate(e.PARTY_STRIDES):
            with self.subTest(party_type=party_type):
                raw = party_entry(party_type) * 2
                self.assertEqual(len(raw), stride * 2)
                decoded = e.decode_trainer_party(trainer_record(party_type, 2), raw)
                self.assertEqual(decoded["trainer"]["party_count"], 2)
                self.assertEqual(len(decoded["party"]), 2)
                first = decoded["party"][0]
                self.assertEqual(
                    (first["dv"], first["ability"], first["level"], first["species"], first["form"]),
                    (250, 0x12, 100, 649, 2),
                )
                self.assertEqual(first.get("item"), 0x1234 if party_type in (2, 3) else None)
                self.assertEqual(first.get("moves"), [1, 2, 3, 4] if party_type in (1, 3) else None)
        trainer = e.decode_trainer(trainer_record())
        self.assertEqual(trainer["words"], [1, 2, 3, 4])
        self.assertEqual(trainer["word0c"], 0x12345678)
        self.assertTrue(trainer["heal_after"])
        self.assertEqual((trainer["money_rate"], trainer["gift_item"]), (9, 0x1234))

    def test_party_and_trainer_boundaries(self):
        self.assertEqual(e.decode_party(b"", 0, 0), [])
        self.assertEqual(len(e.decode_party(party_entry(3) * 6, 3, 6)), 6)
        for args in ((party_entry(0), 4, 1), (party_entry(0), 0, 7),
                     (party_entry(0)[:-1], 0, 1), (party_entry(0) + b"\0", 0, 1)):
            with self.subTest(args=args[1:]), self.assertRaises(ValueError):
                e.decode_party(*args)
        for raw in (trainer_record(4), trainer_record(0, 1, 4),
                    trainer_record(0, 7), bytes(16)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                e.decode_trainer(raw)


class EventWorkTests(unittest.TestCase):
    def setUp(self):
        self.raw = bytearray(e.EVENT_WORK_SIZE)

    def test_flag_boundaries_and_valid_zero(self):
        self.raw[e.EVENT_FLAG_OFFSET] = 1 << 1
        self.assertEqual(e.read_event_flag(self.raw, 1), {"valid": True, "value": 1})
        self.assertEqual(e.read_event_flag(self.raw, 2), {"valid": True, "value": 0})
        self.raw[0x3E7] = 1 << 7
        self.assertEqual(e.read_event_flag(self.raw, e.EVENT_FLAG_MAX), {"valid": True, "value": 1})
        for flag_id in (0, -1, e.EVENT_FLAG_MAX + 1, True, 1.0):
            with self.subTest(flag_id=flag_id):
                self.assertEqual(e.read_event_flag(self.raw, flag_id), {"valid": False, "value": None})
        self.assertEqual(e.read_event_flag(self.raw[:-1], 1), {"valid": False, "value": None})
        self.assertEqual(e.read_event_flag(self.raw, 1, 0x2C), {"valid": False, "value": None})

    def test_work_boundaries_and_valid_zero(self):
        struct.pack_into("<H", self.raw, 0, 0x1234)
        struct.pack_into("<H", self.raw, 0x27A, 0xABCD)
        self.assertEqual(e.read_event_work(self.raw, e.EVENT_WORK_MIN), {"valid": True, "value": 0x1234})
        self.assertEqual(e.read_event_work(self.raw, e.EVENT_WORK_MAX), {"valid": True, "value": 0xABCD})
        struct.pack_into("<H", self.raw, 2, 0)
        self.assertEqual(e.read_event_work(self.raw, e.EVENT_WORK_MIN + 1), {"valid": True, "value": 0})
        for work_id in (0, e.EVENT_WORK_MIN - 1, e.EVENT_WORK_MAX + 1, True, 16384.0):
            with self.subTest(work_id=work_id):
                self.assertEqual(e.read_event_work(self.raw, work_id), {"valid": False, "value": None})
        self.assertEqual(e.read_event_work(self.raw[:-1], e.EVENT_WORK_MIN), {"valid": False, "value": None})
        self.assertEqual(e.read_event_work(self.raw, e.EVENT_WORK_MIN, 0x2C), {"valid": False, "value": None})

    def test_trainer_event_id_mapping_boundaries(self):
        for event_id, trainer_id in ((3000, 0), (4999, 1999), (5000, 0), (5001, 1), (0xFFFE, 60534)):
            with self.subTest(event_id=event_id):
                self.assertEqual(e.trainer_id_from_event(event_id), {"valid": True, "value": trainer_id})
        for event_id in (-1, 0, 2999, 0xFFFF, 0x10000, True, 3000.0):
            with self.subTest(event_id=event_id):
                self.assertEqual(e.trainer_id_from_event(event_id), {"valid": False, "value": None})

    def test_trainer_eye_defeat_read_is_distinct_and_fail_closed(self):
        result = e.read_trainer_eye(self.raw, 3001, 1, 616)
        self.assertEqual(result, {
            "valid": True, "value": 0, "event_id": 3001, "event_flag": 1,
            "trainer_id": 1, "defeat_flag": 1421,
        })
        defeat_offset = e.EVENT_FLAG_OFFSET + (1421 >> 3)
        self.raw[defeat_offset] |= 1 << (1421 % 8)
        self.assertEqual(e.read_trainer_eye(self.raw, 3001, 1, 616)["value"], 1)
        self.assertEqual(e.read_trainer_eye(self.raw, 5001, 1, 616)["value"], 1)
        self.raw[defeat_offset] &= ~(1 << (1421 % 8))
        self.raw[e.EVENT_FLAG_OFFSET] |= 1 << 1
        self.assertEqual(e.read_trainer_eye(self.raw, 3001, 1, 616)["value"], 0)
        self.assertTrue(e.read_trainer_eye(self.raw, 3615, 1, 616)["valid"])
        for event_id, count in ((2999, 616), (3000, 616), (5000, 616), (0xFFFF, 616),
                                (5616, 616), (4999, 616), (4999, 2000)):
            with self.subTest(event_id=event_id, count=count):
                result = e.read_trainer_eye(self.raw, event_id, 1, count)
                self.assertFalse(result["valid"])
                self.assertIsNone(result["value"])
        self.assertIsNone(e.read_trainer_eye(self.raw[:-1], 3001, 1, 616)["value"])
        self.assertIsNone(e.read_trainer_eye(self.raw, 3001, 1, 616, 0x2C)["value"])


class FakeEventWorkRam:
    def __init__(self, words, blobs):
        self.words = words
        self.blobs = blobs

    def u32(self, address):
        return self.words[address]

    def bytes(self, address, size):
        raw = self.blobs[address]
        if len(raw) != size:
            raise ValueError("wrong block size")
        return raw


class EventWorkRamTests(unittest.TestCase):
    def setUp(self):
        self.save_global = 0x1000
        self.save_control = 0x1100
        self.main_save = 0x2000
        self.table = 0x3000
        self.svwk = 0x4000
        self.layout = 0x5000
        self.system_global = 0x6000
        self.game_system = 0x6100
        self.game_data = 0x7000
        self.event_work = 0x9000
        entry = self.layout + e.EVENT_WORK_BLOCK * 12
        self.entry = entry
        self.words = {
            self.save_global: self.save_control,
            self.save_control + 0x10: self.main_save,
            self.main_save + 0x2C: self.table,
            self.main_save + 0x34: self.svwk,
            self.table + 0x14: self.layout,
            entry: e.EVENT_WORK_BLOCK,
            entry + 4: e.EVENT_WORK_BLOCK_SIZE,
            entry + 8: self.event_work - self.svwk,
            self.system_global: self.game_system,
            self.game_system + 0x1C: self.game_data,
            self.game_data + 0x1AC: self.event_work,
        }
        self.raw = bytearray(e.EVENT_WORK_BLOCK_SIZE)

    def read(self):
        ram = FakeEventWorkRam(self.words, {self.event_work: self.raw})
        return e.read_event_work_block(
            ram, save_control_address=self.save_global,
            game_system_address=self.system_global)

    def test_dual_chain_and_aligned_block_validate(self):
        result = self.read()
        self.assertTrue(result["valid"])
        self.assertEqual(result["address"], self.event_work)
        self.assertEqual(result["crosscheck_address"], self.event_work)
        self.assertEqual(result["raw"], self.raw)
        self.assertEqual(e.read_event_flag(result["raw"], 1), {"valid": True, "value": 0})

    def test_crosscheck_mismatch_fails_closed(self):
        self.words[self.game_data + 0x1AC] = self.event_work + 4
        result = self.read()
        self.assertFalse(result["valid"])
        self.assertIsNone(result["raw"])

    def test_unaligned_metadata_and_nonzero_padding_fail_closed(self):
        self.words[self.entry + 4] = e.EVENT_WORK_SIZE
        self.assertFalse(self.read()["valid"])
        self.words[self.entry + 4] = e.EVENT_WORK_BLOCK_SIZE
        self.raw[-1] = 1
        self.assertFalse(self.read()["valid"])
        self.assertEqual(e.read_event_flag(self.raw, 1), {"valid": False, "value": None})


class RomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rom = g5rom._Rom()
        cls.headers = g5rom.narc(cls.rom.file(g5rom.FILE_HEADERS))[0]
        cls.members = g5rom.narc(cls.rom.file(cls.rom.path("a/1/2/5")))
        cls.records = g5rom.narc(cls.rom.file(cls.rom.path("a/0/9/2")))
        cls.parties = g5rom.narc(cls.rom.file(cls.rom.path("a/0/9/3")))

    @classmethod
    def tearDownClass(cls):
        cls.rom.f.close()

    def test_all_zone_event_members_decode(self):
        totals = {"npcs": 0, "triggers": 0, "rail_npcs": 0, "rail_triggers": 0, "invalid_work_gates": 0}
        for zone in range(len(self.headers) // e.ZONE_HEADER_SIZE):
            event_id, raw = e.zone_event_member(self.headers, self.members, zone)
            self.assertEqual(event_id, struct.unpack_from("<H", self.headers, zone * 0x30 + 0x16)[0])
            decoded = e.decode_zone_events(raw)
            totals["npcs"] += len(decoded["npcs"])
            totals["triggers"] += len(decoded["triggers"])
            totals["rail_npcs"] += sum(n["position"]["kind"] == "rail" for n in decoded["npcs"])
            totals["rail_triggers"] += sum(t["position"]["kind"] == "rail" for t in decoded["triggers"])
            totals["invalid_work_gates"] += sum(not t["work_id_valid"] for t in decoded["triggers"])
        self.assertEqual(totals, {
            "npcs": 2257, "triggers": 373, "rail_npcs": 40, "rail_triggers": 10, "invalid_work_gates": 65,
        })

    def test_castelia_rail_golden(self):
        event_id, raw = e.zone_event_member(self.headers, self.members, 28)
        decoded = e.decode_zone_events(raw)
        self.assertEqual(event_id, 28)
        self.assertEqual(decoded["npcs"][0]["position"], {
            "kind": "rail", "rail_index": 4, "line_grid": 4, "width_grid": -2,
        })
        self.assertEqual(decoded["npcs"][0]["event_id"], 9)
        trigger = decoded["triggers"][0]
        self.assertEqual((trigger["script_id"], trigger["work_value"], trigger["work_id"]), (19, 1, 0x40AD))
        self.assertEqual(trigger["position"], {
            "kind": "rail", "rail_index": 4, "line_grid": 24, "width_grid": -5,
            "line_size": 1, "width_size": 8, "spare": 0,
        })

    def test_all_non_null_trainer_parties_decode(self):
        party_types = set()
        for trainer_id in range(1, len(self.records)):
            decoded = e.decode_trainer_party(self.records[trainer_id], self.parties[trainer_id])
            party_types.add(decoded["trainer"]["party_type"])
            self.assertEqual(len(decoded["party"]), decoded["trainer"]["party_count"])
        self.assertEqual(party_types, {0, 1, 2, 3})
        with self.assertRaises(ValueError):
            e.decode_trainer_party(self.records[0], self.parties[0])

    def test_trainer_eye_rom_id_bounds(self):
        _event_id, raw = e.zone_event_member(self.headers, self.members, 319)
        npc = next(n for n in e.decode_zone_events(raw)["npcs"] if n["event_id"] == 3001)
        result = e.read_trainer_eye(bytes(e.EVENT_WORK_SIZE), npc["event_id"], npc["event_flag"], len(self.records))
        self.assertEqual((result["valid"], result["value"], result["trainer_id"], result["defeat_flag"]),
                         (True, 0, 1, 1421))
        for event_id in (3000, 5000, 3000 + len(self.records), 5000 + len(self.records)):
            with self.subTest(event_id=event_id):
                result = e.read_trainer_eye(bytes(e.EVENT_WORK_SIZE), event_id, 0, len(self.records))
                self.assertFalse(result["valid"])
                self.assertIsNone(result["value"])

    def test_trainer_golden_covers_every_party_type(self):
        expected = {
            1: (0, 7, 504, None, None),
            11: (1, 12, 506, None, [44, 526, 0, 0]),
            56: (2, 14, 498, 155, None),
            542: (3, 75, 510, 0, [389, 400, 252, 447]),
        }
        for trainer_id, (party_type, level, species, item, moves) in expected.items():
            with self.subTest(trainer_id=trainer_id):
                decoded = e.decode_trainer_party(self.records[trainer_id], self.parties[trainer_id])
                first = decoded["party"][0]
                self.assertEqual(decoded["trainer"]["party_type"], party_type)
                self.assertEqual((first["level"], first["species"]), (level, species))
                self.assertEqual(first.get("item"), item)
                self.assertEqual(first.get("moves"), moves)


if __name__ == "__main__":
    unittest.main()
