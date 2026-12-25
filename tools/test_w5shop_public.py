"""Fully mocked public shop_buy and fresh-RAM adapter tests."""
import copy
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
import g5shop
import w5ram
import w5shopinput as si
from test_w5shopinput import metadata, shop, yes


VALID = {"row_index": 0, "quantity": 1, "hold": 6, "settle": 25}
SCRIPT = {"script_work": 0x02100280, "wait": g5shop.SHOP_WAIT}


def snapshot(state="LIST_POLL", cursor=0, quantity=1, money=1000,
             item_id=4, price=200, bag_rows=None, yesno=None, next_state=0):
    return shop(state=state, cursor=cursor, quantity=quantity, money=money,
                item_id=item_id, price=price, prices=[200, 250],
                bag_rows=bag_rows, yesno=yesno, next_state=next_state)


class PurchaseFlow:
    """Synthetic shop state machine; all external effects are in-memory."""

    def __init__(self, row=0, money=1000, price=200, item_id=4,
                 no=False, automatic=False, stick=False):
        self.row = row
        self.price = price
        self.item_id = item_id
        self.no = no
        self.automatic = automatic
        self.stick = stick
        self.current = snapshot(money=money)
        self.buttons = []
        self.waits = []
        self.reads = 0

    def selected(self, state, **kwargs):
        bag_rows = tuple(
            (pocket, row["slot"], row["id"], row["qty"])
            for pocket, rows in self.current["bag"].items() for row in rows)
        values = dict(cursor=self.row, item_id=self.item_id, price=self.price,
                      money=self.current.get("money", 1000),
                      quantity=self.current.get("quantity", 1), bag_rows=bag_rows)
        values.update(kwargs)
        return snapshot(state=state, **values)

    def read(self):
        self.reads += 1
        return copy.deepcopy(self.current)

    def press(self, button):
        self.buttons.append(button)
        state = self.current["shop_state_name"]
        cursor = self.current["cursor"]["index"]
        if button == "down" and state == "LIST_POLL" and cursor < self.row:
            self.current = self.selected("LIST_POLL")
            return
        if button == "a" and state == "LIST_POLL":
            self.current = self.selected(
                "QUANTITY_ENTER" if self.automatic else "QUANTITY_STEP",
                quantity=1)
            return
        if button == "up" and state == "QUANTITY_STEP":
            self.current = self.selected(
                "QUANTITY_STEP", quantity=self.current["quantity"] + 1)
            return
        if button == "a" and state == "QUANTITY_STEP":
            if self.automatic:
                self.current = self.selected("YESNO_OPEN", next_state=7)
            else:
                self.current = self.selected(
                    "YESNO_POLL", yesno=yes(1 if self.no else 0))
            return
        if button == "a" and state == "YESNO_POLL":
            if self.no:
                raise AssertionError("A must never be pressed on NO")
            quantity = self.current["quantity"]
            if self.automatic:
                self.current = self.selected("PURCHASE", quantity=quantity)
            else:
                self.current = self.selected(
                    "LIST_POLL", quantity=quantity,
                    money=self.current["money"] - self.price * quantity,
                    item_id=0, price=0,
                    bag_rows=(("items", 0, self.item_id, quantity),))
            return
        raise AssertionError("unexpected input %s in %s" % (button, state))

    def wait(self, frames):
        self.waits.append(frames)
        state = self.current["shop_state_name"]
        if state == "QUANTITY_ENTER":
            self.current = self.selected("QUANTITY_STEP", quantity=1)
        elif state == "YESNO_OPEN":
            self.current = self.selected(
                "YESNO_POLL", yesno=yes(1 if self.no else 0))
        elif state == "PURCHASE" and not self.stick:
            quantity = self.current["quantity"]
            self.current = self.selected(
                "MESSAGE_WAIT", quantity=quantity,
                money=self.current["money"] - self.price * quantity,
                bag_rows=(("items", 0, self.item_id, quantity),), next_state=4)
        elif state == "MESSAGE_WAIT" and not self.stick:
            self.current = self.selected(
                "LIST_POLL", item_id=0, price=0)
        # A stuck automatic state deliberately remains unchanged.

    def controller(self, max_stack=999):
        return si.ShopInput(
            self.read, self.press,
            lookup=lambda item_id: metadata(item_id, max_stack=max_stack))


