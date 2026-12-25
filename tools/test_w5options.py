import copy
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import gen5ram
import w5options


GS = 0x02210000
PROC_SYS = 0x02210100
PROC = 0x02210200
PRINT = 0x02210300
ARGS = 0x02210400
SAVE_CONTROL = 0x02210500
MAIN_SAVE = 0x02210600
TABLE = 0x02210700
LAYOUT = 0x02210800
WORK = 0x02220000
SVWK = 0x02240000
CONFIG = 0x02240100

OVERWORLD = {"kind": "overworld", "awaiting": None, "entries": []}
EVENT = {"kind": "event", "awaiting": "animation", "entries": []}
FIELD_MENU = {
    "kind": "field_menu", "awaiting": "choice", "cursor": 6,
    "entries": [{"id": "button:6", "label": "Options", "button_id": 6, "slot": 6}],
}


def config(text=2, scene=1, style=1, sound=0, button=1):
    return {
        "text_speed": text,
        "sound_mode": sound,
        "battle_style": style,
        "battle_scene": scene,
        "text_language": 0,
        "button_mode": button,
        "battle_flag": 0,
        "window_frame": 0,
        "reserved": 0,
    }


def values(cfg):
    return {field: cfg[field] for field in w5options.VALUE_FIELDS}


def packed_bits(cfg):
    return (cfg["text_speed"] | cfg["sound_mode"] << 4 | cfg["battle_style"] << 6 |
            cfg["battle_scene"] << 7 | cfg["text_language"] << 8 |
            cfg["button_mode"] << 9 | cfg["battle_flag"] << 10 |
            cfg["window_frame"] << 11)


class SparseRam:
    """Mock main RAM. Missing bytes fail reads instead of becoming zero."""

    def __init__(self):
        self.data = {}

    def bytes_at(self, address, raw):
        for i, value in enumerate(raw):
            self.data[address + i] = value

    def bytes(self, address, size):
        try:
            return bytes(self.data[address + i] for i in range(size))
        except KeyError:
            raise RuntimeError("short mock RAM read at %s" % hex(address))

    def write(self, address, fmt, *items):
        self.bytes_at(address, struct.pack("<" + fmt, *items))

    def u8(self, address):
        return self.bytes(address, 1)[0]

    def u16(self, address):
        return struct.unpack("<H", self.bytes(address, 2))[0]

    def u32(self, address):
        return struct.unpack("<I", self.bytes(address, 4))[0]


def make_ram(cfg=None):
    cfg = cfg or config(text=0, scene=0, style=0, sound=1, button=0)
    ram = SparseRam()
    ram.write(gen5ram.SAVE_CONTROL, "I", SAVE_CONTROL)
    ram.write(SAVE_CONTROL + 0x10, "I", MAIN_SAVE)
    ram.write(MAIN_SAVE + 0x2C, "I", TABLE)
    ram.write(MAIN_SAVE + 0x34, "I", SVWK)
    ram.write(TABLE + 0x14, "I", LAYOUT)
    ram.write(LAYOUT + 0x1B * 12, "III", 0x1B, 0x68, CONFIG - SVWK)
    ram.write(CONFIG, "HH", packed_bits(cfg), cfg["reserved"])

    ram.bytes_at(GS, bytes(0x24))
    ram.write(gen5ram.GAME_SYSTEM_GLOBAL, "I", GS)
    ram.write(GS + 0x08, "I", PROC_SYS)
    ram.bytes_at(PROC_SYS, bytes(0x14))
    ram.write(PROC_SYS + 0x08, "III", PROC, 0, 0)
    ram.write(PROC, "8I", w5options.OPTIONS_PROC_DATA, 68, 2, 0,
              ARGS, WORK, 0, 0)
    ram.write(ARGS, "II", 0, GS)
    ram.write(PRINT + 0x10, "I", 0)

    ram.bytes_at(WORK, bytes(0x270))
    ram.write(WORK + 0xD4, "4I", w5options.STATE_MAIN | 1, 0, 0, WORK)
    ram.write(WORK + 0xE4, "3i", 0, 0, 0)
    ram.write(WORK + 0x100, "i", 0)
    ram.write(WORK + 0x108, "I", PRINT)
    ram.write(WORK + 0x110, "2i", 3, 0)
    ram.write(WORK + 0x14C, "i", 0)
    ram.write(WORK + 0x17C, "i", gen5ram.OPTION_SCROLL_Y)
    ram.bytes_at(WORK + 0x18C, bytes(values(cfg)[field] for field in w5options.VALUE_FIELDS))
    ram.write(WORK + 0x191, "B", 11)
    ram.write(WORK + 0x194, "I", CONFIG)
    ram.bytes_at(WORK + 0x248, bytes(values(cfg)[field] for field in w5options.VALUE_FIELDS))
    ram.write(WORK + 0x24D, "B", 11)
    ram.write(WORK + 0x250, "I", CONFIG)
    ram.write(WORK + 0x258, "I", PRINT)
    ram.write(WORK + 0x26C, "I", ARGS)
    return ram


