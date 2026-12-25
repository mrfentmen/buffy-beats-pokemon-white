"""Offline integration tests for w5data against the golden RAM fixture and ROM.

No emulator, MCP session, or live input: fixture bytes come from
evidence/white-route2-level11-ram.bin and ROM tables from rom/white.nds.
The shop tests build the full gen5ram GameSystem -> GameEvent -> ScriptWork
chain in sparse mock RAM so the real gen5ram locators and g5shop reader run
end to end.
"""
import hashlib
import json
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.environ["MCP_URL"] = "http://offline.invalid/mcp"
os.environ["MCP_SESSION_FILE"] = "/tmp/white-offline-tests-no-session"
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5capture
import g5rom
import g5shop
import gen5ram as g
import w5data

FIXTURE = os.path.join(ROOT, "evidence", "white-route2-level11-ram.bin")
FIXTURE_SHA256 = "7d4738c3b56cb2bd8f1b414d5a70960c9157901366f423b8169750756fa13b62"


class SliceRam:
    """Byte-exact view over the golden 4 MiB RAM fixture."""

    def __init__(self, raw):
        self.raw = raw

    def bytes(self, address, size):
        offset = address - g.RAM_BASE
        if offset < 0 or offset + size > len(self.raw):
            raise RuntimeError("outside RAM fixture")
        return self.raw[offset:offset + size]

    def u32(self, address):
        return struct.unpack("<I", self.bytes(address, 4))[0]

    def u16(self, address):
        return struct.unpack("<H", self.bytes(address, 2))[0]


class SparseRam:
    """Byte-exact mock RAM; every unmapped byte fails the read."""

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

    def u32(self, address):
        return struct.unpack("<I", self.bytes(address, 4))[0]

    def u16(self, address):
        return struct.unpack("<H", self.bytes(address, 2))[0]


@unittest.skipUnless(os.path.exists(FIXTURE), "golden White RAM is required")
class GoldenRamCommandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIXTURE, "rb") as handle:
            cls.raw = handle.read()
        assert hashlib.sha256(cls.raw).hexdigest() == FIXTURE_SHA256

    def ram(self):
        return SliceRam(self.raw)

    @unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
    def test_bag_state_reads_golden_bag_balls_and_money(self):
        result = w5data.bag_state(self.ram())
        self.assertEqual(result["money"], 4612)
        self.assertEqual(result["bag"]["key_items"][:2],
                         [{"id": 442, "qty": 1}, {"id": 621, "qty": 1}])
        self.assertEqual(result["balls"]["total"], 0)
        self.assertEqual(len(result["balls"]["counts"]), 26)
        self.assertEqual(result["ball_metadata"]["ball_ids"], list(g5capture.BALL_IDS))
        self.assertEqual(len(result["ball_metadata"]["ball_ids"]), 26)
        self.assertEqual(result["ball_metadata"]["battle_ball_ids"],
                         list(range(1, 17)) + [576])
        json.dumps(result)

    def test_storage_state_reads_golden_party_and_boxes_on_demand(self):
        result = w5data.storage_state(self.ram())
        self.assertEqual(result["party"]["count"], 2)
        self.assertEqual([s["species_id"] for s in result["party"]["slots"][:2]],
                         [498, 506])
        self.assertEqual([s["party_stats"]["level"] for s in result["party"]["slots"][:2]],
                         [11, 3])
        self.assertEqual(result["boxes"]["current"], 0)
        self.assertEqual(result["boxes"]["usable"], 8)
        self.assertEqual(len(result["boxes"]["slots"]), 24)
        self.assertTrue(all(not slot["exists"]
                            for box in result["boxes"]["slots"] for slot in box))
        json.dumps(result)

    @unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
    def test_encounter_state_resolves_route2_from_live_field_zone(self):
        result = w5data.encounter_state(self.ram())
        self.assertEqual(result["zone"], 319)
        self.assertEqual(result["status"], "supported")
        self.assertEqual(result["encounter_id"], 78)
        self.assertEqual(result["value"]["rates"]["grass"], 8)
        self.assertEqual(result["value"]["methods"]["grass"][0]["species"], 504)
        json.dumps(result)

    @unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
    def test_encounter_state_honours_explicit_zone(self):
        result = w5data.encounter_state(self.ram(), zone=390)
        self.assertEqual(result["status"], "no_table")
        self.assertEqual(result["zone"], 390)

    @unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
    def test_trainer_state_joins_route2_rom_npcs_to_live_models(self):
        result = w5data.trainer_state(self.ram())
        self.assertEqual(result["zone"], 319)
        self.assertEqual(result["trainer_count"], 616)
        self.assertTrue(result["event_work"]["valid"])
        trainers = {t["object_id"]: t for t in result["trainers"]}
        self.assertEqual(len(trainers), 14)
        self.assertEqual(result["absent_npcs"], [])
        self.assertTrue(all(t["present"] for t in result["trainers"]))
        defeated = trainers[3]["classification"]
        self.assertEqual(defeated["class"], "trainer_eye")
        self.assertEqual(defeated["defeated"], 1)
        self.assertFalse(defeated["eye_active"])
        active = trainers[4]["classification"]
        self.assertEqual(active["class"], "trainer_eye")
        self.assertEqual(active["defeated"], 0)
        self.assertTrue(active["eye_active"])
        self.assertTrue(active["spawn_eligible"])
        self.assertEqual(trainers[0]["classification"]["class"], "other")
        for trainer in result["trainers"]:
            self.assertEqual(trainer["npc"]["event_id"],
                             trainer["classification"]["event_id"])
            self.assertIn("dir_disp", trainer["live"])
        json.dumps(result)


