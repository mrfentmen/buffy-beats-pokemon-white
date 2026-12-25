import io
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import w5farm


class LegacyBlockerTests(unittest.TestCase):
    def test_heal_battle_and_farm_raise_stable_error_without_runtime_reads(self):
        with mock.patch.object(w5farm.gen5ram, "Ram") as ram, \
                mock.patch.object(w5farm.gen5ram, "DirectRam") as direct, \
                mock.patch.object(w5farm.gen5ram, "state") as state:
            for entry in (w5farm.heal, w5farm.battle, w5farm.farm):
                with self.subTest(entry=entry.__name__):
                    with self.assertRaises(w5farm.FarmError) as raised:
                        entry("legacy", seconds=1)
                    self.assertEqual(raised.exception.code, w5farm.DISABLED_CODE)
                    self.assertIn("no farm entry point is currently enabled", str(raised.exception))
            ram.assert_not_called()
            direct.assert_not_called()
            state.assert_not_called()

    def test_every_cli_command_fails_nonzero_without_runtime_reads(self):
        with mock.patch.object(w5farm.gen5ram, "Ram") as ram, \
                mock.patch.object(w5farm.gen5ram, "DirectRam") as direct:
            for argv in (["heal"], ["battle"], ["farm"], ["state"], []):
                with self.subTest(argv=argv):
                    stderr = io.StringIO()
                    with mock.patch("sys.stderr", stderr):
                        self.assertNotEqual(w5farm.main(argv), 0)
                    self.assertIn("no farm entry point is currently enabled", stderr.getvalue())
            ram.assert_not_called()
            direct.assert_not_called()

    def test_no_legacy_driver_or_automation_success_path_is_exported(self):
        self.assertFalse(hasattr(w5farm, "f"))
        self.assertFalse(hasattr(w5farm, "_in_battle"))
        self.assertFalse(hasattr(w5farm, "_nurse_heal"))


class PureMoveHelperTests(unittest.TestCase):
    def test_move_choice_works_on_action_and_move_menus(self):
        moves = [
            {"id": 33, "name": "Tackle", "pp": 33},
            {"id": 39, "name": "Tail Whip", "pp": 30},
            {"id": 52, "name": "Ember", "pp": 24},
        ]
        action = {"kind": "battle_action", "current_pokemon": {"moves": moves}}
        move_menu = {"kind": "battle_move", "entries": [
            {"id": "move:0", "move_id": 33, "label": "Tackle", "pp": 33, "enabled": True},
            {"id": "move:1", "move_id": 39, "label": "Tail Whip", "pp": 30, "enabled": True},
            {"id": "move:2", "move_id": 52, "label": "Ember", "pp": 24, "enabled": True},
        ]}
        self.assertEqual(w5farm._move_choice(action), "Tackle")
        self.assertEqual(w5farm._move_choice(move_menu), "Tackle")

    def test_move_choice_uses_independent_power_and_pp_data(self):
        screen = {"kind": "battle_move", "entries": [
            {"id": "move:0", "move_id": 1, "label": "Weak", "pp": 10, "enabled": True},
            {"id": "move:1", "move_id": 2, "label": "Strong", "pp": 5, "enabled": True},
            {"id": "move:2", "move_id": 3, "label": "Empty", "pp": 0, "enabled": True},
        ]}
        moves = {
            "1": {"power": 20, "category": "Physical"},
            "2": {"power": 60, "category": "Special"},
            "3": {"power": 100, "category": "Physical"},
        }
        with mock.patch.object(w5farm.gen5ram, "MOVES", moves):
            self.assertEqual(w5farm._move_choice(screen), "Strong")

    def test_move_choice_rejects_status_only_menu(self):
        screen = {"kind": "battle_move", "entries": [
            {"id": "move:0", "move_id": 39, "label": "Tail Whip", "pp": 30, "enabled": True},
        ]}
        with self.assertRaises(w5farm.FarmError):
            w5farm._move_choice(screen)


if __name__ == "__main__":
    unittest.main()
