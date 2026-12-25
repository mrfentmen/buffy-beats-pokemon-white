"""Independent full-inventory checks for g5items and its shop boundaries.

The ROM oracle below reads archives and decodes names separately from the
production item decoder. No existing item test module or live input is used.
"""

import collections
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402  (must precede project imports)
import g5capture  # noqa: E402
import g5items  # noqa: E402
import g5rom  # noqa: E402
import g5shop  # noqa: E402

ROM_PATH = os.path.join(ROOT, "rom", "white.nds")
ORACLE_COUNT = 627
ORACLE_POCKETS = ("items", "medicine", "tmhm", "berries", "key_items")
ORACLE_PLACEHOLDERS = frozenset(("", "???", "None"))
EXPECTED_EMPTY = (0, 113, 114, 115, 126)
EXPECTED_PLACEHOLDERS = (
    0, 113, 114, 115, 120, 121, 122, 123, 124, 125, 126,
    127, 128, 129, 130, 131, 132, 133, 426, 427, 622,
)


def oracle_machine(item_id):
    return 0x148 <= item_id <= 0x1A9 or 0x26A <= item_id <= 0x26C


def oracle_pocket(raw):
    return (struct.unpack_from("<H", raw, 0x08)[0] >> 7) & 0xF


def oracle_battle(raw):
    return (struct.unpack_from("<H", raw, 0x08)[0] >> 11) & 0x1F


def oracle_decode_names(raw):
    """Independent decode of the valid White name bank, including placeholders."""
    if len(raw) < 16:
        raise AssertionError("short name bank")
    languages, count = struct.unpack_from("<HH", raw, 0)
    if (languages, count) != (1, ORACLE_COUNT):
        raise AssertionError("unexpected name-bank shape")
    section_size = struct.unpack_from("<I", raw, 4)[0]
    section = struct.unpack_from("<I", raw, 12)[0]
    if section + section_size != len(raw):
        raise AssertionError("name-bank bounds disagree")
    table_end = section + 4 + count * 8
    names = []
    for index in range(count):
        offset, length, _reserved = struct.unpack_from(
            "<IHH", raw, section + 4 + index * 8)
        start = section + offset
        end = start + length * 2
        if length < 1 or start < table_end or end > len(raw):
            raise AssertionError("bad name descriptor %d" % index)
        key = ((index + 3) * 0x2983) & 0xFFFF
        plain = []
        for position in range(start, end, 2):
            encrypted = struct.unpack_from("<H", raw, position)[0]
            plain.append(encrypted ^ key)
            key = (((key & 0xE000) >> 13) | ((key << 3) & 0xFFFF)) & 0xFFFF
        if plain[-1] != 0xFFFF or 0xFFFF in plain[:-1]:
            raise AssertionError("bad name terminator %d" % index)
        names.append("".join(chr(unit) for unit in plain[:-1]))
    return tuple(names)


def synthetic_record(price_x10=1, pocket=0, item_type=2, battle=0):
    raw = bytearray(36)
    struct.pack_into("<H", raw, 0, price_x10)
    struct.pack_into("<H", raw, 8, (pocket << 7) | (battle << 11))
    raw[13] = item_type
    return bytes(raw)


def synthetic_inputs():
    records = [synthetic_record() for _ in range(ORACLE_COUNT)]
    names = ["Item %d" % item_id for item_id in range(ORACLE_COUNT)]
    battle = [0] * ORACLE_COUNT
    return records, names, battle


def make_shop(item_id, price, amount, *, kind="money", tm=False):
    if kind not in ("money", "battle_points"):
        raise ValueError("bad synthetic currency")
    shop = {
        "task_state": 4,
        "shop_state": 1,
        "items": [{"id": item_id, "price": price}],
        "item_count": 1,
        "is_tm_shop": tm,
        "uses_battle_points": kind == "battle_points",
        "currency": {"kind": kind, "amount": amount},
    }
    shop[kind] = amount
    return shop


