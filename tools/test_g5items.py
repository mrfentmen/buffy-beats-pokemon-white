import hashlib
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5capture
import g5items as items
import g5rom

ROM_PATH = os.path.join(ROOT, "rom", "white.nds")
ROM_SHA256 = "b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6"
EMPTY_IDS = (0, 113, 114, 115, 126)
EXPECTED_BALL_IDS = tuple(range(1, 17)) + tuple(range(492, 501)) + (576,)
EXPECTED_BATTLE_BALL_IDS = tuple(range(1, 17)) + (576,)

# id: (ROM name, price, battle-pocket byte), read from the White ROM.
BALL_GOLDEN = {
    1: ("Master Ball", 0, 1),
    2: ("Ultra Ball", 1200, 1),
    3: ("Great Ball", 600, 1),
    4: ("Poké Ball", 200, 1),
    5: ("Safari Ball", 0, 1),
    6: ("Net Ball", 1000, 1),
    7: ("Dive Ball", 1000, 1),
    8: ("Nest Ball", 1000, 1),
    9: ("Repeat Ball", 1000, 1),
    10: ("Timer Ball", 1000, 1),
    11: ("Luxury Ball", 1000, 1),
    12: ("Premier Ball", 200, 1),
    13: ("Dusk Ball", 1000, 1),
    14: ("Heal Ball", 300, 1),
    15: ("Quick Ball", 1000, 1),
    16: ("Cherish Ball", 200, 1),
    492: ("Fast Ball", 300, 0),
    493: ("Level Ball", 300, 0),
    494: ("Lure Ball", 300, 0),
    495: ("Heavy Ball", 300, 0),
    496: ("Love Ball", 300, 0),
    497: ("Friend Ball", 300, 0),
    498: ("Moon Ball", 300, 0),
    499: ("Sport Ball", 300, 0),
    500: ("Park Ball", 0, 0),
    576: ("Dream Ball", 0, 1),
}


def make_record(price_x10=1, pocket=0, item_type=2, battle=0):
    raw = bytearray(items.RECORD_SIZE)
    struct.pack_into("<H", raw, 0x00, price_x10)
    struct.pack_into("<H", raw, 0x08, (pocket << 7) | (battle << 11))
    raw[0x0D] = item_type
    return bytes(raw)


def battle_byte(raw):
    return (struct.unpack_from("<H", raw, 0x08)[0] >> 11) & 0x1F


def encode_name_bank(names, terminate=True):
    """Build the attested one-language message layout for synthetic tests."""
    names = tuple(names)
    descriptors = bytearray()
    payload = bytearray()
    for index, name in enumerate(names):
        units = [ord(char) for char in name]
        if terminate:
            units.append(0xFFFF)
        offset = 4 + len(names) * 8 + len(payload)
        descriptors.extend(struct.pack("<IHH", offset, len(units), 0x60))
        key = ((index + 3) * 0x2983) & 0xFFFF
        for unit in units:
            payload.extend(struct.pack("<H", unit ^ key))
            key = ((key << 3) | (key >> 13)) & 0xFFFF
    section = (struct.pack("<I", 4 + len(names) * 8 + len(payload)) +
               descriptors + payload)
    header = struct.pack("<HHII", 1, len(names), len(section), 0) + struct.pack("<I", 16)
    return header + section


def simple_table():
    records = [make_record() for _ in range(items.ITEM_COUNT)]
    names = tuple("Item %d" % item_id for item_id in range(items.ITEM_COUNT))
    battle = bytes(battle_byte(raw) for raw in records)
    return items.ItemTable(records, names, battle)


