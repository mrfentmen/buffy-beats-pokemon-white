import hashlib
import io
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5move  # noqa: E402
import g5rom  # noqa: E402

BASE10 = 0x02160000
BASE21 = 0x021D0000
IMAGE_SIZE = 0x10000
GETTER_ADDRESS = 0x0216E420
LDR_ADDRESS = 0x0216E422
LITERAL_ADDRESS = 0x0216E428
TABLE_BASE = 0x021D5E1C
ENTRY_ADDRESS = 0x021D5E58
PROC_POINTER = 0x021D5C44
WORDS = (3, 0x0219A5A1, 0x0219A56D, 0x0216E48D, 0x0216E491)
NORMALIZED = {
    "init": 0x0219A5A0,
    "move": 0x0219A56C,
    "remove": 0x0216E48C,
    "recover": 0x0216E490,
}


def _images(move_code=15, words=WORDS, instruction=0x4801,
            table_base=TABLE_BASE, proc_pointer=PROC_POINTER):
    image10 = bytearray(IMAGE_SIZE)
    image21 = bytearray(IMAGE_SIZE)
    struct.pack_into("<H", image10, LDR_ADDRESS - BASE10, instruction)
    struct.pack_into("<I", image10, LITERAL_ADDRESS - BASE10, table_base)
    entry_address = table_base + 4 * move_code
    if BASE21 <= entry_address and entry_address + 4 <= BASE21 + IMAGE_SIZE:
        struct.pack_into("<I", image21, entry_address - BASE21, proc_pointer)
    if BASE21 <= proc_pointer and proc_pointer + 20 <= BASE21 + IMAGE_SIZE:
        struct.pack_into("<5I", image21, proc_pointer - BASE21, *words)
    return bytes(image10), bytes(image21)


