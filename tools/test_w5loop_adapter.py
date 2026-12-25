"""Offline read-only adapter, routing, and nurse-guard tests."""
import copy
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5rom
import gen5ram
import w5loop
import w5loop_adapter


OVERWORLD = {"kind": "overworld", "awaiting": None, "entries": []}


def position(zone=319, x=748, y=642, facing="right"):
    return {"zone": zone, "x": x, "y": y, "height": 0, "facing": facing}


def team():
    return [{
        "pid": "aaaa", "species_id": 498, "hp": 20, "max_hp": 20,
        "status_raw": 0, "pp_ups": [0, 0, 0, 0],
        "moves": [{"id": 33, "name": "Tackle", "slot": 0, "base_pp": 35,
                   "pp": 35, "max_pp": 35}],
    }]


def public_state(screen=None, pos=None):
    return {
        "screen": copy.deepcopy(screen or OVERWORLD),
        "position": copy.deepcopy(pos or position()),
        "team": team(),
        "battle_status": 0xFFFF,
        "storage": {"boxes": "must not be polled"},
    }


class FakeDriver:
    def __init__(self, raw=None):
        self.raw = public_state() if raw is None else raw
        self.state = mock.Mock(side_effect=self._state)
        # Every input method is explosive: these tests prove it is never called.
        self.go_to = mock.Mock(side_effect=AssertionError("go_to input"))
        self.step = mock.Mock(side_effect=AssertionError("step input"))
        self.attack = mock.Mock(side_effect=AssertionError("fight input"))
        self.run = mock.Mock(side_effect=AssertionError("run input"))
        self.interact = mock.Mock(side_effect=AssertionError("nurse input"))
        self.advance_dialogue = mock.Mock(side_effect=AssertionError("advance input"))
        self.choose = mock.Mock(side_effect=AssertionError("choose input"))
        self.wait = mock.Mock(side_effect=AssertionError("wait input"))
        self.storage = mock.Mock(side_effect=AssertionError("storage read"))

    def _state(self):
        raw = self.raw() if callable(self.raw) else self.raw
        return copy.deepcopy(raw)

    def assert_no_input(self, test):
        for method in (self.go_to, self.step, self.attack, self.run, self.interact,
                       self.advance_dialogue, self.choose, self.wait, self.storage):
            method.assert_not_called()


def ram(status=0):
    return SimpleNamespace(u16=mock.Mock(return_value=status))


def route_edge():
    return {
        "source_zone": 0, "target_zone": 1, "connect_index": 0,
        "class": "door", "exit_dir": 3,
        "crossings": [{
            "source_tile": (1, 0),
            "arrival": {"kind": "grid", "tile": (0, 0), "height": 0, "zone_id": 1},
        }],
    }


def route_collision(blocked_source=frozenset(((2, 0),))):
    def load(zone):
        blocked = set(blocked_source if zone == 0 else ())
        matrix = {"fmt": 0, "w": 1, "h": 1, "collision_complete": True}
        return ([(0, 0, 0)], blocked, ()), matrix
    return load


class SnapshotTests(unittest.TestCase):
    def test_current_and_fresh_use_public_state_and_independent_status(self):
        first = public_state()
        second = public_state({"kind": "battle_action", "awaiting": "choice", "entries": []})
        driver = FakeDriver()
        driver.state = mock.Mock(side_effect=[first, second])
        rams = [ram(0), ram(0x2100)]
        factory = mock.Mock(side_effect=rams)
        classifier = mock.Mock(return_value={"kind": "wild"})
        adapters = w5loop_adapter.build_adapters(
            driver, factory, classifier, graph_loader=lambda: {},
            collision_loader=lambda zone: None)

        current = adapters["current_state"]()
        fresh = adapters["fresh_ram"]()

        self.assertEqual(current["battle_status"], 0)
        self.assertEqual(fresh["battle_status"], 0x2100)
        self.assertEqual(current["screen"], first["screen"])
        self.assertEqual(fresh["position"], second["position"])
        self.assertEqual(fresh["team"], second["team"])
        self.assertEqual(fresh["battle_kind"], {"kind": "wild"})
        self.assertIs(classifier.call_args.args[0], rams[1])
        self.assertNotIn("storage", fresh)
        self.assertEqual(driver.state.call_count, 2)
        self.assertEqual(factory.call_count, 2)
        for view in rams:
            view.u16.assert_called_once_with(gen5ram.BATTLE_STATUS)
        driver.assert_no_input(self)