class FreshRamFactoryTests(unittest.TestCase):
    def test_factory_is_called_for_every_shop_bag_and_yesno_read(self):
        before = snapshot("YESNO_POLL", yesno=yes(0))
        after = snapshot("PURCHASE")
        rams = [object() for _ in range(5)]
        factory = mock.Mock(side_effect=rams)
        buttons = []
        with mock.patch.object(si.g5shop, "read_shop",
                               side_effect=[before, after]) as read_shop, \
                mock.patch.object(si.g5shop, "read_bag",
                                  side_effect=[before["bag"], after["bag"]]) as read_bag, \
                mock.patch.object(si, "decode_yesno", return_value=yes(0)) as read_yesno:
            controller = si.ShopInput.from_ram(
                factory, SCRIPT["script_work"], SCRIPT["wait"], buttons.append,
                lookup=lambda item_id: metadata(item_id))
            result = controller.confirm_yes()
        self.assertTrue(result.pending)
        self.assertEqual(buttons, ["a"])
        self.assertEqual(factory.call_count, 5)
        self.assertEqual(factory.call_args_list, [mock.call()] * 5)
        self.assertEqual([call.args[0] for call in read_shop.call_args_list],
                         [rams[0], rams[3]])
        self.assertEqual([call.args[0] for call in read_bag.call_args_list],
                         [rams[1], rams[4]])
        self.assertEqual(read_yesno.call_args.args[0], rams[2])

    def test_non_callable_object_caller_keeps_the_same_ram_object(self):
        ram = object()
        before = snapshot("YESNO_POLL", yesno=yes(0))
        after = snapshot("PURCHASE")
        with mock.patch.object(si.g5shop, "read_shop",
                               side_effect=[before, after]) as read_shop, \
                mock.patch.object(si.g5shop, "read_bag",
                                  side_effect=[before["bag"], after["bag"]]) as read_bag, \
                mock.patch.object(si, "decode_yesno", return_value=yes(0)) as read_yesno:
            controller = si.ShopInput.from_ram(
                ram, SCRIPT["script_work"], SCRIPT["wait"], lambda button: None,
                lookup=lambda item_id: metadata(item_id))
            controller.confirm_yes()
        for reader in (read_shop, read_bag, read_yesno):
            for call in reader.call_args_list:
                self.assertIs(call.args[0], ram)