def option_state(cfg):
    return {
        "kind": "options", "game_system": GS, "proc": PROC, "work": WORK,
        "config_address": CONFIG, "config": copy.deepcopy(cfg),
        "values": values(cfg), "saved_values": values(cfg),
        "callback": w5options.STATE_MAIN, "runner_state": 0, "finished": 0,
        "print_job": 0, "choice": 3, "decided": 0,
        "command": 0, "touching": 0, "x": 0, "y": 0,
        "scroll_y": gen5ram.OPTION_SCROLL_Y, "result": 0,
        "ready": True, "reason": None,
    }


class OptionsDecoderTests(unittest.TestCase):
    def test_active_chain_and_unpacked_packed_config_mapping(self):
        cfg = config(text=2, scene=1, style=1, sound=1, button=0)
        ram = make_ram(cfg)
        screen = w5options.options_screen(ram)
        self.assertIsNotNone(screen)
        self.assertTrue(screen["ready"])
        self.assertIsNone(screen["reason"])
        self.assertEqual(screen["work"], WORK)
        self.assertEqual(screen["config_address"], CONFIG)
        self.assertEqual(screen["values"], values(cfg))
        self.assertEqual(screen["config"], cfg)
        self.assertEqual(gen5ram.options(ram), cfg)
        self.assertEqual(screen["callback"], w5options.STATE_MAIN)
        self.assertEqual(screen["scroll_y"], 0x18)

    def test_wrong_active_chain_or_work_pointer_is_undecoded(self):
        cases = (
            ("overlay", PROC + 4, "I", 67),
            ("proc data", PROC + 0, "I", 0),
            ("seq", PROC + 8, "I", 1),
            ("sub seq", PROC + 0xC, "I", 1),
            ("next proc", PROC + 0x1C, "I", PROC),
            ("push pending", PROC_SYS + 0xC, "I", 1),
            ("replace pending", PROC_SYS + 0x10, "I", 1),
            ("proc work", PROC + 0x10, "I", 0),
            ("runner work", WORK + 0xE0, "I", 0),
            ("args game system", ARGS + 4, "I", 0),
            ("edited config", WORK + 0x194, "I", 0),
            ("saved config", WORK + 0x250, "I", 0),
            ("buttons print", WORK + 0x108, "I", 0),
            ("print pointer", WORK + 0x258, "I", 0),
            ("invalid value", WORK + 0x18C, "B", 3),
            ("wrong save block", LAYOUT + 0x1B * 12, "I", 0x1A),
        )
        for name, address, fmt, value in cases:
            with self.subTest(name=name):
                ram = make_ram()
                ram.write(address, fmt, value)
                self.assertIsNone(w5options.options_screen(ram))

    def test_ready_and_scroll_invariants(self):
        cases = (
            ("fade in", WORK + 0xD4, "I", w5options.STATE_FADE_IN | 1, "callback"),
            ("finished", WORK + 0xD8, "I", 1, "finished"),
            ("runner state", WORK + 0xDC, "I", 1, "state"),
            ("print busy", PRINT + 0x10, "I", 1, "print"),
            ("button choice", WORK + 0x110, "i", 0, "button"),
            ("button decided", WORK + 0x114, "i", 1, "button"),
            ("input command", WORK + 0xE4, "i", 3, "input"),
            ("touching", WORK + 0x100, "i", 1, "input"),
            ("return result", ARGS + 0, "I", 1, "result"),
            ("scrolled", WORK + 0x17C, "i", 0x16, "scroll"),
        )
        for name, address, fmt, value, reason in cases:
            with self.subTest(name=name):
                ram = make_ram()
                ram.write(address, fmt, value)
                screen = w5options.options_screen(ram)
                self.assertIsNotNone(screen)
                self.assertFalse(screen["ready"])
                self.assertEqual(screen["reason"], reason)

    def test_short_or_missing_ram_is_undecoded(self):
        self.assertIsNone(w5options.options_screen(SparseRam()))
        ram = make_ram()
        del ram.data[WORK]
        self.assertIsNone(w5options.options_screen(ram))