class RecordDecodeTests(unittest.TestCase):
    def test_price_boundaries_and_every_pocket(self):
        for pocket, name in enumerate(items.POCKET_NAMES):
            with self.subTest(pocket=pocket):
                row = items.decode_record(100, make_record(30, pocket, 4, 1),
                                          "Synthetic", 1)
                self.assertTrue(row["supported"])
                self.assertEqual((row["price"], row["pocket"], row["pocket_id"]),
                                 (300, name, pocket))
                self.assertEqual(row["max_stack"], 999)
                self.assertTrue(row["is_ball"])
                self.assertTrue(row["is_battle_ball"])
        for price_x10, expected in ((0, 0), (0xFFFF, 655350)):
            with self.subTest(price_x10=price_x10):
                row = items.decode_record(100, make_record(price_x10), "Synthetic", 0)
                self.assertEqual(row["price"], expected)

    def test_machine_stack_boundaries(self):
        expected = {
            327: 999, 328: 1, 425: 1, 426: 999,
            617: 999, 618: 1, 620: 1, 621: 999,
        }
        for item_id, max_stack in expected.items():
            with self.subTest(item_id=item_id):
                row = items.decode_record(item_id, make_record(), "Synthetic", 0)
                self.assertEqual(row["machine"], max_stack == 1)
                self.assertEqual(row["max_stack"], max_stack)

    def test_empty_sentinel_withholds_shop_fields(self):
        for item_id, name in ((0, "None"), (113, "???")):
            with self.subTest(item_id=item_id):
                row = items.decode_record(item_id, bytes(items.RECORD_SIZE), name, 0)
                self.assertFalse(row["supported"])
                self.assertTrue(row["empty"])
                self.assertEqual(row["name_raw"], name)
                self.assertIsNone(row["name"])
                for field in ("price", "pocket", "pocket_id", "max_stack"):
                    self.assertIsNone(row[field])
                self.assertIn("empty 36-byte sentinel record", row["blocker"])

    def test_invalid_pocket_and_battle_mismatch_block(self):
        for pocket in (5, 15):
            with self.subTest(pocket=pocket):
                row = items.decode_record(100, make_record(pocket=pocket), "Synthetic", 0)
                self.assertFalse(row["supported"])
                self.assertIn("pocket id %d" % pocket, row["blocker"])
                self.assertIsNone(row["max_stack"])
        row = items.decode_record(100, make_record(battle=1), "Synthetic", 0)
        self.assertFalse(row["supported"])
        self.assertIn("selector 13 is 1, a/2/3/2 is 0", row["blocker"])
        self.assertIsNone(row["price"])
        row = items.decode_record(100, make_record(), "Synthetic", None)
        self.assertFalse(row["supported"])
        self.assertIn("invalid a/2/3/2 battle-pocket record None", row["blocker"])

    def test_placeholder_name_does_not_block_proven_numeric_fields(self):
        row = items.decode_record(120, make_record(), "???", 0)
        self.assertTrue(row["supported"])
        self.assertIsNone(row["name"])
        self.assertEqual(row["name_raw"], "???")
        self.assertIn("placeholder", row["name_blocker"])
        self.assertEqual((row["price"], row["pocket"], row["max_stack"]),
                         (10, "items", 999))

    def test_malformed_record_boundaries_raise(self):
        for size in (0, 35, 37):
            with self.subTest(size=size), self.assertRaises(ValueError):
                items.decode_record(1, bytes(size), "Bad", 0)
        for item_id in (-1, 627, True, 1.5, "1"):
            with self.subTest(item_id=item_id), self.assertRaises(ValueError):
                items.decode_record(item_id, make_record(), "Bad", 0)
        with self.assertRaisesRegex(ValueError, "not bytes-like"):
            items.decode_record(1, 36, "Bad", 0)
        with self.assertRaisesRegex(ValueError, "must be an int"):
            items.is_machine_item(328.0)


