import copy
import hashlib
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5shop as s

SCRIPT = 0x02210000
TASK = 0x02210200
LIST = 0x02210500
ENTRIES = 0x02210600
CURSOR_OBJECT = 0x02210800
BP_DATA = 0x02210840
TEXT = 0x02210900
ROM_PATH = os.path.join(ROOT, "rom", "white.nds")
RAM_FIXTURE = os.path.join(ROOT, "evidence", "white-route2-level11-ram.bin")
WAIT_SHA256 = "6d53c865c2b3a4b1eee4d3ae5034300698403d173488382b3a16cecad85bb349"


class SparseRam:
    """Byte-exact mock RAM; every missing byte fails the read."""

    def __init__(self):
        self.data = {}

    def map(self, address, raw):
        for index, value in enumerate(raw):
            self.data[address + index] = value

    def write(self, address, fmt, *values):
        self.map(address, struct.pack("<" + fmt, *values))

    def bytes(self, address, size):
        try:
            return bytes(self.data[address + index] for index in range(size))
        except KeyError as exc:
            raise RuntimeError("short mock RAM read at %s" % hex(address)) from exc


class SliceRam:
    def __init__(self, raw):
        self.raw = raw

    def bytes(self, address, size):
        offset = address - s.RAM_BASE
        if offset < 0 or offset + size > len(self.raw):
            raise RuntimeError("outside RAM fixture")
        return self.raw[offset:offset + size]


class ShortRam(SparseRam):
    def bytes(self, address, size):
        return super().bytes(address, size)[:-1]


def make_bag(rows=(("items", 0, 4, 2),)):
    raw = bytearray(s.BAG_SIZE)
    for pocket, slot, item_id, quantity in rows:
        offset, capacity = s.POCKET_LAYOUT[pocket]
        assert 0 <= slot < capacity
        struct.pack_into("<HH", raw, offset + slot * 4, item_id, quantity)
    return bytes(raw)


def make_task(item_count=2, kind=1, task_state=4, shop_state=1, ids=None, prices=None):
    raw = bytearray(s.SHOP_TASK_SIZE)
    ids = list(range(4, 4 + item_count)) if ids is None else list(ids)
    prices = [200 + 50 * index for index in range(item_count)] if prices is None else list(prices)
    assert len(ids) == len(prices) == item_count
    raw[:4] = bytes((task_state, 0, kind, 0 if kind in s.SPECIAL_SHOP_KINDS else kind))
    raw[8], raw[9] = shop_state, 0
    initialized = task_state > 4 or (task_state == 4 and shop_state > 0)
    struct.pack_into("<H", raw, 0x0C, 0x15)
    struct.pack_into("<I", raw, 0x14, s.MONEY)
    struct.pack_into("<I", raw, 0x18, s.BAG_BASE)
    struct.pack_into("<I", raw, 0x20, BP_DATA)
    struct.pack_into("<H", raw, 0x168, item_count)
    raw[0x16A] = int(initialized and kind == 0xFD)
    raw[0x16B] = int(initialized and kind in (0xFE, 0xFD))
    if task_state >= 4 and item_count:
        struct.pack_into("<I", raw, 0x188, ENTRIES)
        struct.pack_into("<I", raw, 0x1AC, LIST)
    for index, (item_id, price) in enumerate(zip(ids, prices)):
        struct.pack_into("<HHi", raw, 0x28 + index * 8, item_id, 0, price)
    if item_count:
        struct.pack_into("<H", raw, 0x204, ids[0])
        struct.pack_into("<I", raw, 0x208, prices[0] & 0xFFFFFFFF)
        struct.pack_into("<I", raw, 0x20C, 9)
        struct.pack_into("<H", raw, 0x210, 1)
    struct.pack_into("<H", raw, 0x212, int(initialized))
    return raw