class FlowFake:
    """All screen, Config, option-RAM, and input ports are mocked."""

    def __init__(self, cfg, **flags):
        self.config_data = copy.deepcopy(cfg)
        self.screen = copy.deepcopy(flags.pop("initial_screen", OVERWORLD))
        self.option = None
        self.flags = flags
        self.confirm_pending = False
        self.close_pending = False
        self.read_screen = mock.Mock(side_effect=lambda: copy.deepcopy(self.screen))
        self.read_options = mock.Mock(side_effect=lambda: copy.deepcopy(self.option))
        self.read_config = mock.Mock(side_effect=lambda: copy.deepcopy(self.config_data))
        self.press = mock.Mock(side_effect=self._press)
        self.touch = mock.Mock(side_effect=self._touch)
        self.wait = mock.Mock(side_effect=self._wait)
        self.choose = mock.Mock(side_effect=self._choose)

    def run(self):
        return w5options.set_options(
            read_screen=self.read_screen, read_options=self.read_options,
            read_config=self.read_config, press=self.press, touch=self.touch,
            wait=self.wait, choose=self.choose,
        )

    def _press(self, button):
        if button == "x":
            self.screen = copy.deepcopy(FIELD_MENU)
            return
        if button != "b":
            raise AssertionError("unexpected press %r" % button)
        mode = self.flags.get("close_mode", "close")
        if mode == "delayed":
            self.close_pending = True
            self.screen = copy.deepcopy(FIELD_MENU)
        elif mode == "stuck":
            self.screen = copy.deepcopy(FIELD_MENU)
        elif mode == "unexpected":
            self.screen = {"kind": "dialogue", "awaiting": "a", "entries": []}
        elif mode == "ambiguous":
            self.screen = None
        elif mode == "bad_overworld":
            self.screen = {"kind": "overworld", "awaiting": "choice", "entries": []}
        else:
            self.screen = copy.deepcopy(OVERWORLD)

    def _choose(self, entry):
        if entry != "button:6" or not self.flags.get("choose_ok", True):
            return {"ok": False}
        if "open_screen" in self.flags:
            self.screen = copy.deepcopy(self.flags["open_screen"])
            self.option = None
            return {"ok": True}
        self.option = option_state(self.config_data)
        if not self.flags.get("open_ready", True):
            self.option.update(ready=False, reason="print", print_job=1)
        if "open_scroll" in self.flags:
            self.option.update(
                ready=False, reason="scroll", scroll_y=self.flags["open_scroll"]
            )
        if self.flags.get("change_before_touch"):
            changed = 1 if self.config_data["text_speed"] != 1 else 0
            self.config_data["text_speed"] = changed
            self.option["values"]["text_speed"] = changed
            self.option["config"] = copy.deepcopy(self.config_data)
        self.screen = copy.deepcopy(EVENT)
        return {"ok": True}

    def _touch(self, x, y):
        xy = (x, y)
        if xy == gen5ram.option_confirm_touch():
            mode = self.flags.get("confirm_mode", "fade")
            if mode == "exit":
                self.option = None
                self.screen = copy.deepcopy(EVENT)
            elif mode == "wrong_state":
                self.option.update(
                    callback=w5options.STATE_KEEP_SAVED, ready=False,
                    reason="callback", x=x, y=y,
                )
            elif mode == "fade":
                self.option.update(
                    callback=w5options.STATE_FADE_OUT, ready=False,
                    reason="callback", x=x, y=y, result=0,
                )
                self.screen = copy.deepcopy(EVENT)
                self.confirm_pending = True
            return
        choices = {
            gen5ram.option_touch(2): ("text_speed", 2),
            gen5ram.option_touch(4): ("battle_scene", 1),
            gen5ram.option_touch(6): ("battle_style", 1),
        }
        field, wanted = choices[xy]
        after = self.flags.get("after_choice")
        if after == "exit":
            self.option = None
            return
        if not self.flags.get("accept_choices", True):
            return
        if after == "mapping":
            self.option["values"][field] = wanted
            return
        self.config_data[field] = wanted
        self.option["values"][field] = wanted
        self.option["config"] = copy.deepcopy(self.config_data)
        if after == "work":
            self.option["work"] += 4

    def _wait(self, _frames):
        if self.confirm_pending:
            self.confirm_pending = False
            self.option = None
            self.screen = copy.deepcopy(self.flags.get("final_screen", FIELD_MENU))
            if "final_config" in self.flags:
                self.config_data = copy.deepcopy(self.flags["final_config"])
        if self.close_pending:
            self.close_pending = False
            self.screen = copy.deepcopy(OVERWORLD)

    def touches(self):
        return [call.args for call in self.touch.call_args_list]

    def presses(self):
        return [call.args for call in self.press.call_args_list]


