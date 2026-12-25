import hashlib
import os
import struct
import sys
import tempfile
import unittest
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5acmd as a  # noqa: E402


def _entry(code, count):
    return struct.pack("<HH", code, count)


def _operand(target, list_offset):
    return struct.pack("<Hi", target, list_offset)


def _instruction(offset, operand_bytes, **changes):
    ins = {
        "offset": offset, "op": 100, "width": 6, "operand": operand_bytes.hex(),
        "handler": a.OP100_HANDLER, "name": a.OP100_NAME,
    }
    ins.update(changes)
    return ins


def _script_report(instructions, blockers=None):
    if blockers is None:
        blockers = [{"code": "conditional_heal", "offset": 0x56,
                     "message": "direct unconditional healing is not proven"}]
    return {
        "status": "unknown", "zone": 398, "npc_index": 1,
        "expected_event_id": 2100, "event_id": 2100,
        "file_id": 855, "entry": 0, "entry_offset": 0x56,
        "blockers": blockers, "instructions": instructions,
    }


class OperandTests(unittest.TestCase):
    def test_signed_offsets_use_pc_immediately_after_instruction(self):
        positive = a.parse_operand(_operand(0x1234, 0x20), 0x100)
        self.assertEqual((positive["raw_target"], positive["list_offset"],
                          positive["pc_after"], positive["list_address"]),
                         (0x1234, 0x20, 0x108, 0x128))
        self.assertEqual(positive["operand_raw"], "341220000000")
        self.assertEqual(positive["operand_sha256"],
                         hashlib.sha256(bytes.fromhex("341220000000")).hexdigest())

        negative = a.parse_operand(_operand(0x8011, -0x10), 0x100)
        self.assertEqual((negative["raw_target"], negative["list_offset"],
                          negative["pc_after"], negative["list_address"]),
                         (0x8011, -0x10, 0x108, 0xF8))
        self.assertEqual(negative["operand_raw"], "1180f0ffffff")

    def test_invalid_operand_lengths_and_instruction_offsets_fail_closed(self):
        for operand in (None, b"", b"\0" * 5, b"\0" * 7):
            with self.subTest(length=None if operand is None else len(operand)):
                with self.assertRaises(a.AcmdError):
                    a.parse_operand(operand, 0)
        for offset in (-1, True, 1.5, None):
            with self.subTest(offset=offset):
                with self.assertRaises(a.AcmdError):
                    a.parse_operand(_operand(1, 0), offset)