class SyntheticLinkageTests(unittest.TestCase):
    def run_synthetic(self, images, move_code=15, game_code="IRAO"):
        rom = mock.Mock()
        rom.game_code = game_code
        overlays = {10: (images[0], BASE10), 21: (images[1], BASE21)}
        with mock.patch.object(g5move.g5rom, "_Rom", return_value=rom) as constructor, \
                mock.patch.object(g5move.g5scripts, "_load_overlay",
                                  side_effect=lambda _rom, overlay_id: overlays[overlay_id]):
            report = g5move.inspect_move_code(move_code, "synthetic.nds")
        constructor.assert_called_once_with("synthetic.nds")
        rom.f.close.assert_called_once_with()
        return report

    def assert_position_unknown(self, report):
        self.assertIsNone(report["position_static"])
        self.assertFalse(report["static_move_code_authorized"])
        self.assertIn("POSITION_EVIDENCE", {b["code"] for b in report["blockers"]})

    def test_valid_linkage_and_normalized_handlers(self):
        words = (15,) + WORDS[1:]
        report = self.run_synthetic(_images(words=words))
        self.assertTrue(report["linkage_valid"], report["blockers"])
        self.assertEqual(report["move_code"], 15)
        self.assertEqual(report["getter_address"], GETTER_ADDRESS)
        self.assertEqual(report["instruction_address"], LDR_ADDRESS)
        self.assertEqual(report["instruction"], 0x4801)
        self.assertEqual(report["literal_address"], LITERAL_ADDRESS)
        self.assertEqual(report["table_base"], TABLE_BASE)
        self.assertEqual(report["entry_address"], ENTRY_ADDRESS)
        self.assertEqual(report["proc_pointer"], PROC_POINTER)
        self.assertEqual(report["raw_words"], list(words))
        self.assertEqual(len(report["raw_words"]), 5)
        self.assertEqual(report["normalized_handler_pointers"], NORMALIZED)
        self.assertTrue(report["word0_matches_move_code"])
        proc_raw = struct.pack("<5I", *words)
        self.assertEqual(report["proc_raw_hex"], proc_raw.hex())
        self.assertEqual(report["proc_sha256"], hashlib.sha256(proc_raw).hexdigest())
        self.assertEqual(report["instruction_raw_hex"], struct.pack("<H", 0x4801).hex())
        self.assertEqual([b["code"] for b in report["blockers"]], ["POSITION_EVIDENCE"])
        self.assert_position_unknown(report)

    def test_word0_mismatch_is_metadata_not_linkage_failure(self):
        report = self.run_synthetic(_images())
        self.assertTrue(report["linkage_valid"], report["blockers"])
        self.assertEqual(report["raw_words"], list(WORDS))
        self.assertEqual(report["raw_words"][0], 3)
        self.assertFalse(report["word0_matches_move_code"])
        self.assertEqual(report["normalized_handler_pointers"], NORMALIZED)
        self.assert_position_unknown(report)

    def test_invalid_ldr_opcode_fails_closed(self):
        report = self.run_synthetic(_images(instruction=0x4800))
        self.assertFalse(report["linkage_valid"])
        self.assertEqual(report["instruction"], 0x4800)
        self.assertIsNone(report["literal_address"])
        self.assertIsNone(report["table_base"])
        self.assertEqual(report["blockers"][0]["code"], "LDR_OPCODE")
        self.assert_position_unknown(report)

    def test_out_of_range_entry_and_proc_fail_closed(self):
        end = BASE21 + IMAGE_SIZE
        cases = (
            ("entry", _images(table_base=end), "ENTRY_RANGE"),
            ("proc", _images(proc_pointer=end + 4), "PROC_RANGE"),
        )
        for name, images, expected in cases:
            with self.subTest(name=name):
                report = self.run_synthetic(images)
                self.assertFalse(report["linkage_valid"])
                self.assertEqual(report["blockers"][0]["code"], expected)
                self.assertEqual(report["raw_words"], [])
                self.assert_position_unknown(report)

    def test_truncated_proc_list_fails_closed(self):
        proc_pointer = BASE21 + IMAGE_SIZE - 8
        report = self.run_synthetic(_images(proc_pointer=proc_pointer))
        self.assertFalse(report["linkage_valid"])
        self.assertEqual(report["proc_pointer"], proc_pointer)
        self.assertEqual(report["blockers"][0]["code"], "PROC_TRUNCATED")
        self.assertEqual(report["raw_words"], [])
        self.assert_position_unknown(report)

    def test_invalid_move_code_is_rejected_before_rom_open(self):
        for value in (-1, 0x10000, 1.5, True, "15", None):
            with self.subTest(value=value):
                with mock.patch.object(g5move.g5rom, "_Rom") as constructor, \
                        mock.patch.object(g5move.g5scripts, "_load_overlay") as loader:
                    report = g5move.inspect_move_code(value, "unused.nds")
                constructor.assert_not_called()
                loader.assert_not_called()
                self.assertFalse(report["linkage_valid"])
                self.assertEqual(report["blockers"][0]["code"], "INVALID_MOVE_CODE")
                self.assert_position_unknown(report)

    def test_unproven_move_code_is_rejected_before_rom_open(self):
        for value in (0, 14, 16, 999):
            with self.subTest(value=value):
                with mock.patch.object(g5move.g5rom, "_Rom") as constructor, \
                        mock.patch.object(g5move.g5scripts, "_load_overlay") as loader:
                    report = g5move.inspect_move_code(value, "unused.nds")
                constructor.assert_not_called()
                loader.assert_not_called()
                self.assertFalse(report["linkage_valid"])
                self.assertEqual(report["blockers"][0]["code"], "UNSUPPORTED_MOVE_CODE")
                self.assert_position_unknown(report)

    def test_overlay_error_uses_requested_id(self):
        header = bytearray(0x200)
        struct.pack_into("<II", header, 0x50, 0x200, 0x20)
        record = struct.pack("<8I", 10, 0, 0, 0, 0, 0, 0, 0)
        rom = mock.Mock()
        rom.f = io.BytesIO(bytes(header) + record)
        with self.assertRaises(g5move.g5scripts.EvidenceError) as raised:
            g5move.g5scripts._load_overlay(rom, 21)
        self.assertIn("overlay 21", str(raised.exception))
        self.assertNotIn("overlay 10", str(raised.exception))

    def test_invalid_rom_and_game_code_fail_closed(self):
        wrong_game = self.run_synthetic(_images(), game_code="IRBO")
        self.assertFalse(wrong_game["linkage_valid"])
        self.assertEqual(wrong_game["blockers"][0]["code"], "ROM_GAME_CODE")
        self.assert_position_unknown(wrong_game)

        with mock.patch.object(g5move.g5rom, "_Rom", side_effect=OSError("missing ROM")):
            missing = g5move.inspect_move_code(15, "missing.nds")
        self.assertFalse(missing["linkage_valid"])
        self.assertEqual(missing["blockers"][0]["code"], "EVIDENCE_ERROR")
        self.assertIn("missing ROM", missing["blockers"][0]["message"])
        self.assert_position_unknown(missing)


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class WhiteRomGoldenTests(unittest.TestCase):
    def test_code_15_exact_linkage_but_position_static_unknown(self):
        report = g5move.inspect_move_code()
        self.assertTrue(report["linkage_valid"], report["blockers"])
        self.assertEqual(report["move_code"], 15)
        self.assertEqual(report["instruction"], 0x4801)
        self.assertEqual(report["literal_address"], 0x0216E428)
        self.assertEqual(report["table_base"], 0x021D5E1C)
        self.assertEqual(report["entry_address"], 0x021D5E58)
        self.assertEqual(report["proc_pointer"], 0x021D5C44)
        self.assertEqual(report["raw_words"], list(WORDS))
        self.assertEqual(len(report["raw_words"]), 5)
        self.assertEqual(report["normalized_handler_pointers"], NORMALIZED)
        self.assertFalse(report["word0_matches_move_code"])
        self.assertIsNone(report["position_static"])
        self.assertFalse(report["static_move_code_authorized"])
        self.assertEqual([b["code"] for b in report["blockers"]], ["POSITION_EVIDENCE"])
        message = report["blockers"][0]["message"]
        self.assertIn("ACMD", message)
        self.assertIn("event-type", message)
        self.assertIn("reposition", message)
        proc_raw = struct.pack("<5I", *WORDS)
        self.assertEqual(report["proc_raw_hex"], proc_raw.hex())
        self.assertEqual(report["proc_sha256"], hashlib.sha256(proc_raw).hexdigest())


if __name__ == "__main__":
    unittest.main()
