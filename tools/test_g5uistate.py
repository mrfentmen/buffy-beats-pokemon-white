"""Offline tests for the read-only g5uistate decoders.

Bootstrap must be imported before project modules. No ROM, RAM, emulator,
network, or input is used; every snapshot is synthetic.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5uistate as ui  # noqa: E402
import g5shop  # noqa: E402
import w5shopinput  # noqa: E402


def field_snapshot(**overrides):
    entries = [
        {"id": "back", "label": "Back", "button_id": 0, "slot": 0, "col": 0, "row": 0},
        {"id": "button:1", "label": "Pokédex", "button_id": 1, "slot": 1, "col": 1, "row": 0},
        {"id": "button:2", "label": "Bag", "button_id": 2, "slot": 2, "col": 0, "row": 1},
        {"id": "button:6", "label": "Options", "button_id": 6, "slot": 6, "col": 0, "row": 3},
    ]
    snapshot = {"kind": "field_menu", "state": 3, "awaiting": "choice",
                "layout": 7, "cursor": 2, "chosen_button": None,
                "entries": entries}
    snapshot.update(overrides)
    return snapshot


def bag_snapshot():
    bag = {pocket: [] for pocket in ui.POCKETS}
    bag["items"] = [{"slot": 0, "id": 1, "qty": 5}, {"slot": 1, "id": 2, "qty": 3}]
    bag["medicine"] = [{"slot": 0, "id": 17, "qty": 2}]
    bag["tmhm"] = [{"slot": 0, "id": 100, "qty": 1}]
    return bag


def driver_bag_snapshot():
    """Golden gen5ram.bag shape: occupied rows use count, not qty/slot."""
    bag = {pocket: [] for pocket in ui.POCKETS}
    bag["key_items"] = [
        {"id": 442, "name": "Town Map", "count": 1},
        {"id": 621, "name": "Vs. Seeker", "count": 1},
    ]
    return bag


def physical_bag_snapshot():
    """Golden g5capture.read_bag shape with every physical empty slot."""
    bag = {
        pocket: [{"id": 0, "qty": 0} for _ in range(g5shop.POCKET_LAYOUT[pocket][1])]
        for pocket in ui.POCKETS
    }
    bag["items"][3] = {"id": 1, "qty": 5}
    bag["items"][7] = {"id": 2, "qty": 3}
    bag["medicine"][0] = {"id": 17, "qty": 2}
    bag["tmhm"][108] = {"id": 100, "qty": 1}
    return bag


def party_snapshot():
    return {"party": [
        {"slot": 1, "species_id": 498, "level": 5, "hp": 23, "max_hp": 23},
        {"slot": 2, "species_id": 500, "level": 5, "hp": 0, "max_hp": 21},
    ]}


def shop_snapshot(**overrides):
    snapshot = {
        "kind": "shop", "task_state": 4, "task_state_name": "SHOP",
        "shop_state": 1, "shop_state_name": "LIST_POLL",
        "item_count": 2,
        "items": [{"id": 1, "price": 300}, {"id": 17, "price": 200}],
        "cursor": {"kind": "item", "index": 1, "item_index": 1, "value": 1,
                   "scroll": 0, "row": 1, "visible_rows": 3},
        "busy": False, "awaiting": "choice",
    }
    snapshot.update(overrides)
    return snapshot


class OfflineGateTests(unittest.TestCase):
    def test_bootstrap_precedes_project_imports(self):
        self.assertIn("test_00_offline", sys.modules)

    def test_module_emits_no_input(self):
        exported = [name for name in vars(ui)
                    if name.startswith(("press_", "send_", "tap_", "hold_"))]
        self.assertEqual(exported, [])

    def test_automatic_shop_states_use_the_shared_offline_constant(self):
        self.assertIs(ui.AUTOMATIC_SHOP_STATES, w5shopinput.AUTOMATIC_STATES)


class LayoutLookupTests(unittest.TestCase):
    def test_supported_layouts_have_no_proven_touch_regions(self):
        for screen in ("field_menu", "bag", "party", "shop"):
            with self.subTest(screen=screen):
                desc = ui.layout(screen)
                self.assertEqual(desc.status, ui.SUPPORTED)
                self.assertEqual(desc.regions, ui.UNKNOWN)
                self.assertEqual(desc.centers, ui.UNKNOWN)
                self.assertTrue(desc.source)
                self.assertIn("no in-scope", desc.reason)

    def test_unknown_layout_id_and_screen_are_unknown(self):
        for screen in ("bogus", None, 7, ["shop"]):
            with self.subTest(screen=screen):
                desc = ui.layout(screen)
                self.assertEqual(desc.status, ui.UNKNOWN)
                self.assertEqual(desc.regions, ui.UNKNOWN)

    def test_unsupported_screens_are_blocked(self):
        for screen in ("cggear", "battle", "save", "yes_no", "options"):
            with self.subTest(screen=screen):
                desc = ui.layout(screen)
                self.assertEqual(desc.status, ui.BLOCKED)
                self.assertEqual(desc.regions, ui.BLOCKED)
                self.assertEqual(desc.centers, ui.BLOCKED)
                self.assertTrue(desc.reason)
        self.assertIn("C-Gear", ui.layout("cggear").reason)

    def test_field_menu_layout_byte_is_never_a_proven_layout_id(self):
        result = ui.decode("field_menu", field_snapshot(layout=255))
        self.assertEqual(result.summary["layout_raw"], 255)
        self.assertEqual(result.summary["layout_id"], ui.UNKNOWN)
        self.assertEqual(result.region, ui.UNKNOWN)


class DecoderTests(unittest.TestCase):
    def test_field_menu_valid_snapshot(self):
        result = ui.decode("field_menu", field_snapshot())
        self.assertEqual(result.status, ui.SUPPORTED)
        self.assertEqual(result.summary["cursor"], 2)
        self.assertEqual(result.summary["awaiting"], "choice")
        self.assertEqual(result.summary["entries"][3], (6, "Options", 6))

    def test_field_menu_malformed_entries_fail_closed(self):
        bad = (
            field_snapshot(kind="battle"),
            field_snapshot(state=11),
            field_snapshot(awaiting="unknown"),
            field_snapshot(cursor=7),
            field_snapshot(chosen_button=2, state=3),
            field_snapshot(entries=[{"id": "back", "label": "Wrong",
                                     "button_id": 0, "slot": 0,
                                     "col": 0, "row": 0}]),
            field_snapshot(entries=[{"id": "back", "label": "Back",
                                     "button_id": 0, "slot": 0,
                                     "col": 1, "row": 0}]),
            field_snapshot(entries=[]),
        )
        for snapshot in bad:
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(ui.DecodeError):
                    ui.decode_field_menu(snapshot)

    def test_bag_golden_shop_shape_and_wrapper(self):
        wrapped = ui.decode("bag", {"bag": bag_snapshot(), "money": 4000})
        direct = ui.decode("bag", bag_snapshot())
        self.assertEqual(wrapped.summary["counts"], direct.summary["counts"])
        self.assertEqual(direct.summary["counts"]["items"], 2)
        self.assertEqual(direct.summary["counts"]["medicine"], 1)
        self.assertEqual(direct.summary["case_order"], ui.BAG_CASE_ORDER)
        self.assertEqual(direct.summary["layout_id"], ui.UNKNOWN)
        self.assertIn("g5shop.decode_bag", direct.source)
        self.assertEqual(direct.region, ui.UNKNOWN)

    def test_bag_golden_driver_count_shape(self):
        result = ui.decode_bag(driver_bag_snapshot())
        self.assertEqual(result.status, ui.SUPPORTED)
        self.assertEqual(result.summary["counts"]["key_items"], 2)
        for pocket in ("items", "tmhm", "medicine", "berries"):
            self.assertEqual(result.summary["counts"][pocket], 0)
        self.assertIn("gen5ram.bag", result.source)
        self.assertIn("count", result.source)
        self.assertEqual(result.region, ui.UNKNOWN)
        minimal = driver_bag_snapshot()
        minimal["key_items"] = [{"id": 442, "count": 1}]
        self.assertEqual(ui.decode_bag(minimal).summary["counts"]["key_items"], 1)

    def test_bag_golden_physical_shape_ignores_empty_slots(self):
        bag = physical_bag_snapshot()
        result = ui.decode_bag(bag)
        self.assertEqual(result.summary["counts"]["items"], 2)
        self.assertEqual(result.summary["counts"]["medicine"], 1)
        self.assertEqual(result.summary["counts"]["tmhm"], 1)
        self.assertEqual(result.summary["counts"]["key_items"], 0)
        self.assertEqual(result.summary["counts"]["berries"], 0)
        self.assertGreater(len(bag["items"]), result.summary["counts"]["items"])
        self.assertIn("g5capture.read_bag", result.source)
        self.assertEqual(result.region, ui.UNKNOWN)
        empty = {
            pocket: [{"id": 0, "qty": 0} for _ in range(g5shop.POCKET_LAYOUT[pocket][1])]
            for pocket in ui.POCKETS
        }
        empty_result = ui.decode_bag(empty)
        self.assertTrue(all(count == 0 for count in empty_result.summary["counts"].values()))

    def test_bag_rejects_ambiguous_mixed_and_contradictory_shapes(self):
        ambiguous_wrapper = dict(bag_snapshot(), items=[])
        ambiguous_wrapper["bag"] = bag_snapshot()
        mixed_pockets = driver_bag_snapshot()
        mixed_pockets["items"] = bag_snapshot()["items"]
        mixed_rows = dict(bag_snapshot(), items=[
            {"slot": 0, "id": 1, "qty": 5}, {"id": 2, "count": 3}])
        partial_physical = physical_bag_snapshot()
        partial_physical["berries"] = []
        empty_id_with_quantity = physical_bag_snapshot()
        empty_id_with_quantity["items"][0] = {"id": 0, "qty": 1}
        occupied_with_zero = physical_bag_snapshot()
        occupied_with_zero["items"][0] = {"id": 1, "qty": 0}
        physical_with_slot = physical_bag_snapshot()
        physical_with_slot["items"][0] = {"slot": 0, "id": 0, "qty": 0}
        malformed = (
            ambiguous_wrapper,
            {pocket: [] for pocket in ui.POCKETS if pocket != "berries"},
            {pocket: [] for pocket in ui.POCKETS},
            mixed_pockets,
            mixed_rows,
            partial_physical,
            empty_id_with_quantity,
            occupied_with_zero,
            physical_with_slot,
            dict(bag_snapshot(), items=[{"id": 5, "qty": 1}]),
            dict(bag_snapshot(), items=[{"slot": 0, "id": 1, "count": 5}]),
            dict(bag_snapshot(), items=[{"id": 1, "count": 5, "qty": 5}]),
            dict(bag_snapshot(), items=[{"slot": 0, "id": 1, "qty": 5},
                                        {"slot": 0, "id": 2, "qty": 3}]),
            dict(bag_snapshot(), items=[{"slot": 0, "id": 1, "qty": 5},
                                        {"slot": 1, "id": 1, "qty": 3}]),
            dict(bag_snapshot(), tmhm=[{"slot": 0, "id": 100, "qty": 2}]),
        )
        for snapshot in malformed:
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(ui.DecodeError):
                    ui.decode_bag(snapshot)

    def test_party_valid_and_malformed(self):
        result = ui.decode("party", party_snapshot())
        self.assertEqual(result.summary["count"], 2)
        self.assertEqual(result.summary["fainted"], 1)
        self.assertEqual([row["slot"] for row in result.summary["members"]], [1, 2])
        self.assertEqual(result.summary["layout_id"], ui.UNKNOWN)
        for snapshot in (
            {"party": party_snapshot()["party"] * 3},
            {"party": [dict(party_snapshot()["party"][0], hp=99)]},
            {"party": [party_snapshot()["party"][0],
                       dict(party_snapshot()["party"][1], slot=1)]},
            {"party": [dict(party_snapshot()["party"][0], species_id=0)]},
            {"party": None},
        ):
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(ui.DecodeError):
                    ui.decode_party(snapshot)

    def test_shop_item_and_cancel_cursors(self):
        item = ui.decode("shop", shop_snapshot())
        self.assertEqual(item.summary["state"], "LIST_POLL")
        self.assertEqual(item.summary["cursor_kind"], "item")
        self.assertEqual(item.summary["visible_rows"], 3)
        self.assertEqual(item.summary["interaction"], "READY")
        cancel = shop_snapshot(cursor={"kind": "cancel", "index": 2,
                                       "item_index": None, "value": -2,
                                       "scroll": 0, "row": 2, "visible_rows": 3})
        self.assertEqual(ui.decode_shop(cancel).summary["cursor_kind"], "cancel")

    def test_shop_state_can_be_decoded_from_number_alone(self):
        snapshot = shop_snapshot()
        del snapshot["shop_state_name"]
        self.assertEqual(ui.decode_shop(snapshot).summary["state"], "LIST_POLL")

    def test_shop_malformed_states_cursors_and_rows(self):
        bad = (
            shop_snapshot(shop_state_name="BOGUS"),
            shop_snapshot(shop_state_name="QUANTITY_STEP", shop_state=1),
            shop_snapshot(task_state=5),
            shop_snapshot(items=[]),
            shop_snapshot(item_count=3),
            shop_snapshot(items=[{"id": 1, "price": 0}]),
            shop_snapshot(cursor={"kind": "item", "index": 2,
                                  "item_index": 2, "value": 2,
                                  "scroll": 0, "row": 2, "visible_rows": 3}),
            shop_snapshot(cursor={"kind": "item", "index": 0,
                                  "item_index": 1, "value": 0,
                                  "scroll": 0, "row": 0, "visible_rows": 3}),
            shop_snapshot(cursor={"kind": "cancel", "index": 2,
                                  "item_index": 0, "value": -2,
                                  "scroll": 0, "row": 2, "visible_rows": 3}),
            shop_snapshot(cursor={"kind": "sideways", "index": 0}),
            shop_snapshot(cursor={"kind": "item", "index": 1,
                                  "item_index": 1, "value": 1,
                                  "scroll": 1, "row": 1, "visible_rows": 3}),
            shop_snapshot(cursor={"kind": "item", "index": 1,
                                  "item_index": 1, "value": 1,
                                  "scroll": 0, "row": 1, "visible_rows": 7}),
        )
        for snapshot in bad:
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(ui.DecodeError):
                    ui.decode_shop(snapshot)

    def test_shop_busy_and_automatic_states_block_interaction(self):
        automatic = ui.decode_shop(shop_snapshot(
            shop_state=2, shop_state_name="QUANTITY_ENTER"))
        self.assertEqual(automatic.summary["interaction"], ui.BLOCKED)
        busy = ui.decode_shop(shop_snapshot(busy=True))
        self.assertEqual(busy.summary["interaction"], ui.BLOCKED)
        locked = ui.decode_shop(shop_snapshot(awaiting="animation"))
        self.assertEqual(locked.summary["interaction"], ui.BLOCKED)
        self.assertNotIn("buttons", automatic.summary)

    def test_unsupported_and_unknown_screens_do_not_decode(self):
        for screen, status in (("cggear", ui.BLOCKED), ("battle", ui.BLOCKED),
                               ("bogus", ui.UNKNOWN)):
            with self.subTest(screen=screen):
                result = ui.decode(screen, {})
                self.assertEqual(result.status, status)
                self.assertEqual(result.summary, {})
                self.assertEqual(result.region, status)


class NavigationTests(unittest.TestCase):
    def test_supported_navigation_is_descriptive_and_unresolved(self):
        for screen, action in (("field_menu", "cursor"), ("bag", "case"),
                               ("party", "select"), ("shop", "cursor")):
            with self.subTest(screen=screen, action=action):
                nav = ui.navigation(screen, action)
                self.assertEqual(nav.status, ui.SUPPORTED)
                self.assertIn("UNKNOWN", nav.description)
                self.assertTrue(nav.source)
        self.assertEqual(ui.POCKETS, tuple(g5shop.POCKET_LAYOUT))

    def test_unsupported_navigation_is_blocked(self):
        for screen, action in (("cggear", "launch"), ("shop", "buy"),
                               ("bag", "touch"), ("field_menu", "press_a")):
            with self.subTest(screen=screen, action=action):
                nav = ui.navigation(screen, action)
                self.assertEqual(nav.status, ui.BLOCKED)
                self.assertEqual(nav.description, ui.BLOCKED)
        self.assertEqual(ui.navigation("bogus", "cursor").status, ui.UNKNOWN)


class RegionResolverTests(unittest.TestCase):
    def test_single_hit_dead_zone_and_ambiguous_edge(self):
        regions = [(0, 10, 0, 10), (0, 10, 10, 20)]
        self.assertEqual(ui.resolve_region(regions, 5, 5), 0)
        self.assertEqual(ui.resolve_region(regions, 15, 5), 1)
        self.assertEqual(ui.resolve_region(regions, 10, 5), ui.UNKNOWN)
        self.assertEqual(ui.resolve_region(regions, 5, 11), ui.UNKNOWN)
        self.assertEqual(ui.resolve_region(regions, 5, 192), ui.UNKNOWN)
        self.assertEqual(ui.resolve_region(regions, -1, 5), ui.UNKNOWN)

    def test_malformed_regions_fail_closed(self):
        for regions in ([], "not-regions", [(0, 10, 0)],
                        [(20, 10, 0, 5)], [(0, 193, 0, 5)],
                        [(0, 10, 0, 257)], [None]):
            with self.subTest(regions=regions):
                self.assertEqual(ui.resolve_region(regions, 0, 0), ui.UNKNOWN)

    def test_region_center_uses_inclusive_projection(self):
        self.assertEqual(ui.Region(24, 144, 0, 255).center(), (127, 84))


if __name__ == "__main__":
    unittest.main()
