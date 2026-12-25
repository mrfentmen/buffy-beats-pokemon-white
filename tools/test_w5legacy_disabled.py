import builtins
import contextlib
import json
import os
import runpy
import sys
import unittest
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))

import test_00_offline  # noqa: F401,E402
import gen5ram
import g5nav
import gen5map
import mcp_client as mc
import white
import skip_cutscene
import g5skip
import w5bot
import w5game
import w5dpad
import w5fast
import w5walk
import ocr

LEGACY = "LEGACY_AUTOMATION_DISABLED"


class LegacyDisabledTests(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.forbidden = {}
        targets = (
            ("session", mc, "_with_session"),
            ("rpc", mc, "_rpc"),
            ("post", mc, "_post"),
            ("urlopen", urllib.request, "urlopen"),
            ("ram_read", gen5ram, "mcp_read_memory"),
            ("stdin", builtins, "input"),
            ("mkdirs", os, "makedirs"),
        )
        for name, target, attribute in targets:
            self.forbidden[name] = self.stack.enter_context(mock.patch.object(target, attribute))
        self.fake_ocr = mock.Mock(name="ocr")
        self.fake_image = mock.Mock(name="Image")
        self.fake_pil = mock.Mock(name="PIL", Image=self.fake_image)
        self.fake_vision = mock.Mock(name="Vision")
        self.fake_quartz = mock.Mock(name="Quartz")
        self.fake_foundation = mock.Mock(name="Foundation")
        self.stack.enter_context(mock.patch.dict(sys.modules, {
            "ocr": self.fake_ocr,
            "PIL": self.fake_pil,
            "PIL.Image": self.fake_image,
            "Vision": self.fake_vision,
            "Quartz": self.fake_quartz,
            "Foundation": self.fake_foundation,
        }))
        self.forbidden["ocr"] = self.fake_ocr.read_text
        self.forbidden["vision"] = self.fake_image.open
        self.forbidden["image_convert"] = self.fake_image.convert
        self.forbidden["vision_request"] = self.fake_vision.VNRecognizeTextRequest.alloc
        self.forbidden["quartz"] = self.fake_quartz.CGImageSourceCreateWithData
        self.forbidden["foundation"] = self.fake_foundation.NSData.dataWithBytes_length_

    def tearDown(self):
        called = {name: call.call_count for name, call in self.forbidden.items() if call.call_count}
        self.stack.close()
        self.assertEqual(called, {}, "forbidden controller/OCR/network calls")

    def assertDisabled(self, function, *args, **kwargs):
        with self.assertRaises(RuntimeError) as caught:
            function(*args, **kwargs)
        self.assertEqual(str(caught.exception), LEGACY)

    def assertCases(self, cases):
        for name, function, args in cases:
            with self.subTest(name=name):
                self.assertDisabled(function, *args)

    def assertCliDisabled(self, relative_path, *args):
        path = os.path.join(ROOT, relative_path)
        with mock.patch.object(sys, "argv", [path] + list(args)):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(path, run_name="__main__")
        self.assertEqual(caught.exception.code, LEGACY)

    def forbid_navigation(self):
        for name, attribute in (("nav_loc", "loc"), ("nav_step", "step"), ("nav_travel", "travel")):
            self.forbidden[name] = self.stack.enter_context(mock.patch.object(g5nav, attribute))

    def forbid_map_writes(self):
        self.forbidden["map_mkdirs"] = self.stack.enter_context(mock.patch.object(gen5map.os, "makedirs"))
        self.forbidden["map_open"] = self.stack.enter_context(
            mock.patch.object(builtins, "open", mock.mock_open()))

    def test_w5game_farm_auto_battle_and_heal_are_disabled(self):
        self.forbid_navigation()
        self.assertCases((
            ("farm", w5game.farm, ([(1, 2)],)),
            ("auto_battle", w5game.auto_battle, ()),
            ("heal_accumula", w5game.heal_accumula, ()),
        ))

    def test_w5game_settle_walk_and_talk_are_disabled(self):
        self.forbid_navigation()
        self.assertCases((
            ("settle", w5game.settle, ()),
            ("_walkable_to", w5game._walkable_to, (1, 2)),
            ("talk_to", w5game.talk_to, (1, 2)),
        ))

    def test_w5bot_snapshot_input_and_ocr_are_disabled(self):
        self.assertCases((
            ("snapshot", w5bot.snapshot, ()),
            ("act", w5bot.act, ({"type": "press", "button": "a"},)),
            ("press", w5bot.press, ("a",)),
            ("summary", w5bot.summary, ()),
        ))

    def test_w5dpad_menu_automation_is_disabled(self):
        self.assertCases((
            ("wait", w5dpad.wait, (1,)),
            ("open_fight", w5dpad.open_fight, ()),
            ("pick_move", w5dpad.pick_move, (0,)),
            ("turn", w5dpad.turn, ()),
        ))

    def test_w5fast_live_ram_and_movement_are_disabled(self):
        self.assertCases((
            ("READ", w5fast.READ, (0, 1)),
            ("pos", w5fast.pos, ()),
            ("msg", w5fast.msg, ()),
            ("party", w5fast.party, ()),
            ("state", w5fast.state, ()),
            ("press", w5fast.press, ("a",)),
            ("step", w5fast.step, ("up",)),
            ("goto", w5fast.goto, (1, 2)),
            ("_learn", w5fast._learn, (1, 2, 3)),
            ("_Shim.bytes", w5fast._Shim().bytes, (0, 1)),
        ))

    def test_white_controller_ocr_and_vision_are_disabled(self):
        self.assertCases((
            ("_call", white._call, ("act", {})),
            ("state", white.state, ()),
            ("act", white.act, ({"type": "press", "button": "a"},)),
            ("_img", white._img, ("top",)),
            ("ocr_screen", white.ocr_screen, ("top",)),
            ("screen_text", white.screen_text, ()),
            ("screens_hash", white.screens_hash, ()),
            ("press_many", white.press_many, (2,)),
        ))
        with self.subTest(name="skip"):
            self.assertDisabled(white.skip, until="[")

    def test_skip_cutscene_press_batch_is_disabled(self):
        self.assertDisabled(skip_cutscene.press_batch, 8)

    def test_g5skip_ram_controller_and_ocr_are_disabled(self):
        self.assertCases((
            ("read_pages", g5skip.read_pages, ()),
            ("_images", g5skip._images, ({},)),
            ("screenshot", g5skip.screenshot, ()),
            ("press_a", g5skip.press_a, (2, 10)),
            ("wait", g5skip.wait, (1,)),
            ("_ocr_pair", g5skip._ocr_pair, ([],)),
        ))
        with self.subTest(name="skip"):
            self.assertDisabled(g5skip.skip, until="[")

    def test_g5nav_live_movement_is_disabled(self):
        self.assertCases((
            ("_xy", g5nav._xy, ()),
            ("loc", g5nav.loc, ()),
            ("step", g5nav.step, ("up",)),
            ("goto", g5nav.goto, (1, 2)),
            ("travel", g5nav.travel, (1, 2)),
            ("probe", g5nav.probe, ("up",)),
        ))

    def test_gen5map_automation_and_live_render_are_disabled(self):
        self.forbid_navigation()
        self.forbid_map_writes()
        mapping = {"zone": 1, "walk": [], "blocked": [], "notes": {}}
        self.assertCases((
            ("save", gen5map.save, (mapping,)),
            ("explore", gen5map.explore, ()),
            ("render_live_default", gen5map.render, ()),
            ("render_without_loc", gen5map.render, (mapping,)),
            ("note", gen5map.note, (1, 2, "x")),
            ("goto", gen5map.goto, (1, 2)),
        ))

    def test_w5walk_walk_and_goto_are_disabled(self):
        self.forbid_navigation()
        self.assertCases((
            ("walk", w5walk.walk, ([(0, 0), (1, 0)],)),
            ("goto", w5walk.goto, (0, 1, 2)),
        ))

    def test_ocr_read_and_image_conversion_are_disabled(self):
        self.assertCases((
            ("read_text", ocr.read_text, (self.fake_image,)),
            ("cg_image", ocr.cg_image, (self.fake_image,)),
        ))

    def test_all_cli_entry_points_exit_before_calls(self):
        cases = (
            ("tools/agent/w5game.py", ("farm", "1,2")),
            ("tools/agent/w5game.py", ("battle",)),
            ("tools/agent/w5game.py", ("heal",)),
            ("tools/agent/w5bot.py", ("state",)),
            ("tools/agent/w5dpad.py", ("turn",)),
            ("tools/agent/w5fast.py", ("step", "up")),
            ("tools/white.py", ("act", "press_a")),
            ("tools/white.py", ("ocr",)),
            ("tools/skip_cutscene.py", ("80",)),
            ("tools/g5skip.py", ("--max", "300")),
        )
        for path, args in cases:
            with self.subTest(path=path, args=args):
                self.assertCliDisabled(path, *args)

    def test_followup_cli_entry_points_exit_before_calls(self):
        cases = (
            ("tools/g5nav.py", ("goto", "1", "2")),
            ("tools/g5nav.py", ("step", "up")),
            ("tools/g5nav.py", ("travel", "1", "2")),
            ("tools/g5nav.py", ("pos",)),
            ("tools/gen5map.py", ("explore",)),
            ("tools/gen5map.py", ("show",)),
            ("tools/gen5map.py", ("note", "1", "2", "x")),
            ("tools/gen5map.py", ("goto", "1", "2")),
            ("tools/ocr.py", ("tools/.mcp_images/get_state_top.png",)),
        )
        for path, args in cases:
            with self.subTest(path=path, args=args):
                self.assertCliDisabled(path, *args)

    def test_white_import_has_no_directory_side_effect(self):
        path = os.path.join(ROOT, "tools/white.py")
        with mock.patch.object(os, "makedirs", side_effect=AssertionError("mkdir during import")):
            namespace = runpy.run_path(path, run_name="white_import_probe")
        self.assertIn("act", namespace)

    def test_ocr_import_has_no_image_framework_side_effect(self):
        real_import = builtins.__import__
        blocked = {"PIL", "Vision", "Quartz", "Foundation"}

        def offline_import(name, *args, **kwargs):
            if name.split(".")[0] in blocked:
                raise AssertionError("image framework import: " + name)
            return real_import(name, *args, **kwargs)

        path = os.path.join(ROOT, "tools/ocr.py")
        with mock.patch.object(builtins, "__import__", side_effect=offline_import):
            namespace = runpy.run_path(path, run_name="ocr_import_probe")
        self.assertIn("read_text", namespace)

    def test_pure_offline_helpers_remain_available(self):
        self.forbid_navigation()
        self.assertEqual(w5bot.classify("FIGHT\nBAG"), "battle_command")
        self.assertEqual(w5bot.yesno_selected("> YES", "NO"), "YES")
        self.assertEqual(w5game._cap("fire"), "Fire")
        self.assertTrue(w5dpad.is_move_list({"bottom": "PP 35/35"}))
        self.assertEqual(white._parse_action('{"type":"wait"}'), {"type": "wait"})
        self.assertEqual(g5skip._decode("Hello\uffff".encode("utf-16le")), ["Hello"])
        self.assertEqual(g5skip.classify("YES", "NO")[0], "stop")
        self.assertEqual(gen5map._route((0, 0), (1, 0), {(0, 0), (1, 0)}), ["right"])
        mapping = {"walk": [[0, 0], [1, 0]], "blocked": [], "notes": {}}
        self.assertEqual(
            gen5map.render(mapping, radius=1, loc={"zone": 1, "x": 0, "y": 0}),
            "   0 P.",
        )
        self.assertEqual(ocr.clean_text("  Hello\x00 ,  world ! "), "Hello, world!")
        with mock.patch.object(w5walk.g5rom, "zone_cells", return_value=[(0, 0, 0)]), \
                mock.patch.object(w5walk.g5rom, "npc_positions", return_value=[]), \
                mock.patch.object(w5walk.g5rom, "blocked", return_value=False):
            self.assertEqual(w5walk.bfs(0, (0, 0), (1, 0)), [(0, 0), (1, 0)])
        with mock.patch.object(w5fast, "_free", return_value=True):
            self.assertEqual(w5fast._bfs(0, (0, 0), (1, 0)), [(0, 0), (1, 0)])
        snapshot = {
            "kind": "overworld", "selected": None, "top": "", "bottom": "",
            "ram": {
                "location": {"zone": 1, "x": 2, "y": 3}, "party": [],
                "player": {"money": 4, "badges": []}, "message": [],
            },
        }
        self.assertEqual(json.loads(w5bot.summary(snapshot))["zone"], 1)


if __name__ == "__main__":
    unittest.main()
