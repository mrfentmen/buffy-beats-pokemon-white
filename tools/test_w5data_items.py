"""Focused tests for g5items integration in w5data on-demand commands.

Mocked tests cover per-row shop enrichment (metadata pocket/max_stack, final
shop price, explicit blockers) and the bag_state ball-table cross-check.
Offline ROM golden tests cover items 442/621 and all 26 balls through the real
cached table. No emulator, MCP session, or game input: RAM is always mocked.
"""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["MCP_URL"] = "http://offline.invalid/mcp"
os.environ["MCP_SESSION_FILE"] = "/tmp/white-offline-tests-no-session"
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5capture
import g5rom
import g5shop
import gen5ram
import w5data
import w5ram


def make_meta(item_id, **overrides):
    """One synthetic g5items.lookup row; overrides force blocker shapes."""
    row = {"supported": True, "id": item_id, "name": "Item %d" % item_id,
           "name_raw": "Item %d" % item_id, "price": 100, "pocket": "items",
           "pocket_id": 0, "max_stack": 999, "item_type": 2, "battle_pockets": 0,
           "battle_pocket_record": 0, "is_ball": False, "is_battle_ball": False,
           "machine": False, "empty": False, "blocker": None, "name_blocker": None}
    row.update(overrides)
    return row


def make_shop(items, *, task_state=4, shop_state=1, money=1000, kind="money",
              is_tm_shop=False, currency=True):
    """Synthetic read_shop result; currency mirrors read_shop's own rule."""
    shop = {"task_state": task_state, "shop_state": shop_state, "items": items,
            "item_count": len(items), "is_tm_shop": is_tm_shop,
            "uses_battle_points": kind == "battle_points", "currency": None}
    if currency and task_state == 4 and 0 < shop_state < len(g5shop.SHOP_STATES) - 1:
        shop["currency"] = {"kind": kind, "amount": money}
        shop[kind] = money
    return shop


def make_bag(rows=()):
    """g5shop.read_bag shape: occupied {slot,id,qty} rows per pocket."""
    bag = {pocket: [] for pocket in g5shop.POCKET_LAYOUT}
    for pocket, slot, item_id, qty in rows:
        bag[pocket].append({"slot": slot, "id": item_id, "qty": qty})
    return bag


def enrich(shop, bag, metadata):
    """Run the real _enrich_shop with a mocked item table and bag read."""
    table = mock.Mock()
    table.lookup.side_effect = metadata.__getitem__
    with mock.patch.object(w5data, "_item_table", return_value=table), \
            mock.patch.object(w5data.g5shop, "read_bag", return_value=bag) as read_bag:
        result = w5data._enrich_shop(shop, object())
    return result, read_bag