def make_bag(rows=()):
    bag = {pocket: [] for pocket in ORACLE_POCKETS}
    for pocket, slot, item_id, quantity in rows:
        bag[pocket].append({"slot": slot, "id": item_id, "qty": quantity})
    return bag


def metadata_affordable(row, shop, bag):
    """Exercise g5shop only with explicit, matching, supported metadata."""
    if type(row) is not dict or row.get("supported") is not True:
        blocker = row.get("blocker") if type(row) is dict else "missing metadata row"
        raise ValueError("item metadata blocked: %s" % blocker)
    if row.get("id") != shop["items"][0]["id"]:
        raise ValueError("item metadata id mismatch")
    pocket = row.get("pocket")
    if pocket not in g5shop.POCKET_LAYOUT:
        raise ValueError("item metadata pocket missing")
    max_stack = row.get("max_stack")
    if type(max_stack) is not int:
        raise ValueError("item metadata max_stack missing")
    return g5shop.affordable_quantity(
        shop, bag, pocket=pocket, row_index=0, max_stack=max_stack)


class RomInventoryOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rom = g5rom._Rom(ROM_PATH)
        try:
            cls.game_code = rom.game_code
            item_archive = rom.file(rom.path("a/0/2/4"))
            name_archive = rom.file(rom.path("a/0/0/2"))
            cls.battle_archive = rom.file(rom.path("a/2/3/2"))
        finally:
            rom.f.close()
        cls.records = g5rom.narc(item_archive)
        cls.name_banks = g5rom.narc(name_archive)
        cls.name_bank = cls.name_banks[0x36]
        cls.battle_files = g5rom.narc(cls.battle_archive)
        cls.battle = cls.battle_files[0]
        cls.names = oracle_decode_names(cls.name_bank)
        cls.table = g5items.load(ROM_PATH)
        cls.rows = cls.table.all()

    def test_production_table_matches_independent_raw_rebuild(self):
        self.assertEqual(self.game_code, "IRAO")
        self.assertEqual(len(self.records), ORACLE_COUNT)
        self.assertTrue(all(len(raw) == 36 for raw in self.records))
        self.assertEqual(len(self.battle_files), 1)
        self.assertEqual(len(self.battle), ORACLE_COUNT)
        rebuilt = g5items.ItemTable(self.records, self.names, self.battle)
        self.assertEqual(self.rows, rebuilt.all())

    def test_id_boundaries_and_no_out_of_range_clamping(self):
        self.assertEqual(tuple(row["id"] for row in self.rows), tuple(range(627)))
        self.assertFalse(self.table.lookup(0)["supported"])
        self.assertTrue(self.table.lookup(1)["supported"])
        self.assertTrue(self.table.lookup(626)["supported"])
        for item_id in (0, 1, 626):
            with self.subTest(boundary=item_id):
                self.assertEqual(g5items.lookup(item_id, ROM_PATH),
                                 self.table.lookup(item_id))
        for bad_id in (-1, 627, 628, None, False, True, 1.0, "1"):
            with self.subTest(bad_id=bad_id):
                for row in (self.table.lookup(bad_id), g5items.lookup(bad_id, ROM_PATH)):
                    self.assertFalse(row["supported"])
                    self.assertTrue(row["blocker"])
                    for field in ("price", "pocket", "pocket_id", "max_stack"):
                        self.assertIsNone(row[field])
        self.assertNotEqual(self.table.lookup(627)["blocker"],
                            self.table.lookup(0)["blocker"])

    def test_every_id_matches_raw_price_pocket_stack_and_flags(self):
        expected_supported = []
        empty_ids = []
        for item_id, (raw, related, raw_name, row) in enumerate(zip(
                self.records, self.battle, self.names, self.rows)):
            empty = not any(raw)
            pocket_id = oracle_pocket(raw)
            battle = oracle_battle(raw)
            machine = oracle_machine(item_id)
            if empty:
                empty_ids.append(item_id)
            else:
                expected_supported.append(item_id)
            with self.subTest(item_id=item_id):
                self.assertLess(pocket_id, len(ORACLE_POCKETS))
                self.assertEqual(row["id"], item_id)
                self.assertEqual(row["name_raw"], raw_name)
                expected_name = (None if raw_name in ORACLE_PLACEHOLDERS else raw_name)
                self.assertEqual(row["name"], expected_name)
                self.assertEqual(bool(row["name_blocker"]), expected_name is None)
                self.assertEqual(row["empty"], empty)
                self.assertEqual(row["supported"], not empty)
                self.assertEqual(row["item_type"], raw[13])
                self.assertEqual(row["battle_pockets"], battle)
                self.assertEqual(row["battle_pocket_record"], related)
                self.assertEqual(related, battle)
                self.assertEqual(row["is_ball"], raw[13] == 4)
                self.assertEqual(row["is_battle_ball"], bool(battle & 1))
                self.assertEqual(row["machine"], machine)
                if empty:
                    self.assertTrue(row["blocker"])
                    for field in ("price", "pocket", "pocket_id", "max_stack"):
                        self.assertIsNone(row[field])
                else:
                    self.assertIsNone(row["blocker"])
                    self.assertEqual(row["price"],
                                     struct.unpack_from("<H", raw, 0)[0] * 10)
                    self.assertEqual(row["pocket_id"], pocket_id)
                    self.assertEqual(row["pocket"], ORACLE_POCKETS[pocket_id])
                    self.assertEqual(row["max_stack"], 1 if machine else 999)
        self.assertEqual(tuple(empty_ids), EXPECTED_EMPTY)
        self.assertEqual(self.table.supported_ids, tuple(expected_supported))
        self.assertEqual(self.table.supported_count, 622)
        self.assertEqual(self.table.unsupported_ids, EXPECTED_EMPTY)

    def test_all_627_names_match_independent_message_decode(self):
        self.assertEqual(len(self.names), ORACLE_COUNT)
        self.assertEqual(g5items.decode_names(self.name_bank), self.names)
        placeholder_ids = tuple(
            index for index, name in enumerate(self.names)
            if name in ORACLE_PLACEHOLDERS)
        self.assertEqual(placeholder_ids, EXPECTED_PLACEHOLDERS)
        self.assertEqual(len(placeholder_ids), 21)
        self.assertEqual(self.table.name_count, 606)
        self.assertEqual(sum(row["name"] is not None for row in self.rows), 606)
        for item_id, expected in ((1, "Master Ball"), (4, "Poké Ball"),
                                  (17, "Potion"), (328, "TM01"),
                                  (442, "Town Map"), (621, "Xtransceiver"),
                                  (626, "Xtransceiver")):
            with self.subTest(item_id=item_id):
                self.assertEqual(self.names[item_id], expected)
                self.assertEqual(self.table.lookup(item_id)["name"], expected)
        for item_id in placeholder_ids:
            with self.subTest(placeholder=item_id):
                row = self.table.lookup(item_id)
                self.assertIsNone(row["name"])
                self.assertEqual(row["name_raw"], self.names[item_id])
                self.assertTrue(row["name_blocker"])

    def test_ball_records_and_capture_list_are_complete(self):
        ball_ids = tuple(item_id for item_id, raw in enumerate(self.records)
                         if any(raw) and raw[13] == 4)
        flag_ids = tuple(item_id for item_id, raw in enumerate(self.records)
                         if oracle_battle(raw) & 1)
        flag_set = set(flag_ids)
        battle_balls = tuple(item_id for item_id in ball_ids if item_id in flag_set)
        self.assertEqual(len(ball_ids), 26)
        self.assertEqual(len(set(ball_ids)), 26)
        self.assertEqual(self.table.ball_ids, ball_ids)
        self.assertEqual(g5capture.BALL_IDS, ball_ids)
        self.assertEqual(self.table.ball_count, 26)
        self.assertEqual(flag_ids, battle_balls)
        self.assertEqual(self.table.battle_ball_ids, battle_balls)
        self.assertEqual(self.table.battle_ball_count, 17)
        self.assertEqual(set(ball_ids) - flag_set, set(range(492, 501)))
        self.assertIn(b"battle_pocket.dat", self.battle_archive)
        self.assertEqual(self.table.battle_pocket_counts,
                         dict(collections.Counter(self.battle)))
        for item_id in ball_ids:
            with self.subTest(ball=item_id):
                row = self.table.lookup(item_id)
                self.assertTrue(row["supported"])
                self.assertIsNotNone(row["name"])
                self.assertEqual(row["name_raw"], self.names[item_id])
                self.assertEqual((row["pocket"], row["max_stack"]), ("items", 999))
                self.assertTrue(row["is_ball"])
                self.assertEqual(row["is_battle_ball"], item_id in flag_set)

    def test_tm_hm_sequence_prices_and_stack_boundaries(self):
        expected = {}
        for number in range(1, 93):
            expected[327 + number] = "TM%02d" % number
        for number in range(1, 7):
            expected[419 + number] = "HM%02d" % number
        for item_id, number in zip(range(618, 621), range(93, 96)):
            expected[item_id] = "TM%02d" % number
        self.assertEqual(len(expected), 101)
        raw_tmhm = {item_id for item_id, raw in enumerate(self.records)
                    if oracle_pocket(raw) == 2}
        machine_ids = {item_id for item_id in range(ORACLE_COUNT)
                       if oracle_machine(item_id)}
        self.assertEqual(raw_tmhm, set(expected))
        self.assertEqual(machine_ids, set(expected))
        raw_prices = {}
        for item_id, name in expected.items():
            with self.subTest(item_id=item_id, name=name):
                row = self.table.lookup(item_id)
                price = struct.unpack_from("<H", self.records[item_id], 0)[0] * 10
                raw_prices[item_id] = price
                self.assertTrue(row["supported"])
                self.assertEqual(row["name"], name)
                self.assertEqual(row["price"], price)
                self.assertEqual(price == 0, 420 <= item_id <= 425)
                self.assertEqual((row["pocket"], row["pocket_id"]), ("tmhm", 2))
                self.assertEqual((row["machine"], row["max_stack"]), (True, 1))
        self.assertEqual(dict(collections.Counter(raw_prices.values())),
                         {0: 6, 10000: 83, 30000: 3, 50000: 4, 70000: 3, 90000: 2})
        self.assertEqual(self.table.lookup(334)["price"], 50000)  # TM07 is not flat-priced.
        for item_id in (327, 426, 617, 621):
            with self.subTest(boundary=item_id):
                row = self.table.lookup(item_id)
                self.assertTrue(row["supported"])
                self.assertEqual((row["machine"], row["max_stack"]), (False, 999))
                self.assertNotEqual(row["pocket"], "tmhm")