def make_list(item_count=2, scroll=0, row=0, no_cancel=0, template_cancelable=True):
    raw = bytearray(s.LIST_MENU_SIZE)
    count = item_count + 1
    struct.pack_into("<I", raw, 0x00, ENTRIES)
    struct.pack_into("<HH", raw, 0x10, count, min(s.LIST_VISIBLE_ROWS, count))
    struct.pack_into("<H", raw, 0x1A, 0x8000 if template_cancelable else 0)
    struct.pack_into("<I", raw, 0x1C, TASK + s.SHOP_WORK_OFFSET)
    struct.pack_into("<I", raw, 0x3C, CURSOR_OBJECT)
    struct.pack_into("<HH", raw, 0x40, scroll, row)
    raw[0x4A] = no_cancel
    return raw


def make_entries(item_count=2):
    raw = bytearray((item_count + 2) * s.LIST_ENTRY_SIZE)
    for index in range(item_count + 1):
        value = s.LIST_CANCEL_VALUE if index == item_count else index
        struct.pack_into("<II", raw, index * 8, TEXT + index * 4, value)
    struct.pack_into("<II", raw, (item_count + 1) * 8, s.LIST_TERMINATOR, 0x15)
    return raw


def make_ram(item_count=2, kind=1, task_state=4, shop_state=1, ids=None, prices=None,
             scroll=0, row=0, no_cancel=0, money=1000, battle_points=7, bag_raw=None):
    ram = SparseRam()
    script = bytearray(s.SCRIPT_WORK_SIZE)
    struct.pack_into("<I", script, 0, s.SCRIPT_WORK_MAGIC)
    struct.pack_into("<I", script, s.USER_WORK_OFFSET, TASK)
    ram.map(SCRIPT, script)
    ram.map(TASK, make_task(item_count, kind, task_state, shop_state, ids, prices))
    ram.map(LIST, make_list(item_count, scroll, row, no_cancel))
    ram.map(ENTRIES, make_entries(item_count))
    ram.write(s.MONEY, "I", money)
    ram.write(BP_DATA, "H", battle_points)
    ram.map(s.BAG_BASE, make_bag() if bag_raw is None else bag_raw)
    return ram


def read_shop(ram):
    return s.read_shop(ram, SCRIPT, s.SHOP_WAIT | 1)


