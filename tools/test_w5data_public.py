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
import w5ram


class PublicDataCommandTests(unittest.TestCase):
    def call(self, command, target, payload):
        with mock.patch.object(w5ram.gen5ram, "Ram", return_value=object()), \
                mock.patch.object(w5ram.w5data, target, return_value=payload), \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            return getattr(w5ram, command)()

    def test_unsupported_encounter_is_not_ok(self):
        result = self.call("encounters", "encounter_state", {
            "status": "unsupported", "supported": False, "value": None,
            "blocker": "bad table", "zone": 1, "encounter_id": 2,
        })
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "BAD_ENCOUNTERS")
        self.assertEqual(result["error"]["message"], "bad table")

    def test_invalid_event_work_is_not_ok(self):
        result = self.call("trainers", "trainer_state", {
            "zone": 1, "event_work": {"valid": False, "address": None},
            "trainers": [], "absent_npcs": [],
        })
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "EVENT_WORK_INVALID")

    def test_battle_kind_preserves_wild_and_trainer_results(self):
        for kind in ("wild", "trainer"):
            with self.subTest(kind=kind):
                payload = {"result": kind, "kind": kind, "class": kind,
                           "supported": True, "blocker": None,
                           "trainer_id": 123 if kind == "trainer" else None}
                result = self.call("battle_kind", "battle_kind_state", payload)
                self.assertTrue(result["ok"])
                self.assertEqual(result["result"], kind)
                self.assertEqual(result["trainer_id"], payload["trainer_id"])
                self.assertNotIn("error", result)

    def test_unsupported_battle_kind_is_not_ok(self):
        result = self.call("battle_kind", "battle_kind_state", {
            "status": "unsupported", "result": "unsupported", "supported": False,
            "blocker": "contradictory battle evidence",
        })
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "BAD_BATTLE_KIND")
        self.assertEqual(result["error"]["message"], "contradictory battle evidence")
        self.assertEqual(result["result"], "unsupported")

    def test_no_encounter_table_remains_a_valid_typed_result(self):
        result = self.call("encounters", "encounter_state", {
            "status": "no_table", "supported": False, "value": None,
            "blocker": "0xFFFF", "zone": 1, "encounter_id": 0xFFFF,
        })
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "no_table")


if __name__ == "__main__":
    unittest.main()