class BattleClassificationTests(unittest.TestCase):
    def test_supported_wild_uses_a_fresh_ram_and_sends_no_input(self):
        driver = FakeDriver()
        fresh = ram(0x2100)
        classifier = mock.Mock(return_value={"kind": "wild"})
        adapters = w5loop_adapter.build_adapters(
            driver, lambda: fresh, classifier, graph_loader=lambda: {},
            collision_loader=lambda zone: None)
        snapshot = {"battle_status": 0x2100,
                    "screen": {"kind": "battle_action", "awaiting": "choice"},
                    "battle_kind": {"kind": "wild"}}
        self.assertTrue(adapters["battle"]["is_wild"](snapshot))
        classifier.assert_called_once_with(fresh)
        fresh.u16.assert_called_once_with(gen5ram.BATTLE_STATUS)
        driver.assert_no_input(self)


class DisabledIterationTests(unittest.TestCase):
    def test_built_adapters_are_not_validated_read_or_used_by_run_iteration(self):
        driver = FakeDriver()
        factory = mock.Mock()
        classifier = mock.Mock()
        graph_loader = mock.Mock()
        collision_loader = mock.Mock()
        adapters = w5loop_adapter.build_adapters(
            driver, factory, classifier, graph_loader=graph_loader,
            collision_loader=collision_loader)

        result = w5loop.run_iteration(adapters)

        self.assertIs(result["ok"], False)
        self.assertEqual(result["blocker"], "FARM_AUTOMATION_DISABLED")
        self.assertEqual(result["error"]["code"], "FARM_AUTOMATION_DISABLED")
        driver.state.assert_not_called()
        factory.assert_not_called()
        classifier.assert_not_called()
        graph_loader.assert_not_called()
        collision_loader.assert_not_called()
        driver.assert_no_input(self)

    def test_public_guard_precedes_mapping_and_options_validation(self):
        result = w5loop.run_iteration(object(), object())
        self.assertIs(result["ok"], False)
        self.assertEqual(result["error"]["code"], "FARM_AUTOMATION_DISABLED")


class RoutingTests(unittest.TestCase):
    def test_same_tile_is_an_empty_verified_route_without_rom_reads(self):
        driver = FakeDriver()
        graph_loader = mock.Mock()
        collision_loader = mock.Mock()
        adapters = w5loop_adapter.build_adapters(
            driver, lambda: ram(), graph_loader=graph_loader,
            collision_loader=collision_loader)
        pos = {"zone": 319, "x": 748, "y": 642, "height": 0}
        result = adapters["routing"]["plan"](pos, dict(pos))
        self.assertEqual(result, {"verified": True, "targets": []})
        graph_loader.assert_not_called()
        collision_loader.assert_not_called()
        driver.assert_no_input(self)

    def test_verified_route_returns_public_goal_target_without_input(self):
        driver = FakeDriver()
        edge = route_edge()
        graph_loader = mock.Mock(return_value={0: [edge], 1: []})
        collision_loader = mock.Mock(side_effect=route_collision())
        adapters = w5loop_adapter.build_adapters(
            driver, lambda: ram(), graph_loader=graph_loader,
            collision_loader=collision_loader)
        start = {"zone": 0, "x": 0, "y": 0, "height": 0}
        goal = {"zone": 1, "x": 2, "y": 0}

        result = adapters["routing"]["plan"](start, goal)

        self.assertEqual(result, {"verified": True, "targets": [goal]})
        graph_loader.assert_called_once_with()
        self.assertEqual(collision_loader.call_args_list, [mock.call(0), mock.call(1)])
        driver.assert_no_input(self)

    def test_collision_blocker_returns_none_without_input(self):
        driver = FakeDriver()
        edge = route_edge()
        adapters = w5loop_adapter.build_adapters(
            driver, lambda: ram(), graph_loader=lambda: {0: [edge], 1: []},
            collision_loader=route_collision(frozenset(((1, 0), (2, 0)))))
        result = adapters["routing"]["plan"](
            {"zone": 0, "x": 0, "y": 0, "height": 0}, {"zone": 1, "x": 2, "y": 0})
        self.assertIsNone(result)
        driver.assert_no_input(self)