class ShopBuyFlowTests(unittest.TestCase):
    def test_valid_explicit_row_and_one_step_quantity_purchase(self):
        flow = PurchaseFlow(row=1, price=250, item_id=5)
        result = flow.controller().buy(
            1, 2, max_polls=8, wait_frames=0, wait=flow.wait)
        self.assertFalse(result.pending)
        self.assertTrue(result.purchase_verified)
        self.assertEqual(flow.buttons, ["down", "a", "up", "a", "a"])
        self.assertEqual(result.money_delta, -500)
        self.assertEqual(result.item_delta, 2)
        self.assertEqual(result.item_after, 2)

    def test_exact_money_and_max_stack_are_allowed_and_verified(self):
        flow = PurchaseFlow(money=200, price=200)
        result = flow.controller(max_stack=1).buy(
            0, 1, max_polls=4, wait_frames=0, wait=flow.wait)
        self.assertTrue(result.purchase_verified)
        self.assertFalse(result.pending)
        self.assertEqual(result.money_after, 0)
        self.assertEqual(result.item_after, 1)

    def test_no_selection_stops_before_final_a(self):
        flow = PurchaseFlow(no=True)
        with self.assertRaises(si.ShopInputError) as raised:
            flow.controller().buy(0, 1, max_polls=4, wait_frames=0, wait=flow.wait)
        self.assertEqual(raised.exception.code, si.YES_NOT_SELECTED)
        self.assertEqual(flow.buttons, ["a", "a"])
        self.assertEqual(flow.current["shop_state_name"], "YESNO_POLL")

    def test_automatic_states_use_bounded_fresh_read_polling(self):
        flow = PurchaseFlow(automatic=True)
        result = flow.controller().buy(
            0, 1, max_polls=8, wait_frames=3, wait=flow.wait)
        self.assertTrue(result.purchase_verified)
        self.assertFalse(result.pending)
        self.assertEqual(flow.waits, [3, 3, 3, 3])
        self.assertEqual(flow.buttons, ["a", "a", "a"])
        self.assertGreaterEqual(flow.reads, 10)

    def test_final_automatic_state_returns_pending_at_poll_cap(self):
        flow = PurchaseFlow(automatic=True, stick=True)
        result = flow.controller().buy(
            0, 1, max_polls=4, wait_frames=1, wait=flow.wait)
        self.assertTrue(result.pending)
        self.assertFalse(result.purchase_verified)
        self.assertEqual(result.blocker, si.MAX_POLLS)
        self.assertEqual(result.state, "PURCHASE")
        self.assertEqual(flow.buttons, ["a", "a", "a"])
        self.assertEqual(len(flow.waits), 4)

    def test_unaffordable_target_blocks_before_any_input(self):
        flow = PurchaseFlow(money=100, price=200)
        with self.assertRaises(si.ShopInputError) as raised:
            flow.controller().buy(0, 1, max_polls=4, wait_frames=0, wait=flow.wait)
        self.assertEqual(raised.exception.code, si.INSUFFICIENT_FUNDS)
        self.assertEqual(flow.buttons, [])