class ShopDecodeTests(unittest.TestCase):
    def test_money_items_quantity_and_cursor(self):
        ram = make_ram()
        shop = read_shop(ram)
        self.assertEqual((shop["script_work"], shop["task_address"], shop["wait"]),
                         (SCRIPT, TASK, s.SHOP_WAIT))
        self.assertEqual((shop["task_state_name"], shop["shop_state_name"]), ("SHOP", "LIST_POLL"))
        self.assertEqual((shop["shop_kind"], shop["shop_variant"]), (1, 1))
        self.assertEqual(shop["items"], [{"id": 4, "price": 200}, {"id": 5, "price": 250}])
        self.assertEqual((shop["item_id"], shop["price"], shop["quantity"], shop["max_quantity"]),
                         (4, 200, 1, 9))
        self.assertEqual(shop["cursor"], {
            "count": 3, "visible_rows": 3, "scroll": 0, "row": 0, "index": 0,
            "kind": "item", "value": 0, "item_index": 0,
            "cancelable": True, "template_cancelable": True,
        })
        self.assertEqual((shop["money"], shop["battle_points"]), (1000, 7))
        self.assertEqual(shop["currency"], {"kind": "money", "amount": 1000})
        bag = s.read_bag(ram)
        self.assertEqual(s.owned_quantity(bag, 4), 2)
        self.assertEqual(s.owned_quantity(bag, 5), 0)
        self.assertEqual(s.affordable_quantity(shop, bag, max_stack=999), 5)
        self.assertEqual(s.affordable_quantity(shop, bag, pocket="items", row_index=1, max_stack=999), 4)

    def test_signed_prices_zero_price_and_battle_points(self):
        shop = read_shop(make_ram(kind=0xFE, prices=[200, -350], money=999999, battle_points=7))
        self.assertEqual(shop["items"][1]["price"], -350)
        self.assertEqual(shop["currency"], {"kind": "battle_points", "amount": 7})
        bag = s.read_bag(make_ram())
        self.assertEqual(s.affordable_quantity(shop, bag, row_index=0, max_stack=999), 0)
        with self.assertRaises(ValueError):
            s.affordable_quantity(shop, bag, pocket="items", row_index=1, max_stack=999)
        zero = read_shop(make_ram(prices=[0, 250]))
        self.assertEqual(zero["items"][0]["price"], 0)
        with self.assertRaises(ValueError):
            s.affordable_quantity(zero, bag, row_index=0, max_stack=999)

    def test_special_kinds_and_forty_rows(self):
        for kind in sorted(s.SPECIAL_SHOP_KINDS):
            with self.subTest(kind=kind):
                shop = read_shop(make_ram(kind=kind))
                self.assertEqual((shop["shop_kind"], shop["shop_variant"]), (kind, 0))
                self.assertEqual(shop["uses_battle_points"], kind in (0xFE, 0xFD))
                self.assertEqual(shop["is_tm_shop"], kind == 0xFD)
        shop = read_shop(make_ram(item_count=40))
        self.assertEqual(shop["item_count"], 40)
        self.assertEqual(len(shop["items"]), 40)
        self.assertEqual(shop["cursor"]["visible_rows"], 7)

    def test_invalid_states_kinds_counts_and_quantities(self):
        cases = (
            ("task state", TASK + 0, "B", 8),
            ("sub state", TASK + 1, "B", 1),
            ("shop state", TASK + 8, "B", 12),
            ("next state", TASK + 9, "B", 12),
            ("early shop", TASK + 0, "B", 0),
            ("bad exit", TASK + 0, "B", 5),
            ("special variant", TASK + 2, "B", 0xFF),
            ("ordinary variant", TASK + 3, "B", 2),
            ("excess items", TASK + 0x168, "H", 41),
            ("TM flag", TASK + 0x16A, "B", 2),
            ("BP flag", TASK + 0x16B, "B", 2),
            ("quantity", TASK + 0x210, "H", 100),
            ("max quantity", TASK + 0x20C, "I", 100),
            ("intro", TASK + 0x212, "H", 2),
            ("current item", TASK + 0x204, "H", 627),
            ("row item", TASK + 0x28, "H", 0),
        )
        for label, address, fmt, value in cases:
            with self.subTest(label=label):
                ram = make_ram()
                ram.write(address, fmt, value)
                with self.assertRaises(ValueError):
                    read_shop(ram)
        for raw in (bytes(s.SHOP_TASK_SIZE - 1), bytes(s.SHOP_TASK_SIZE + 1)):
            with self.assertRaises(ValueError):
                s.decode_shop_task(raw)
        ram = make_ram(shop_state=2)
        ram.write(TASK + 0x210, "H", 0)
        with self.assertRaises(ValueError):
            read_shop(ram)

    def test_malformed_pointers_wait_and_short_reads(self):
        with self.assertRaises(ValueError):
            s.read_shop(make_ram(), SCRIPT, s.SHOP_WAIT + 4)
        cases = (
            ("magic", SCRIPT + 0, "I", 0),
            ("null userWork", SCRIPT + s.USER_WORK_OFFSET, "I", 0),
            ("unaligned userWork", SCRIPT + s.USER_WORK_OFFSET, "I", TASK + 1),
            ("outside userWork", SCRIPT + s.USER_WORK_OFFSET, "I", 0x02400000),
            ("money base", TASK + 0x14, "I", s.MONEY + 4),
            ("bag base", TASK + 0x18, "I", s.BAG_BASE + 4),
            ("BP pointer", TASK + 0x20, "I", 1),
            ("itemSlots", TASK + 0x188, "I", 0x02400000),
            ("itemSlots tail", TASK + 0x188, "I", s.RAM_BASE + s.RAM_SIZE - 8),
            ("listMenu", TASK + 0x1AC, "I", 1),
            ("list items", LIST + 0x00, "I", ENTRIES + 4),
            ("list userData", LIST + 0x1C, "I", TASK),
            ("cursor object", LIST + 0x3C, "I", 0),
            ("entry text", ENTRIES + 0, "I", 1),
        )
        for label, address, fmt, value in cases:
            with self.subTest(label=label):
                ram = make_ram()
                ram.write(address, fmt, value)
                with self.assertRaises(ValueError):
                    read_shop(ram)
        with self.assertRaises(ValueError):
            read_shop(SparseRam())
        short = ShortRam()
        short.map(SCRIPT, bytes(s.SCRIPT_WORK_SIZE))
        with self.assertRaises(ValueError):
            read_shop(short)
        with self.assertRaises(ValueError):
            s.read_shop(make_ram(), SCRIPT + 1, s.SHOP_WAIT)

    def test_scroll_cancel_rows_and_list_validation(self):
        shop = read_shop(make_ram(item_count=9, scroll=2, row=3))
        self.assertEqual((shop["cursor"]["scroll"], shop["cursor"]["row"], shop["cursor"]["index"]),
                         (2, 3, 5))
        self.assertEqual((shop["cursor"]["kind"], shop["cursor"]["value"]), ("item", 5))
        cancel = read_shop(make_ram(item_count=9, scroll=3, row=6))
        self.assertEqual((cancel["cursor"]["kind"], cancel["cursor"]["value"],
                          cancel["cursor"]["item_index"], cancel["cursor"]["index"]),
                         ("cancel", -2, None, 9))
        with self.assertRaises(ValueError):
            s.affordable_quantity(cancel, s.read_bag(make_ram()), max_stack=999)
        self.assertEqual(s.affordable_quantity(cancel, s.read_bag(make_ram()), row_index=0, max_stack=999), 5)
        unscrolled_cancel = read_shop(make_ram(row=2))
        self.assertEqual(unscrolled_cancel["cursor"]["index"], 2)
        disabled = read_shop(make_ram(no_cancel=1))
        self.assertFalse(disabled["cursor"]["cancelable"])
        self.assertTrue(disabled["cursor"]["template_cancelable"])
        for scroll, row in ((0, 3), (1, 0)):
            with self.subTest(scroll=scroll, row=row), self.assertRaises(ValueError):
                read_shop(make_ram(scroll=scroll, row=row))
        mutations = (
            (LIST + 0x10, "H", 4), (LIST + 0x10, "H", 2),
            (LIST + 0x12, "H", 2), (LIST + 0x12, "H", 8),
            (LIST + 0x1A, "H", 0), (LIST + 0x4A, "B", 2),
            (ENTRIES + 4, "I", 1), (ENTRIES + 2 * 8 + 4, "I", 0),
            (ENTRIES + 3 * 8, "I", 0),
        )
        for address, fmt, value in mutations:
            with self.subTest(address=hex(address)):
                ram = make_ram()
                ram.write(address, fmt, value)
                with self.assertRaises(ValueError):
                    read_shop(ram)
        with self.assertRaises(ValueError):
            s.decode_list_menu(make_list(), make_entries()[:-1], item_count=2,
                               items_address=ENTRIES, shop_address=TASK + 8)

    def test_preinit_exit_and_quantity_states(self):
        for task_state, shop_state in ((0, 0), (4, 0)):
            with self.subTest(task_state=task_state, shop_state=shop_state):
                shop = read_shop(make_ram(item_count=0, task_state=task_state, shop_state=shop_state))
                self.assertFalse(shop["initialized"])
                self.assertIsNone(shop["currency"])
                self.assertIsNone(shop["cursor"])
                self.assertEqual((shop["money"], shop["battle_points"]), (1000, 7))
        quantity = read_shop(make_ram(shop_state=3))
        self.assertEqual(quantity["shop_state_name"], "QUANTITY_STEP")
        exited = make_ram(task_state=5, shop_state=11)
        exited.write(TASK + 0x1AC, "I", 1)  # freed stale pointer is not followed
        shop = read_shop(exited)
        self.assertIsNone(shop["cursor"])
        self.assertIsNone(shop["currency"])
        with self.assertRaises(ValueError):
            s.affordable_quantity(shop, s.read_bag(exited), row_index=0, max_stack=999)


