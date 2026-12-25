import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5items
import g5shop
import w5shop_adapter as wa
from test_g5shop import (  # noqa: E402
    BP_DATA, ENTRIES, LIST, RAM_FIXTURE, ROM_PATH, SCRIPT, TASK,
    SliceRam, SparseRam, make_bag, make_ram,
)


def active_script(_ram):
    return {"script_work": SCRIPT, "wait": g5shop.SHOP_WAIT | 1}


def metadata(item_id, **changes):
    row = {
        "supported": True, "id": item_id, "name": "Item %d" % item_id,
        "price": 200 if item_id == 4 else 250,
        "pocket": "items", "pocket_id": 0, "max_stack": 999,
        "machine": False, "blocker": None,
    }
    row.update(changes)
    if "pocket" in changes and "pocket_id" not in changes:
        pocket = changes["pocket"]
        row["pocket_id"] = (g5items.POCKET_NAMES.index(pocket)
                            if pocket in g5items.POCKET_NAMES else 99)
    if "machine" in changes and "max_stack" not in changes:
        row["max_stack"] = 1 if changes["machine"] else 999
    return row


def adapter_for(ram, locator=active_script, **changes):
    return wa.ShopPreflightAdapter(
        ram, locator, lookup=lambda item_id: metadata(item_id, **changes))


class ReadOnlyRam:
    def __init__(self, ram):
        self.ram = ram
        self.reads = []

    def bytes(self, address, size):
        self.reads.append((address, size))
        return self.ram.bytes(address, size)

    def write(self, *_args):
        raise AssertionError("preflight attempted a RAM write")