class ListTests(unittest.TestCase):
    def test_entries_terminator_raw_bytes_and_hash(self):
        raw = (b"\x00" + _entry(0x66, 1) + _entry(0xFE, 0x1234) + b"\xAA")
        result = a.decode_list(raw, 1, dispatch_map={0x66: "walk"})
        self.assertTrue(result["terminated"])
        self.assertEqual(result["blockers"], [])
        self.assertEqual(result["movement_class"], "walk")
        self.assertEqual(result["raw_hex"], "66000100fe003412")
        self.assertEqual(result["raw_sha256"],
                         hashlib.sha256(bytes.fromhex(result["raw_hex"])).hexdigest())
        self.assertEqual([(e["code"], e["count"], e["raw_offset"]) for e in result["entries"]],
                         [(0x66, 1, 1), (0xFE, 0x1234, 5)])
        self.assertTrue(result["entries"][1]["terminator"])
        self.assertTrue(result["entries"][1]["count_ignored"])

    def test_unknown_dispatch_blocks_semantics_but_preserves_raw_inventory(self):
        raw = _entry(0x66, 1) + _entry(0xFE, 0)
        result = a.decode_list(raw, 0)
        self.assertTrue(result["terminated"])
        self.assertEqual(result["movement_class"], "unknown")
        self.assertEqual(result["entries"][0]["movement_class"], "unknown")
        self.assertEqual(result["raw_hex"], raw.hex())
        self.assertEqual([(b["code"], b["reason"]) for b in result["blockers"]],
                         [("ACMD_EVIDENCE", "unknown-dispatch")])

    def test_invalid_terminator_is_rejected(self):
        raw = _entry(0xFF, 0) + _entry(0xFE, 0)
        result = a.decode_list(raw, 0, dispatch_map={})
        self.assertFalse(result["terminated"])
        self.assertTrue(result["entries"][0]["invalid_terminator"])
        self.assertEqual(result["raw_hex"], "ff000000")
        self.assertEqual([b["reason"] for b in result["blockers"]],
                         ["invalid-terminator"])

    def test_missing_terminator_and_truncated_entry_are_distinct(self):
        missing = a.decode_list(_entry(1, 1), 0, dispatch_map={1: "walk"})
        self.assertEqual([b["reason"] for b in missing["blockers"]],
                         ["missing-terminator"])
        self.assertFalse(missing["terminated"])

        truncated = a.decode_list(_entry(1, 1) + b"\x02\x00", 0,
                                  dispatch_map={1: "walk"})
        self.assertEqual([b["reason"] for b in truncated["blockers"]],
                         ["truncated-list"])
        self.assertEqual(truncated["raw_hex"], "01000100" + "0200")
        self.assertFalse(truncated["terminated"])

    def test_out_of_range_and_excessive_lists_are_rejected(self):
        raw = _entry(0xFE, 0)
        for address in (-1, len(raw), len(raw) + 1):
            with self.subTest(address=address):
                result = a.decode_list(raw, address)
                self.assertEqual([b["reason"] for b in result["blockers"]],
                                 ["out-of-range-list"])
                self.assertEqual(result["raw_hex"], "")

        excessive = a.decode_list(_entry(1, 1) * 2 + _entry(0xFE, 0), 0,
                                  max_entries=2, dispatch_map={1: "walk"})
        self.assertEqual([b["reason"] for b in excessive["blockers"]],
                         ["excessive-entries"])
        self.assertEqual(len(excessive["entries"]), 2)
        self.assertEqual(len(excessive["raw_hex"]) // 2, 8)
        self.assertFalse(excessive["terminated"])


class TargetAndInventoryTests(unittest.TestCase):
    def test_direct_indirect_and_special_targets_are_not_conflated(self):
        direct = a._target_evidence(7)
        self.assertEqual(direct[:3], (None, "unknown", "direct-object-lookup"))
        self.assertEqual((direct[3]["code"], direct[3]["reason"]),
                         ("TARGET_EVIDENCE", "direct-target-unresolved"))
        for raw in (0x4000, 0x8011, 0xBFFF):
            with self.subTest(work_target=raw):
                target_id, kind, lookup, blocker = a._target_evidence(raw)
                self.assertIsNone(target_id)
                self.assertEqual(kind, "unknown")
                self.assertEqual(lookup, "work-value-lookup")
                self.assertEqual((blocker["code"], blocker["reason"]),
                                 ("TARGET_EVIDENCE", "indirect-work-target"))

        f1 = a._target_evidence(0xF1)
        f2 = a._target_evidence(0xF2)
        self.assertEqual(f1[2], "special-talk-target-unresolved")
        self.assertEqual(f2[2], "special-move-code-0x30-lookup")
        self.assertEqual(f1[3]["reason"], "special-talk-target")
        self.assertEqual(f2[3]["reason"], "special-move-code-target")
        self.assertIsNone(f1[0])
        self.assertIsNone(f2[0])
        self.assertEqual(f1[1], f2[1])
        self.assertEqual(f1[1], "unknown")

    def test_mixed_target_and_dispatch_evidence_stays_unknown(self):
        raw = bytearray(0x30)
        first_operand = _operand(0xFF, 0)
        second_operand = _operand(0x8011, 0)
        raw[0x10:0x18] = struct.pack("<H", 100) + first_operand
        raw[0x18:0x20] = _entry(0x66, 1) + _entry(0xFE, 0)
        raw[0x20:0x28] = struct.pack("<H", 100) + second_operand
        raw[0x28:0x30] = _entry(0, 1) + _entry(0xFE, 0)
        report = _script_report([
            _instruction(0x10, first_operand),
            _instruction(0x20, second_operand),
        ])
        result = a._inventory(report, raw)
        self.assertEqual(result["target_ids"], [0xFF, 0x8011])
        self.assertEqual(result["lists"][0]["raw_target"], 0xFF)
        self.assertIsNone(result["lists"][0]["target_id"])
        self.assertNotEqual(result["lists"][0]["raw_target"], result["npc_index"])
        self.assertIsNone(result["lists"][1]["target_id"])
        self.assertTrue(all(item["target_exists"] is None for item in result["lists"]))
        self.assertTrue(all(item["target_kind"] == "unknown" for item in result["lists"]))
        self.assertTrue(all(item["movement_class"] == "unknown" for item in result["lists"]))
        self.assertEqual(result["target_kind"], "unknown")
        self.assertEqual(result["movement_class"], "unknown")
        self.assertIsNone(result["position_static"])
        self.assertFalse(result["static_move_code_authorized"])
        self.assertEqual(Counter(b["code"] for b in result["blockers"]),
                         {"TARGET_EVIDENCE": 2, "ACMD_EVIDENCE": 2})
        self.assertEqual(result["counts"],
                         {"op100": 2, "lists": 2, "entries": 4,
                          "terminators": 2, "blockers": 4})

    def test_invalid_handler_operand_and_script_evidence_stop_semantic_use(self):
        operand = _operand(0xFF, 0)
        bad_handler = a._inventory(_script_report([
            _instruction(0, operand, handler=0),
        ]), _entry(0xFE, 0))
        self.assertEqual([b["reason"] for b in bad_handler["blockers"]],
                         ["invalid-op100-dispatch"])
        self.assertEqual(bad_handler["lists"], [])

        bad_operand = a._inventory(_script_report([
            _instruction(0, operand, operand="ff00"),
        ]), _entry(0xFE, 0))
        self.assertEqual([b["reason"] for b in bad_operand["blockers"]],
                         ["invalid-operand"])
        self.assertEqual(bad_operand["lists"], [])

        bad_script = a._inventory(_script_report([], [
            {"code": "unknown_opcode", "offset": 0x56, "message": "unknown"},
        ]), _entry(0xFE, 0))
        self.assertEqual([b["reason"] for b in bad_script["blockers"]],
                         ["script-evidence"])
        self.assertEqual(bad_script["lists"], [])
        for result in (bad_handler, bad_operand, bad_script):
            self.assertEqual(result["status"], "unknown")
            self.assertEqual(result["target_kind"], "unknown")
            self.assertEqual(result["movement_class"], "unknown")
            self.assertIsNone(result["position_static"])
            self.assertFalse(result["static_move_code_authorized"])

    def test_missing_rom_returns_unknown_without_lists(self):
        with tempfile.TemporaryDirectory() as directory:
            result = a.inspect_acmd_lists(os.path.join(directory, "missing.nds"))
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["lists"], [])
        self.assertEqual(result["counts"]["blockers"], 1)
        self.assertEqual(result["blockers"][0]["reason"], "script-evidence")
        self.assertFalse(result["static_move_code_authorized"])