class BagAndHelperTests(unittest.TestCase):
    def test_all_five_pockets_and_proven_addresses(self):
        rows = (
            ("items", 2, 4, 5), ("key_items", 1, 442, 1), ("tmhm", 3, 327, 1),
            ("medicine", 4, 17, 2), ("berries", 5, 80, 3),
        )
        raw = make_bag(rows)
        bag = s.decode_bag(raw)
        ram = SparseRam()
        ram.map(s.BAG_BASE, raw)
        self.assertEqual(s.read_bag(ram), bag)
        for pocket, slot, item_id, quantity in rows:
            with self.subTest(pocket=pocket):
                self.assertEqual(bag[pocket], [{"slot": slot, "id": item_id, "qty": quantity}])
                self.assertEqual(s.owned_quantity(bag, item_id), quantity)
        self.assertEqual({name: s.BAG_BASE + layout[0] for name, layout in s.POCKET_LAYOUT.items()}, {
            "items": 0x02233FCC, "key_items": 0x022344A4, "tmhm": 0x022345F0,
            "medicine": 0x022347A4, "berries": 0x02234864,
        })
        self.assertEqual(s.owned_quantity(bag, 500), 0)

    def test_malformed_bag_slots_and_rows(self):
        cases = (
            (("items", 0, 0, 1),), (("items", 0, 4, 0),),
            (("items", 0, 4, 1000),), (("items", 0, 627, 1),),
            (("tmhm", 0, 327, 2),),
            (("items", 0, 4, 1), ("key_items", 0, 4, 1)),
        )
        for rows in cases:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                s.decode_bag(make_bag(rows))
        for raw in (bytes(s.BAG_SIZE - 1), bytes(s.BAG_SIZE + 1)):
            with self.assertRaises(ValueError):
                s.decode_bag(raw)
        bag = s.decode_bag(make_bag())
        for invalid in (0, 627, True, -1):
            with self.subTest(item_id=invalid), self.assertRaises(ValueError):
                s.owned_quantity(bag, invalid)
        broken = copy.deepcopy(bag)
        broken["items"][0]["slot"] = 1
        broken["items"].append({"slot": 0, "id": 5, "qty": 1})
        with self.assertRaises(ValueError):
            s.owned_quantity(broken, 4)
        with self.assertRaises(ValueError):
            s.owned_quantity({}, 4)

    def test_helper_rejects_invalid_state_currency_price_and_pocket(self):
        ram = make_ram()
        shop = read_shop(ram)
        bag = s.read_bag(ram)
        with self.assertRaises(ValueError):
            s.affordable_quantity(shop, bag, row_index=1, max_stack=999)  # unowned pocket unknown
        with self.assertRaises(ValueError):
            s.affordable_quantity(shop, bag, pocket="unknown", row_index=1, max_stack=999)
        with self.assertRaises(ValueError):
            s.affordable_quantity(shop, bag, pocket="medicine", row_index=0, max_stack=999)
        for mutate in (
            lambda value: value.update(task_state=3),
            lambda value: value.update(shop_state=11),
            lambda value: value.update(currency=None),
            lambda value: value["currency"].update(amount=-1),
            lambda value: value["currency"].update(amount=7),
            lambda value: value["items"][0].update(price=True),
            lambda value: value.update(is_tm_shop=1),
        ):
            with self.subTest(mutate=mutate):
                broken = copy.deepcopy(shop)
                mutate(broken)
                with self.assertRaises(ValueError):
                    s.affordable_quantity(broken, bag, row_index=0, max_stack=999)
        poor = read_shop(make_ram(money=0))
        self.assertEqual(s.affordable_quantity(poor, bag, row_index=0, max_stack=999), 0)

    def test_max_stack_required_and_validated(self):
        ram = make_ram()
        shop = read_shop(ram)
        bag = s.read_bag(ram)
        with self.assertRaises(ValueError):
            s.affordable_quantity(shop, bag, row_index=0)
        for value in (None, 0, -1, 1000, True, False, 1.5, "999"):
            with self.subTest(max_stack=value), self.assertRaises(ValueError):
                s.affordable_quantity(shop, bag, row_index=0, max_stack=value)
        with self.assertRaises(ValueError):
            s.affordable_quantity(shop, bag, row_index=0, max_stack=1)  # owned 2 > limit 1
        full_rows = tuple(("medicine", slot, 100 + slot, 1) for slot in range(0x30))
        full = make_ram(ids=[500, 501], bag_raw=make_bag(full_rows))
        with self.assertRaises(ValueError):
            s.affordable_quantity(read_shop(full), s.read_bag(full),
                                  pocket="medicine", row_index=0)  # full pocket is not metadata

    def test_unique_key_medicine_and_berry_item_limits(self):
        empty = make_ram(ids=[442, 17], money=10000, bag_raw=make_bag(()))
        shop = read_shop(empty)
        bag = s.read_bag(empty)
        self.assertEqual(s.affordable_quantity(shop, bag, pocket="key_items",
                                               row_index=0, max_stack=1), 1)
        self.assertEqual(s.affordable_quantity(shop, bag, pocket="medicine",
                                               row_index=1, max_stack=1), 1)
        unique = make_ram(ids=[600, 601], money=10000, bag_raw=make_bag(()))
        self.assertEqual(s.affordable_quantity(read_shop(unique), s.read_bag(unique),
                                               pocket="items", row_index=0, max_stack=1), 1)

        owned_raw = make_bag((("key_items", 0, 442, 1), ("medicine", 0, 17, 1),
                              ("items", 0, 600, 1)))
        owned = make_ram(ids=[442, 17], money=10000, bag_raw=owned_raw)
        owned_shop = read_shop(owned)
        owned_bag = s.read_bag(owned)
        self.assertEqual(s.owned_quantity(owned_bag, 442), 1)
        self.assertEqual(s.owned_quantity(owned_bag, 17), 1)
        self.assertEqual(s.affordable_quantity(owned_shop, owned_bag, row_index=0, max_stack=1), 0)
        self.assertEqual(s.affordable_quantity(owned_shop, owned_bag, row_index=1, max_stack=1), 0)
        owned_unique = make_ram(ids=[600, 601], money=10000, bag_raw=owned_raw)
        self.assertEqual(s.affordable_quantity(read_shop(owned_unique), s.read_bag(owned_unique),
                                               row_index=0, max_stack=1), 0)

        berry = make_ram(ids=[80, 81], money=10000,
                         bag_raw=make_bag((("berries", 5, 80, 2),)))
        berry_shop = read_shop(berry)
        berry_bag = s.read_bag(berry)
        self.assertEqual(s.owned_quantity(berry_bag, 80), 2)
        self.assertEqual(s.affordable_quantity(berry_shop, berry_bag, row_index=0, max_stack=5), 3)
        self.assertEqual(s.affordable_quantity(berry_shop, berry_bag, row_index=0, max_stack=2), 0)
        with self.assertRaises(ValueError):
            s.affordable_quantity(berry_shop, berry_bag, row_index=0, max_stack=1)
        bad_key = make_ram(ids=[442, 17], bag_raw=make_bag((("key_items", 0, 442, 2),)))
        with self.assertRaises(ValueError):
            s.affordable_quantity(read_shop(bad_key), s.read_bag(bad_key), row_index=0, max_stack=1)

    def test_ordinary_stack_owned_and_currency_limits(self):
        for money, expected in ((0, 0), (199, 0), (200, 1), (399, 1),
                                (400, 2), (1000, 5), (100000, 99)):
            with self.subTest(money=money):
                ram = make_ram(money=money)
                self.assertEqual(s.affordable_quantity(read_shop(ram), s.read_bag(ram),
                                                       row_index=0, max_stack=999), expected)
        ram = make_ram(money=100000)
        shop = read_shop(ram)
        bag = s.read_bag(ram)
        self.assertEqual(s.affordable_quantity(shop, bag, row_index=0, max_stack=5), 3)
        self.assertEqual(s.affordable_quantity(shop, bag, row_index=0, max_stack=2), 0)
        for owned, expected in ((998, 1), (999, 0)):
            with self.subTest(owned=owned):
                ram = make_ram(money=100000, bag_raw=make_bag((("items", 0, 4, owned),)))
                self.assertEqual(s.affordable_quantity(read_shop(ram), s.read_bag(ram),
                                                       row_index=0, max_stack=999), expected)
        bp = read_shop(make_ram(kind=0xFE, prices=[3, 250], money=999999, battle_points=7))
        self.assertEqual(s.affordable_quantity(bp, bag, row_index=0, max_stack=999), 2)

    def test_bag_full_existing_stack_and_tm_edges(self):
        full_rows = tuple(("medicine", slot, 100 + slot, 1) for slot in range(0x30))
        full_bag_raw = make_bag(full_rows)
        ram = make_ram(ids=[500, 501], money=100000, bag_raw=full_bag_raw)
        shop = read_shop(ram)
        bag = s.read_bag(ram)
        self.assertEqual(s.affordable_quantity(shop, bag, pocket="medicine", row_index=0, max_stack=999), 0)
        one_free = bytearray(full_bag_raw)
        offset = s.POCKET_LAYOUT["medicine"][0]
        struct.pack_into("<HH", one_free, offset, 0, 0)
        ram = make_ram(ids=[500, 501], money=100000, bag_raw=bytes(one_free))
        self.assertEqual(s.affordable_quantity(read_shop(ram), s.read_bag(ram),
                                               pocket="medicine", row_index=0, max_stack=999), 99)
        ram = make_ram(ids=[100, 501], money=100000, bag_raw=full_bag_raw)
        self.assertEqual(s.affordable_quantity(read_shop(ram), s.read_bag(ram),
                                               pocket="medicine", row_index=0, max_stack=999), 99)
        struct.pack_into("<HH", one_free, offset, 100, 998)
        ram = make_ram(ids=[100, 501], money=100000, bag_raw=bytes(one_free))
        self.assertEqual(s.affordable_quantity(read_shop(ram), s.read_bag(ram), row_index=0, max_stack=999), 1)
        struct.pack_into("<HH", one_free, offset, 100, 999)
        ram = make_ram(ids=[100, 501], money=100000, bag_raw=bytes(one_free))
        self.assertEqual(s.affordable_quantity(read_shop(ram), s.read_bag(ram), row_index=0, max_stack=999), 0)

        tm_ram = make_ram(kind=0xFD, ids=[327, 328], prices=[10, 20], money=0,
                          battle_points=1000, bag_raw=make_bag(()))
        tm_shop = read_shop(tm_ram)
        self.assertEqual(tm_shop["currency"], {"kind": "battle_points", "amount": 1000})
        self.assertEqual(s.affordable_quantity(tm_shop, s.read_bag(tm_ram), row_index=0, max_stack=1), 1)
        tm_rows = tuple(("tmhm", slot, 328 + slot, 1) for slot in range(0x6D))
        full_tm = make_ram(kind=0xFD, ids=[327, 328], prices=[10, 20], battle_points=1000,
                           bag_raw=make_bag(tm_rows))
        self.assertEqual(s.affordable_quantity(read_shop(full_tm), s.read_bag(full_tm),
                                               row_index=0, max_stack=1), 0)
        owned_tm = make_ram(kind=0xFD, ids=[327, 328], prices=[10, 20], battle_points=1000,
                            bag_raw=make_bag((("tmhm", 0, 327, 1),)))
        self.assertEqual(s.affordable_quantity(read_shop(owned_tm), s.read_bag(owned_tm),
                                               row_index=0, max_stack=1), 0)



