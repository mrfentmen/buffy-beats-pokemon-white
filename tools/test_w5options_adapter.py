"""Focused offline tests for the injected read-only options preflight."""
import copy
import hashlib
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede project imports)
import g5rom
import gen5ram
import w5options
import w5options_adapter as adapter
import test_w5options as fixture

ALETHEIA_TOOLS = "/tmp/aletheia/tools"
if os.path.isdir(ALETHEIA_TOOLS):
    sys.path.insert(0, ALETHEIA_TOOLS)
try:
    import blz
except ImportError:
    blz = None

FIXTURE = os.path.join(ROOT, "evidence", "white-route2-level11-ram.bin")
FIXTURE_SHA256 = "7d4738c3b56cb2bd8f1b414d5a70960c9157901366f423b8169750756fa13b62"
CHOICES_ROM = 0x021BB724


def codes(result):
    return [item["code"] for item in result["blockers"]]


def blocker(result, code):
    return next(item for item in result["blockers"] if item["code"] == code)


class PreflightTests(unittest.TestCase):
    def test_ready_desired_config_has_full_identity_and_no_input(self):
        ram = fixture.make_ram(fixture.config())
        with mock.patch.object(w5options, "set_options") as set_options:
            result = adapter.preflight(ram=ram)

        self.assertTrue(result["ok"])
        self.assertEqual(result["blockers"], [])
        self.assertEqual(result["pending_fields"], [])
        self.assertFalse(result["input_enabled"])
        self.assertFalse(result["set_options_called"])
        self.assertTrue(result["authorization_required"])
        set_options.assert_not_called()
        identity = result["evidence"]["identity"]
        self.assertEqual(identity["game_system"], fixture.GS)
        self.assertEqual(identity["proc_sys"], fixture.PROC_SYS)
        self.assertEqual(identity["proc"], fixture.PROC)
        self.assertEqual(identity["work"], fixture.WORK)
        self.assertEqual(identity["config_address"], fixture.CONFIG)
        self.assertEqual(identity["overlay"], 68)
        self.assertEqual(identity["proc_data"], w5options.OPTIONS_PROC_DATA)
        self.assertEqual(identity["seq"], 2)
        self.assertTrue(result["evidence"]["options"]["ready"])
        self.assertEqual(result["evidence"]["options"]["callback"], w5options.STATE_MAIN)
        self.assertEqual(
            [(item["label"], item["current"], item["desired"], item["matches"])
             for item in result["evidence"]["targets"]],
            [("FAST", 2, 2, True), ("OFF", 1, 1, True), ("SET", 1, 1, True)],
        )

    def test_ready_pending_config_is_evidence_not_a_blocker(self):
        result = adapter.preflight(
            ram=fixture.make_ram(fixture.config(text=0, scene=0, style=0))
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["blockers"], [])
        self.assertEqual(
            result["pending_fields"], ["text_speed", "battle_scene", "battle_style"]
        )
        self.assertEqual(
            [(item["label"], item["current"], item["desired"], item["choice"])
             for item in result["evidence"]["pending_changes"]],
            [("FAST", 0, 2, 2), ("OFF", 0, 1, 4), ("SET", 0, 1, 6)],
        )
        self.assertEqual(
            [item["matches"] for item in result["evidence"]["targets"]],
            [False, False, False],
        )
        self.assertFalse(result["input_enabled"])
        self.assertFalse(result["set_options_called"])

    def test_correct_targets_are_absent_from_pending_evidence(self):
        result = adapter.preflight(
            ram=fixture.make_ram(fixture.config(text=2, scene=0, style=1))
        )

        self.assertTrue(result["ok"])
        self.assertEqual(result["pending_fields"], ["battle_scene"])
        self.assertEqual(
            [item["matches"] for item in result["evidence"]["targets"]],
            [True, False, True],
        )

    def test_wrong_missing_and_stale_pointers_are_typed(self):
        cases = (
            ("game system missing", gen5ram.GAME_SYSTEM_GLOBAL, 0,
             "GAME_SYSTEM_POINTER_MISSING"),
            ("proc sys missing", fixture.GS + 0x08, 0, "PROC_SYS_POINTER_MISSING"),
            ("proc missing", fixture.PROC_SYS + 0x08, 0, "ACTIVE_PROC_POINTER_MISSING"),
            ("work missing", fixture.PROC + 0x14, 0, "OPTIONS_WORK_POINTER_MISSING"),
            ("work stale", fixture.PROC + 0x14, 0x01000000, "OPTIONS_WORK_POINTER_STALE"),
            ("overlay wrong", fixture.PROC + 0x04, 67, "OPTIONS_OVERLAY_MISMATCH"),
            ("proc data wrong", fixture.PROC + 0x00, 0, "OPTIONS_PROC_DATA_MISMATCH"),
        )
        for name, address, value, code in cases:
            with self.subTest(name=name):
                ram = fixture.make_ram(fixture.config())
                ram.write(address, "I", value)
                result = adapter.preflight(ram=ram)
                self.assertFalse(result["ok"])
                self.assertIn(code, codes(result))
                self.assertFalse(result["input_enabled"])
                self.assertFalse(result["set_options_called"])
                if code == "OPTIONS_OVERLAY_MISMATCH":
                    evidence = blocker(result, code)["evidence"]
                    self.assertEqual(evidence, {"expected": 68, "actual": 67})

    def test_expected_identity_mismatch_is_stale_even_when_ready(self):
        result = adapter.preflight(
            ram=fixture.make_ram(fixture.config()),
            expected={
                "proc": fixture.PROC,
                "work": fixture.WORK + 4,
                "overlay": 68,
                "config_address": fixture.CONFIG,
            },
        )

        self.assertFalse(result["ok"])
        self.assertIn("OPTIONS_IDENTITY_STALE", codes(result))
        mismatch = blocker(result, "OPTIONS_IDENTITY_STALE")["evidence"]["mismatches"]
        self.assertEqual(mismatch["work"], {
            "expected": fixture.WORK + 4, "actual": fixture.WORK,
        })
        self.assertTrue(result["evidence"]["options"]["ready"])

    def test_not_ready_states_have_typed_blockers(self):
        cases = (
            ("fade in", fixture.WORK + 0xD4, "I", w5options.STATE_FADE_IN | 1,
             "OPTIONS_FADE_IN_UNSUPPORTED"),
            ("apply", fixture.WORK + 0xD4, "I", w5options.STATE_APPLY | 1,
             "OPTIONS_APPLY_UNSUPPORTED"),
            ("runner state", fixture.WORK + 0xDC, "I", 1,
             "OPTIONS_RUNNER_STATE_UNSUPPORTED"),
            ("finished", fixture.WORK + 0xD8, "I", 1,
             "OPTIONS_RUNNER_FINISHED_UNSUPPORTED"),
            ("print", fixture.PRINT + 0x10, "I", 1, "OPTIONS_PRINT_BUSY"),
            ("button", fixture.WORK + 0x110, "i", 0, "OPTIONS_BUTTON_PENDING"),
            ("input", fixture.WORK + 0xE4, "i", 3, "OPTIONS_INPUT_PENDING"),
            ("result", fixture.ARGS + 0, "I", 1, "OPTIONS_RESULT_UNSUPPORTED"),
            ("scroll", fixture.WORK + 0x17C, "i", 0x16, "OPTIONS_SCROLL_UNSUPPORTED"),
            ("push", fixture.PROC_SYS + 0x0C, "I", 1,
             "OPTIONS_PROC_TRANSITION_UNSUPPORTED"),
            ("seq", fixture.PROC + 0x08, "I", 1, "OPTIONS_PROC_STATE_UNSUPPORTED"),
        )
        for name, address, fmt, value, code in cases:
            with self.subTest(name=name):
                ram = fixture.make_ram(fixture.config())
                ram.write(address, fmt, value)
                result = adapter.preflight(ram=ram)
                self.assertFalse(result["ok"])
                self.assertIn(code, codes(result))

    def test_ready_flag_cannot_override_callback_or_print_state(self):
        ram = fixture.make_ram(fixture.config())
        decoded = w5options.options_screen(ram)

        def inconsistent(_ram):
            screen = copy.deepcopy(decoded)
            screen.update(
                ready=True, reason=None,
                callback=w5options.STATE_FADE_OUT, print_job=1,
            )
            return screen

        result = adapter.preflight(ram=ram, decode_options=inconsistent)

        self.assertFalse(result["ok"])
        self.assertIn("OPTIONS_FADE_OUT_UNSUPPORTED", codes(result))
        self.assertIn("OPTIONS_PRINT_BUSY", codes(result))

    def test_config_snapshot_mismatches_are_blocked(self):
        original = fixture.config(text=0, scene=0, style=0)
        changed = fixture.config(text=1, scene=0, style=0)

        packed_ram = fixture.make_ram(original)
        packed_ram.write(fixture.CONFIG, "HH", fixture.packed_bits(changed), 0)
        unpacked_ram = fixture.make_ram(original)
        unpacked_ram.write(fixture.WORK + 0x18C, "B", 2)
        cases = (
            ("packed changed", packed_ram, None, 1, 0, 1),
            ("unpacked changed", unpacked_ram, None, 0, 2, 0),
            ("independent stale", fixture.make_ram(original), lambda _ram: changed, 1, 0, 0),
        )
        for name, ram, reader, independent, unpacked, packed in cases:
            with self.subTest(name=name):
                kwargs = {} if reader is None else {"read_config": reader}
                result = adapter.preflight(ram=ram, **kwargs)
                self.assertFalse(result["ok"])
                self.assertIn("CONFIG_SCREEN_MISMATCH", codes(result))
                evidence = blocker(result, "CONFIG_SCREEN_MISMATCH")["evidence"]
                self.assertEqual(evidence["independent"]["text_speed"], independent)
                self.assertEqual(evidence["unpacked"]["text_speed"], unpacked)
                self.assertEqual(evidence["packed"]["text_speed"], packed)

    def test_missing_unsupported_and_failed_config_readback_is_typed(self):
        missing = adapter.preflight(
            ram=fixture.make_ram(fixture.config()), read_config=lambda _ram: None,
        )
        self.assertFalse(missing["ok"])
        self.assertIn("CONFIG_UNDECODED", codes(missing))
        self.assertTrue(all(
            item["current"] is None and not item["supported"]
            for item in missing["evidence"]["targets"]
        ))

        invalid = adapter.preflight(ram=fixture.make_ram(fixture.config(text=3)))
        self.assertFalse(invalid["ok"])
        self.assertIn("CONFIG_VALUE_UNSUPPORTED", codes(invalid))
        fast = invalid["evidence"]["targets"][0]
        self.assertEqual(fast["current"], 3)
        self.assertFalse(fast["supported"])
        self.assertFalse(fast["matches"])

        absent_field = dict(fixture.config())
        del absent_field["battle_scene"]
        absent = adapter.preflight(
            ram=fixture.make_ram(fixture.config()), read_config=lambda _ram: absent_field,
        )
        self.assertIn("CONFIG_FIELD_UNDECODED", codes(absent))

        reader = mock.Mock(side_effect=RuntimeError("synthetic read failure"))
        ram = fixture.make_ram(fixture.config())
        failed = adapter.preflight(ram=ram, read_config=reader)
        self.assertIn("CONFIG_READ_ERROR", codes(failed))
        reader.assert_called_once_with(ram)

    def test_decoder_errors_unsupported_screens_and_missing_ram_fail_closed(self):
        ram = fixture.make_ram(fixture.config())
        decoder = mock.Mock(side_effect=RuntimeError("synthetic decoder failure"))
        failed = adapter.preflight(ram=ram, decode_options=decoder)
        self.assertIn("OPTIONS_DECODER_ERROR", codes(failed))
        decoder.assert_called_once_with(ram)

        unsupported = adapter.preflight(ram=ram, decode_options=lambda _ram: {"kind": "dialogue"})
        self.assertIn("OPTIONS_SCREEN_UNSUPPORTED", codes(unsupported))

        not_callable = adapter.preflight(ram=ram, decode_options=object())
        self.assertIn("OPTIONS_DECODER_UNSUPPORTED", codes(not_callable))

        decode = mock.Mock()
        read = mock.Mock()
        missing = adapter.preflight(ram=None, decode_options=decode, read_config=read)
        self.assertIn("RAM_READER_MISSING", codes(missing))
        decode.assert_not_called()
        read.assert_not_called()
        self.assertFalse(missing["input_enabled"])
        self.assertFalse(missing["set_options_called"])