ROM_LISTS = [
    (0x122, "ff0082010000", 0xFF, 386, 0x12A, 0x2AC,
     "66000100fe000000", "413362a3f9eac7e3e0e198de25b739063cc6af6885cd2731ddc3e8c26a4b30d7",
     [(0x66, 1, 0x2AC, False), (0xFE, 0, 0x2B0, True)]),
    (0x130, "ff007c010000", 0xFF, 380, 0x138, 0x2B4,
     "00000100fe000000", "fea2c5edee0b2f23dc8f403f7efa8f11c0811b8ebb837b4ac1f2c592cde9e096",
     [(0, 1, 0x2B4, False), (0xFE, 0, 0x2B8, True)]),
    (0x158, "ff005c010000", 0xFF, 348, 0x160, 0x2BC,
     "68000100fe000000", "46ceb55c18a75871d1638f5c538e0adb20b1efa7f41802ebc1026e538dff8b85",
     [(0x68, 1, 0x2BC, False), (0xFE, 0, 0x2C0, True)]),
    (0x286, "118012000000", 0x8011, 18, 0x28E, 0x2A0,
     "640001003e000100fe000000", "26bcc245b2b9ee335cee97e0fffc0a86950df6920973c538d90c26d7e2f5f3c4",
     [(0x64, 1, 0x2A0, False), (0x3E, 1, 0x2A4, False), (0xFE, 0, 0x2A8, True)]),
    (0x2CE, "118016000000", 0x8011, 22, 0x2D6, 0x2EC,
     "4b000100fe000000", "9f7cf1e6fbbc8dd9420c7baef46d90d7990621f1c0cd05a55b02304340aee470",
     [(0x4B, 1, 0x2EC, False), (0xFE, 0, 0x2F0, True)]),
    (0x337, "118021000000", 0x8011, 33, 0x33F, 0x360,
     "00000100fe000000", "fea2c5edee0b2f23dc8f403f7efa8f11c0811b8ebb837b4ac1f2c592cde9e096",
     [(0, 1, 0x360, False), (0xFE, 0, 0x364, True)]),
    (0x34B, "118015000000", 0x8011, 21, 0x353, 0x368,
     "01000100fe000000", "5f3e28fdbb939f40a6dbd6cb4f1c9f2e096b093565defd27ae7a32daaa692425",
     [(1, 1, 0x368, False), (0xFE, 0, 0x36C, True)]),
]