def _blz_decompress(data):
    """Strict enough BLZ decode for the local ROM golden; stdlib only."""
    if len(data) < 8:
        raise ValueError("short BLZ footer")
    inc_len = struct.unpack_from("<I", data, len(data) - 4)[0]
    word = struct.unpack_from("<I", data, len(data) - 8)[0]
    enc_len, hdr_len = word & 0x00FFFFFF, word >> 24
    if inc_len == 0:
        return bytes(data)
    dec_len = len(data) - enc_len
    pak_len = enc_len - hdr_len
    raw_len = dec_len + enc_len + inc_len
    if not (0 < hdr_len <= enc_len <= len(data)) or dec_len < 0 or pak_len < 0:
        raise ValueError("invalid BLZ footer")
    out = bytearray(raw_len)
    out[:dec_len] = data[:dec_len]
    stream = data[dec_len:dec_len + pak_len][::-1]
    produced = bytearray()
    want = raw_len - dec_len
    sp = mask = flags = 0
    while len(produced) < want:
        if mask == 0:
            if sp >= len(stream):
                raise ValueError("short BLZ flags")
            flags, sp, mask = stream[sp], sp + 1, 0x80
        if flags & mask:
            if sp + 1 >= len(stream):
                raise ValueError("short BLZ token")
            token = (stream[sp] << 8) | stream[sp + 1]
            sp += 2
            length, disp = (token >> 12) + 3, (token & 0xFFF) + 3
            if disp > len(produced):
                raise ValueError("invalid BLZ displacement")
            length = min(length, want - len(produced))
            base = len(produced) - disp
            for index in range(length):
                produced.append(produced[base + index])
        else:
            if sp >= len(stream):
                raise ValueError("short BLZ literal")
            produced.append(stream[sp])
            sp += 1
        mask >>= 1
    if sp != len(stream):
        raise ValueError("trailing BLZ stream bytes")
    out[dec_len:] = produced[::-1]
    return bytes(out)


