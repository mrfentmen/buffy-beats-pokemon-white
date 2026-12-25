import os
import sys
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import w5battle


ACTION_REGIONS = [
    (24, 144, 0, 255),
    (144, 192, 0, 80),
    (144, 192, 176, 255),
    (152, 192, 88, 168),
]
MOVE_REGIONS = [
    (32, 80, 0, 128),
    (32, 80, 128, 255),
    (80, 128, 0, 128),
    (80, 128, 128, 255),
    (144, 192, 176, 255),
]
TARGET_REGIONS = [(32, 80, 0, 255)]


class FakeMenus:
    def __init__(self, action=None, move=None, target=None):
        self.menus = {
            "action": SimpleNamespace(regions=ACTION_REGIONS if action is None else action),
            "move": SimpleNamespace(regions=MOVE_REGIONS if move is None else move),
        }
        if target is not None:
            self.menus["target"] = SimpleNamespace(regions=target)
        self.requests = []

    def menu(self, name):
        self.requests.append(name)
        return self.menus[name]


class FakeIO:
    def __init__(self, screens=()):
        self.screens = list(screens)
        self.events = []
        self.touches = []
        self.reads = 0

    def read(self):
        self.reads += 1
        self.events.append(("read", self.reads))
        if not self.screens:
            raise AssertionError("unexpected RAM read")
        return self.screens.pop(0)

    def touch(self, x, y):
        self.events.append(("touch", x, y))
        self.touches.append((x, y))


def action_menu():
    return {
        "kind": "battle_action", "screen": 1, "awaiting": "choice",
        "busy": False, "input_enabled": True, "input_locked": False,
        "pending": -1, "choice_made": False,
        "entries": [
            {"id": "battle:" + label.lower(), "index": i, "label": label, "enabled": True}
            for i, label in enumerate(("Fight", "Bag", "Pokémon", "Run"))
        ],
        "action": {"kind": 0, "move_id": 0, "target_pos": 6},
        "target_chosen": False,
    }


def move_menu():
    entries = []
    for i, (move_id, label, pp) in enumerate(((33, "Tackle", 33), (39, "Tail Whip", 30),
                                               (0, "move 0", 0), (0, "move 0", 0))):
        entries.append({"id": "move:%d" % i, "index": i, "move_id": move_id,
                        "label": label, "pp": pp, "enabled": bool(move_id)})
    entries.append({"id": "battle:back", "index": 4, "label": "Back", "enabled": True})
    return {
        "kind": "battle_move", "screen": 2, "awaiting": "choice",
        "busy": False, "input_enabled": True, "input_locked": False,
        "pending": -1, "choice_made": False, "entries": entries,
        "action": {"kind": 0, "move_id": 0, "target_pos": 6},
        "target_chosen": False,
    }


def target_menu(count=1):
    entries = [
        {"id": "target:%d" % (i + 1), "index": i, "view_pos": i + 1,
         "label": "Purrloin" if i == 0 else "Patrat", "enabled": True}
        for i in range(count)
    ]
    return {
        "kind": "battle_target", "screen": 3, "awaiting": "choice",
        "busy": False, "input_enabled": True, "input_locked": False,
        "pending": -1, "choice_made": False, "entries": entries,
        "action": {"kind": 1, "move_id": 33, "target_pos": 6},
        "target_chosen": False,
    }


def animation(move_id=33, target_pos=1, target_chosen=False):
    return {
        "kind": "battle_animation", "screen": 0, "awaiting": "animation",
        "busy": True, "input_enabled": False, "input_locked": False,
        "pending": 0, "choice_made": True, "entries": [],
        "action": {"kind": 1, "move_id": move_id, "target_pos": target_pos},
        "target_chosen": target_chosen,
    }