@unittest.skipUnless(os.path.exists(a.g5rom.ROM_PATH), "local White ROM is required")
class RomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = a.inspect_acmd_lists()

    def test_script_resolution_and_instruction_golden(self):
        r = self.report
        self.assertEqual((r["zone"], r["npc_index"], r["event_id"]), (398, 1, 2100))
        self.assertEqual((r["script_file_id"], r["script_entry"],
                          r["script_entry_offset"], r["script_size"]),
                         (855, 0, 0x56, 0x980))
        self.assertEqual(r["script_sha256"],
                         "759cc0fcab91929cf1cd384c981ca00cfc82a14e65258a334d4fa24e5e8a51b6")
        self.assertEqual(r["address_space"], "script-file-relative")
        self.assertEqual(r["instruction_offsets"], [row[0] for row in ROM_LISTS])
        self.assertEqual(r["target_ids"], [0xFF, 0x8011])
        self.assertEqual(r["script_status"], "unknown")
        self.assertEqual([(b["code"], b["offset"]) for b in r["script_blockers"]],
                         [("conditional_heal", 0x56)])

    def test_operand_list_entry_and_hash_golden(self):
        self.assertEqual(len(self.report["lists"]), len(ROM_LISTS))
        for actual, expected in zip(self.report["lists"], ROM_LISTS):
            (offset, operand, target, list_offset, pc_after, address,
             raw_hex, raw_sha, entries) = expected
            with self.subTest(instruction_offset=offset):
                self.assertEqual((actual["instruction_offset"], actual["operand_raw"],
                                  actual["raw_target"], actual["list_offset"],
                                  actual["pc_after"], actual["list_address"]),
                                 (offset, operand, target, list_offset, pc_after, address))
                self.assertEqual(actual["operand_sha256"],
                                 hashlib.sha256(bytes.fromhex(operand)).hexdigest())
                self.assertEqual((actual["raw_hex"], actual["raw_sha256"]),
                                 (raw_hex, raw_sha))
                self.assertTrue(actual["terminated"])
                self.assertEqual([(e["code"], e["count"], e["raw_offset"], e["terminator"])
                                  for e in actual["entries"]], entries)
                for entry in actual["entries"]:
                    self.assertEqual(entry["raw_hex"],
                                     struct.pack("<HH", entry["code"], entry["count"]).hex())

    def test_counts_and_fail_closed_semantics_golden(self):
        r = self.report
        self.assertEqual(r["counts"], {"op100": 7, "lists": 7, "entries": 15,
                                       "terminators": 7, "blockers": 15})
        self.assertEqual(sum(len(item["raw_hex"]) // 2 for item in r["lists"]), 60)
        self.assertEqual(sum(not entry["terminator"] for item in r["lists"]
                             for entry in item["entries"]), 8)
        self.assertTrue(all(item["terminated"] for item in r["lists"]))
        self.assertTrue(all(item["target_exists"] is None for item in r["lists"]))
        self.assertTrue(all(item["target_kind"] == "unknown" for item in r["lists"]))
        self.assertTrue(all(item["movement_class"] == "unknown" for item in r["lists"]))
        self.assertEqual(Counter(b["code"] for b in r["blockers"]),
                         {"TARGET_EVIDENCE": 7, "ACMD_EVIDENCE": 8})
        self.assertEqual(Counter(b["reason"] for b in r["blockers"]),
                         {"direct-target-unresolved": 3, "indirect-work-target": 4,
                          "unknown-dispatch": 8})
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["target_kind"], "unknown")
        self.assertEqual(r["movement_class"], "unknown")
        self.assertIsNone(r["position_static"])
        self.assertFalse(r["static_move_code_authorized"])


if __name__ == "__main__":
    unittest.main()