class MalformedMetadataTests(unittest.TestCase):
    def test_missing_and_malformed_record_inputs_raise(self):
        for raw in (None, 36, bytes(35), bytes(37)):
            with self.subTest(raw_type=type(raw).__name__, length=(
                    len(raw) if isinstance(raw, bytes) else None)):
                with self.assertRaises(ValueError):
                    g5items.decode_record(17, raw, None, 0)
        for item_id in (-1, 627):
            with self.subTest(item_id=item_id), self.assertRaises(ValueError):
                g5items.decode_record(item_id, synthetic_record(), None, 0)

    def test_missing_name_is_explicit_and_never_invented(self):
        row = g5items.decode_record(
            17, synthetic_record(price_x10=30, pocket=1, battle=4), None, 4)
        self.assertTrue(row["supported"])
        self.assertIsNone(row["name"])
        self.assertIsNone(row["name_raw"])
        self.assertIn("unavailable", row["name_blocker"])
        self.assertEqual((row["price"], row["pocket"], row["max_stack"]),
                         (300, "medicine", 999))
        records, names, battle = synthetic_inputs()
        names[17] = None
        table = g5items.ItemTable(records, names, battle)
        self.assertEqual(len(table.all()), ORACLE_COUNT)
        self.assertEqual(table.name_count, ORACLE_COUNT - 1)
        self.assertIsNone(table.lookup(17)["name"])

    def test_missing_battle_record_blocks_without_dropping_id(self):
        records, names, battle = synthetic_inputs()
        battle[17] = None
        table = g5items.ItemTable(records, names, battle)
        row = table.lookup(17)
        self.assertEqual(len(table.all()), ORACLE_COUNT)
        self.assertEqual(table.unsupported_ids, (17,))
        self.assertEqual(table.supported_count, ORACLE_COUNT - 1)
        self.assertFalse(row["supported"])
        self.assertTrue(row["blocker"])
        self.assertEqual(table.battle_pocket_counts.get(None), 1)
        for field in ("price", "pocket", "pocket_id", "max_stack"):
            self.assertIsNone(row[field])
        records[17] = None
        with self.assertRaises(ValueError):
            g5items.ItemTable(records, names, battle)

    def test_invalid_crosschecks_and_pockets_never_fall_back(self):
        for related in (None, True, -1, 256):
            with self.subTest(related=related):
                row = g5items.decode_record(100, synthetic_record(), "Item", related)
                self.assertFalse(row["supported"])
                self.assertIn("invalid", row["blocker"])
                for field in ("price", "pocket", "pocket_id", "max_stack"):
                    self.assertIsNone(row[field])
        mismatch = g5items.decode_record(100, synthetic_record(), "Item", 1)
        self.assertFalse(mismatch["supported"])
        self.assertIn("mismatch", mismatch["blocker"])
        bad_pocket = g5items.decode_record(
            100, synthetic_record(pocket=5), "Item", 0)
        self.assertFalse(bad_pocket["supported"])
        self.assertIn("pocket id 5", bad_pocket["blocker"])
        self.assertIsNone(bad_pocket["max_stack"])
        empty = g5items.decode_record(0, bytes(36), "None", 1)
        self.assertFalse(empty["supported"])
        self.assertIn("empty", empty["blocker"])
        self.assertIsNone(empty["max_stack"])

    def test_machine_stack_is_not_inferred_from_pocket(self):
        machine = g5items.decode_record(
            328, synthetic_record(pocket=0), "Synthetic TM", 0)
        nonmachine = g5items.decode_record(
            17, synthetic_record(pocket=2), "Synthetic medicine", 0)
        self.assertEqual((machine["pocket"], machine["max_stack"]), ("items", 1))
        self.assertEqual((nonmachine["pocket"], nonmachine["max_stack"]),
                         ("tmhm", 999))


class ShopMetadataEdgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = g5items.load(ROM_PATH)

    def assert_metadata_blocked(self, row, shop, bag=None):
        if bag is None:
            bag = make_bag()
        with mock.patch.object(g5shop, "affordable_quantity",
                               wraps=g5shop.affordable_quantity) as afford:
            with self.assertRaises(ValueError):
                metadata_affordable(row, shop, bag)
            afford.assert_not_called()

    def test_blockers_and_id_mismatch_never_reach_shop(self):
        row = self.table.lookup(113)
        row["pocket"] = "items"
        row["max_stack"] = 999
        self.assertFalse(row["supported"])
        self.assert_metadata_blocked(row, make_shop(113, 100, 1000))
        self.assert_metadata_blocked(None, make_shop(4, 200, 1000))
        self.assert_metadata_blocked(
            self.table.lookup(17), make_shop(4, 200, 1000))

    def test_missing_and_invalid_pocket_or_stack_fail_closed(self):
        shop = make_shop(17, 300, 1000)
        for field, value in (("pocket", None), ("pocket", "unknown"),
                             ("max_stack", None), ("max_stack", True),
                             ("max_stack", 1.5), ("max_stack", "999")):
            with self.subTest(field=field, value=value):
                row = dict(self.table.lookup(17))
                row[field] = value
                self.assert_metadata_blocked(row, shop)
        for value in (-1, 0, 1000):
            with self.subTest(max_stack=value):
                row = dict(self.table.lookup(17))
                row["max_stack"] = value
                with mock.patch.object(g5shop, "affordable_quantity",
                                       wraps=g5shop.affordable_quantity) as afford:
                    with self.assertRaises(ValueError):
                        metadata_affordable(row, shop, make_bag())
                    afford.assert_called_once()

    def test_shop_price_currency_and_99_cap_boundaries(self):
        row = self.table.lookup(17)
        self.assertEqual(row["price"], 300)
        cases = ((0, 0), (299, 0), (300, 1), (599, 1), (600, 2),
                 (29699, 98), (29700, 99), (29999, 99),
                 (30000, 99), (1000000000, 99))
        for money, expected in cases:
            with self.subTest(money=money):
                shop = make_shop(17, 300, money)
                self.assertEqual(metadata_affordable(row, shop, make_bag()), expected)
        differently_priced = make_shop(17, 250, 1000)
        self.assertEqual(metadata_affordable(row, differently_priced, make_bag()), 4)

    def test_owned_stack_and_pocket_mismatch_edges(self):
        row = self.table.lookup(17)
        shop = make_shop(17, 300, 100000)
        for quantity, expected in ((998, 1), (999, 0)):
            with self.subTest(quantity=quantity):
                bag = make_bag((("medicine", 0, 17, quantity),))
                self.assertEqual(metadata_affordable(row, shop, bag), expected)
        too_small = dict(row)
        too_small["max_stack"] = 1
        with self.assertRaises(ValueError):
            metadata_affordable(too_small, shop,
                                make_bag((("medicine", 0, 17, 2),)))
        wrong_pocket = dict(row)
        wrong_pocket["pocket"] = "items"
        with self.assertRaises(ValueError):
            metadata_affordable(wrong_pocket, shop,
                                make_bag((("medicine", 0, 17, 2),)))

    def test_tm_hm_affordability_stack_and_price_edges(self):
        tm = self.table.lookup(328)
        for points, expected in ((0, 0), (9999, 0), (10000, 1), (65535, 1)):
            with self.subTest(points=points):
                shop = make_shop(328, 10000, points,
                                 kind="battle_points", tm=True)
                self.assertEqual(metadata_affordable(tm, shop, make_bag()), expected)
        owned = make_bag((("tmhm", 0, 328, 1),))
        shop = make_shop(328, 10000, 65535, kind="battle_points", tm=True)
        self.assertEqual(metadata_affordable(tm, shop, owned), 0)
        with self.assertRaises(ValueError):
            metadata_affordable(tm, shop, make_bag((("tmhm", 0, 328, 2),)))
        raw_bag = bytearray(g5shop.BAG_SIZE)
        struct.pack_into("<HH", raw_bag, g5shop.POCKET_LAYOUT["tmhm"][0], 328, 2)
        with self.assertRaises(ValueError):
            g5shop.decode_bag(bytes(raw_bag))
        hm = self.table.lookup(420)
        self.assertEqual((hm["price"], hm["max_stack"]), (0, 1))
        for price in (0, -1):
            with self.subTest(hm_shop_price=price), self.assertRaises(ValueError):
                metadata_affordable(hm, make_shop(420, price, 1000, tm=True),
                                    make_bag())
        with self.assertRaises(ValueError):
            metadata_affordable(self.table.lookup(17),
                                make_shop(17, 300, 1000,
                                          kind="battle_points", tm=True),
                                make_bag())

    def test_full_pocket_one_free_slot_and_existing_stack(self):
        row = self.table.lookup(17)
        shop = make_shop(17, 300, 100000)
        capacity = g5shop.POCKET_LAYOUT["medicine"][1]
        full_rows = tuple(("medicine", slot, 100 + slot, 1)
                          for slot in range(capacity))
        self.assertEqual(metadata_affordable(row, shop, make_bag(full_rows)), 0)
        self.assertEqual(metadata_affordable(row, shop, make_bag(full_rows[:-1])), 99)
        stacked_rows = full_rows[:-1] + (("medicine", capacity - 1, 17, 998),)
        self.assertEqual(metadata_affordable(row, shop, make_bag(stacked_rows)), 1)


if __name__ == "__main__":
    unittest.main()
