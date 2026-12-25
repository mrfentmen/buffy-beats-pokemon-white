"""Offline tests for the disabled w5loop entry point and pure helpers."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import w5loop


class NoTouch:
    """Any adapter/option inspection fails the test immediately."""

    def __getattr__(self, name):
        raise AssertionError("unexpected attribute access: %s" % name)

    def __getitem__(self, key):
        raise AssertionError("unexpected item access: %r" % (key,))

    def __iter__(self):
        raise AssertionError("unexpected iteration")

    def keys(self):
        raise AssertionError("unexpected keys()")


class FakeAdapters:
    def __init__(self):
        self.calls = []

        def method(name):
            def call(*args, **kwargs):
                self.calls.append(name)
                raise AssertionError("automation attempted: %s" % name)
            return call

        self.adapters = {
            "current_state": method("current_state"),
            "fresh_ram": method("fresh_ram"),
            "routing": {"plan": method("plan")},
            "movement": {"go_to": method("go_to"), "step": method("step")},
            "battle": {"supported": False, "is_wild": method("is_wild"),
                       "fight": method("fight"), "run": method("run")},
            "nurse": {"interact": method("interact"),
                      "profile": dict(w5loop.NURSE_PROFILE)},
            "dialogue": {"advance": method("advance"), "choose": method("choose")},
            "wait": method("wait"),
        }


class DisabledIterationTests(unittest.TestCase):
    def assertDisabled(self, result):
        self.assertIs(result["ok"], False)
        self.assertEqual(result["blocker"], "FARM_AUTOMATION_DISABLED")
        self.assertEqual(result["error"]["code"], "FARM_AUTOMATION_DISABLED")

    def test_public_run_iteration_blocks_before_reads_routing_or_input(self):
        fake = FakeAdapters()
        result = w5loop.run_iteration(fake.adapters, {"max_grass_steps": 1})
        self.assertDisabled(result)
        self.assertEqual(fake.calls, [])

    def test_public_run_iteration_blocks_before_adapter_and_option_validation(self):
        for adapters, options in ((None, None), (NoTouch(), object())):
            with self.subTest(adapters=type(adapters).__name__):
                self.assertDisabled(w5loop.run_iteration(adapters, options))

    def test_private_automation_helpers_also_fail_closed_before_adapter_access(self):
        calls = (
            lambda: w5loop._read(NoTouch(), "fresh_ram"),
            lambda: w5loop._fresh(NoTouch()),
            lambda: w5loop._plan(NoTouch(), NoTouch(), NoTouch()),
            lambda: w5loop._pause(NoTouch(), NoTouch()),
            lambda: w5loop._step(NoTouch(), NoTouch(), NoTouch()),
            lambda: w5loop._follow(NoTouch(), NoTouch(), NoTouch(), NoTouch()),
            lambda: w5loop._follow_goal(NoTouch(), NoTouch(), NoTouch()),
            lambda: w5loop._battle(NoTouch(), NoTouch(), NoTouch()),
            lambda: w5loop._grass(NoTouch(), NoTouch()),
            lambda: w5loop._nurse_heal(NoTouch(), NoTouch(), NoTouch()),
        )
        for call in calls:
            with self.subTest(call=call):
                with self.assertRaises(w5loop.LoopBlocked) as raised:
                    call()
                self.assertEqual(raised.exception.code, "FARM_AUTOMATION_DISABLED")


class OptionsTests(unittest.TestCase):
    def test_defaults_are_bounded_and_normalized(self):
        cfg = w5loop._options(None)
        self.assertEqual(cfg["max_grass_steps"], 8)
        self.assertEqual(cfg["max_battle_turns"], 8)
        self.assertEqual(cfg["grass_directions"], ("right", "left"))
        self.assertEqual(cfg["grass_tiles"], w5loop.GRASS_TILES)

    def test_pure_overrides_do_not_need_adapters(self):
        cfg = w5loop._options({"grass_tiles": [(1, 2)],
                               "grass_directions": ["up"], "wait_frames": 0})
        self.assertEqual(cfg["grass_tiles"], ((1, 2),))
        self.assertEqual(cfg["grass_directions"], ("up",))
        self.assertEqual(cfg["wait_frames"], 0)

    def test_invalid_options_remain_pure_terminal_errors(self):
        for options in ({"max_grass_steps": 0}, {"unknown": 1},
                        {"battle_command": "item"}):
            with self.subTest(options=options):
                with self.assertRaises(w5loop.LoopBlocked) as raised:
                    w5loop._options(options)
                self.assertEqual(raised.exception.code, "INVALID_CONFIG")


class DisabledRoutingHelperTests(unittest.TestCase):
    def test_plan_blocks_before_calling_the_router(self):
        plan = mock.Mock()
        adapters = {"routing": {"plan": plan}}
        with self.assertRaises(w5loop.LoopBlocked) as raised:
            w5loop._plan(adapters, {"zone": 398}, {"zone": 319})
        self.assertEqual(raised.exception.code, "FARM_AUTOMATION_DISABLED")
        plan.assert_not_called()


class NursePromptTests(unittest.TestCase):
    def test_decoder_entries_do_not_require_an_enabled_field(self):
        screen = {"entries": [
            {"id": "option:yes", "label": "YES"},
            {"id": "option:no", "label": "NO"},
        ]}
        self.assertTrue(w5loop._yes_no(screen))

    def test_explicitly_disabled_prompt_is_rejected(self):
        screen = {"entries": [
            {"id": "option:yes", "label": "YES", "enabled": True},
            {"id": "option:no", "label": "NO", "enabled": False},
        ]}
        self.assertFalse(w5loop._yes_no(screen))

    def test_nurse_script_validation_is_pure(self):
        self.assertEqual(w5loop._script_id({"screen": {"script_id": 2100}}), 2100)
        with self.assertRaises(w5loop.LoopBlocked) as raised:
            w5loop._script_id({"screen": {"script_id": 2099}})
        self.assertEqual(raised.exception.code, "WRONG_NURSE_SCREEN")


class PureMoveSelectionTests(unittest.TestCase):
    def snapshot(self, move_id, pp=10):
        return {"screen": {"kind": "overworld"},
                "team": [{"moves": [{"id": move_id, "pp": pp}]}]}

    def test_damaging_move_selection_uses_static_metadata_only(self):
        self.assertEqual(w5loop._damaging_selector(self.snapshot(33)), "move:0")

    def test_status_only_move_has_no_damaging_pp(self):
        with self.assertRaises(w5loop.LoopBlocked) as raised:
            w5loop._damaging_selector(self.snapshot(39))
        self.assertEqual(raised.exception.code, "NO_DAMAGING_PP")


if __name__ == "__main__":
    unittest.main()
