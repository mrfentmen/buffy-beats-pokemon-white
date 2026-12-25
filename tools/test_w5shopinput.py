import copy
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5shop
import w5shopinput as si


POCKETS = tuple(g5shop.POCKET_LAYOUT)


def bag(rows=()):
    result = {pocket: [] for pocket in POCKETS}
    for pocket, slot, item_id, quantity in rows:
        result[pocket].append({"slot": slot, "id": item_id, "qty": quantity})
    for rows_in_pocket in result.values():
        rows_in_pocket.sort(key=lambda row: row["slot"])
    return result


def metadata(item_id, pocket="items", max_stack=999, supported=True):
    return {
        "supported": supported, "id": item_id, "pocket": pocket,
        "max_stack": max_stack if supported else None,
        "price": 1, "blocker": None if supported else "synthetic blocker",
    }


def shop(state="LIST_POLL", cursor=0, quantity=1, money=1000, price=200,
         owned=0, bag_rows=None, yesno=None, max_quantity=99, next_state=0,
         item_id=4, busy=False, prices=None):
    states = g5shop.SHOP_STATES
    number = states.index(state)
    item_count = 2
    if cursor == item_count:
        cursor_row = {
            "kind": "cancel", "index": cursor, "item_index": None, "value": -2,
            "scroll": 0, "row": cursor, "visible_rows": 3, "count": 3,
        }
    else:
        cursor_row = {
            "kind": "item", "index": cursor, "item_index": cursor, "value": cursor,
            "scroll": 0, "row": cursor, "visible_rows": 3, "count": 3,
        }
    rows = bag(bag_rows if bag_rows is not None else
               (("items", 0, 4, owned),) if owned else ())
    result = {
        "task_state": 4, "task_state_name": "SHOP",
        "shop_state": number, "shop_state_name": state, "next_state": next_state,
        "item_count": item_count,
        "items": [{"id": 4, "price": prices[0] if prices else price},
                  {"id": 5, "price": prices[1] if prices else 250}],
        "cursor": cursor_row, "item_id": item_id, "price": price,
        "quantity": quantity, "max_quantity": max_quantity,
        "is_tm_shop": False, "uses_battle_points": False,
        "money": money, "battle_points": 0,
        "currency": {"kind": "money", "amount": money},
        "bag": rows, "busy": busy,
    }
    if yesno is not None:
        result["yesno"] = yesno
    return result


def yes(selected=0):
    return {"selected": selected, "selection": "YES" if selected == 0 else "NO",
            "values": (0, -2)}


class FakeIO:
    def __init__(self, snapshots, lookup=None):
        self.snapshots = list(snapshots)
        self.lookup = lookup or (lambda item_id: metadata(item_id))
        self.buttons = []
        self.reads = 0
        self.events = []

    def read(self):
        self.reads += 1
        self.events.append("read")
        if not self.snapshots:
            raise AssertionError("unexpected fresh read")
        return copy.deepcopy(self.snapshots.pop(0))

    def press(self, button):
        self.buttons.append(button)
        self.events.append("press:" + button)

    def controller(self):
        return si.ShopInput(self.read, self.press, lookup=self.lookup)


