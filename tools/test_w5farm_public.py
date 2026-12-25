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
import w5ram  # noqa: E402


FARM_CAPS = {
    "max_grass_steps": 32,
    "max_battle_turns": 16,
    "max_battle_polls": 240,
    "max_dialogue_polls": 240,
    "max_route_steps": 300,
    "wait_frames": 30,
}


class FarmIterationPublicTests(unittest.TestCase):
    def setUp(self):
        self.build = self.patch(w5ram.w5loop_adapter, "build_adapters")
        self.run = self.patch(w5ram.w5loop, "run_iteration")
        self.print_result = self.patch(w5ram, "_print_result")
        self.inputs = [
            self.patch(w5ram, name) for name in
            ("_raw_act", "_call", "press", "hold", "touch", "_wait_frames")
        ]
        self.inputs.extend((
            self.patch(w5ram.mc, "_with_session"),
            self.patch(w5ram.mc, "_rpc"),
        ))
        self.rams = [
            self.patch(w5ram.gen5ram, name) for name in ("Ram", "DirectRam")
        ]

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def assert_no_execution(self):
        self.build.assert_not_called()
        self.run.assert_not_called()
        for mocked in (*self.inputs, *self.rams):
            mocked.assert_not_called()

    def assert_disabled(self, result):
        self.assertEqual(set(result), {"ok", "error"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "FARM_AUTOMATION_DISABLED")

    def test_valid_options_return_disabled_without_execution(self):
        cases = (
            {},
            {"max_grass_steps": 3, "battle_command": "run",
             "grass_directions": ["left", "right"],
             "grass_tiles": [[748, 642], [749, 642]]},
        )
        for options in cases:
            for through_act in (False, True):
                with self.subTest(options=options, through_act=through_act):
                    result = (w5ram.act({"type": "farm_iteration", "options": options})
                              if through_act else w5ram.farm_iteration(options))
                    self.assert_disabled(result)
                    self.assert_no_execution()

    def test_every_cap_is_inclusive_but_still_disabled(self):
        self.assertEqual(w5ram.FARM_OPTION_CAPS, FARM_CAPS)
        for name, cap in FARM_CAPS.items():
            with self.subTest(name=name):
                self.assert_disabled(w5ram.farm_iteration({name: cap}))
                self.assert_no_execution()

    def test_every_cap_overflow_is_rejected_before_execution(self):
        for name, cap in FARM_CAPS.items():
            with self.subTest(name=name):
                with self.assertRaises(w5ram.FarmIterationError) as raised:
                    w5ram.farm_iteration({name: cap + 1})
                self.assertEqual(raised.exception.code, "INVALID_CONFIG")
                self.assert_no_execution()

    def test_invalid_options_are_rejected_before_execution(self):
        values = (
            {"unknown": 1}, {"adapters": lambda: {}},
            {"max_grass_steps": lambda: 1}, {"max_grass_steps": 0},
            {"max_grass_steps": 1.5}, {"wait_frames": -1},
            {"battle_command": "item"}, {"grass_directions": []},
            {"grass_directions": ["diagonal"]}, {"grass_tiles": []},
            {"grass_tiles": [(1,)]}, {"grass_tiles": [(1, 2, 3)]},
            [], "options", lambda: {}, None,
        )
        for value in values:
            with self.subTest(value=repr(value)):
                with self.assertRaises(w5ram.FarmIterationError) as raised:
                    w5ram.farm_iteration(value)
                self.assertEqual(raised.exception.code, "INVALID_CONFIG")
                self.assert_no_execution()

    def test_act_rejects_injection_and_unknown_keys_before_execution(self):
        actions = (
            {"type": "farm_iteration", "adapters": lambda: {}},
            {"type": "farm_iteration", "options": {"adapters": lambda: {}}},
            {"type": "farm_iteration", "unknown": True},
        )
        for action in actions:
            with self.subTest(action=repr(action)):
                with self.assertRaises(w5ram.FarmIterationError):
                    w5ram.act(action)
                self.assert_no_execution()

    def test_cli_json_validation_happens_without_execution(self):
        cases = (
            (["farm_iteration", "{not json"], "INVALID_JSON"),
            (["farm_iteration", "[]"], "INVALID_CONFIG"),
        )
        for argv, code in cases:
            with self.subTest(argv=argv):
                with self.assertRaises(w5ram.FarmIterationError) as raised:
                    w5ram.main(argv)
                self.assertEqual(raised.exception.code, code)
                self.print_result.assert_not_called()
                self.assert_no_execution()

    def test_cli_valid_options_print_disabled_without_execution(self):
        cases = (
            ["farm_iteration"],
            ["farm_iteration", '{"max_route_steps": 300}'],
            ["farm_iteration", "--options", '{"wait_frames": 30}'],
        )
        for argv in cases:
            with self.subTest(argv=argv):
                self.print_result.reset_mock()
                self.assertEqual(w5ram.main(argv), 0)
                result = self.print_result.call_args.args[0]
                self.assert_disabled(result)
                self.assert_no_execution()

    def test_state_poll_does_not_start_farm_iteration(self):
        with mock.patch.object(w5ram.gen5ram, "state", return_value={
                "party": [], "player": {"money": 0, "badges": []}, "extras": {}}), \
                mock.patch.object(w5ram.gen5ram, "game_system", return_value=None), \
                mock.patch.object(w5ram.gen5ram, "screen_state",
                                  return_value={"kind": "overworld", "awaiting": None}), \
                mock.patch.object(w5ram.gen5ram, "position", return_value=None):
            w5ram.state()
        self.build.assert_not_called()
        self.run.assert_not_called()
        for mocked in self.inputs:
            mocked.assert_not_called()
        self.rams[0].assert_called_once_with()
        self.rams[1].assert_not_called()


if __name__ == "__main__":
    unittest.main()
