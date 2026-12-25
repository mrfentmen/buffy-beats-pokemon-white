from contextlib import contextmanager
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["MCP_URL"] = "http://offline.invalid/mcp"
os.environ["MCP_SESSION_FILE"] = "/tmp/white-offline-tests-no-session"
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import w5ram


BATTLE_KINDS = (
    "battle_action", "battle_move", "battle_target", "battle_choice",
    "battle_rotate", "battle_counter", "battle_message", "battle_end",
    "battle_level_up", "battle_reply_wait", "battle_animation", "battle_unknown",
)


class W5RamAutomationDisableTests(unittest.TestCase):
    @contextmanager
    def patch_public(self, **overrides):
        names = (
            "state", "screen", "_battle_screen", "position", "touch", "press",
            "hold", "_raw_act", "_wait_frames", "_battle_input", "_choose", "wait",
        )
        patches = {name: mock.DEFAULT for name in names}
        patches.update(overrides)
        with mock.patch.multiple(w5ram, **patches) as mocks:
            mocks.update(overrides)
            yield mocks

    def assert_plain_error(self, result, code):
        self.assertEqual(set(result), {"ok", "error"})
        self.assertFalse(result["ok"])
        self.assertEqual(set(result["error"]), {"code", "message"})
        self.assertEqual(result["error"]["code"], code)

    def assert_not_called(self, mocks, *names):
        for name in names:
            mocks[name].assert_not_called()

    def test_attack_and_run_block_before_ram_or_input(self):
        for method in ("attack", "run"):
            for through_act in (False, True):
                with self.subTest(method=method, through_act=through_act), \
                        self.patch_public() as mocks, \
                        mock.patch.object(w5ram.gen5ram, "Ram") as ram, \
                        mock.patch.object(w5ram.gen5ram, "DirectRam") as direct:
                    if through_act:
                        result = w5ram.act({"type": method})
                    else:
                        result = getattr(w5ram, method)()
                self.assert_plain_error(result, "BATTLE_AUTOMATION_DISABLED")
                for mocked in tuple(mocks.values()) + (ram, direct):
                    mocked.assert_not_called()

    def test_farm_iteration_blocks_before_adapters_ram_or_input(self):
        for through_act in (False, True):
            with self.subTest(through_act=through_act), \
                    self.patch_public() as mocks, \
                    mock.patch.object(w5ram.gen5ram, "Ram") as ram, \
                    mock.patch.object(w5ram.gen5ram, "DirectRam") as direct, \
                    mock.patch.object(w5ram.w5loop_adapter, "build_adapters") as build, \
                    mock.patch.object(w5ram.w5loop, "run_iteration") as iterate:
                if through_act:
                    result = w5ram.act({"type": "farm_iteration", "options": {}})
                else:
                    result = w5ram.farm_iteration({})
            self.assert_plain_error(result, "FARM_AUTOMATION_DISABLED")
            for mocked in tuple(mocks.values()) + (ram, direct, build, iterate):
                mocked.assert_not_called()

    def test_battle_choose_is_disabled_for_every_menu_kind(self):
        entries = {
            "battle_action": "battle:fight", "battle_move": "move:0",
            "battle_target": "target:1", "battle_choice": "option:yes",
        }
        for kind, entry in entries.items():
            with self.subTest(kind=kind):
                scr = {"kind": kind, "awaiting": "choice", "entries": [], "outcome": 1}
                with self.patch_public(state=mock.Mock(return_value={"screen": scr})) as mocks:
                    result = w5ram.choose(entry)
                self.assert_plain_error(result, "BATTLE_CHOICE_UNSUPPORTED")
                mocks["state"].assert_called_once_with()
                self.assert_not_called(
                    mocks, "_choose", "_battle_input", "_battle_screen", "touch",
                    "press", "hold", "_raw_act", "_wait_frames", "wait")

    def test_field_choose_dispatch_is_unchanged(self):
        for kind in ("field_menu", "yes_no"):
            with self.subTest(kind=kind):
                scr = {"kind": kind, "awaiting": "choice"}
                sentinel = {"ok": True, "kind": kind}
                with self.patch_public(
                        state=mock.Mock(return_value={"screen": scr}),
                        _choose=mock.Mock(return_value=sentinel)) as mocks:
                    result = w5ram.choose("option:yes")
                self.assertIs(result, sentinel)
                mocks["_choose"].assert_called_once_with(scr, "option:yes")

    def test_advance_dialogue_rejects_battle_screens_before_input(self):
        for kind in BATTLE_KINDS:
            with self.subTest(kind=kind):
                scr = {"kind": kind, "awaiting": "a", "outcome": 1}
                with self.patch_public(state=mock.Mock(return_value={"screen": scr})) as mocks, \
                        mock.patch.object(w5ram, "_advance_screen") as advance:
                    result = w5ram.advance_dialogue()
                self.assert_plain_error(result, "BATTLE_AUTOMATION_DISABLED")
                mocks["state"].assert_called_once_with()
                advance.assert_not_called()
                self.assert_not_called(
                    mocks, "touch", "press", "hold", "_raw_act", "_wait_frames", "wait")

    def test_advance_dialogue_field_behavior_is_unchanged(self):
        for kind in ("dialogue", "save", "report"):
            with self.subTest(kind=kind):
                scr = {"kind": kind, "awaiting": "a"}
                sentinel = {"ok": True}
                with self.patch_public(state=mock.Mock(return_value={"screen": scr})) as mocks, \
                        mock.patch.object(w5ram, "_done", return_value=sentinel):
                    result = w5ram.advance_dialogue()
                self.assertIs(result, sentinel)
                mocks["press"].assert_called_once_with("a", hold=6, settle=10)

    def test_advance_dialogue_rejects_nonready_field_screens(self):
        screens = (
            {"kind": "dialogue", "awaiting": "animation"},
            {"kind": "event", "awaiting": "a"},
            {"kind": "overworld", "awaiting": "a"},
        )
        for scr in screens:
            with self.subTest(scr=scr), self.patch_public(
                    state=mock.Mock(return_value={"screen": scr})) as mocks, \
                    mock.patch.object(w5ram, "_advance_screen") as advance, \
                    mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: {
                        "ok": False, "error": {"code": code, "message": message}}):
                result = w5ram.advance_dialogue()
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["code"], "NOT_DIALOGUE")
            advance.assert_not_called()
            self.assert_not_called(
                mocks, "touch", "press", "hold", "_raw_act", "_wait_frames", "wait")

    def test_settle_rejects_battle_screens_before_input(self):
        for kind in BATTLE_KINDS:
            with self.subTest(kind=kind):
                scr = {"kind": kind, "awaiting": "a", "outcome": 1}
                with self.patch_public(screen=mock.Mock(return_value=scr)) as mocks, \
                        mock.patch.object(w5ram, "_advance_screen") as advance:
                    result = w5ram.settle(1)
                self.assert_plain_error(result, "BATTLE_AUTOMATION_DISABLED")
                mocks["screen"].assert_called_once_with()
                mocks["state"].assert_not_called()
                advance.assert_not_called()
                self.assert_not_called(
                    mocks, "touch", "press", "hold", "_raw_act", "_wait_frames", "wait")

    def test_settle_unchanged_field_dialogue_returns_input_not_confirmed(self):
        first = {"kind": "dialogue", "awaiting": "printing", "page": 1, "outcome": 1}
        with self.patch_public(screen=mock.Mock(side_effect=[first, dict(first)])) as mocks:
            result = w5ram.settle(2)
        self.assert_plain_error(result, "INPUT_NOT_CONFIRMED")
        self.assertEqual(mocks["screen"].call_count, 2)
        mocks["press"].assert_called_once_with("a", hold=30, settle=5)
        self.assert_not_called(mocks, "_raw_act", "_wait_frames", "wait", "state")

    def test_settle_changed_field_dialogue_still_advances(self):
        first = {"kind": "dialogue", "awaiting": "printing", "page": 1}
        second = {"kind": "dialogue", "awaiting": "a", "page": 2}
        terminal = {"kind": "overworld", "outcome": 1}
        with self.patch_public(
                screen=mock.Mock(side_effect=[first, second, terminal])) as mocks, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram.settle(3)
        self.assertEqual(result, {"ok": True})
        self.assertEqual(mocks["press"].call_args_list, [
            mock.call("a", hold=30, settle=5), mock.call("a", hold=6, settle=10),
        ])
        mocks["_wait_frames"].assert_not_called()

    def test_settle_field_wait_behavior_is_unchanged(self):
        waiting = {"kind": "dialogue", "awaiting": "animation"}
        terminal = {"kind": "overworld"}
        sentinel = {"ok": True}
        with self.patch_public(
                screen=mock.Mock(side_effect=[waiting, terminal])) as mocks, \
                mock.patch.object(w5ram, "_done", return_value=sentinel):
            result = w5ram.settle(2)
        self.assertIs(result, sentinel)
        mocks["_wait_frames"].assert_called_once_with(30)
        mocks["press"].assert_not_called()

    def test_actions_advertise_only_read_only_battle_kind(self):
        for kind in BATTLE_KINDS:
            for awaiting in ("choice", "animation", "a"):
                with self.subTest(kind=kind, awaiting=awaiting):
                    self.assertEqual(w5ram._actions(kind, awaiting), ["battle_kind"])
        self.assertEqual(w5ram._actions("dialogue", "a"), ["advance_dialogue", "wait"])
        self.assertEqual(w5ram._actions("yes_no", "choice"), ["choose", "wait"])
        self.assertEqual(
            w5ram._actions("overworld", None),
            ["go_to", "interact", "set_options", "save_game", "wait"])