# --- Full synthetic GameSystem -> GameEvent -> ScriptWork -> ShopTask chain ---
GS = 0x02100000
FM = 0x02100100
EV = 0x02100200
EW = 0x02100240
SW = 0x02100280
SS = 0x02100400
VR = 0x02100440
CR = 0x02100480
COMMON = 0x02100500
TASK = 0x02100600
LIST = 0x02100900
ENTRIES = 0x02100980
CURSOR_OBJECT = 0x02100A00
BP_DATA = 0x02100A40
TEXT = 0x02100A80


def make_task(item_count=2, money_data=g5shop.MONEY):
    raw = bytearray(g5shop.SHOP_TASK_SIZE)
    raw[:4] = bytes((4, 0, 1, 1))  # SHOP task, ordinary kind 1
    raw[8], raw[9] = 1, 0         # LIST_POLL
    struct.pack_into("<H", raw, 0x0C, 0x15)
    struct.pack_into("<I", raw, 0x14, money_data)
    struct.pack_into("<I", raw, 0x18, g5shop.BAG_BASE)
    struct.pack_into("<I", raw, 0x20, BP_DATA)
    struct.pack_into("<H", raw, 0x168, item_count)
    struct.pack_into("<I", raw, 0x188, ENTRIES)
    struct.pack_into("<I", raw, 0x1AC, LIST)
    for index in range(item_count):
        struct.pack_into("<HHi", raw, 0x28 + index * 8, 4 + index, 0, 200 + 50 * index)
    struct.pack_into("<H", raw, 0x204, 4)
    struct.pack_into("<I", raw, 0x208, 200)
    struct.pack_into("<I", raw, 0x20C, 9)
    struct.pack_into("<H", raw, 0x210, 1)
    struct.pack_into("<H", raw, 0x212, 1)
    return raw


def make_list(item_count=2):
    raw = bytearray(g5shop.LIST_MENU_SIZE)
    count = item_count + 1
    struct.pack_into("<I", raw, 0x00, ENTRIES)
    struct.pack_into("<HH", raw, 0x10, count, min(g5shop.LIST_VISIBLE_ROWS, count))
    struct.pack_into("<H", raw, 0x1A, 0x8000)
    struct.pack_into("<I", raw, 0x1C, TASK + g5shop.SHOP_WORK_OFFSET)
    struct.pack_into("<I", raw, 0x3C, CURSOR_OBJECT)
    struct.pack_into("<HH", raw, 0x40, 0, 0)
    raw[0x4A] = 0
    return raw


def make_entries(item_count=2):
    raw = bytearray((item_count + 2) * g5shop.LIST_ENTRY_SIZE)
    for index in range(item_count + 1):
        value = g5shop.LIST_CANCEL_VALUE if index == item_count else index
        struct.pack_into("<II", raw, index * 8, TEXT + index * 4, value)
    struct.pack_into("<II", raw, (item_count + 1) * 8, g5shop.LIST_TERMINATOR, 0x15)
    return raw