class NameDecodeTests(unittest.TestCase):
    def test_cipher_unicode_placeholders_and_last_id(self):
        names = ["Item %d" % index for index in range(items.ITEM_COUNT)]
        names[0] = "None"
        names[4] = "Poké Ball"
        names[113] = "???"
        names[626] = "Xtransceiver"
        decoded = items.decode_names(encode_name_bank(names))
        self.assertEqual(decoded, tuple(names))
        self.assertEqual((decoded[0], decoded[4], decoded[113], decoded[626]),
                         ("None", "Poké Ball", "???", "Xtransceiver"))

    def test_bad_header_count_and_bounds_raise(self):
        names = ["Item %d" % index for index in range(items.ITEM_COUNT)]
        raw = encode_name_bank(names)
        for malformed in (b"", raw[:15], raw[:-1], 16):
            with self.subTest(size=len(malformed) if not isinstance(malformed, int) else malformed), \
                    self.assertRaises(ValueError):
                items.decode_names(malformed)
        wrong_count = encode_name_bank(names[:-1])
        with self.assertRaisesRegex(ValueError, "626 entries, expected 627"):
            items.decode_names(wrong_count)
        wrong_language = bytearray(raw)
        struct.pack_into("<H", wrong_language, 0, 2)
        with self.assertRaisesRegex(ValueError, "2 languages"):
            items.decode_names(wrong_language)
        bad_offset = bytearray(raw)
        struct.pack_into("<I", bad_offset, 20, 0xFFFFFFFF)
        with self.assertRaisesRegex(ValueError, "invalid offset/length"):
            items.decode_names(bad_offset)

    def test_missing_terminator_and_control_code_raise(self):
        names = ["Item %d" % index for index in range(items.ITEM_COUNT)]
        with self.assertRaisesRegex(ValueError, "trailing terminator"):
            items.decode_names(encode_name_bank(names, terminate=False))
        names[1] = "Bad\uF000"
        with self.assertRaisesRegex(ValueError, "unsupported control code"):
            items.decode_names(encode_name_bank(names))


class ItemTableTests(unittest.TestCase):
    def test_every_id_and_defensive_copies(self):
        table = simple_table()
        rows = table.all()
        self.assertEqual(len(table), 627)
        self.assertEqual(len(rows), 627)
        self.assertEqual(tuple(row["id"] for row in rows), tuple(range(627)))
        self.assertEqual(table.supported_count, 627)
        self.assertEqual(table.unsupported_ids, ())
        changed = table.lookup(4)
        changed["price"] = -1
        changed["max_stack"] = 1
        self.assertEqual(table.lookup(4)["price"], 10)
        self.assertEqual(table.lookup(4)["max_stack"], 999)

    def test_lookup_type_and_range_blockers(self):
        table = simple_table()
        for item_id in (-1, 627, True, 1.5, "4"):
            with self.subTest(item_id=item_id):
                row = table.lookup(item_id)
                self.assertFalse(row["supported"])
                self.assertTrue(row["blocker"])
                self.assertIsNone(row["pocket"])
                self.assertIsNone(row["max_stack"])
        self.assertIn("outside 0..626", table.lookup(627)["blocker"])
        self.assertIn("must be an int", table.lookup(True)["blocker"])

    def test_table_count_and_record_size_validation(self):
        records = [make_record() for _ in range(items.ITEM_COUNT)]
        names = tuple("Item" for _ in range(items.ITEM_COUNT))
        battle = bytes(items.ITEM_COUNT)
        for args in ((records[:-1], names, battle),
                     (records, names[:-1], battle),
                     (records, names, battle[:-1])):
            with self.subTest(counts=tuple(map(len, args))), self.assertRaises(ValueError):
                items.ItemTable(*args)
        records[0] = bytes(35)
        with self.assertRaisesRegex(ValueError, "35 bytes, expected 36"):
            items.ItemTable(records, names, battle)

    def test_ball_type_and_battle_flag_are_independent(self):
        records = [make_record() for _ in range(items.ITEM_COUNT)]
        records[1] = make_record(item_type=4, battle=0)
        records[2] = make_record(item_type=2, battle=1)
        records[3] = make_record(item_type=4, battle=1)
        names = tuple("Item %d" % index for index in range(items.ITEM_COUNT))
        battle = bytes(battle_byte(raw) for raw in records)
        table = items.ItemTable(records, names, battle)
        self.assertEqual(table.ball_ids, (1, 3))
        self.assertEqual(table.battle_ball_ids, (3,))
        self.assertEqual(tuple(row["id"] for row in table.all() if row["is_battle_ball"]),
                         (2, 3))
        self.assertEqual((table.ball_count, table.battle_ball_count), (2, 1))
        self.assertEqual(table.battle_pocket_counts, {0: 625, 1: 2})

    def test_empty_record_remains_in_explicit_coverage(self):
        records = [make_record() for _ in range(items.ITEM_COUNT)]
        records[0] = bytes(items.RECORD_SIZE)
        names = ["Item %d" % index for index in range(items.ITEM_COUNT)]
        names[0] = "None"
        battle = bytes(battle_byte(raw) for raw in records)
        table = items.ItemTable(records, names, battle)
        self.assertEqual(len(table.all()), 627)
        self.assertEqual(table.supported_count, 626)
        self.assertEqual(table.unsupported_ids, (0,))
        self.assertTrue(table.lookup(0)["empty"])
        self.assertEqual(table.lookup(0)["name_raw"], "None")