class PublicShopBuyTests(unittest.TestCase):
    def setUp(self):
        self.mocked = []
        self.ram = self.patch(w5ram.gen5ram, "Ram")
        self.direct_ram = self.patch(w5ram.gen5ram, "DirectRam")
        self.press = self.patch(w5ram, "press")
        self.hold = self.patch(w5ram, "hold")
        self.touch = self.patch(w5ram, "touch")
        self.wait = self.patch(w5ram, "wait")
        self.raw_act = self.patch(w5ram, "_raw_act")
        self.call = self.patch(w5ram, "_call")
        self.wait_frames = self.patch(w5ram, "_wait_frames")
        self.with_session = self.patch(w5ram.mc, "_with_session")
        self.rpc = self.patch(w5ram.mc, "_rpc")
        self.script = self.patch(w5ram.w5data, "shop_script", return_value=SCRIPT)
        self.from_ram = self.patch(w5ram.w5shopinput.ShopInput, "from_ram")
        self.print_result = self.patch(w5ram, "_print_result")

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        mocked = patcher.start()
        self.mocked.append(mocked)
        return mocked

    def reset(self):
        for mocked in self.mocked:
            mocked.reset_mock()

    def assert_no_input_or_ram(self):
        for mocked in (self.ram, self.direct_ram, self.press, self.hold,
                       self.touch, self.wait, self.raw_act, self.call,
                       self.wait_frames, self.with_session, self.rpc):
            mocked.assert_not_called()

    def test_public_binding_uses_ram_factory_and_explicit_hold_settle(self):
        controller = mock.Mock()
        sentinel = {"ok": True, "pending": False}
        self.from_ram.return_value = controller

        def buy(*args, **kwargs):
            binding = self.from_ram.call_args.args[3]
            binding("down")
            return sentinel

        controller.buy.side_effect = buy
        options = dict(VALID, hold=7, settle=9, max_polls=12, wait_frames=4)
        result = w5ram.shop_buy(options)
        self.assertIs(result, sentinel)
        args = self.from_ram.call_args.args
        self.assertIs(args[0], self.ram)
        self.assertEqual(args[1:3], (SCRIPT["script_work"], SCRIPT["wait"]))
        self.press.assert_called_once_with("down", hold=7, settle=9)
        self.assertEqual(controller.buy.call_args.args, (0, 1))
        self.assertEqual(controller.buy.call_args.kwargs["max_polls"], 12)
        self.assertEqual(controller.buy.call_args.kwargs["wait_frames"], 4)
        self.assertIs(controller.buy.call_args.kwargs["wait"], self.wait)

    def test_public_valid_flow_returns_evidence_mapping(self):
        flow = PurchaseFlow(row=1, price=250, item_id=5)
        self.from_ram.return_value = flow.controller()
        result = w5ram.shop_buy(dict(VALID, row_index=1, quantity=2))
        self.assertTrue(result["ok"])
        self.assertTrue(result["completed"])
        self.assertFalse(result["pending"])
        self.assertTrue(result["purchase_verified"])
        self.assertEqual(result["money_delta"], -500)
        self.assertEqual(result["item_delta"], 2)
        self.assertEqual(result["buttons"], ["down", "a", "up", "a", "a"])

    def test_public_no_selection_is_typed_pending_and_never_presses_a_on_no(self):
        flow = PurchaseFlow(no=True)
        self.from_ram.return_value = flow.controller()
        result = w5ram.shop_buy(VALID)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], si.YES_NOT_SELECTED)
        self.assertTrue(result["pending"])
        self.assertEqual(result["shop_state"], "YESNO_POLL")
        self.assertEqual(flow.buttons, ["a", "a"])

    def test_public_automatic_flow_uses_only_bounded_public_wait(self):
        flow = PurchaseFlow(automatic=True)
        self.from_ram.return_value = flow.controller()
        self.wait.side_effect = flow.wait
        result = w5ram.shop_buy(dict(VALID, max_polls=8, wait_frames=3))
        self.assertTrue(result["ok"])
        self.assertEqual(self.wait.call_args_list, [mock.call(3)] * 4)
        self.assertEqual(flow.buttons, ["a", "a", "a"])

    def test_public_final_automatic_timeout_preserves_pending(self):
        flow = PurchaseFlow(automatic=True, stick=True)
        self.from_ram.return_value = flow.controller()
        self.wait.side_effect = flow.wait
        result = w5ram.shop_buy(dict(VALID, max_polls=4, wait_frames=1))
        self.assertFalse(result["ok"])
        self.assertFalse(result["completed"])
        self.assertTrue(result["pending"])
        self.assertEqual(result["error"]["code"], si.MAX_POLLS)
        self.assertEqual(result["shop_state"], "PURCHASE")
        self.assertEqual(self.wait.call_count, 4)
        self.assertEqual(flow.buttons, ["a", "a", "a"])

    def test_missing_shop_context_returns_blocker_without_input(self):
        self.script.side_effect = w5ram.w5data.DataError(
            "NOT_SHOP", "no active White StepShopTask")
        result = w5ram.shop_buy(VALID)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NOT_SHOP")
        self.assertFalse(result["pending"])
        self.from_ram.assert_not_called()
        self.press.assert_not_called()
        self.wait.assert_not_called()

    def test_public_unaffordable_blocker_sends_no_input(self):
        flow = PurchaseFlow(money=100, price=200)
        self.from_ram.return_value = flow.controller()
        result = w5ram.shop_buy(VALID)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], si.INSUFFICIENT_FUNDS)
        self.assertFalse(result["input_sent"])
        self.assertEqual(flow.buttons, [])

    def test_invalid_options_and_cap_overflow_happen_before_ram_or_input(self):
        cases = [
            {}, [], None, lambda: {},
            {"row_index": 0},
            dict(VALID, unknown=1),
            dict(VALID, hold=lambda: 6),
            dict(VALID, row_index=40), dict(VALID, row_index=-1),
            dict(VALID, quantity=0), dict(VALID, quantity=100),
            dict(VALID, hold=0), dict(VALID, hold=31),
            dict(VALID, settle=-1), dict(VALID, settle=61),
            dict(VALID, max_polls=0), dict(VALID, max_polls=241),
            dict(VALID, wait_frames=-1), dict(VALID, wait_frames=31),
            dict(VALID, quantity=True),
        ]
        for options in cases:
            with self.subTest(options=repr(options)):
                self.reset()
                with self.assertRaises(w5ram.ShopBuyError) as raised:
                    w5ram.shop_buy(options)
                self.assertEqual(raised.exception.code, "INVALID_CONFIG")
                self.assert_no_input_or_ram()
                self.script.assert_not_called()
                self.from_ram.assert_not_called()

    def test_act_rejects_caller_addresses_before_execution(self):
        for key in ("script_work", "task_address", "wait", "ram", "press"):
            with self.subTest(key=key):
                self.reset()
                action = {"type": "shop_buy", "options": dict(VALID), key: 1}
                with self.assertRaises(w5ram.ShopBuyError) as raised:
                    w5ram.act(action)
                self.assertEqual(raised.exception.code, "INVALID_CONFIG")
                self.assert_no_input_or_ram()
                self.script.assert_not_called()
                self.from_ram.assert_not_called()

    def test_invalid_cli_json_is_typed_before_execution(self):
        with self.assertRaises(w5ram.ShopBuyError) as raised:
            w5ram.main(["shop_buy", "{not json"])
        self.assertEqual(raised.exception.code, "INVALID_JSON")
        self.assert_no_input_or_ram()
        self.script.assert_not_called()
        self.from_ram.assert_not_called()
        self.print_result.assert_not_called()

    def test_non_object_cli_json_and_act_json_are_rejected_before_execution(self):
        for argv in (["shop_buy", "[]"], ["act", "{not json"]):
            with self.subTest(argv=argv):
                self.reset()
                with self.assertRaises(w5ram.ShopBuyError) as raised:
                    w5ram.main(argv)
                self.assertEqual(raised.exception.code,
                                 "INVALID_CONFIG" if argv[0] == "shop_buy" else "INVALID_JSON")
                self.assert_no_input_or_ram()
                self.script.assert_not_called()
                self.from_ram.assert_not_called()
                self.print_result.assert_not_called()

    def test_act_and_cli_dispatch_exactly_once(self):
        sentinel = {"ok": True, "pending": False}
        with mock.patch.object(w5ram, "shop_buy", return_value=sentinel) as buy:
            self.assertIs(w5ram.act({"type": "shop_buy", "options": dict(VALID)}), sentinel)
            buy.assert_called_once_with(dict(VALID))
            buy.reset_mock()
            self.assertEqual(w5ram.main(["shop_buy", json.dumps(VALID)]), 0)
            buy.assert_called_once_with(dict(VALID))
            self.print_result.assert_called_once_with(sentinel)

    def test_state_poll_never_starts_shop_buy(self):
        with mock.patch.object(w5ram, "shop_buy") as buy, \
                mock.patch.object(w5ram.gen5ram, "state", return_value={
                    "party": [], "player": {"money": 0, "badges": []}, "extras": {}}), \
                mock.patch.object(w5ram.gen5ram, "game_system", return_value=None), \
                mock.patch.object(w5ram.gen5ram, "screen_state",
                                  return_value={"kind": "overworld", "awaiting": None}), \
                mock.patch.object(w5ram.gen5ram, "position", return_value=None):
            w5ram.state()
        buy.assert_not_called()
        self.script.assert_not_called()
        self.from_ram.assert_not_called()
        self.press.assert_not_called()
        self.wait.assert_not_called()


if __name__ == "__main__":
    unittest.main()