class OfflineGoldenTests(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(RAM_FIXTURE), "local White RAM golden is required")
    def test_real_ram_five_pocket_bag(self):
        with open(RAM_FIXTURE, "rb") as handle:
            raw = handle.read()
        self.assertEqual(len(raw), s.RAM_SIZE)
        bag = s.read_bag(SliceRam(raw))
        self.assertEqual(bag["key_items"], [
            {"slot": 0, "id": 442, "qty": 1}, {"slot": 1, "id": 621, "qty": 1},
        ])
        for pocket in ("items", "tmhm", "medicine", "berries"):
            self.assertEqual(bag[pocket], [])
        self.assertEqual(s.owned_quantity(bag, 442), 1)
        self.assertEqual(s.owned_quantity(bag, 4), 0)

    @unittest.skipUnless(os.path.exists(ROM_PATH), "local White ROM is required")
    def test_white_overlay_wait_function_and_reference(self):
        with open(ROM_PATH, "rb") as rom:
            header = rom.read(0x200)
            self.assertEqual(header[0x0C:0x10], b"IRAO")
            fat_offset = struct.unpack_from("<I", header, 0x48)[0]
            overlay_offset, overlay_size = struct.unpack_from("<II", header, 0x50)
            rom.seek(overlay_offset)
            table = rom.read(overlay_size)
            records = [struct.unpack_from("<8I", table, offset)
                       for offset in range(0, len(table), 0x20)]
            record = next(record for record in records if record[0] == 21)
            _oid, load_address, ram_size, _bss, _init0, _init1, file_id, _flags = record
            rom.seek(fat_offset + file_id * 8)
            start, end = struct.unpack("<II", rom.read(8))
            rom.seek(start)
            packed = rom.read(end - start)
        raw = _blz_decompress(packed)
        self.assertEqual(len(raw), ram_size)
        offset = s.SHOP_WAIT - load_address
        self.assertGreaterEqual(offset, 0)
        function = raw[offset:offset + 256]
        self.assertEqual(len(function), 256)
        self.assertEqual(hashlib.sha256(function).hexdigest(), WAIT_SHA256)
        self.assertEqual(raw.count(struct.pack("<I", s.SHOP_WAIT | 1)), 1)


if __name__ == "__main__":
    unittest.main()