class ShopEnrichmentTests(unittest.TestCase):
    def test_shop_state_enriches_rows_end_to_end(self):
        shop = make_shop([{"id": 17, "price": 300}], money=1000)
        metadata = {17: make_meta(17, name="Potion", price=300,
                                  pocket="medicine", pocket_id=1)}
        script = {"wait": g5shop.SHOP_WAIT, "script_work": 0x02100280}
        table = mock.Mock()
        table.lookup.side_effect = metadata.__getitem__
        with mock.patch.object(w5data.gen5ram, "game_system", return_value={"zone": 1}), \
                mock.patch.object(w5data.gen5ram, "event_chain",
                                  return_value=[{"func": gen5ram.EVENT_SCRIPT}]), \
                mock.patch.object(w5data.gen5ram, "script_from_event", return_value=script), \
                mock.patch.object(w5data.g5shop, "read_shop", return_value=shop), \
                mock.patch.object(w5data, "_item_table", return_value=table), \
                mock.patch.object(w5data.g5shop, "read_bag", return_value=make_bag()):
            result = w5data.shop_state(object())
        row = result["items"][0]
        self.assertEqual((row["id"], row["price"]), (17, 300))
        self.assertEqual(row["metadata"]["name"], "Potion")
        self.assertEqual(row["metadata"]["pocket"], "medicine")
        self.assertEqual(row["affordable_quantity"], 3)  # 1000 // 300
        self.assertIsNone(row["affordable_blocker"])
        self.assertEqual(result["currency"], {"kind": "money", "amount": 1000})
        json.dumps(result)

    def test_supported_medicine_uses_metadata_pocket(self):
        metadata = {17: make_meta(17, name="Potion", price=300,
                                  pocket="medicine", pocket_id=1)}
        shop = make_shop([{"id": 17, "price": 300}], money=1000)
        bag = make_bag((("medicine", 0, 17, 2),))
        result, _read_bag = enrich(shop, bag, metadata)
        row = result["items"][0]
        self.assertEqual(row["metadata"]["pocket"], "medicine")
        # A wrong pocket would raise "item pocket mismatch" into a blocker.
        self.assertEqual(row["affordable_quantity"], 3)  # min(1000//300, 99, 999-2)
        self.assertIsNone(row["affordable_blocker"])

    def test_zero_and_negative_price_key_items_block(self):
        metadata = {442: make_meta(442, name="Town Map", price=0,
                                   pocket="key_items", pocket_id=4)}
        for price in (0, -350):
            with self.subTest(price=price):
                shop = make_shop([{"id": 442, "price": price}], money=1000)
                result, _read_bag = enrich(shop, make_bag(), metadata)
                row = result["items"][0]
                self.assertIsNone(row["affordable_quantity"])
                self.assertIn("positive", row["affordable_blocker"])

    def test_final_shop_price_overrides_zero_metadata_price(self):
        metadata = {442: make_meta(442, name="Town Map", price=0,
                                   pocket="key_items", pocket_id=4)}
        shop = make_shop([{"id": 442, "price": 100}], money=1000)
        result, _read_bag = enrich(shop, make_bag(), metadata)
        row = result["items"][0]
        self.assertEqual(row["metadata"]["price"], 0)
        self.assertEqual(row["affordable_quantity"], 10)  # 1000 // 100 final price
        self.assertIsNone(row["affordable_blocker"])

    def test_tm_stack_one_from_metadata(self):
        metadata = {328: make_meta(328, name="TM01", price=10000, pocket="tmhm",
                                   pocket_id=2, max_stack=1, machine=True)}
        shop = make_shop([{"id": 328, "price": 10000}], money=10000)
        result, _read_bag = enrich(shop, make_bag(), metadata)
        row = result["items"][0]
        self.assertEqual(row["metadata"]["max_stack"], 1)
        self.assertEqual(row["affordable_quantity"], 1)  # min(1, 99, 1-0)
        self.assertIsNone(row["affordable_blocker"])

    def test_tm_stack_one_owned_is_zero(self):
        metadata = {328: make_meta(328, name="TM01", price=10000, pocket="tmhm",
                                   pocket_id=2, max_stack=1, machine=True)}
        shop = make_shop([{"id": 328, "price": 10000}], money=10000)
        bag = make_bag((("tmhm", 0, 328, 1),))
        result, _read_bag = enrich(shop, bag, metadata)
        row = result["items"][0]
        self.assertEqual(row["affordable_quantity"], 0)
        self.assertIsNone(row["affordable_blocker"])

    def test_tm_shop_flag_accepts_metadata_tmhm_pocket(self):
        metadata = {328: make_meta(328, price=10000, pocket="tmhm",
                                   pocket_id=2, max_stack=1, machine=True)}
        shop = make_shop([{"id": 328, "price": 10000}], money=10000, is_tm_shop=True)
        result, _read_bag = enrich(shop, make_bag(), metadata)
        self.assertEqual(result["items"][0]["affordable_quantity"], 1)
        self.assertIsNone(result["items"][0]["affordable_blocker"])

    def test_ordinary_999_stack_currency_boundaries(self):
        metadata = {4: make_meta(4, price=200)}
        for money, expected in ((0, 0), (199, 0), (200, 1), (399, 1),
                                (1000, 5), (100000, 99)):
            with self.subTest(money=money):
                shop = make_shop([{"id": 4, "price": 200}], money=money)
                result, _read_bag = enrich(shop, make_bag(), metadata)
                row = result["items"][0]
                self.assertEqual(row["affordable_quantity"], expected)
                self.assertIsNone(row["affordable_blocker"])

    def test_ordinary_999_stack_owned_boundaries(self):
        metadata = {4: make_meta(4, price=200)}
        for owned, expected in ((998, 1), (999, 0)):
            with self.subTest(owned=owned):
                shop = make_shop([{"id": 4, "price": 200}], money=100000)
                bag = make_bag((("items", 0, 4, owned),))
                result, _read_bag = enrich(shop, bag, metadata)
                row = result["items"][0]
                self.assertEqual(row["affordable_quantity"], expected)
                self.assertIsNone(row["affordable_blocker"])

    def test_battle_point_currency_boundary(self):
        metadata = {4: make_meta(4, price=200)}
        shop = make_shop([{"id": 4, "price": 3}], money=7, kind="battle_points")
        result, _read_bag = enrich(shop, make_bag(), metadata)
        row = result["items"][0]
        self.assertEqual(row["affordable_quantity"], 2)  # 7 // 3
        self.assertIsNone(row["affordable_blocker"])

    def test_unsupported_metadata_blocks_with_metadata_blocker(self):
        blocker = ("item 113 has an empty 36-byte sentinel record; price, MyItem "
                   "pocket and max_stack are undefined")
        metadata = {113: make_meta(113, supported=False, name=None, price=None,
                                   pocket=None, max_stack=None, blocker=blocker)}
        shop = make_shop([{"id": 113, "price": 100}], money=1000)
        result, _read_bag = enrich(shop, make_bag(), metadata)
        row = result["items"][0]
        self.assertIsNone(row["affordable_quantity"])
        self.assertEqual(row["affordable_blocker"], blocker)
        self.assertFalse(row["metadata"]["supported"])

    def test_missing_pocket_or_max_stack_blocks(self):
        for overrides, expected in (( {"pocket": None}, "no proven pocket"),
                                    ({"max_stack": None}, "no proven max_stack")):
            with self.subTest(overrides=overrides):
                metadata = {4: make_meta(4, price=200, **overrides)}
                shop = make_shop([{"id": 4, "price": 200}], money=1000)
                result, _read_bag = enrich(shop, make_bag(), metadata)
                row = result["items"][0]
                self.assertIsNone(row["affordable_quantity"])
                self.assertIn(expected, row["affordable_blocker"])

    def test_full_bag_blocks_unowned_row_but_not_owned(self):
        capacity = g5shop.POCKET_LAYOUT["items"][1]
        rows = tuple(("items", slot, 100 + slot, 1) for slot in range(capacity))
        metadata = {4: make_meta(4, price=200), 150: make_meta(150, price=200)}
        shop = make_shop([{"id": 4, "price": 200}, {"id": 150, "price": 200}],
                         money=100000)
        result, _read_bag = enrich(shop, make_bag(rows), metadata)
        unowned, owned = result["items"]
        self.assertIsNone(unowned["affordable_quantity"])
        self.assertIn("items pocket is full", unowned["affordable_blocker"])
        self.assertEqual(owned["affordable_quantity"], 99)  # min(500, 99, 999-1)
        self.assertIsNone(owned["affordable_blocker"])

    def test_non_list_shop_states_block_every_row_without_bag_read(self):
        metadata = {4: make_meta(4, price=200)}
        cases = (
            ("camera task state",
             make_shop([{"id": 4, "price": 200}], task_state=3, shop_state=0),
             "not in a list/quantity state"),
            ("yesno state", make_shop([{"id": 4, "price": 200}], shop_state=5),
             "not in a list/quantity state"),
            ("exit state", make_shop([{"id": 4, "price": 200}], shop_state=11),
             "not in a list/quantity state"),
            ("undecoded currency", make_shop([{"id": 4, "price": 200}], currency=False),
             "currency is not decoded"),
        )
        for label, shop, expected in cases:
            with self.subTest(label=label):
                result, read_bag = enrich(shop, make_bag(), metadata)
                row = result["items"][0]
                self.assertIsNone(row["affordable_quantity"])
                self.assertIn(expected, row["affordable_blocker"])
                self.assertEqual(row["metadata"]["id"], 4)
                read_bag.assert_not_called()

    def test_list_and_quantity_states_compute(self):
        metadata = {4: make_meta(4, price=200)}
        for shop_state in (1, 2, 3):
            with self.subTest(shop_state=shop_state):
                shop = make_shop([{"id": 4, "price": 200}],
                                 shop_state=shop_state, money=1000)
                result, read_bag = enrich(shop, make_bag(), metadata)
                self.assertEqual(result["items"][0]["affordable_quantity"], 5)
                self.assertIsNone(result["items"][0]["affordable_blocker"])
                read_bag.assert_called_once()