class LocatorError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class PreflightTests(unittest.TestCase):
    def assertCode(self, result, code):
        self.assertFalse(result.ok)
        self.assertEqual(result.code, code)
        self.assertIsInstance(result.blocker, wa.ShopBlocker)
        self.assertEqual(result.blocker.code, code)

    def test_success_api_evidence_and_read_only_factory(self):
        snapshots = []

        def factory():
            ram = ReadOnlyRam(make_ram())
            snapshots.append(ram)
            return ram

        locator_snapshots = []

        def locator(ram):
            locator_snapshots.append(ram)
            return active_script(ram)

        adapter = wa.ShopPreflightAdapter(
            factory, locator, lookup=lambda item_id: metadata(item_id))
        result = adapter.check(0, 2)
        self.assertTrue(result.ok)
        self.assertIsNone(result.blocker)
        self.assertIsNone(result.code)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(locator_snapshots, snapshots)
        self.assertTrue(snapshots[0].reads)
        evidence = result.evidence
        self.assertEqual(evidence["script"]["wait"], g5shop.SHOP_WAIT)
        self.assertEqual(evidence["currency"], {"kind": "money", "amount": 1000})
        self.assertEqual(evidence["row"], {
            "id": 4, "price": 200, "base_price": 200, "pocket": "items",
            "max_stack": 999, "name": "Item 4",
        })
        self.assertEqual(evidence["owned"], 2)
        self.assertEqual(evidence["pocket"], {
            "name": "items", "used": 1, "capacity": 310, "free": 309,
        })
        self.assertEqual(evidence["affordable_quantity"], 5)
        self.assertEqual(evidence["total_price"], 400)
        self.assertTrue(evidence["preflight_only"])
        self.assertFalse(evidence["input_enabled"])
        self.assertFalse(wa.INPUT_ENABLED)
        for name in ("buy", "purchase", "press", "touch", "input"):
            self.assertFalse(hasattr(adapter, name))
        other = wa.preflight(make_ram(), active_script, 1, 1,
                             lookup=lambda item_id: metadata(item_id))
        self.assertTrue(other.ok)
        self.assertEqual(other.evidence["total_price"], 250)
        self.assertEqual(other.evidence["affordable_quantity"], 4)

    def test_wrong_screen_and_mandatory_active_locator(self):
        with self.assertRaises(TypeError):
            wa.ShopPreflightAdapter(make_ram(), None)
        cases = (
            (lambda _ram: None, make_ram()),
            (lambda _ram: {"script_work": SCRIPT, "wait": g5shop.SHOP_WAIT + 4}, make_ram()),
            (lambda _ram: (_ for _ in ()).throw(LocatorError("NOT_SHOP")), make_ram()),
            (active_script, make_ram(item_count=0, task_state=0, shop_state=0)),
            (active_script, make_ram(shop_state=2)),
        )
        for locator, ram in cases:
            with self.subTest(locator=locator, state=ram.bytes(TASK + 8, 1)[0]):
                self.assertCode(adapter_for(ram, locator).check(0), wa.WRONG_SCREEN)
        self.assertCode(adapter_for(make_ram(), lambda _ram: (_ for _ in ()).throw(
            LocatorError("BAD_SHOP"))).check(0), wa.STALE_POINTER)

    def test_stale_script_task_list_and_bag_reads(self):
        mutations = (
            (SCRIPT + g5shop.USER_WORK_OFFSET, "I", 0),
            (SCRIPT + g5shop.USER_WORK_OFFSET, "I", TASK + 1),
            (LIST + 0x00, "I", ENTRIES + 4),
            (LIST + 0x1C, "I", TASK),
        )
        for address, fmt, value in mutations:
            with self.subTest(address=hex(address)):
                ram = make_ram()
                ram.write(address, fmt, value)
                self.assertCode(adapter_for(ram).check(0), wa.STALE_POINTER)
        self.assertCode(adapter_for(SparseRam()).check(0), wa.STALE_POINTER)
        malformed = make_ram(bag_raw=make_bag((("items", 0, 0, 1),)))
        self.assertCode(adapter_for(malformed).check(0), wa.STALE_POINTER)

    def test_invalid_requests_rows_prices_and_owner_pocket(self):
        calls = []

        def factory():
            calls.append(1)
            return make_ram()

        adapter = wa.ShopPreflightAdapter(
            factory, active_script, lookup=lambda item_id: metadata(item_id))
        for row, quantity in ((-1, 1), (True, 1), (0, 0), (0, 100), (0, True), (0, 1.5)):
            with self.subTest(row=row, quantity=quantity):
                result = adapter.check(row, quantity)
                expected = wa.INVALID_ROW if row != 0 else wa.INVALID_QUANTITY
                self.assertCode(result, expected)
        self.assertEqual(calls, [])
        self.assertCode(adapter.check(2), wa.INVALID_ROW)
        self.assertEqual(len(calls), 1)
        for price in (0, -1):
            with self.subTest(price=price):
                ram = make_ram(prices=[price, 250])
                self.assertCode(adapter_for(ram).check(0), wa.INVALID_PRICE)
        wrong_owner = make_ram(bag_raw=make_bag((("medicine", 0, 4, 2),)))
        self.assertCode(adapter_for(wrong_owner).check(0), wa.INVALID_BAG)

    def test_item_metadata_and_stack_blockers(self):
        cases = (
            ({"supported": False, "blocker": "synthetic unsupported"}, wa.INVALID_ITEM_METADATA),
            ({"id": 999}, wa.INVALID_ITEM_METADATA),
            ({"price": None}, wa.INVALID_ITEM_METADATA),
            ({"pocket": "unknown"}, wa.INVALID_ITEM_METADATA),
            ({"machine": True}, wa.INVALID_ITEM_METADATA),
            ({"max_stack": None}, wa.INVALID_STACK_METADATA),
            ({"max_stack": 0}, wa.INVALID_STACK_METADATA),
            ({"max_stack": 1000}, wa.INVALID_STACK_METADATA),
            ({"max_stack": True}, wa.INVALID_STACK_METADATA),
            ({"max_stack": "999"}, wa.INVALID_STACK_METADATA),
            ({"max_stack": 1}, wa.INVALID_STACK_METADATA),  # owned two exceeds one
        )
        for changes, code in cases:
            with self.subTest(changes=changes):
                self.assertCode(adapter_for(make_ram(), **changes).check(0), code)
        full_rows = tuple(("medicine", slot, 100 + slot, 1) for slot in range(0x30))
        full = make_ram(ids=[500, 501], bag_raw=make_bag(full_rows))
        result = adapter_for(full, pocket="medicine", max_stack=None).check(0)
        self.assertCode(result, wa.INVALID_STACK_METADATA)
        self.assertNotIn("bag", result.evidence)

    def test_item_specific_stack_and_owned_quantity(self):
        ram = make_ram(money=10000)
        adapter = adapter_for(ram, max_stack=5)
        self.assertTrue(adapter.check(0, 3).ok)
        limited = adapter.check(0, 4)
        self.assertCode(limited, wa.UNAFFORDABLE)
        self.assertEqual(limited.evidence["affordable_quantity"], 3)
        self.assertEqual(limited.evidence["owned"], 2)

        empty_key = make_ram(ids=[442, 621], bag_raw=make_bag(()))
        key_adapter = adapter_for(empty_key, pocket="key_items", max_stack=1)
        self.assertTrue(key_adapter.check(0, 1).ok)
        self.assertCode(key_adapter.check(0, 2), wa.UNAFFORDABLE)
        owned_key = make_ram(ids=[442, 621], bag_raw=make_bag((("key_items", 0, 442, 1),)))
        self.assertCode(adapter_for(owned_key, pocket="key_items", max_stack=1).check(0),
                        wa.STACK_FULL)
        excess_key = make_ram(ids=[442, 621], bag_raw=make_bag((("key_items", 0, 442, 2),)))
        self.assertCode(adapter_for(excess_key, pocket="key_items", max_stack=1).check(0),
                        wa.INVALID_STACK_METADATA)

    def test_unaffordable_money_bp_and_remaining_stack(self):
        poor = adapter_for(make_ram(money=399)).check(0, 2)
        self.assertCode(poor, wa.UNAFFORDABLE)
        self.assertEqual(poor.evidence["total_price"], 400)
        self.assertEqual(poor.evidence["currency"]["amount"], 399)
        bp = adapter_for(make_ram(kind=0xFE, money=999999, battle_points=7)).check(0)
        self.assertCode(bp, wa.UNAFFORDABLE)
        self.assertEqual(bp.evidence["currency"], {"kind": "battle_points", "amount": 7})
        nearly_full = make_ram(money=10000, bag_raw=make_bag((("items", 0, 4, 998),)))
        result = adapter_for(nearly_full).check(0, 2)
        self.assertCode(result, wa.UNAFFORDABLE)
        self.assertEqual(result.evidence["affordable_quantity"], 1)
        self.assertEqual(result.evidence["total_price"], 400)

    def test_full_pocket_existing_owner_and_stack_full(self):
        full_rows = tuple(("medicine", slot, 100 + slot, 1) for slot in range(0x30))
        full_raw = make_bag(full_rows)
        full = make_ram(ids=[500, 501], money=100000, bag_raw=full_raw)
        result = adapter_for(full, pocket="medicine").check(0)
        self.assertCode(result, wa.POCKET_FULL)
        self.assertEqual(result.evidence["pocket"]["used"], 48)
        self.assertEqual(result.evidence["pocket"]["free"], 0)
        owned = make_ram(ids=[100, 501], money=100000, bag_raw=full_raw)
        self.assertTrue(adapter_for(owned, pocket="medicine").check(0).ok)

        tm = make_ram(kind=0xFD, ids=[328, 329], battle_points=1000,
                      bag_raw=make_bag((("tmhm", 0, 328, 1),)))
        self.assertCode(adapter_for(tm, pocket="tmhm", machine=True).check(0), wa.STACK_FULL)