def make_script_ram(wait_function, money_data=g5shop.MONEY):
    """Full chain; wait_function is written with the Thumb bit set."""
    ram = SparseRam()
    ram.write(g.GAME_SYSTEM_GLOBAL, "I", GS)
    gs = bytearray(0x24)
    struct.pack_into("<I", gs, g.GS_EVENT, EV)
    struct.pack_into("<I", gs, g.GS_FIELD_MAP, FM)
    ram.map(GS, gs)
    ram.write(g.PARENT_ZONE, "H", 319)
    fm = bytearray(0xE0)
    struct.pack_into("<i", fm, g.FM_MAIN_STATE, 1)
    struct.pack_into("<H", fm, g.FM_LOCATION_ZONE, 319)
    ram.map(FM, fm)
    ram.map(EV, struct.pack("<IIIII", 0, g.EVENT_SCRIPT, 0, EW, GS))
    ram.map(EW, struct.pack("<II", SW, SS))
    sw = bytearray(g5shop.SCRIPT_WORK_SIZE)
    struct.pack_into("<I", sw, 0, g5shop.SCRIPT_WORK_MAGIC)
    struct.pack_into("<I", sw, g5shop.USER_WORK_OFFSET, TASK)
    ram.map(SW, sw)
    ss = bytearray(0x18)
    ss[2] = 1
    struct.pack_into("<I", ss, 4, VR)
    ram.map(SS, ss)
    vr = bytearray(0x30)
    struct.pack_into("<I", vr, 0x10, wait_function | 1)
    struct.pack_into("<I", vr, 0x20, CR)
    ram.map(VR, vr)
    cr = bytearray(0x24)
    struct.pack_into("<I", cr, 0x20, COMMON)
    ram.map(CR, cr)
    ram.map(COMMON, bytearray(0x110))
    ram.map(TASK, make_task(money_data=money_data))
    ram.map(LIST, make_list())
    ram.map(ENTRIES, make_entries())
    ram.map(g5shop.BAG_BASE, bytes(g5shop.BAG_SIZE))  # valid empty MyItem
    ram.write(g5shop.MONEY, "I", 1000)
    ram.write(BP_DATA, "H", 7)
    return ram


class ShopChainTests(unittest.TestCase):
    @unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
    def test_full_chain_reads_shop_through_gen5ram_locators(self):
        ram = make_script_ram(g5shop.SHOP_WAIT)
        result = w5data.shop_state(ram)
        self.assertEqual(result["script_work"], SW)
        self.assertEqual(result["task_address"], TASK)
        self.assertEqual(result["wait"], g5shop.SHOP_WAIT)
        self.assertEqual(result["task_state_name"], "SHOP")
        self.assertEqual(result["shop_state_name"], "LIST_POLL")
        self.assertEqual([(row["id"], row["price"]) for row in result["items"]],
                         [(4, 200), (5, 250)])
        first, second = result["items"]
        self.assertEqual(first["metadata"]["name"], "Poké Ball")
        self.assertEqual(first["metadata"]["pocket"], "items")
        self.assertEqual(first["metadata"]["max_stack"], 999)
        self.assertEqual(first["affordable_quantity"], 5)  # 1000 // 200
        self.assertIsNone(first["affordable_blocker"])
        # Safari Ball ROM price is 0; the final shop price 250 wins.
        self.assertEqual(second["metadata"]["name"], "Safari Ball")
        self.assertEqual(second["metadata"]["price"], 0)
        self.assertEqual(second["affordable_quantity"], 4)  # 1000 // 250
        self.assertIsNone(second["affordable_blocker"])
        self.assertEqual(result["money"], 1000)
        self.assertEqual(result["battle_points"], 7)
        self.assertEqual(result["currency"], {"kind": "money", "amount": 1000})
        self.assertEqual(result["cursor"]["kind"], "item")
        self.assertEqual(result["cursor"]["item_index"], 0)
        json.dumps(result)

    def test_full_chain_with_plain_wait_is_not_shop(self):
        ram = make_script_ram(g.WAIT_PLAIN)
        with mock.patch.object(w5data.g5shop, "read_shop") as read:
            with self.assertRaises(w5data.DataError) as ctx:
                w5data.shop_state(ram)
        self.assertEqual(ctx.exception.code, "NOT_SHOP")
        read.assert_not_called()

    def test_full_chain_with_invalid_task_is_bad_shop(self):
        ram = make_script_ram(g5shop.SHOP_WAIT, money_data=0x02100000)
        with self.assertRaises(w5data.DataError) as ctx:
            w5data.shop_state(ram)
        self.assertEqual(ctx.exception.code, "BAD_SHOP")

    def test_no_field_system_is_not_shop(self):
        ram = SparseRam()
        ram.write(g.GAME_SYSTEM_GLOBAL, "I", 0)
        with self.assertRaises(w5data.DataError) as ctx:
            w5data.shop_state(ram)
        self.assertEqual(ctx.exception.code, "NOT_SHOP")


if __name__ == "__main__":
    unittest.main()