class OptionsFlowTests(unittest.TestCase):
    def test_already_correct_values_return_without_input(self):
        fake = FlowFake(config())
        result = fake.run()
        self.assertEqual(result["changed"], [])
        self.assertEqual(result["config"], config())
        fake.press.assert_not_called()
        fake.choose.assert_not_called()
        fake.touch.assert_not_called()
        fake.wait.assert_not_called()
        fake.read_options.assert_not_called()

    def test_each_changed_value_then_one_confirmation(self):
        cases = (
            ("text_speed", {"text": 0}, gen5ram.option_touch(2)),
            ("battle_scene", {"scene": 0}, gen5ram.option_touch(4)),
            ("battle_style", {"style": 0}, gen5ram.option_touch(6)),
        )
        for field, kwargs, xy in cases:
            with self.subTest(field=field):
                fake = FlowFake(config(**kwargs))
                result = fake.run()
                self.assertTrue(result["ok"])
                self.assertEqual(result["changed"], [field])
                self.assertEqual(result["config"], config())
                self.assertEqual(result["screen"], OVERWORLD)
                self.assertEqual(fake.presses(), [("x",), ("b",)])
                fake.choose.assert_called_once_with("button:6")
                self.assertEqual(fake.touches(), [xy, gen5ram.option_confirm_touch()])

    def test_all_changes_skip_correct_values_and_keep_order(self):
        fake = FlowFake(config(text=0, scene=1, style=0))
        result = fake.run()
        self.assertEqual(result["changed"], ["text_speed", "battle_style"])
        self.assertEqual(fake.touches(), [
            gen5ram.option_touch(2), gen5ram.option_touch(6),
            gen5ram.option_confirm_touch(),
        ])

        fake = FlowFake(config(text=0, scene=0, style=0))
        result = fake.run()
        self.assertEqual(result["changed"], ["text_speed", "battle_scene", "battle_style"])
        self.assertEqual(fake.touches(), [
            gen5ram.option_touch(2), gen5ram.option_touch(4),
            gen5ram.option_touch(6), gen5ram.option_confirm_touch(),
        ])

    def test_b_closes_field_menu_after_bounded_fresh_readback(self):
        fake = FlowFake(config(text=0), close_mode="delayed")
        result = fake.run()
        self.assertTrue(result["ok"])
        self.assertEqual(result["screen"], OVERWORLD)
        self.assertEqual(result["config"], config())
        self.assertEqual(fake.presses(), [("x",), ("b",)])
        self.assertEqual(fake.touches(), [
            gen5ram.option_touch(2), gen5ram.option_confirm_touch(),
        ])
        fake.wait.assert_called_with(1)

    def test_b_not_closing_aborts_without_retry(self):
        with mock.patch.object(w5options, "CLOSE_POLLS", 3):
            fake = FlowFake(config(text=0), close_mode="stuck")
            with self.assertRaises(w5options.OptionsError) as caught:
                fake.run()
        self.assertEqual(caught.exception.code, "MENU_CLOSE_FAILED")
        self.assertEqual(fake.presses(), [("x",), ("b",)])
        self.assertEqual(fake.touches(), [
            gen5ram.option_touch(2), gen5ram.option_confirm_touch(),
        ])

    def test_unexpected_or_ambiguous_close_screen_never_retries_b(self):
        cases = (
            ("unexpected", "UNEXPECTED_SCREEN"),
            ("ambiguous", "SCREEN_UNDECODED"),
            ("bad_overworld", "UNEXPECTED_SCREEN"),
        )
        for mode, code in cases:
            with self.subTest(mode=mode):
                fake = FlowFake(config(text=0), close_mode=mode)
                with self.assertRaises(w5options.OptionsError) as caught:
                    fake.run()
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(fake.presses(), [("x",), ("b",)])
                self.assertEqual(fake.touches(), [
                    gen5ram.option_touch(2), gen5ram.option_confirm_touch(),
                ])

    def test_final_readback_failure_never_retries_confirm(self):
        for bad in (config(text=1), config(sound=1)):
            with self.subTest(bad=bad):
                fake = FlowFake(config(text=0), final_config=bad)
                with self.assertRaises(w5options.OptionsError) as caught:
                    fake.run()
                self.assertEqual(caught.exception.code, "READBACK_MISMATCH")
                self.assertEqual(fake.touches(), [
                    gen5ram.option_touch(2), gen5ram.option_confirm_touch(),
                ])
                self.assertEqual(fake.presses(), [("x",), ("b",)])

    def test_bad_initial_config_and_unexpected_screen_send_no_input(self):
        fake = FlowFake(config(text=3))
        with self.assertRaises(w5options.OptionsError) as caught:
            fake.run()
        self.assertEqual(caught.exception.code, "CONFIG_UNDECODED")
        fake.press.assert_not_called()
        fake.touch.assert_not_called()

        fake = FlowFake(config(text=0), initial_screen={"kind": "dialogue"})
        with self.assertRaises(w5options.OptionsError) as caught:
            fake.run()
        self.assertEqual(caught.exception.code, "UNEXPECTED_SCREEN")
        fake.read_config.assert_not_called()
        fake.press.assert_not_called()
        fake.touch.assert_not_called()

    def test_choose_failure_and_unexpected_open_screen_abort(self):
        fake = FlowFake(config(text=0), choose_ok=False)
        with self.assertRaises(w5options.OptionsError) as caught:
            fake.run()
        self.assertEqual(caught.exception.code, "MENU_CHOICE_FAILED")
        fake.touch.assert_not_called()

        fake = FlowFake(config(text=0), open_screen={"kind": "dialogue"})
        with self.assertRaises(w5options.OptionsError) as caught:
            fake.run()
        self.assertEqual(caught.exception.code, "UNEXPECTED_SCREEN")
        fake.touch.assert_not_called()

    def test_not_ready_and_scrolled_open_never_touch(self):
        with mock.patch.object(w5options, "OPEN_POLLS", 3):
            fake = FlowFake(config(text=0), open_ready=False)
            with self.assertRaises(w5options.OptionsError) as caught:
                fake.run()
            self.assertEqual(caught.exception.code, "OPTIONS_NOT_OPEN")
            fake.touch.assert_not_called()

        fake = FlowFake(config(text=0), open_scroll=0x16)
        with self.assertRaises(w5options.OptionsError) as caught:
            fake.run()
        self.assertEqual(caught.exception.code, "OPTIONS_SCROLL_CHANGED")
        fake.touch.assert_not_called()

    def test_unaccepted_choice_has_no_blind_retry(self):
        with mock.patch.object(w5options, "CHOICE_POLLS", 3):
            fake = FlowFake(config(text=0), accept_choices=False)
            with self.assertRaises(w5options.OptionsError) as caught:
                fake.run()
            self.assertEqual(caught.exception.code, "CHOICE_NOT_ACCEPTED")
            self.assertEqual(fake.touches(), [gen5ram.option_touch(2)])

    def test_work_change_and_packed_mismatch_abort_after_one_touch(self):
        for flag, code in (("work", "OPTIONS_WORK_CHANGED"),
                           ("mapping", "CONFIG_SCREEN_MISMATCH"),
                           ("exit", "OPTIONS_UNDECODED")):
            with self.subTest(flag=flag):
                fake = FlowFake(config(text=0), after_choice=flag)
                with self.assertRaises(w5options.OptionsError) as caught:
                    fake.run()
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(fake.touches(), [gen5ram.option_touch(2)])

    def test_external_change_before_touch_aborts(self):
        fake = FlowFake(config(text=0), change_before_touch=True)
        with self.assertRaises(w5options.OptionsError) as caught:
            fake.run()
        self.assertEqual(caught.exception.code, "CONFIG_CHANGED")
        fake.touch.assert_not_called()

    def test_confirm_requires_transition_evidence_and_field_menu(self):
        cases = (
            ("exit", {}, "CONFIRM_UNDECODED"),
            ("wrong_state", {}, "CONFIRM_AMBIGUOUS"),
            ("none", {"CONFIRM_POLLS": 2}, "CONFIRM_TIMEOUT"),
            ("fade", {"final_screen": OVERWORLD}, "UNEXPECTED_SCREEN"),
        )
        for mode, flags, code in cases:
            with self.subTest(mode=mode, code=code):
                polls = flags.pop("CONFIRM_POLLS", None)
                fake = FlowFake(config(text=0), confirm_mode=mode, **flags)
                patcher = (mock.patch.object(w5options, "CONFIRM_POLLS", polls)
                           if polls else mock.patch.object(w5options, "CONFIRM_POLLS", 240))
                with patcher:
                    with self.assertRaises(w5options.OptionsError) as caught:
                        fake.run()
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(fake.touches(), [
                    gen5ram.option_touch(2), gen5ram.option_confirm_touch(),
                ])
                self.assertEqual(fake.presses(), [("x",)])

    def test_static_touch_evidence_and_verify_readback(self):
        self.assertEqual(gen5ram.FIELD_MENU_BUTTONS[6], "Options")
        self.assertEqual(
            [gen5ram.option_touch(i) for i in (2, 4, 6)],
            [(232, 36), (220, 60), (220, 84)],
        )
        self.assertEqual(gen5ram.option_confirm_touch(), (148, 180))
        desired = config()
        self.assertEqual(w5options.verify_readback(mock.Mock(return_value=desired)), desired)
        with self.assertRaises(w5options.OptionsError) as caught:
            w5options.verify_readback(mock.Mock(return_value=config(scene=0)))
        self.assertEqual(caught.exception.code, "READBACK_MISMATCH")


if __name__ == "__main__":
    unittest.main()
