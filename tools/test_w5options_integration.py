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
import w5options
import w5ram


class W5OptionsIntegrationTests(unittest.TestCase):
    def test_success_wrapper_uses_verified_flow_and_settle_one_touch(self):
        applied = {"ok": True, "changed": ["text_speed"], "config": {"text_speed": 2},
                   "screen": {"kind": "overworld"}}
        with mock.patch.object(w5ram.w5options, "set_options", return_value=applied) as flow, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram.set_options()
        self.assertTrue(result["ok"])
        self.assertEqual(result["options"], applied)
        kwargs = flow.call_args.kwargs
        self.assertIs(kwargs["read_screen"], w5ram.screen)
        self.assertIs(kwargs["wait"], w5ram._wait_frames)
        self.assertIs(kwargs["choose"], w5ram.choose)
        with mock.patch.object(w5ram, "touch") as touch:
            kwargs["touch"](12, 34)
        touch.assert_called_once_with(12, 34, settle=1)

    def test_config_reads_use_fresh_ram_instances(self):
        with mock.patch.object(w5ram.w5options, "set_options", return_value={"ok": True}) as flow, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            w5ram.set_options()
        read_config = flow.call_args.kwargs["read_config"]
        with mock.patch.object(w5ram.gen5ram, "Ram", side_effect=["first", "second"]) as ram, \
                mock.patch.object(w5ram.gen5ram, "options", side_effect=lambda value: value):
            self.assertEqual(read_config(), "first")
            self.assertEqual(read_config(), "second")
        self.assertEqual(ram.call_count, 2)

    def test_options_error_preserves_code_and_changes(self):
        error = w5options.OptionsError("OPTIONS_TEST", "bad options", [{"field": "text_speed"}])
        with mock.patch.object(w5ram.w5options, "set_options", side_effect=error), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: {
                    "ok": False, "error": {"code": code, "message": message}, **kw}):
            result = w5ram.set_options()
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "OPTIONS_TEST")
        self.assertEqual(result["changes"], [{"field": "text_speed"}])

    def test_typed_action_and_overworld_actions_include_set_options(self):
        with mock.patch.object(w5ram, "set_options", return_value={"ok": True}) as setter:
            self.assertEqual(w5ram.act({"type": "set_options"}), {"ok": True})
        setter.assert_called_once_with()
        self.assertIn("set_options", w5ram._actions("overworld", None))


if __name__ == "__main__":
    unittest.main()