@unittest.skipUnless(os.path.exists(FIXTURE), "offline golden RAM is required")
class OfflineGoldenTests(unittest.TestCase):
    def test_golden_config_targets_do_not_prove_an_options_screen(self):
        with open(FIXTURE, "rb") as handle:
            raw = handle.read()
        self.assertEqual(len(raw), gen5ram.RAM_SIZE)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), FIXTURE_SHA256)

        def read(address, size):
            offset = address - gen5ram.RAM_BASE
            return raw[offset:offset + size]

        result = adapter.preflight(ram=gen5ram.Ram(read=read))

        self.assertFalse(result["ok"])
        self.assertIn("OPTIONS_OVERLAY_MISMATCH", codes(result))
        self.assertIn("OPTIONS_PROC_DATA_MISMATCH", codes(result))
        self.assertIn("OPTIONS_SCREEN_UNDECODED", codes(result))
        self.assertEqual(result["evidence"]["identity"]["overlay"], 21)
        self.assertEqual(result["evidence"]["config"], {
            "text_speed": 1, "sound_mode": 0, "battle_style": 0,
            "battle_scene": 0, "text_language": 0, "button_mode": 1,
            "battle_flag": 0, "window_frame": 0, "reserved": 0,
        })
        self.assertEqual(
            [(item["label"], item["current"], item["desired"])
             for item in result["evidence"]["targets"]],
            [("FAST", 1, 2), ("OFF", 0, 1), ("SET", 0, 1)],
        )
        self.assertEqual(
            result["pending_fields"], ["text_speed", "battle_scene", "battle_style"]
        )
        self.assertFalse(result["input_enabled"])
        self.assertFalse(result["set_options_called"])