class ShopInputTests(unittest.TestCase):
    def assert_error(self, code, fn, *args):
        with self.assertRaises(si.ShopInputError) as raised:
            fn(*args)
        self.assertEqual(raised.exception.code, code)
        return raised.exception

    def test_explicit_row_selection_uses_buttons_and_fresh_readback(self):
        io = FakeIO([
            shop(cursor=0), shop(cursor=1), shop(cursor=1),
            shop(cursor=1), shop(state="QUANTITY_STEP", cursor=1, item_id=5, price=250,
                                 prices=[200, 250]),
        ])
        result = io.controller().select_row(1)
        self.assertEqual(io.buttons, ["down", "a"])
        self.assertEqual(result.row_index, 1)
        self.assertEqual(result.state, "QUANTITY_STEP")
        self.assertEqual(io.reads, 5)
        self.assertTrue(all(button in si.BUTTONS for button in io.buttons))

    def test_row_selection_never_defaults_to_current_row(self):
        io = FakeIO([shop(cursor=0)])
        self.assert_error(si.INVALID_ROW, io.controller().select_row, None)
        self.assertEqual(io.buttons, [])

    def test_move_to_explicit_row_checks_each_single_step(self):
        io = FakeIO([shop(cursor=0), shop(cursor=1), shop(cursor=1)])
        result = io.controller().move_to_row(1)
        self.assertEqual(io.buttons, ["down"])
        self.assertEqual(result.after["cursor"]["index"], 1)
        self.assertEqual(io.reads, 3)

    def test_increment_and_decrement_use_up_down_and_verify_quantity(self):
        increment_io = FakeIO([
            shop(state="QUANTITY_STEP", quantity=1),
            shop(state="QUANTITY_STEP", quantity=2),
        ])
        increased = increment_io.controller().increment_quantity()
        self.assertEqual(increment_io.buttons, ["up"])
        self.assertEqual(increased.quantity, 2)

        decrement_io = FakeIO([
            shop(state="QUANTITY_STEP", quantity=2),
            shop(state="QUANTITY_STEP", quantity=1),
        ])
        decreased = decrement_io.controller().decrement_quantity()
        self.assertEqual(decrement_io.buttons, ["down"])
        self.assertEqual(decreased.quantity, 1)

    def test_quantity_upper_and_lower_bounds_send_zero_input(self):
        upper = FakeIO([shop(state="QUANTITY_STEP", quantity=2, money=400)])
        self.assert_error(si.INVALID_QUANTITY, upper.controller().increment_quantity)
        self.assertEqual(upper.buttons, [])
        lower = FakeIO([shop(state="QUANTITY_STEP", quantity=1)])
        self.assert_error(si.INVALID_QUANTITY, lower.controller().decrement_quantity)
        self.assertEqual(lower.buttons, [])

    def test_quantity_uses_final_price_owned_stack_and_99_cap(self):
        # Metadata price is deliberately different; final row price wins.
        io = FakeIO([shop(money=100000, price=200, owned=998)])
        self.assertEqual(io.controller().affordable_quantity(0), 1)
        cap_io = FakeIO([shop(money=100000, price=1, owned=0)])
        self.assertEqual(cap_io.controller().affordable_quantity(0), 99)
        lookup_io = FakeIO([shop(money=1000, price=200)],
                           lookup=lambda item_id: metadata(item_id, max_stack=3))
        self.assertEqual(lookup_io.controller().affordable_quantity(0), 3)

    def test_invalid_decoded_quantity_sends_zero_input(self):
        io = FakeIO([shop(state="QUANTITY_STEP", quantity=0)])
        self.assert_error(si.INVALID_QUANTITY, io.controller().increment_quantity)
        self.assertEqual(io.buttons, [])

    def test_quantity_enter_is_busy_and_sends_zero_input(self):
        io = FakeIO([shop(state="QUANTITY_ENTER", quantity=1)])
        self.assert_error(si.BUSY, io.controller().increment_quantity)
        self.assertEqual(io.buttons, [])

    def test_quantity_confirm_verifies_prompt_transition(self):
        io = FakeIO([
            shop(state="QUANTITY_STEP", quantity=2),
            shop(state="YESNO_POLL", quantity=2, yesno=yes(0)),
        ])
        result = io.controller().confirm_quantity()
        self.assertEqual(io.buttons, ["a"])
        self.assertEqual(result.action, "confirm_quantity")
        self.assertFalse(result.pending)
        self.assertFalse(result.purchase_verified)

    def test_final_confirm_requires_decoded_yes(self):
        io = FakeIO([shop(state="YESNO_POLL", quantity=1, yesno=yes(1))])
        self.assert_error(si.YES_NOT_SELECTED, io.controller().confirm_yes)
        self.assertEqual(io.buttons, [])
        missing = FakeIO([shop(state="YESNO_POLL", quantity=1)])
        self.assert_error(si.INVALID_YESNO, missing.controller().confirm_yes)
        self.assertEqual(missing.buttons, [])

    def test_final_confirm_accepts_purchase_state_without_claiming_payment(self):
        before = shop(state="YESNO_POLL", quantity=2, yesno=yes(0))
        after = shop(state="PURCHASE", quantity=2)
        io = FakeIO([before, after])
        result = io.controller().confirm_yes()
        self.assertEqual(io.buttons, ["a"])
        self.assertTrue(result.pending)
        self.assertFalse(result.purchase_verified)
        self.assertEqual(result.money_delta, 0)
        self.assertEqual(result.item_delta, 0)

    def test_final_confirm_claims_only_independent_exact_deltas(self):
        before = shop(state="YESNO_POLL", quantity=2, money=1000, yesno=yes(0))
        after = shop(state="MESSAGE_WAIT", quantity=2, money=600, next_state=9,
                     bag_rows=(("items", 0, 4, 2),))
        io = FakeIO([before, after])
        result = io.controller().confirm_yes()
        self.assertTrue(result.purchase_verified)
        self.assertEqual(result.money_delta, -400)
        self.assertEqual(result.item_delta, 2)
        self.assertTrue(result.pending)

    def test_final_confirm_allows_exact_money_stack_limit_and_latch_reset(self):
        before = shop(state="YESNO_POLL", quantity=1, money=200, price=200, yesno=yes(0))
        after = shop(state="LIST_POLL", quantity=1, money=0, price=0, item_id=0,
                     owned=1, prices=[200, 250])
        io = FakeIO([before, after], lookup=lambda item_id: metadata(item_id, max_stack=1))
        result = io.controller().confirm_yes()
        self.assertTrue(result.purchase_verified)
        self.assertEqual(result.money_delta, -200)
        self.assertEqual(result.item_delta, 1)
        self.assertFalse(result.pending)

    def test_final_confirm_rejects_unproven_money_or_bag_changes(self):
        before = shop(state="YESNO_POLL", quantity=2, money=1000, yesno=yes(0))
        after = shop(state="MESSAGE_WAIT", quantity=2, money=1000, next_state=9)
        io = FakeIO([before, after])
        error = self.assert_error(si.PURCHASE_NOT_VERIFIED, io.controller().confirm_yes)
        self.assertTrue(error.input_sent)
        self.assertEqual(io.buttons, ["a"])

    def test_cancel_verifies_list_poll_and_no_purchase_delta(self):
        io = FakeIO([
            shop(state="QUANTITY_STEP", quantity=2),
            shop(state="LIST_POLL", quantity=2),
        ])
        result = io.controller().cancel()
        self.assertEqual(io.buttons, ["b"])
        self.assertEqual(result.state, "LIST_POLL")
        self.assertFalse(result.purchase_verified)

    def test_cancel_allows_item_latch_reset_without_changing_money_or_bag(self):
        before = shop(state="QUANTITY_STEP", quantity=2, item_id=4, price=200)
        after = shop(state="LIST_POLL", quantity=2, item_id=0, price=0, prices=[200, 250])
        io = FakeIO([before, after])
        result = io.controller().cancel()
        self.assertEqual(io.buttons, ["b"])
        self.assertEqual(result.state, "LIST_POLL")
        self.assertFalse(result.purchase_verified)

    def test_cancel_rejects_transitional_or_changed_readback_without_retry(self):
        io = FakeIO([
            shop(state="QUANTITY_STEP", quantity=2),
            shop(state="LIST_RESUME", quantity=2, next_state=1),
        ])
        error = self.assert_error(si.CANCEL_NOT_CONFIRMED, io.controller().cancel)
        self.assertTrue(error.input_sent)
        self.assertEqual(io.buttons, ["b"])
        self.assertEqual(io.reads, 2)

    def test_cancel_from_list_is_rejected_before_input(self):
        io = FakeIO([shop(state="LIST_POLL")])
        self.assert_error(si.UNSUPPORTED_STATE, io.controller().cancel)
        self.assertEqual(io.buttons, [])

    def test_busy_screen_sends_zero_input(self):
        io = FakeIO([shop(busy=True)])
        self.assert_error(si.BUSY, io.controller().select_row, 1)
        self.assertEqual(io.buttons, [])

    def test_changed_screen_after_input_is_not_retried(self):
        io = FakeIO([
            shop(state="QUANTITY_STEP", quantity=1),
            shop(state="QUANTITY_STEP", quantity=1),
        ])
        error = self.assert_error(si.INPUT_NOT_CONFIRMED, io.controller().increment_quantity)
        self.assertTrue(error.input_sent)
        self.assertEqual(io.buttons, ["up"])
        self.assertEqual(io.reads, 2)

    def test_unsupported_metadata_full_pocket_and_insufficient_money_block_input(self):
        unsupported = FakeIO([shop()], lookup=lambda item_id: metadata(item_id, supported=False))
        self.assert_error(si.MISSING_METADATA, unsupported.controller().select_row, 0)
        self.assertEqual(unsupported.buttons, [])

        full_rows = tuple(("medicine", slot, 100 + slot, 1) for slot in range(0x30))
        full = FakeIO([shop(bag_rows=full_rows)],
                      lookup=lambda item_id: metadata(item_id, pocket="medicine"))
        self.assert_error(si.POCKET_FULL, full.controller().select_row, 0)
        self.assertEqual(full.buttons, [])

        poor = FakeIO([shop(money=199)])
        self.assert_error(si.INSUFFICIENT_FUNDS, poor.controller().select_row, 0)
        self.assertEqual(poor.buttons, [])

    def test_missing_cursor_items_and_bad_transition_are_fail_closed(self):
        missing_cursor = shop()
        del missing_cursor["cursor"]
        io = FakeIO([missing_cursor])
        self.assert_error(si.MISSING_CURSOR, io.controller().select_row, 0)
        self.assertEqual(io.buttons, [])

        missing_items = shop()
        missing_items["items"] = []
        missing_items["item_count"] = 0
        io = FakeIO([missing_items])
        self.assert_error(si.MISSING_ITEMS, io.controller().select_row, 0)
        self.assertEqual(io.buttons, [])

        changed = FakeIO([
            shop(state="QUANTITY_STEP", quantity=1),
            shop(state="MESSAGE_WAIT", quantity=1, next_state=6),
        ])
        self.assert_error(si.SCREEN_CHANGED, changed.controller().increment_quantity)
        self.assertEqual(changed.buttons, ["up"])

    def test_unsupported_state_and_ambiguous_yesno_send_zero_input(self):
        io = FakeIO([shop(state="PURCHASE")])
        self.assert_error(si.UNSUPPORTED_STATE, io.controller().confirm)
        self.assertEqual(io.buttons, [])
        ambiguous = FakeIO([shop(state="YESNO_POLL", yesno={"selected": 0, "values": (1, -2)})])
        self.assert_error(si.INVALID_YESNO, ambiguous.controller().confirm_yes)
        self.assertEqual(ambiguous.buttons, [])