class W5RamPathTests(unittest.TestCase):
    def setUp(self):
        w5ram._LEARNED_BLOCKED.clear()

    def tearDown(self):
        w5ram._LEARNED_BLOCKED.clear()

    def run_path(self, info, paths, step_fn, max_steps=150):
        current = {"zone": 319, "x": 0, "y": 0, "facing": "right"}

        def step_wrapper(direction, start=None):
            nonlocal current
            moved, new_pos = step_fn(direction, start or current)
            current = new_pos or current
            return moved, new_pos

        def hold_wrapper(direction, frames):
            for _ in range(frames // 15):
                moved, _new_pos = step_wrapper(direction, current)
                if not moved:
                    break

        with mock.patch.object(w5ram, "position", side_effect=lambda: current) as position, \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_models", return_value=[]) as models, \
                mock.patch.object(w5ram, "_bfs", side_effect=paths) as bfs, \
                mock.patch.object(w5ram, "step", side_effect=step_wrapper) as step, \
                mock.patch.object(w5ram, "hold", side_effect=hold_wrapper) as hold, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_local(info, max_steps)
        return result, position, models, bfs, step, hold

    def test_straight_path_holds_interior_and_verifies_goal(self):
        def move(direction, start=None):
            x, y = start["x"], start["y"]
            dx, dy = w5ram.DIRS[direction]
            return True, {"zone": 319, "x": x + dx, "y": y + dy, "facing": direction}

        result, position, models, bfs, step, hold = self.run_path(
            {"kind": "tile", "zone": 319, "x": 3, "y": 0},
            [[(0, 0), (1, 0), (2, 0), (3, 0)]], move)
        self.assertTrue(result["ok"])
        self.assertEqual(position.call_count, 2)
        self.assertEqual(models.call_count, 1)
        self.assertEqual(bfs.call_count, 1)
        self.assertEqual(step.call_count, 1)
        self.assertIsNotNone(step.call_args.kwargs["start"])
        hold.assert_called_once_with("right", 30)

    def test_straight_chunk_stops_before_warp_tile(self):
        path = [(0, 0), (1, 0), (2, 0), (3, 0)]
        direction, chunk = w5ram._straight_chunk(path, 1, stop_tiles={(2, 0)})
        self.assertEqual(direction, "right")
        self.assertEqual(chunk, [(1, 1, 0)])
        direction, chunk = w5ram._straight_chunk(path, 2, stop_tiles={(2, 0)})
        self.assertEqual(chunk, [(2, 2, 0)])

    def test_turns_keep_verified_single_steps_and_reuse_start(self):
        def move(direction, start=None):
            x, y = start["x"], start["y"]
            dx, dy = w5ram.DIRS[direction]
            return True, {"zone": 319, "x": x + dx, "y": y + dy, "facing": direction}

        result, position, _models, _bfs, step, hold = self.run_path(
            {"kind": "tile", "zone": 319, "x": 1, "y": 1},
            [[(0, 0), (1, 0), (1, 1)]], move)
        self.assertTrue(result["ok"])
        self.assertEqual(position.call_count, 1)
        self.assertEqual(step.call_count, 2)
        self.assertEqual(hold.call_count, 0)
        for call in step.call_args_list:
            self.assertIsNotNone(call.kwargs["start"])

    def test_warp_waits_for_delayed_zone_pointer(self):
        start = {"zone": 319, "x": 1, "y": 1, "facing": "right"}
        transient = {"zone": 999, "x": 1, "y": 1, "facing": "right"}
        arrived = {"zone": 320, "x": 1, "y": 1, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, arrived]), \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "step", return_value=(True, transient)) as step, \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_local({"kind": "warp", "zone": 319, "target_zone": 320,
                                      "goals": {(1, 1)}, "allowed": {(1, 1)}})
        self.assertTrue(result["ok"])
        self.assertEqual(result["detail"], "warped")
        step.assert_called_once()
        wait.assert_called_once_with(30)

    def test_blocked_tile_replans_from_verified_position(self):
        def move(direction, start=None):
            x, y = start["x"], start["y"]
            if (x, y, direction) == (1, 0, "right"):
                return False, start
            dx, dy = w5ram.DIRS[direction]
            return True, {"zone": 319, "x": x + dx, "y": y + dy, "facing": direction}

        result, _position, models, bfs, step, _hold = self.run_path(
            {"kind": "tile", "zone": 319, "x": 3, "y": 0},
            [[(0, 0), (1, 0), (2, 0), (3, 0)],
             [(1, 0), (1, 1), (2, 1), (3, 1), (3, 0)]], move)
        self.assertTrue(result["ok"])
        self.assertEqual(bfs.call_count, 2)
        self.assertEqual(models.call_count, 2)
        self.assertNotIn((319, 2, 0), w5ram._LEARNED_BLOCKED)
        for call in step.call_args_list:
            self.assertIsNotNone(call.kwargs["start"])

    def test_encounter_during_hold_interrupts_without_retrying_direction(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, None]) as position, \
                mock.patch.object(w5ram, "_quick_kind", side_effect=["overworld", "overworld", "battle_action"]), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_bfs", return_value=[(0, 0), (1, 0), (2, 0), (3, 0)]), \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "hold") as hold, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._go_local({"kind": "tile", "zone": 319, "x": 3, "y": 0})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INTERRUPTED")
        self.assertEqual(result["error"]["message"], "battle_action")
        hold.assert_called_once_with("right", 30)
        step.assert_not_called()
        self.assertEqual(position.call_count, 2)
        self.assertNotIn((319, 1, 0), w5ram._LEARNED_BLOCKED)

    def test_step_stops_when_position_disappears_in_battle(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", return_value=None) as position, \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "_quick_kind", return_value="battle_action"), \
                mock.patch.object(w5ram, "_wait_frames") as wait:
            moved, current = w5ram.step("right", start=start)
        self.assertFalse(moved)
        self.assertIsNone(current)
        press.assert_called_once_with("right", hold=6, settle=25)
        self.assertEqual(position.call_count, 1)
        wait.assert_not_called()

    def test_step_recovers_transient_position_loss_in_overworld(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        arrived = {"zone": 319, "x": 1, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[None, arrived]), \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_wait_frames") as wait:
            moved, current = w5ram.step("right", attempts=1, start=start)
        self.assertTrue(moved)
        self.assertEqual(current, arrived)
        press.assert_called_once_with("right", hold=6, settle=25)
        wait.assert_called_once_with(30)

    def test_stale_position_encounter_does_not_learn_block(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, start]), \
                mock.patch.object(w5ram, "_quick_kind", side_effect=["overworld", "overworld", "battle_action"]), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_bfs", return_value=[(0, 0), (1, 0), (2, 0), (3, 0)]), \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "hold") as hold, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._go_local({"kind": "tile", "zone": 319, "x": 3, "y": 0})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INTERRUPTED")
        hold.assert_called_once_with("right", 30)
        step.assert_not_called()
        self.assertNotIn((319, 1, 0), w5ram._LEARNED_BLOCKED)

    def test_learned_block_does_not_override_warp_goal(self):
        w5ram._LEARNED_BLOCKED.add((319, 1, 0))
        with mock.patch.object(w5ram, "_map_info", return_value=([(0, 0, 0)], set(), [])):
            path = w5ram._bfs(319, (0, 0), {(1, 0)}, (), {(1, 0)})
        self.assertEqual(path, [(0, 0), (1, 0)])

    def test_exact_verified_tile_budget_reaches_goal(self):
        def move(direction, start=None):
            x, y = start["x"], start["y"]
            dx, dy = w5ram.DIRS[direction]
            return True, {"zone": 319, "x": x + dx, "y": y + dy, "facing": direction}

        for goal, path, budget in ((1, [(0, 0), (1, 0)], 1),
                                   (3, [(0, 0), (1, 0), (2, 0), (3, 0)], 3)):
            with self.subTest(goal=goal):
                result, _position, _models, _bfs, _step, _hold = self.run_path(
                    {"kind": "tile", "zone": 319, "x": goal, "y": 0}, [path], move, budget)
                self.assertTrue(result["ok"])

    def test_zone_change_rereads_position_after_wait(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        transient = {"zone": 999, "x": 1, "y": 0, "facing": "right"}
        arrived = {"zone": 320, "x": 1, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, arrived]), \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_bfs", return_value=[(0, 0), (1, 0)]), \
                mock.patch.object(w5ram, "step", return_value=(True, transient)), \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._go_local({"kind": "warp", "zone": 319, "target_zone": 320,
                                      "goals": {(1, 0)}, "allowed": {(1, 0)}})
        self.assertTrue(result["ok"])
        self.assertEqual(result["detail"], "warped")
        wait.assert_called_once_with(30)

    def test_warp_confirmation_rereads_old_zone_pointer(self):
        start = {"zone": 319, "x": 1, "y": 1, "facing": "right"}
        transient = {"zone": 999, "x": 1, "y": 1, "facing": "right"}
        arrived = {"zone": 320, "x": 1, "y": 1, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, start, arrived]), \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "step", return_value=(True, transient)) as step, \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._go_local({"kind": "warp", "zone": 319, "target_zone": 320,
                                      "goals": {(1, 1)}, "allowed": {(1, 1)}})
        self.assertTrue(result["ok"])
        self.assertEqual(result["detail"], "warped")
        step.assert_called_once()
        self.assertEqual(wait.call_count, 2)

    def test_battle_unknown_is_not_a_warp_delay(self):
        with mock.patch.object(w5ram, "_quick_kind", return_value="battle_unknown"), \
                mock.patch.object(w5ram, "position") as position, \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._go_local({"kind": "warp", "zone": 319, "target_zone": 320,
                                      "goals": {(0, 0)}, "allowed": {(0, 0)}})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INTERRUPTED")
        position.assert_not_called()
        wait.assert_not_called()

    def test_warp_goal_with_unknown_facing_returns_typed_error(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "unknown"}
        with mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "position", return_value=start), \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_local({"kind": "warp", "zone": 319, "target_zone": 320,
                                      "goals": {(0, 0)}, "allowed": {(0, 0)}})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "BAD_DIRECTION")
        step.assert_not_called()

    def test_position_loss_has_a_bounded_retry_count(self):
        with mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "position", return_value=None) as position, \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_local({"kind": "tile", "zone": 319, "x": 1, "y": 0})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NO_POSITION")
        self.assertEqual(position.call_count, 5)
        self.assertEqual(wait.call_count, 4)


    def test_step_rejects_changed_position_during_battle(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        arrived = {"zone": 319, "x": 1, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", return_value=arrived), \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "_quick_kind", return_value="battle_action"):
            moved, current = w5ram.step("right", start=start)
        self.assertFalse(moved)
        self.assertIsNone(current)
        press.assert_called_once_with("right", hold=6, settle=25)

    def test_hold_rejects_changed_stale_position_during_battle(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        arrived = {"zone": 319, "x": 1, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, arrived]), \
                mock.patch.object(w5ram, "_quick_kind", side_effect=["overworld", "overworld", "battle_action"]), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_bfs", return_value=[(0, 0), (1, 0), (2, 0), (3, 0)]), \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "hold") as hold, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._go_local({"kind": "tile", "zone": 319, "x": 3, "y": 0})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INTERRUPTED")
        hold.assert_called_once_with("right", 30)
        step.assert_not_called()
        self.assertEqual(w5ram._LEARNED_BLOCKED, set())

    def test_battle_during_warp_wait_never_confirms_arrival(self):
        start = {"zone": 319, "x": 1, "y": 1, "facing": "right"}
        transient = {"zone": 999, "x": 1, "y": 1, "facing": "right"}
        arrived = {"zone": 320, "x": 1, "y": 1, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, arrived]) as position, \
                mock.patch.object(w5ram, "_quick_kind", side_effect=[
                    "overworld", "overworld", "overworld", "event", "battle_unknown"]), \
                mock.patch.object(w5ram, "step", return_value=(True, transient)) as step, \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._go_local({"kind": "warp", "zone": 319, "target_zone": 320,
                                      "goals": {(1, 1)}, "allowed": {(1, 1)}})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "INTERRUPTED")
        self.assertEqual(result["error"]["message"], "battle_unknown")
        step.assert_called_once()
        wait.assert_called_once_with(30)
        self.assertEqual(position.call_count, 1)

    def test_final_iteration_arrival_is_not_lost(self):
        current = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        goal = {"zone": 319, "x": 1, "y": 0, "facing": "right"}
        calls = {"count": 0}

        def move(direction, start=None):
            calls["count"] += 1
            if calls["count"] < 20:
                return False, start
            current.update(goal)
            return True, current

        with mock.patch.object(w5ram, "MAX_NO_PROGRESS", 20), \
                mock.patch.object(w5ram, "position", side_effect=lambda: current), \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_bfs", return_value=[(0, 0), (1, 0)]), \
                mock.patch.object(w5ram, "step", side_effect=move) as step, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_local({"kind": "tile", "zone": 319, "x": 1, "y": 0}, max_steps=1)
        self.assertTrue(result["ok"])
        self.assertEqual(result["detail"], "at_target")
        self.assertEqual(step.call_count, 20)

    def test_three_fruitless_replans_return_stuck_with_trace(self):
        def move(_direction, start=None):
            return False, start

        with mock.patch.object(w5ram, "_trace") as trace:
            result, _position, _models, bfs, step, hold = self.run_path(
                {"kind": "tile", "zone": 319, "x": 1, "y": 0},
                [[(0, 0), (1, 0)]] * 3, move)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "STUCK")
        self.assertEqual(bfs.call_count, 3)
        self.assertEqual(step.call_count, 3)
        hold.assert_not_called()
        self.assertEqual(w5ram._LEARNED_BLOCKED, set())
        events = [call.args[0] for call in trace.call_args_list]
        for expected in ("path", "chunk", "chunk_result", "no_progress"):
            self.assertIn(expected, events)

    def test_step_trace_contains_input_result_position_and_kind(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        arrived = {"zone": 319, "x": 1, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", return_value=arrived), \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "press"), \
                mock.patch.object(w5ram, "_trace") as trace:
            moved, current = w5ram.step("right", attempts=1, start=start)
        self.assertTrue(moved)
        self.assertEqual(current, arrived)
        self.assertEqual([call.args[0] for call in trace.call_args_list],
                         ["step_press", "step_result"])
        result = trace.call_args_list[1].kwargs
        self.assertEqual(result["position"], arrived)
        self.assertEqual(result["kind"], "overworld")
        self.assertTrue(result["moved"])

    def test_hold_overshoot_charges_actual_distance_and_stops(self):
        start = {"zone": 319, "x": 0, "y": 0, "facing": "right"}
        overshoot = {"zone": 319, "x": 3, "y": 0, "facing": "right"}
        with mock.patch.object(w5ram, "position", side_effect=[start, overshoot]), \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_bfs", return_value=[(0, 0), (1, 0), (2, 0), (3, 0)]), \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "hold") as hold, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_local({"kind": "tile", "zone": 319, "x": 3, "y": 0}, max_steps=2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "MAX_STEPS")
        hold.assert_called_once_with("right", 30)
        step.assert_not_called()

    def test_quick_kind_checks_battle_before_missing_field(self):
        with mock.patch.object(w5ram.gen5ram, "DirectRam") as direct, \
                mock.patch.object(w5ram.gen5ram, "game_system") as field, \
                mock.patch.object(w5ram.gen5ram, "screen_state", return_value={"kind": "battle_action"}) as state:
            direct.return_value.u16.return_value = 0x2100
            self.assertEqual(w5ram._quick_kind(), "battle_action")
        field.assert_not_called()
        state.assert_called_once_with(direct.return_value)


    def test_person_goals_refresh_moves_with_npc(self):
        info = {"object_id": 7, "x": 5, "y": 5}
        with mock.patch.object(w5ram, "_models", return_value=[{"object_id": 7, "x": 5, "y": 6}]):
            goals = w5ram._person_goals(info)
        self.assertEqual((info["x"], info["y"]), (5, 6))
        self.assertEqual(goals, {(4, 6), (6, 6), (5, 5), (5, 7)})

    def test_old_npc_goal_is_not_accepted_after_target_moves(self):
        current = {"zone": 319, "x": 4, "y": 5, "facing": "right"}
        info = {"kind": "person", "zone": 319, "object_id": 7, "x": 5, "y": 5,
                "goals": {(4, 5), (6, 5), (5, 4), (5, 6)}}
        with mock.patch.object(w5ram, "position", return_value=current), \
                mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_models", return_value=[{"object_id": 7, "x": 5, "y": 6}]), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_bfs", return_value=None), \
                mock.patch.object(w5ram, "_face_target") as face, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_local(info)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NO_PATH")
        self.assertEqual((info["x"], info["y"]), (5, 6))
        face.assert_not_called()


class W5RamConnectTests(unittest.TestCase):
    def edge(self, kind="door"):
        return {"source_zone": 320, "connect_index": 0, "target_zone": 397,
                "target_exit": 0, "class": kind, "exit_dir": 3, "exit_type": 1,
                "source_tile": (15, 4),
                "area": {"kind": "grid", "size_x": 1, "size_z": 1},
                "crossings": [{"source_tile": (15, 4), "exit_info": 0x230,
                               "arrival": {"tile": (768, 647), "height": 0}}]}

    def plan(self, edge, kind=None):
        kind = kind or edge["class"]
        crossing = edge["crossings"][0]
        if kind == "door":
            approach, step_tile = (15, 4), (16, 4)
        else:
            approach, step_tile = (14, 4), (15, 4)
        return {"crossing": crossing, "class": kind, "approach_tile": approach,
                "facing": "right", "step_tile": step_tile}

    def run_connect(self, edge, plan, positions, step_result, max_steps=150, kinds=None):
        quick = mock.patch.object(w5ram, "_quick_kind",
                                  side_effect=kinds) if kinds is not None else \
            mock.patch.object(w5ram, "_quick_kind", return_value="overworld")
        with quick, \
                mock.patch.object(w5ram, "position", side_effect=positions) as position, \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_collision_info",
                                  return_value=({"fmt": 0, "w": 1, "h": 1}, set())), \
                mock.patch.object(w5ram.w5nav, "plan_approaches",
                                  return_value=([plan], [])) as approaches, \
                mock.patch.object(w5ram, "_zone_graph", return_value={320: [], 397: [], 398: []}), \
                mock.patch.object(w5ram, "_go_local") as go_local, \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "step", return_value=step_result) as step, \
                mock.patch.object(w5ram, "hold") as hold, \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_trace") as trace, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_connect(edge, max_steps)
        return result, SimpleNamespace(position=position, go_local=go_local, press=press,
                                       step=step, hold=hold, wait=wait, approaches=approaches,
                                       trace=trace)

    def test_walk_crossing_steps_onto_area_without_face_input(self):
        edge = self.edge("walk")
        plan = self.plan(edge)
        start = {"zone": 320, "x": 14, "y": 4, "height": 0, "facing": "left"}
        arrived = {"zone": 397, "x": 768, "y": 647, "height": 0, "facing": "right"}
        result, mocks = self.run_connect(edge, plan, [start, start], (True, arrived))
        self.assertTrue(result["ok"])
        self.assertEqual(plan["step_tile"], (15, 4))
        mocks.press.assert_not_called()
        mocks.go_local.assert_not_called()
        mocks.step.assert_called_once_with("right", attempts=1, start=start)

    def test_door_verifies_decoded_facing_before_one_crossing_step(self):
        edge = self.edge("door")
        plan = self.plan(edge)
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "left"}
        faced = dict(start, facing="right")
        arrived = {"zone": 397, "x": 768, "y": 647, "height": 0, "facing": "right"}
        result, mocks = self.run_connect(edge, plan, [start, start, faced], (True, arrived))
        self.assertTrue(result["ok"])
        mocks.press.assert_called_once_with("right", hold=3, settle=10)
        mocks.step.assert_called_once_with("right", attempts=1, start=faced)
        self.assertEqual(mocks.step.call_count, 1)

    def test_failed_crossing_is_never_retried(self):
        edge = self.edge("door")
        plan = self.plan(edge)
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "right"}
        result, mocks = self.run_connect(edge, plan, [start, start, start, start], (False, start))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "WARP_FAILED")
        mocks.step.assert_called_once_with("right", attempts=1, start=start)
        mocks.press.assert_not_called()
        self.assertEqual(mocks.position.call_count, 4)
        self.assertEqual(mocks.wait.call_count, 2)

    def test_arrival_prediction_mismatch_is_logged_but_not_fatal(self):
        edge = self.edge("door")
        plan = self.plan(edge)
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "right"}
        actual = {"zone": 397, "x": 7, "y": 19, "height": 0, "facing": "down"}
        with mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_zone_graph", return_value={397: [], 398: []}), \
                mock.patch.object(w5ram, "position") as position, \
                mock.patch.object(w5ram, "_trace") as trace, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._finish_connect(edge, plan, start, actual)
        self.assertTrue(result["ok"])
        self.assertEqual(result["zone"], 397)
        position.assert_not_called()
        mismatch = next(call for call in trace.call_args_list
                        if call.args[0] == "arrival_mismatch")
        self.assertTrue(mismatch.kwargs["force"])
        self.assertEqual(mismatch.kwargs["predicted"]["tile"], (768, 647))
        self.assertEqual(mismatch.kwargs["actual"]["tile"], (7, 19))

    def test_wrong_destination_zone_is_not_accepted_as_a_tile_mismatch(self):
        edge = self.edge("door")
        plan = self.plan(edge)
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "right"}
        actual = {"zone": 398, "x": 7, "y": 19, "height": 0, "facing": "down"}
        with mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_zone_graph", return_value={320: [], 397: [], 398: []}), \
                mock.patch.object(w5ram, "position", return_value=actual) as position, \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_done") as done, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._finish_connect(edge, plan, start, actual)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "WRONG_ZONE")
        self.assertEqual(result["actual_zone"], 398)
        self.assertEqual(position.call_count, 2)
        self.assertEqual(wait.call_count, 2)
        done.assert_not_called()

    def test_same_zone_arrival_needs_transition_evidence_even_if_prediction_matches(self):
        edge = self.edge("door")
        edge["target_zone"] = 320
        edge["crossings"][0]["arrival"] = {"tile": (15, 5), "height": 0}
        plan = self.plan(edge)
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "right"}
        arrived = {"zone": 320, "x": 15, "y": 5, "height": 0, "facing": "right"}
        with mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "position", return_value=arrived), \
                mock.patch.object(w5ram, "_wait_frames") as wait, \
                mock.patch.object(w5ram, "_zone_graph", return_value={320: []}), \
                mock.patch.object(w5ram, "_trace") as trace, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._finish_connect(edge, plan, start, arrived)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "WARP_FAILED")
        self.assertEqual(wait.call_count, 2)
        trace.assert_not_called()

        with mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "_zone_graph", return_value={320: []}), \
                mock.patch.object(w5ram, "_trace") as trace, \
                mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)):
            result = w5ram._finish_connect(edge, plan, start, arrived, saw_transition=True)
        self.assertTrue(result["ok"])
        self.assertEqual(trace.call_args.args[0], "connect_arrival")

    def test_facing_input_transition_is_not_followed_by_a_second_crossing(self):
        edge = self.edge("door")
        edge["target_zone"] = 320
        edge["crossings"][0]["arrival"] = {"tile": (15, 5), "height": 0}
        plan = self.plan(edge)
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "left"}
        arrived = {"zone": 320, "x": 15, "y": 5, "height": 0, "facing": "right"}
        result, mocks = self.run_connect(
            edge, plan, [start, start, arrived], (False, start),
            kinds=["overworld", "loading", "overworld"])
        self.assertTrue(result["ok"])
        mocks.press.assert_called_once_with("right", hold=3, settle=10)
        mocks.step.assert_not_called()

    def test_zero_budget_sends_no_approach_or_crossing_input(self):
        edge = self.edge("door")
        plan = self.plan(edge)
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "right"}
        result, mocks = self.run_connect(edge, plan, [start], (False, start), max_steps=0)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "MAX_STEPS")
        mocks.approaches.assert_not_called()
        mocks.go_local.assert_not_called()
        mocks.press.assert_not_called()
        mocks.step.assert_not_called()

    def test_unsupported_edge_sends_no_input_and_returns_blockers(self):
        edge = self.edge("door")
        start = {"zone": 320, "x": 15, "y": 4, "height": 0, "facing": "right"}
        blockers = [{"source_zone": 320, "connect_index": 0,
                     "reason": "multi-cell fmt-0 collision is unsupported"}]
        with mock.patch.object(w5ram, "_quick_kind", return_value="overworld"), \
                mock.patch.object(w5ram, "position", return_value=start), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "_collision_info",
                                  return_value=({"fmt": 0, "w": 2, "h": 1}, set())), \
                mock.patch.object(w5ram.w5nav, "plan_approaches", return_value=([], blockers)), \
                mock.patch.object(w5ram, "_go_local") as go_local, \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "hold") as hold, \
                mock.patch.object(w5ram, "_raw_act") as act, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram._go_connect(edge)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "UNSUPPORTED_EDGE")
        self.assertEqual(result["blockers"], blockers)
        go_local.assert_not_called()
        press.assert_not_called()
        step.assert_not_called()
        hold.assert_not_called()
        act.assert_not_called()

    def test_public_no_route_returns_exact_blockers_without_input(self):
        current = {"screen": {"kind": "overworld"},
                   "position": {"zone": 319, "x": 760, "y": 648, "height": 0}}
        blockers = [{"source_zone": 319, "connect_index": 0,
                     "target_zone": 320, "reason": "unknown exit type 99"}]
        with mock.patch.object(w5ram, "state", return_value=current), \
                mock.patch.object(w5ram, "_resolve_target",
                                  return_value={"kind": "zone", "zone": 398}), \
                mock.patch.object(w5ram, "_zone_path", return_value=None), \
                mock.patch.object(w5ram, "_ZONE_SKIPPED", blockers), \
                mock.patch.object(w5ram, "_go_connect") as go_connect, \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram.go_to("398")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NO_ROUTE")
        self.assertEqual(result["blockers"], blockers)
        go_connect.assert_not_called()
        press.assert_not_called()
        step.assert_not_called()

    def test_map_info_preserves_raw_indices_and_marks_unsupported_connects(self):
        edge = self.edge("door")
        edge["connect_index"] = 1
        sources = [
            {"index": 0, "zone_id": 0xFFFF, "exit_id": 0, "exit_dir": 0,
             "exit_type": 99, "class": "fallback",
             "area": {"kind": "grid", "x": 24, "y": 0, "z": 40,
                      "size_x": 1, "size_z": 1}},
            {"index": 1},
        ]
        skipped = [{"source_zone": 320, "connect_index": 0,
                    "reason": "unknown exit type 99"}]
        game = mock.Mock()
        with mock.patch.dict(w5ram._MAP_CACHE, clear=True), \
                mock.patch.object(w5ram.g5rom, "load", return_value=game), \
                mock.patch.object(w5ram.g5rom, "zone_cells", return_value=[(0, 0, 0)]), \
                mock.patch.object(w5ram, "_collision_info",
                                  return_value=({"fmt": 0, "w": 1, "h": 1}, set())), \
                mock.patch.object(w5ram, "_zone_graph", return_value={320: [edge]}), \
                mock.patch.object(w5ram, "_ZONE_SKIPPED", skipped), \
                mock.patch.object(w5ram.g5graph, "zone_connects", return_value=sources), \
                mock.patch.object(w5ram.w5nav, "plan_approaches", return_value=([object()], [])):
            warps = w5ram._map_info(320)[2]
        self.assertEqual([warp["id"] for warp in warps], ["warp:0", "warp:1"])
        self.assertNotIn("_edge", warps[0])
        self.assertEqual(warps[0]["_blockers"], skipped)
        self.assertIs(warps[1]["_edge"], edge)

    def test_public_unsupported_raw_warp_sends_no_input(self):
        current = {"screen": {"kind": "overworld"},
                   "position": {"zone": 320, "x": 15, "y": 4, "height": 0}}
        blockers = [{"source_zone": 320, "connect_index": 0,
                     "reason": "rail connect is unsupported"}]
        warp = {"target_zone": 397, "_blockers": blockers}
        with mock.patch.object(w5ram, "state", return_value=current), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [warp])), \
                mock.patch.object(w5ram, "_go_local") as go_local, \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram.go_to("warp:0")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "UNSUPPORTED_EDGE")
        self.assertEqual(result["blockers"], blockers)
        go_local.assert_not_called()
        press.assert_not_called()
        step.assert_not_called()

    def test_invalid_collision_chunk_marks_map_incomplete_without_raising(self):
        game = mock.Mock()
        game.permissions.side_effect = IndexError("bad chunk")
        game.zone_map.return_value = {"matrix": {"fmt": 0, "w": 1, "h": 1}}
        matrix, blocked = w5ram._collision_info(game, 320, [(0, 0, 0xFFFFFFFF)])
        self.assertFalse(matrix["collision_complete"])
        self.assertEqual(blocked, set())

    def test_negative_warp_index_is_a_bad_target_without_input(self):
        current = {"screen": {"kind": "overworld"},
                   "position": {"zone": 320, "x": 15, "y": 4, "height": 0}}
        with mock.patch.object(w5ram, "state", return_value=current), \
                mock.patch.object(w5ram, "_models", return_value=[]), \
                mock.patch.object(w5ram, "_map_info", return_value=([], set(), [])), \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "step") as step, \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            result = w5ram.go_to("warp:-1")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "BAD_TARGET")
        press.assert_not_called()
        step.assert_not_called()