@unittest.skipUnless(os.path.exists(ROM_PATH), "local White ROM is required")
class RomGoldenTests(unittest.TestCase):
    def test_rom_metadata_and_final_shop_price(self):
        adapter = wa.ShopPreflightAdapter(make_ram(), active_script)
        ball = adapter.check(0, 2)
        self.assertTrue(ball.ok)
        self.assertEqual(ball.evidence["row"]["name"], "Poké Ball")
        self.assertEqual(ball.evidence["row"]["base_price"], 200)
        self.assertEqual(ball.evidence["row"]["max_stack"], 999)
        safari = adapter.check(1, 1)
        self.assertTrue(safari.ok)
        self.assertEqual(safari.evidence["row"]["name"], "Safari Ball")
        self.assertEqual(safari.evidence["row"]["base_price"], 0)
        self.assertEqual(safari.evidence["row"]["price"], 250)


@unittest.skipUnless(os.path.exists(ROM_PATH) and os.path.exists(RAM_FIXTURE),
                     "local White ROM and RAM golden are required")
class RamGoldenTests(unittest.TestCase):
    def test_real_bag_and_money_with_explicitly_synthetic_shop_chain(self):
        with open(RAM_FIXTURE, "rb") as handle:
            raw = bytearray(handle.read())
        synthetic = make_ram(ids=[442, 621], prices=[200, 250])
        for address, size in ((SCRIPT, g5shop.SCRIPT_WORK_SIZE),
                              (TASK, g5shop.SHOP_TASK_SIZE),
                              (LIST, g5shop.LIST_MENU_SIZE),
                              (ENTRIES, 4 * g5shop.LIST_ENTRY_SIZE),
                              (BP_DATA, 2)):
            offset = address - g5shop.RAM_BASE
            raw[offset:offset + size] = synthetic.bytes(address, size)
        result = wa.ShopPreflightAdapter(SliceRam(bytes(raw)), active_script).check(0, 2)
        self.assertTrue(result.ok)
        evidence = result.evidence
        self.assertEqual(evidence["shop"]["money"], 4612)
        self.assertEqual(evidence["owned"], 1)
        self.assertEqual(evidence["pocket"], {
            "name": "key_items", "used": 2, "capacity": 83, "free": 81,
        })
        self.assertEqual(evidence["total_price"], 400)
        self.assertEqual(evidence["row"]["base_price"], g5items.lookup(442)["price"])
        self.assertEqual([(row["id"], row["qty"]) for row in evidence["bag"]["key_items"]],
                         [(442, 1), (621, 1)])


if __name__ == "__main__":
    unittest.main()