class NurseDialogueTests(unittest.TestCase):
    def nurse_state(self, script_id=2100):
        screen = {
            "kind": "yes_no", "awaiting": "choice", "script_id": script_id,
            "entries": [
                {"id": "option:yes", "label": "Yes", "enabled": True},
                {"id": "option:no", "label": "No", "enabled": True},
            ],
        }
        return public_state(screen, position(398, 7, 12, "up"))

    def adapters(self, driver):
        return w5loop_adapter.build_adapters(
            driver, lambda: ram(0), graph_loader=lambda: {},
            collision_loader=lambda zone: None)

    def test_fresh_yes_no_preserves_parent_script_without_choosing(self):
        driver = FakeDriver(self.nurse_state())
        adapters = self.adapters(driver)
        fresh = adapters["fresh_ram"]()
        self.assertEqual(fresh["screen"]["script_id"], 2100)
        self.assertEqual(w5loop._script_id(fresh), 2100)
        driver.assert_no_input(self)

    def test_wrong_parent_script_blocks_choose_before_input(self):
        driver = FakeDriver(self.nurse_state(2099))
        adapters = self.adapters(driver)
        result = adapters["dialogue"]["choose"]("option:yes")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "WRONG_NURSE_SCREEN")
        driver.assert_no_input(self)

    def test_nurse_interact_rejects_any_other_profile_before_reads_or_input(self):
        driver = FakeDriver()
        adapters = self.adapters(driver)
        profile = dict(w5loop.NURSE_PROFILE, zone=397)
        result = adapters["nurse"]["interact"](profile)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NURSE_PROFILE_UNSUPPORTED")
        driver.state.assert_not_called()
        driver.assert_no_input(self)

    def test_wrong_counter_screen_blocks_interact_before_input(self):
        driver = FakeDriver(public_state(OVERWORLD, position(319, 748, 642, "right")))
        adapters = self.adapters(driver)
        result = adapters["nurse"]["interact"](dict(w5loop.NURSE_PROFILE))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NURSE_COUNTER_NOT_VERIFIED")
        driver.assert_no_input(self)


class ContractTests(unittest.TestCase):
    def test_adapter_construction_is_read_only_and_preserves_public_bindings(self):
        driver = FakeDriver()
        factory = mock.Mock()
        classifier = mock.Mock()
        wait = mock.Mock()
        graph_loader = mock.Mock()
        collision_loader = mock.Mock()
        adapters = w5loop_adapter.build_adapters(
            driver, factory, classifier, wait=wait, graph_loader=graph_loader,
            collision_loader=collision_loader)

        self.assertFalse(adapters["battle"]["supported"])
        with self.assertRaises(w5loop.LoopBlocked) as raised:
            w5loop._validate_adapters(adapters)
        self.assertEqual(raised.exception.code, "BATTLE_INPUT_UNSUPPORTED")
        self.assertEqual(set(adapters), {
            "current_state", "fresh_ram", "routing", "movement", "battle",
            "nurse", "dialogue", "wait",
        })
        self.assertIs(adapters["movement"]["go_to"], driver.go_to)
        self.assertIs(adapters["movement"]["step"], driver.step)
        self.assertIs(adapters["battle"]["fight"], driver.attack)
        self.assertIs(adapters["battle"]["run"], driver.run)
        self.assertIs(adapters["wait"], wait)
        self.assertEqual(adapters["nurse"]["profile"], w5loop.NURSE_PROFILE)
        self.assertTrue(callable(adapters["routing"]["plan"]))
        self.assertTrue(callable(adapters["dialogue"]["advance"]))
        self.assertTrue(callable(adapters["dialogue"]["choose"]))
        self.assertFalse(hasattr(w5loop_adapter, "farm_iteration"))
        driver.state.assert_not_called()
        factory.assert_not_called()
        classifier.assert_not_called()
        graph_loader.assert_not_called()
        collision_loader.assert_not_called()
        driver.assert_no_input(self)


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class OfflineRomRouteTests(unittest.TestCase):
    def test_critical_center_routes_preflight_offline_without_ram_or_input(self):
        driver = FakeDriver()
        adapters = w5loop_adapter.build_adapters(driver, lambda: ram(0))
        grass = position(319, 748, 642, "right")
        center = position(398, 7, 12, "up")
        center_goal = {"zone": 398, "x": 7, "y": 12}
        grass_goal = {"zone": 319, "x": 748, "y": 642}

        to_center = adapters["routing"]["plan"](grass, center_goal)
        to_grass = adapters["routing"]["plan"](center, grass_goal)

        self.assertEqual(to_center, {"verified": True, "targets": [center_goal]})
        self.assertEqual(to_grass, {"verified": True, "targets": [grass_goal]})
        driver.state.assert_not_called()
        driver.assert_no_input(self)


if __name__ == "__main__":
    unittest.main()