class W5RamInputTests(unittest.TestCase):
    def test_act_ok_false_is_not_silent_success(self):
        response = {"content": [{"type": "text", "text": '{"ok":false,"problem":"interrupted by the human"}'}]}
        with mock.patch.object(w5ram.mc, "_with_session", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "interrupted by the human"):
                w5ram._call("act", {"action": {"type": "wait", "frames": 1}})

    def test_touch_uses_native_bottom_screen_coordinates(self):
        with mock.patch.object(w5ram, "_raw_act") as act:
            w5ram.touch(128, 172, settle=25)
            act.assert_called_once_with({"type": "touch", "x": 128, "y": 172, "settle": 25})
            with self.assertRaises(ValueError):
                w5ram.touch(256, 172)
            self.assertEqual(act.call_count, 1)

class W5RamDataCommandTests(unittest.TestCase):
    def run_command(self, method, *args, **kwargs):
        with mock.patch.object(w5ram, "_done", side_effect=lambda ok, **kw: dict(kw, ok=ok)), \
                mock.patch.object(w5ram, "_error", side_effect=lambda code, message, **kw: dict(
                    kw, ok=False, error={"code": code, "message": message})):
            return getattr(w5ram, method)(*args, **kwargs)

    def test_act_dispatches_each_read_only_command(self):
        for kind in ("bag", "storage", "encounters", "trainers", "battle_kind", "shop", "capture"):
            with self.subTest(kind=kind):
                sentinel = {"ok": True, "kind": kind}
                with mock.patch.object(w5ram, kind, return_value=sentinel) as command:
                    self.assertIs(w5ram.act({"type": kind}), sentinel)
                    command.assert_called_once_with()
                with mock.patch.object(w5ram, kind, return_value=sentinel) as command:
                    self.assertIs(w5ram.act(kind), sentinel)
                    command.assert_called_once_with()

    def test_unknown_action_is_still_unsupported(self):
        result = self.run_command("act", {"type": "purchase"})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "UNSUPPORTED")

    def test_each_command_uses_a_fresh_ram_view(self):
        rams = [mock.Mock(name="ram1"), mock.Mock(name="ram2")]
        with mock.patch.object(w5ram.gen5ram, "Ram", side_effect=rams) as ram_cls, \
                mock.patch.object(w5ram.w5data, "bag_state",
                                  return_value={"bag": {}, "balls": {}, "money": 0}) as bag_state:
            self.run_command("bag")
            self.run_command("bag")
        self.assertEqual(ram_cls.call_count, 2)
        self.assertEqual([call.args[0] for call in bag_state.call_args_list], rams)

    def test_battle_kind_uses_a_fresh_ram_for_every_call(self):
        rams = [mock.Mock(name="battle_ram1"), mock.Mock(name="battle_ram2")]
        payload = {"result": "wild", "supported": True, "blocker": None}
        with mock.patch.object(w5ram.gen5ram, "Ram", side_effect=rams) as ram_cls, \
                mock.patch.object(w5ram.w5data, "battle_kind_state",
                                  return_value=payload) as battle_kind_state:
            first = self.run_command("battle_kind")
            second = self.run_command("battle_kind")
        self.assertTrue(first["ok"] and second["ok"])
        self.assertEqual(ram_cls.call_count, 2)
        self.assertEqual([call.args[0] for call in battle_kind_state.call_args_list], rams)

    def test_battle_kind_cli_dispatches_without_other_commands(self):
        sentinel = {"ok": True, "result": "wild"}
        with mock.patch.object(w5ram, "battle_kind", return_value=sentinel) as command, \
                mock.patch.object(w5ram, "_print_result") as print_result:
            self.assertEqual(w5ram.main(["battle_kind"]), 0)
        command.assert_called_once_with()
        print_result.assert_called_once_with(sentinel)

    def test_battle_kind_cli_serializes_raw_outcome_bytes(self):
        payload = {"ok": True, "result": "wild", "outcome_raw": b"\x01\x00\x00\x00"}
        with mock.patch.object(w5ram, "battle_kind", return_value=payload), \
                mock.patch("builtins.print") as print_result:
            self.assertEqual(w5ram.main(["battle_kind"]), 0)
        output = print_result.call_args.args[0]
        self.assertIn('"outcome_raw": "01000000"', output)
        self.assertEqual(payload["outcome_raw"], b"\x01\x00\x00\x00")

    def test_state_poll_never_reads_full_storage(self):
        with mock.patch.object(w5ram.w5data, "storage_state") as storage_state, \
                mock.patch.object(w5ram.w5data.g5capture, "read_storage") as read_storage, \
                mock.patch.object(w5ram.w5data, "battle_kind_state") as battle_kind_state, \
                mock.patch.object(w5ram.gen5ram, "Ram"), \
                mock.patch.object(w5ram.gen5ram, "state", return_value={
                    "party": [], "player": {"money": 0, "badges": []}, "extras": {}}), \
                mock.patch.object(w5ram.gen5ram, "game_system", return_value=None), \
                mock.patch.object(w5ram.gen5ram, "screen_state",
                                  return_value={"kind": "overworld", "awaiting": None}), \
                mock.patch.object(w5ram.gen5ram, "position", return_value=None):
            result = w5ram.state()
        storage_state.assert_not_called()
        read_storage.assert_not_called()
        battle_kind_state.assert_not_called()
        self.assertNotIn("boxes", result)
        self.assertNotIn("storage", result)
        self.assertEqual(result["team"], [])

    def test_shop_not_shop_error_keeps_typed_code(self):
        with mock.patch.object(w5ram.w5data, "shop_state", side_effect=w5ram.w5data.DataError(
                "NOT_SHOP", "script wait 0x21b1010 is not White StepShopTask")):
            result = self.run_command("shop")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "NOT_SHOP")
        self.assertIn("StepShopTask", result["error"]["message"])

    def test_shop_success_returns_typed_payload(self):
        payload = {"task_state": 4, "shop_state_name": "LIST_POLL",
                   "items": [{"id": 4, "price": 200}], "currency": {"kind": "money", "amount": 1000}}
        with mock.patch.object(w5ram.w5data, "shop_state", return_value=payload):
            result = self.run_command("shop")
        self.assertTrue(result["ok"])
        self.assertEqual(result["items"], payload["items"])
        self.assertEqual(result["currency"], payload["currency"])

    def test_value_error_maps_to_command_error_code(self):
        with mock.patch.object(w5ram.w5data, "bag_state",
                               side_effect=ValueError("items slot 0 has invalid item id")):
            result = self.run_command("bag")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "BAD_BAG")

    def test_capture_command_returns_blocker_and_sends_no_input(self):
        with mock.patch.object(w5ram, "_raw_act") as act, \
                mock.patch.object(w5ram, "press") as press, \
                mock.patch.object(w5ram, "touch") as touch:
            result = self.run_command("capture")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "CAPTURE_BLOCKED")
        self.assertIn("disabled", result["error"]["message"])
        self.assertFalse(result["available"])
        act.assert_not_called()
        press.assert_not_called()
        touch.assert_not_called()

    def test_read_only_commands_send_no_game_input(self):
        payloads = {
            "bag": ("bag_state", {"bag": {}, "balls": {}, "money": 0}),
            "storage": ("storage_state", {"party": {}, "boxes": {}}),
            "encounters": ("encounter_state", {"status": "supported", "supported": True,
                                               "value": None, "blocker": None,
                                               "zone": 1, "encounter_id": 0}),
            "trainers": ("trainer_state", {"zone": 1, "trainer_count": 1,
                                           "event_work": {"valid": True, "address": 0x02200000},
                                           "trainers": [], "absent_npcs": []}),
            "battle_kind": ("battle_kind_state", {
                "result": "wild", "kind": "wild", "class": "wild",
                "supported": True, "blocker": None}),
            "shop": ("shop_state", {"task_state": 4}),
        }
        for kind, (fn_name, payload) in payloads.items():
            with self.subTest(kind=kind):
                with mock.patch.object(w5ram.w5data, fn_name, return_value=payload), \
                        mock.patch.object(w5ram, "_raw_act") as act, \
                        mock.patch.object(w5ram, "press") as press, \
                        mock.patch.object(w5ram, "touch") as touch:
                    result = self.run_command(kind)
                self.assertTrue(result["ok"])
                act.assert_not_called()
                press.assert_not_called()
                touch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