class SparseRam:
    def __init__(self):
        self.data = {}

    def map(self, address, raw):
        for index, value in enumerate(raw):
            self.data[address + index] = value

    def bytes(self, address, size):
        try:
            return bytes(self.data[address + index] for index in range(size))
        except KeyError as exc:
            raise RuntimeError("short synthetic RAM read") from exc


class ShopInputAdapterTests(unittest.TestCase):
    TASK = 0x02210000
    MENU = 0x02210200
    ITEMS = 0x02210300
    TEXT = 0x02210400

    def yesno_ram(self, selected=0, second_value=0xFFFFFFFE):
        ram = SparseRam()
        ram.map(self.TASK + si.YESNO_MENU_OFFSET, struct.pack("<I", self.MENU))
        menu = bytearray(si.YESNO_MENU_SIZE)
        struct.pack_into("<I", menu, 0, self.ITEMS)
        menu[9], menu[10] = 1, 2
        struct.pack_into("<I", menu, 0x28, 2)
        menu[0x2D] = selected
        ram.map(self.MENU, menu)
        entries = bytearray(si.YESNO_ITEMS_SIZE)
        struct.pack_into("<II", entries, 0, self.TEXT, 0)
        struct.pack_into("<II", entries, 8, self.TEXT + 4, second_value)
        ram.map(self.ITEMS, entries)
        ram.map(self.TEXT, b"YES\x00NO\x00")
        return ram

    def test_yesno_decoder_reads_selected_yes_and_no(self):
        for selected, expected in ((0, "YES"), (1, "NO")):
            with self.subTest(selected=selected):
                snapshot = shop(state="YESNO_POLL", yesno=yes(selected))
                snapshot["task_address"] = self.TASK
                decoded = si.decode_yesno(self.yesno_ram(selected), snapshot)
                self.assertEqual(decoded["selection"], expected)
                self.assertEqual(decoded["values"], (0, -2))

    def test_yesno_decoder_rejects_ambiguous_values(self):
        snapshot = shop(state="YESNO_POLL", yesno=yes(0))
        snapshot["task_address"] = self.TASK
        with self.assertRaises(ValueError):
            si.decode_yesno(self.yesno_ram(second_value=1), snapshot)

    def test_from_ram_injects_fresh_shop_bag_and_yesno_reads(self):
        before = shop(state="YESNO_POLL", quantity=1, yesno=yes(0))
        after = shop(state="PURCHASE", quantity=1)
        buttons = []
        with mock.patch.object(si.g5shop, "read_shop", side_effect=[before, after]) as read_shop, \
                mock.patch.object(si.g5shop, "read_bag",
                                  side_effect=[before["bag"], after["bag"]]) as read_bag, \
                mock.patch.object(si, "decode_yesno", return_value=yes(0)) as read_yesno:
            controller = si.ShopInput.from_ram(
                object(), 0x02210000, g5shop.SHOP_WAIT, buttons.append,
                lookup=lambda item_id: metadata(item_id))
            result = controller.confirm_yes()
        self.assertEqual(buttons, ["a"])
        self.assertEqual(read_shop.call_count, 2)
        self.assertEqual(read_bag.call_count, 2)
        self.assertEqual(read_yesno.call_count, 1)
        self.assertTrue(result.pending)
        self.assertFalse(result.purchase_verified)


if __name__ == "__main__":
    unittest.main()