class W5BattleTests(unittest.TestCase):
    def controller(self, screens=(), menus=None):
        io = FakeIO(screens)
        menus = menus if menus is not None else FakeMenus(target=TARGET_REGIONS)
        return w5battle.BattleInput(menus, io.read, io.touch), io, menus

    def assert_error(self, code, callable_, *args):
        with self.assertRaises(w5battle.BattleInputError) as raised:
            callable_(*args)
        self.assertEqual(raised.exception.code, code)
        return raised.exception

    def assert_disabled(self, callable_, *args):
        return self.assert_error("BATTLE_AUTOMATION_DISABLED", callable_, *args)

    def assert_blocked(self, io, menus, callable_, *args):
        self.assert_disabled(callable_, *args)
        self.assertEqual(io.reads, 0)
        self.assertEqual(io.touches, [])
        self.assertEqual(io.events, [])
        self.assertEqual(menus.requests, [])

    def assert_no_io(self, io):
        self.assertEqual(io.reads, 0)
        self.assertEqual(io.touches, [])
        self.assertEqual(io.events, [])

    def test_choose_fight_is_disabled_before_read_or_touch(self):
        controller, io, menus = self.controller()
        self.assert_blocked(io, menus, controller.choose, w5battle.Fight(move=0))

    def test_choose_run_is_disabled_before_read_or_touch(self):
        controller, io, menus = self.controller()
        self.assert_blocked(io, menus, controller.choose, w5battle.Run())

    def test_fight_is_disabled_before_changed_screen_reads(self):
        controller, io, menus = self.controller([action_menu(), move_menu()])
        self.assert_blocked(io, menus, controller.fight)

    def test_run_is_disabled_before_busy_screen_reads(self):
        busy = dict(action_menu(), awaiting="animation", busy=True, input_enabled=False)
        controller, io, menus = self.controller([busy])
        self.assert_blocked(io, menus, controller.run)

    def test_select_is_disabled_before_screen_validation(self):
        controller, io, menus = self.controller()
        self.assert_blocked(io, menus, controller.select, None, "move", 0, "move")

    def test_battle_animation_is_disabled_before_read(self):
        controller, io, menus = self.controller([animation()])
        self.assert_blocked(io, menus, controller.fight)

    def test_touch_plan_is_disabled_before_read_or_touch(self):
        controller, io, menus = self.controller()
        plan = controller._plan(move_menu(), "move", 0, "move")
        self.assertEqual(menus.requests, ["move"])
        self.assert_disabled(controller._touch_plan, plan)
        self.assert_no_io(io)
        self.assertEqual(menus.requests, ["move"])

    def test_stored_touch_callable_is_disabled(self):
        controller, io, menus = self.controller()
        self.assert_blocked(io, menus, controller._touch, 64, 56)

    def test_numeric_string_move_planning_preserves_rom_slot_precedence(self):
        controller, io, _menus = self.controller()
        plan = controller._plan(move_menu(), "move", "0", "move")
        self.assertEqual(plan.move_id, 33)
        self.assertEqual(plan.point, (64, 56))
        self.assert_no_io(io)

    def test_action_planning_preserves_fight_and_run_rom_regions(self):
        controller, io, menus = self.controller()
        fight = controller._plan(action_menu(), "fight", "battle:fight", "action")
        run = controller._plan(action_menu(), "run", "battle:run", "action")
        self.assertEqual(fight.point, (127, 84))
        self.assertEqual(run.point, (128, 172))
        self.assertEqual(menus.requests, ["action", "action"])
        self.assert_no_io(io)

    def test_single_target_planning_preserves_metadata(self):
        controller, io, _menus = self.controller()
        plan = controller._plan(target_menu(), "target", "target:1", "target")
        self.assertEqual(plan.entry_id, "target:1")
        self.assertEqual(plan.view_pos, 1)
        self.assertEqual(plan.label, "Purrloin")
        self.assertEqual(plan.point, (127, 56))
        self.assert_no_io(io)

    def test_invalid_touch_region_planning_is_preserved(self):
        bad_regions = list(ACTION_REGIONS)
        bad_regions[3] = (152, 192, 168, 88)
        controller, io, _menus = self.controller(menus=FakeMenus(action=bad_regions))
        self.assert_error("INVALID_TOUCH_REGION", controller._plan,
                          action_menu(), "fight", "battle:fight", "action")
        self.assert_no_io(io)

    def test_overlapping_region_planning_is_preserved(self):
        bad_regions = list(ACTION_REGIONS)
        bad_regions[1] = (24, 144, 0, 255)
        controller, io, _menus = self.controller(menus=FakeMenus(action=bad_regions))
        self.assert_error("AMBIGUOUS_LAYOUT", controller._plan,
                          action_menu(), "fight", "battle:fight", "action")
        self.assert_no_io(io)

    def test_multi_target_planning_is_preserved(self):
        controller, io, menus = self.controller()
        self.assert_error("MULTI_TARGET_UNSUPPORTED", controller._plan,
                          target_menu(2), "target", None, "target")
        self.assertEqual(menus.requests, [])
        self.assert_no_io(io)

    def test_missing_target_rom_table_planning_is_preserved(self):
        controller, io, _menus = self.controller(menus=FakeMenus())
        self.assert_error("UNSUPPORTED_TARGET_LAYOUT", controller._plan,
                          target_menu(), "target", None, "target")
        self.assert_no_io(io)


if __name__ == "__main__":
    unittest.main()