@unittest.skipUnless(
    blz is not None and os.path.exists(g5rom.ROM_PATH),
    "local White ROM and the offline Aletheia BLZ reader are required",
)
class OfflineRomTests(unittest.TestCase):
    def test_proc_data_and_fast_off_set_choice_records(self):
        self.assertEqual(adapter.TARGET_SPECS, (
            ("text_speed", 2, 2, "FAST"),
            ("battle_scene", 1, 4, "OFF"),
            ("battle_style", 1, 6, "SET"),
        ))
        rom = g5rom._Rom()
        self.addCleanup(rom.f.close)
        with open(g5rom.ROM_PATH, "rb") as handle:
            header = handle.read(0x160)
            overlay_offset, overlay_size = struct.unpack_from("<II", header, 0x50)
            self.assertEqual(overlay_size % 32, 0)
            handle.seek(overlay_offset + 68 * 32)
            entry = struct.unpack("<8I", handle.read(32))
        _oid, base, size, _bss, _init0, _init1, file_id, last = entry
        packed = rom.file(file_id)
        flags = last >> 24
        compressed_size = last & 0xFFFFFF
        data = (blz.decompress(packed[:compressed_size], 0, expect_size=size)
                if flags & 1 else packed)
        self.assertEqual(len(data), size)
        self.assertEqual(
            struct.unpack_from("<3I", data, w5options.OPTIONS_PROC_DATA - base),
            (0x021B95C1, 0x021B982D, 0x021B9789),
        )

        for field, wanted, choice, label in adapter.TARGET_SPECS:
            with self.subTest(field=field):
                row, _value, existing_label, rect = gen5ram.OPTION_CHOICES[choice]
                setting, value, _ax, _ay, x, y, width, height = struct.unpack_from(
                    "<IIiihhhh", data, CHOICES_ROM + choice * 24 - base,
                )
                self.assertEqual(setting, row)
                self.assertEqual(value, wanted)
                self.assertEqual(label, existing_label)
                self.assertEqual((x, y, width, height), rect)


if __name__ == "__main__":
    unittest.main()