@unittest.skipUnless(os.path.exists(ROM_PATH), "local White ROM is required")
class OfflineRomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = items.load(ROM_PATH)

    def assert_metadata(self, item_id, name, price, pocket, pocket_id,
                        max_stack, item_type, battle):
        row = self.table.lookup(item_id)
        self.assertTrue(row["supported"], row["blocker"])
        self.assertEqual((row["name"], row["name_raw"]), (name, name))
        self.assertEqual((row["price"], row["pocket"], row["pocket_id"]),
                         (price, pocket, pocket_id))
        self.assertEqual(row["max_stack"], max_stack)
        self.assertEqual((row["item_type"], row["battle_pockets"],
                          row["battle_pocket_record"]), (item_type, battle, battle))
        return row

    def test_rom_identity_and_archive_shape(self):
        digest = hashlib.sha256()
        with open(ROM_PATH, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        self.assertEqual(digest.hexdigest(), ROM_SHA256)
        rom = g5rom._Rom(ROM_PATH)
        try:
            self.assertEqual(rom.game_code, "IRAO")
            records = g5rom.narc(rom.file(rom.path(items.ITEM_ARCHIVE)))
            banks = g5rom.narc(rom.file(rom.path(items.NAME_ARCHIVE)))
            battle_data = rom.file(rom.path(items.BATTLE_ARCHIVE))
        finally:
            rom.f.close()
        self.assertEqual(len(records), 627)
        self.assertTrue(all(len(raw) == 36 for raw in records))
        self.assertEqual(struct.unpack_from("<H", banks[items.NAME_MEMBER], 2)[0], 627)
        self.assertIn(b"battle_pocket.dat", battle_data)
        battle = g5rom.narc(battle_data)
        self.assertEqual(len(battle), 1)
        self.assertEqual(len(battle[0]), 627)

    def test_every_id_has_explicit_supported_or_blocked_result(self):
        rows = self.table.all()
        self.assertEqual(tuple(row["id"] for row in rows), tuple(range(627)))
        self.assertEqual(self.table.unsupported_ids, EMPTY_IDS)
        self.assertEqual(self.table.supported_count, 622)
        self.assertEqual(self.table.name_count, 606)
        for row in rows:
            with self.subTest(item_id=row["id"]):
                if row["supported"]:
                    self.assertIs(type(row["price"]), int)
                    self.assertGreaterEqual(row["price"], 0)
                    self.assertIn(row["pocket"], items.POCKET_NAMES)
                    self.assertEqual(row["pocket_id"],
                                     items.POCKET_NAMES.index(row["pocket"]))
                    self.assertEqual(row["max_stack"], 1 if row["machine"] else 999)
                    self.assertEqual(row["battle_pockets"], row["battle_pocket_record"])
                else:
                    self.assertTrue(row["blocker"])
                    for field in ("price", "pocket", "pocket_id", "max_stack"):
                        self.assertIsNone(row[field])
                if row["name"] is None:
                    self.assertTrue(row["name_blocker"])
                else:
                    self.assertIsNone(row["name_blocker"])

    def test_sentinels_placeholders_and_last_record_are_preserved(self):
        for item_id in EMPTY_IDS:
            with self.subTest(item_id=item_id):
                row = self.table.lookup(item_id)
                self.assertFalse(row["supported"])
                self.assertTrue(row["empty"])
                self.assertEqual(row["name_raw"], "None" if item_id == 0 else "???")
                self.assertIn("empty 36-byte sentinel record", row["blocker"])
        for item_id in (120, 426, 427, 622):
            with self.subTest(placeholder=item_id):
                row = self.table.lookup(item_id)
                self.assertTrue(row["supported"])
                self.assertIsNone(row["name"])
                self.assertEqual(row["name_raw"], "???")
        last = self.table.lookup(626)
        self.assertTrue(last["supported"])
        self.assertEqual((last["name"], last["pocket"], last["max_stack"]),
                         ("Xtransceiver", "key_items", 999))

    def test_medicine_and_key_item_goldens(self):
        self.assert_metadata(17, "Potion", 300, "medicine", 1, 999, 0, 4)
        self.assert_metadata(23, "Full Restore", 3000, "medicine", 1, 999, 0, 12)
        self.assert_metadata(442, "Town Map", 0, "key_items", 4, 999, 0, 0)
        self.assert_metadata(621, "Xtransceiver", 0, "key_items", 4, 999, 0, 0)

    def test_tm_hm_goldens_and_machine_boundaries(self):
        for item_id, name, price in (
                (328, "TM01", 10000), (419, "TM92", 10000),
                (420, "HM01", 0), (425, "HM06", 0),
                (618, "TM93", 10000), (619, "TM94", 10000),
                (620, "TM95", 10000)):
            with self.subTest(item_id=item_id):
                row = self.assert_metadata(item_id, name, price, "tmhm", 2, 1, 0, 0)
                self.assertTrue(row["machine"])
        expected_machine = set(range(328, 426)) | set(range(618, 621))
        rows = self.table.all()
        self.assertEqual({row["id"] for row in rows if row["supported"] and row["machine"]},
                         expected_machine)
        self.assertEqual({row["id"] for row in rows if row["supported"] and
                          row["pocket"] == "tmhm"}, expected_machine)
        self.assertTrue(all(row["max_stack"] == 999 for row in rows
                            if row["supported"] and not row["machine"]))
        self.assert_metadata(327, "Razor Fang", 2100, "items", 0, 999, 1, 0)
        boundary = self.table.lookup(426)
        self.assertEqual((boundary["name"], boundary["price"], boundary["pocket"],
                          boundary["max_stack"]), (None, 0, "items", 999))
        self.assert_metadata(617, "Dark Stone", 0, "key_items", 4, 999, 0, 0)

    def test_all_capture_balls_and_current_id_list_cross_check(self):
        self.assertEqual(tuple(BALL_GOLDEN), EXPECTED_BALL_IDS)
        self.assertEqual(self.table.ball_ids, EXPECTED_BALL_IDS)
        self.assertEqual(self.table.ball_ids, g5capture.BALL_IDS)
        self.assertEqual(self.table.ball_count, 26)
        for item_id, (name, price, battle) in BALL_GOLDEN.items():
            with self.subTest(item_id=item_id, name=name):
                row = self.assert_metadata(item_id, name, price, "items", 0, 999, 4, battle)
                self.assertTrue(row["is_ball"])
                self.assertEqual(row["is_battle_ball"], bool(battle & 1))
        self.assertEqual(self.table.battle_ball_ids, EXPECTED_BATTLE_BALL_IDS)
        self.assertEqual(self.table.battle_ball_ids, tuple(range(1, 17)) + (576,))
        self.assertEqual(self.table.battle_ball_count, 17)
        self.assertTrue(set(self.table.battle_ball_ids) < set(self.table.ball_ids))

    def test_related_battle_record_and_type_census(self):
        self.assertEqual(self.table.battle_pocket_counts,
                         {0: 558, 1: 17, 2: 11, 4: 20, 8: 20, 12: 1})
        self.assertEqual(sum(self.table.battle_pocket_counts.values()), 627)
        type_counts = {}
        for row in self.table.all():
            self.assertEqual(row["battle_pockets"], row["battle_pocket_record"])
            type_counts[row["item_type"]] = type_counts.get(row["item_type"], 0) + 1
        self.assertEqual(type_counts, {0: 293, 1: 149, 2: 112, 3: 35, 4: 26, 5: 12})
        self.assertTrue(all(self.table.lookup(item_id)["is_ball"]
                            for item_id in self.table.battle_ball_ids))

    def test_module_lookup_api_uses_the_same_table(self):
        self.assertEqual(items.lookup(4, ROM_PATH), self.table.lookup(4))
        blocked = items.lookup(627, ROM_PATH)
        self.assertFalse(blocked["supported"])
        self.assertIn("outside 0..626", blocked["blocker"])
        self.assertIsNone(blocked["max_stack"])


if __name__ == "__main__":
    unittest.main()