class BagBallMetadataTests(unittest.TestCase):
    def test_ball_table_mismatch_raises_typed_dataerror_before_ram_reads(self):
        table = mock.Mock()
        table.ball_ids = (1, 2, 3)
        table.battle_ball_ids = (1,)
        with mock.patch.object(w5data, "_item_table", return_value=table), \
                mock.patch.object(w5data.g5capture, "read_bag") as read_bag, \
                mock.patch.object(w5data.g5capture, "ball_inventory") as balls, \
                mock.patch.object(w5data.g5capture, "read_money") as money:
            with self.assertRaises(w5data.DataError) as ctx:
                w5data.bag_state(object())
        self.assertEqual(ctx.exception.code, "BALL_TABLE_MISMATCH")
        self.assertIn("disagree", str(ctx.exception))
        read_bag.assert_not_called()
        balls.assert_not_called()
        money.assert_not_called()


class ZeroGameInputTests(unittest.TestCase):
    def run_command(self, command, target, payload=None, side_effect=None):
        with mock.patch.object(w5ram.gen5ram, "Ram", return_value=object()), \
                mock.patch.object(w5ram.w5data, target, return_value=payload,
                                  side_effect=side_effect), \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})), \
                mock.patch.object(w5ram, "_raw_act") as act, \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "touch") as touch:
            result = getattr(w5ram, command)()
        return result, act, press, touch

    def test_shop_command_with_enriched_rows_sends_no_input(self):
        payload = make_shop([{"id": 4, "price": 200}], money=1000)
        payload["items"] = [dict(payload["items"][0], metadata=make_meta(4, price=200),
                                 affordable_quantity=5, affordable_blocker=None)]
        result, act, press, touch = self.run_command("shop", "shop_state", payload)
        self.assertTrue(result["ok"])
        self.assertEqual(result["items"][0]["affordable_quantity"], 5)
        act.assert_not_called()
        press.assert_not_called()
        touch.assert_not_called()

    def test_bag_command_with_ball_metadata_sends_no_input(self):
        payload = {"bag": {}, "balls": {"counts": {}, "total": 0}, "money": 0,
                   "ball_metadata": {"ball_ids": list(g5capture.BALL_IDS),
                                     "battle_ball_ids": list(range(1, 17)) + [576]}}
        result, act, press, touch = self.run_command("bag", "bag_state", payload)
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["ball_metadata"]["ball_ids"]), 26)
        act.assert_not_called()
        press.assert_not_called()
        touch.assert_not_called()

    def test_ball_table_mismatch_propagates_typed_code(self):
        result, act, press, touch = self.run_command(
            "bag", "bag_state",
            side_effect=w5data.DataError("BALL_TABLE_MISMATCH", "tables disagree"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "BALL_TABLE_MISMATCH")
        act.assert_not_called()
        press.assert_not_called()
        touch.assert_not_called()

    def test_enrichment_only_reads_ram_bytes(self):
        ram = mock.Mock()
        ram.bytes.return_value = bytes(g5shop.BAG_SIZE)
        shop = make_shop([{"id": 4, "price": 200}], money=1000)
        table = mock.Mock()
        table.lookup.side_effect = {4: make_meta(4, price=200)}.__getitem__
        with mock.patch.object(w5data, "_item_table", return_value=table):
            result = w5data._enrich_shop(shop, ram)
        self.assertEqual(result["items"][0]["affordable_quantity"], 5)
        ram.bytes.assert_called_once_with(g5shop.BAG_BASE, g5shop.BAG_SIZE)
        for call in ram.mock_calls:
            self.assertEqual(call[0], "bytes")

    def test_state_poll_never_loads_item_table(self):
        with mock.patch.object(w5ram.w5data, "_item_table") as item_table, \
                mock.patch.object(w5ram.gen5ram, "Ram"), \
                mock.patch.object(w5ram.gen5ram, "state", return_value={
                    "party": [], "player": {"money": 0, "badges": []}, "extras": {}}), \
                mock.patch.object(w5ram.gen5ram, "game_system", return_value=None), \
                mock.patch.object(w5ram.gen5ram, "screen_state",
                                  return_value={"kind": "overworld", "awaiting": None}), \
                mock.patch.object(w5ram.gen5ram, "position", return_value=None):
            w5ram.state()
        item_table.assert_not_called()


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class OfflineRomGoldenTests(unittest.TestCase):
    """Golden checks through the real cached ROM table (offline, read-only)."""

    @classmethod
    def setUpClass(cls):
        cls.table = w5data._item_table()

    def test_key_items_442_and_621_metadata(self):
        for item_id, name in ((442, "Town Map"), (621, "Xtransceiver")):
            with self.subTest(item_id=item_id):
                row = self.table.lookup(item_id)
                self.assertTrue(row["supported"], row["blocker"])
                self.assertEqual(row["name"], name)
                self.assertEqual(row["price"], 0)
                self.assertEqual(row["pocket"], "key_items")
                self.assertEqual(row["max_stack"], 999)

    def test_all_26_balls_match_capture_table(self):
        self.assertEqual(tuple(self.table.ball_ids), tuple(g5capture.BALL_IDS))
        self.assertEqual(len(self.table.ball_ids), 26)
        self.assertEqual(tuple(self.table.battle_ball_ids),
                         tuple(range(1, 17)) + (576,))
        for item_id in g5capture.BALL_IDS:
            with self.subTest(item_id=item_id):
                row = self.table.lookup(item_id)
                self.assertTrue(row["supported"], row["blocker"])
                self.assertTrue(row["is_ball"])
                self.assertEqual(row["pocket"], "items")
                self.assertEqual(row["max_stack"], 999)

    def test_shop_enrichment_golden_442_and_621(self):
        shop = make_shop([{"id": 442, "price": 100}, {"id": 621, "price": 0}],
                         money=1000)
        with mock.patch.object(w5data.g5shop, "read_bag", return_value=make_bag()):
            result = w5data._enrich_shop(shop, object())
        first, second = result["items"]
        self.assertEqual(first["metadata"]["name"], "Town Map")
        self.assertEqual(first["metadata"]["pocket"], "key_items")
        self.assertEqual(first["affordable_quantity"], 10)  # 1000 // 100 final price
        self.assertIsNone(first["affordable_blocker"])
        self.assertEqual(second["metadata"]["name"], "Xtransceiver")
        self.assertIsNone(second["affordable_quantity"])
        self.assertIn("positive", second["affordable_blocker"])
        json.dumps(result)

    def test_shop_enrichment_golden_all_26_balls(self):
        items = [{"id": item_id, "price": 100} for item_id in g5capture.BALL_IDS]
        shop = make_shop(items, money=100000)
        with mock.patch.object(w5data.g5shop, "read_bag", return_value=make_bag()):
            result = w5data._enrich_shop(shop, object())
        self.assertEqual(len(result["items"]), 26)
        for row in result["items"]:
            with self.subTest(item_id=row["id"]):
                self.assertTrue(row["metadata"]["supported"])
                self.assertTrue(row["metadata"]["is_ball"])
                self.assertEqual(row["metadata"]["pocket"], "items")
                self.assertEqual(row["affordable_quantity"], 99)  # SHOP_QUANTITY_MAX
                self.assertIsNone(row["affordable_blocker"])
        battle = [row["id"] for row in result["items"]
                  if row["metadata"]["is_battle_ball"]]
        self.assertEqual(battle, list(range(1, 17)) + [576])
        json.dumps(result)


if __name__ == "__main__":
    unittest.main()
