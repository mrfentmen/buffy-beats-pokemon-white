import hashlib
import json
import os
import re
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5scripts as s  # noqa: E402

ALETHEIA = "/tmp/aletheia"


def _handlers():
    return [s.OPCODE_EVIDENCE[op][1] | 1 if op in s.OPCODE_EVIDENCE else 0
            for op in range(s.COMMAND_COUNT)]


def _ins(op, operand=b""):
    return struct.pack("<H", op) + operand


def _script(code):
    # One u32 offset, one u16 terminator, then code at offset 6.
    return struct.pack("<IH", 2, s.TERMINATOR) + code, 6


def _rows():
    return [(0xFFFF, 0xFFFF, 0, 3, 0) for _ in range(s.RANGE_COUNT)]


def _c_body(source, name):
    with open(os.path.join(ALETHEIA, source)) as handle:
        text = handle.read()
    match = re.search(r"^[\w *]*\b" + re.escape(name) + r"\s*\([^;]*?\)\s*\{",
                      text, re.M | re.S)
    if match is None:
        raise AssertionError("missing C body for " + name)
    pos = match.end() - 1
    depth = 0
    while pos < len(text):
        if text[pos] == "{":
            depth += 1
        elif text[pos] == "}":
            depth -= 1
            if depth == 0:
                return text[match.start():pos + 1]
        pos += 1
    raise AssertionError("unterminated C body for " + name)


def _assert_line_range(test, source, name, lines):
    with open(os.path.join(ALETHEIA, source)) as handle:
        source_lines = handle.read().splitlines()
    start, end = lines
    test.assertIn(name, source_lines[start - 1])
    test.assertEqual(source_lines[end - 1].strip(), "}")


def _compact(text):
    return "".join(text.split())


_CURSOR_TOKENS = tuple(_compact(token) for token in (
    "VM_ReadU16(vm)", "VM_GetU32(vm)",
    "SCRIPT_WORK_ReadWorkPointer(vm,", "SCRIPT_WORK_ReadWorkValue(vm,",
    "ScriptVm_ReadU8(vm)", "ReadByte(vm)", "ReadScriptByte(vm)",
    "*vm->pc", "=*pc;", "vm->pc++", "vm->pc=pc+1", "vm->pc=vm->pc+1",
))


def _assert_no_cursor_reads(test, text):
    compact = _compact(text)
    for token in _CURSOR_TOKENS:
        test.assertNotIn(token, compact)


class EntryTests(unittest.TestCase):
    def test_entry_offsets_and_selected_entry_validation(self):
        raw = struct.pack("<IIH", 6, 2, s.TERMINATOR) + _ins(2)
        first = s.script_entry(raw, 0)
        second = s.script_entry(raw, 1)
        self.assertEqual(s.entry_offset(1, 2), 10)
        self.assertEqual((first["offset"], second["offset"]), (10, 10))
        self.assertEqual(second["entry_count"], 2)
        self.assertEqual(second["code_start"], 10)
        with self.assertRaises(s.EvidenceError):
            s.script_entry(raw, 2)
        with self.assertRaises(s.EvidenceError):
            s.entry_offset(-1, 0)

    def test_missing_ambiguous_and_bad_entries_fail_closed(self):
        bad_entries = (
            b"",
            struct.pack("<I", 0),
            struct.pack("<IH", 0, s.TERMINATOR) + _ins(2),  # points into table
            struct.pack("<IH", 2, s.TERMINATOR) + _ins(2) + struct.pack("<H", s.TERMINATOR),
        )
        for raw in bad_entries:
            with self.subTest(raw=raw.hex()), self.assertRaises(s.EvidenceError):
                s.script_entry(raw, 0)

    def test_thumb_literal_is_derived_and_checked(self):
        image = bytearray(0x40)
        struct.pack_into("<H", image, 0x10, 0x4801)
        struct.pack_into("<I", image, 0x18, 0x12345678)
        self.assertEqual(s.thumb_ldr_literal(image, 0x2000, 0x2010, 0x4801), 0x12345678)
        with self.assertRaises(s.EvidenceError):
            s.thumb_ldr_literal(image, 0x2000, 0x2010, 0x4802)
        with self.assertRaises(s.EvidenceError):
            s.thumb_ldr_literal(image, 0x2000, 0x203E, 0x4801)


class RangeTests(unittest.TestCase):
    def setUp(self):
        self.header = bytearray(s.g5events.ZONE_HEADER_SIZE)
        struct.pack_into("<H", self.header, 0x06, 0x123)
        struct.pack_into("<H", self.header, 0x0A, 0x456)

    def test_zone_fallback_uses_header_and_id_minus_one(self):
        resolved = s.resolve_script(1, self.header, _rows())
        self.assertTrue(resolved["fallback"])
        self.assertEqual(resolved["file_id"], 0x123)
        self.assertEqual(resolved["entry"], 0)
        self.assertEqual(resolved["text_msg"], 0x456)
        resolved = s.resolve_script(7, self.header, _rows())
        self.assertEqual((resolved["file_id"], resolved["entry"]), (0x123, 6))
        zero = s.resolve_script(0, self.header, _rows())
        self.assertEqual((zero["file_id"], zero["entry"]), (0x356, 0))

    def test_range_selection_and_ordered_gap(self):
        rows = _rows()
        rows[0] = (100, 199, 855, 3, 346)
        selected = s.resolve_script(100, self.header, rows)
        self.assertEqual(selected["file_id"], 855)
        self.assertEqual(selected["entry"], 0)
        self.assertEqual(selected["range_row"], 0)
        self.assertEqual(s.resolve_script(199, self.header, rows)["entry"], 99)
        with self.assertRaises(s.EvidenceError):
            s.resolve_script(200, self.header, rows)

    def test_unknown_range_rows_fail_closed(self):
        for rows in (None, _rows()[:-1], [None] * s.RANGE_COUNT,
                     [(0xFFFF, 0, 0, 3, 0)] * s.RANGE_COUNT):
            with self.subTest(rows=type(rows).__name__), self.assertRaises(s.EvidenceError):
                s.resolve_script(1, self.header, rows)
        with self.assertRaises(s.EvidenceError):
            s.resolve_script(-1, self.header, _rows())
        with self.assertRaises(s.EvidenceError):
            s.decode_range_table(bytes(s.RANGE_COUNT * s.RANGE_SIZE - 1))


class TraceTests(unittest.TestCase):
    def test_linear_direct_heal_is_the_only_positive_synthetic(self):
        raw, start = _script(_ins(s.HEAL_OP) + _ins(2))
        report = s.trace_script(raw, start, _handlers())
        self.assertEqual(report["status"], "nurse")
        self.assertEqual(report["direct_heal_offsets"], [start])
        self.assertIsNone(report["conditional_offset"])
        self.assertEqual(report["blockers"], [])

    def test_opcode_76_consumes_one_byte_and_continues(self):
        raw, start = _script(_ins(76, b"\xA5") + _ins(2))
        report = s.trace_script(raw, start, _handlers())
        self.assertEqual([(ins["op"], ins["width"], ins["operand"])
                          for ins in report["instructions"]],
                         [(76, 1, "a5"), (2, 0, "")])
        self.assertEqual([blocker["code"] for blocker in report["blockers"]],
                         ["no_direct_heal"])

    def test_recovery_and_shop_are_not_healing(self):
        for op, operand, key in ((303, b"\0\0", "recovery_animation_offsets"),
                                 (329, bytes(4), "shop_offsets")):
            with self.subTest(op=op):
                raw, start = _script(_ins(op, operand) + _ins(2))
                report = s.trace_script(raw, start, _handlers())
                self.assertEqual(report["status"], "unknown")
                self.assertEqual(report[key], [start])
                self.assertEqual(report["direct_heal_offsets"], [])
                self.assertEqual(report["blockers"][0]["code"], "no_direct_heal")

    def test_conditional_heal_is_not_unconditional_proof(self):
        # Call target and fallthrough are both offset 12; healing is after op4.
        raw, start = _script(_ins(4, bytes(4)) + _ins(s.HEAL_OP) + _ins(2))
        report = s.trace_script(raw, start, _handlers())
        self.assertEqual(report["status"], "unknown")
        self.assertEqual(report["direct_heal_offsets"], [12])
        self.assertEqual(report["conditional_offset"], 6)
        self.assertEqual(report["blockers"][0]["code"], "conditional_heal")

    def test_unknown_null_mismatched_and_truncated_handlers(self):
        cases = []
        raw, start = _script(_ins(6))
        cases.append(("unknown_opcode", raw, start, _handlers()))
        handlers = _handlers()
        handlers[s.HEAL_OP] = 0
        raw, start = _script(_ins(s.HEAL_OP) + _ins(2))
        cases.append(("null_handler", raw, start, handlers))
        handlers = _handlers()
        handlers[s.HEAL_OP] = 0x12345
        raw, start = _script(_ins(s.HEAL_OP) + _ins(2))
        cases.append(("unpinned_handler", raw, start, handlers))
        raw, start = _script(_ins(9, b"\0"))
        cases.append(("truncated", raw, start, _handlers()))
        for code, raw, start, handlers in cases:
            with self.subTest(code=code):
                report = s.trace_script(raw, start, handlers)
                self.assertEqual(report["status"], "unknown")
                self.assertIn(code, [blocker["code"] for blocker in report["blockers"]])

    def test_unknown_width_and_invalid_target(self):
        catalog = dict(s.OPCODE_EVIDENCE)
        catalog[6] = (None, 0x1234, "SyntheticUnknown", "synthetic")
        handlers = _handlers()
        handlers[6] = 0x1235
        raw, start = _script(_ins(6))
        report = s.trace_script(raw, start, handlers, catalog=catalog)
        self.assertEqual(report["blockers"][0]["code"], "unknown_width")
        raw, start = _script(_ins(30, struct.pack("<i", -8)))
        report = s.trace_script(raw, start, _handlers())
        self.assertIn("invalid_target", [blocker["code"] for blocker in report["blockers"]])
        self.assertEqual(report["status"], "unknown")


@unittest.skipUnless(os.path.isdir(ALETHEIA), "matched offline evidence is required")
class MatchedEvidenceTests(unittest.TestCase):
    def test_catalog_addresses_names_and_sources_are_exact(self):
        rows = {}
        for region in ("arm9", "ov010", "ov021"):
            path = os.path.join(ALETHEIA, "layout", "matched_white", region + ".json")
            with open(path) as handle:
                for row in json.load(handle)["functions"]:
                    rows[row["name"]] = row
        for op, (_width, address, name, source) in s.OPCODE_EVIDENCE.items():
            with self.subTest(op=op, name=name):
                row = rows[name]
                self.assertEqual(int(row["white_address"], 16), address)
                self.assertEqual(row["source"], source)
                self.assertEqual(row["status"], "EXACT")
                self.assertTrue(os.path.isfile(os.path.join(ALETHEIA, source)))
        self.assertEqual(int(rows["POKE_TOOL_HealParty"]["white_address"], 16),
                         s.POKE_TOOL_HEAL_PARTY)
        self.assertEqual(s.OPCODE_EVIDENCE[76][0], 1)

    def test_direct_width_evidence_and_raw_readers(self):
        expected = {
            8: 2, 9: 2, 25: 4, 31: 5, 61: 8, 62: 0, 71: 2, 76: 1,
            100: 6, 101: 0, 117: 2, 166: 2, 205: 2, 206: 2, 208: 4,
            212: 4, 256: 2, 259: 4, 570: 4,
        }
        reads = {
            8: ("VM_PushStack(vm, VM_ReadU16(vm));",),
            9: ("VM_PushStack(vm, SCRIPT_WORK_ReadWorkValue(vm, cmdWork));",),
            25: ("u16 workValue = *SCRIPT_WORK_ReadWorkPointer(vm, cmdWork);",
                 "vm->cmpFlag = SCRIPT_WORK_CompareValues(workValue, VM_ReadU16(vm));"),
            31: ("u8 condition = *pc;", "vm->pc = pc + 1;", "offset = VM_GetU32(vm);"),
            61: ("msgFileId = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);",
                 "msgId = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);",
                 "windowKind = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);",
                 "winType = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);"),
            62: (),
            71: ("u16 *result = SCRIPT_WORK_ReadWorkPointer(vm, cmdWork);",),
            76: ("WORDSET_SetSlotMyStatus(wordSet, ScriptVm_ReadU8(vm), myStatus);",),
            100: ("objId = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);",
                  "listOffset = VM_GetU32(vm);"),
            101: (),
            117: ("animeCode = VM_ReadU16(vm);",),
            166: ("u32 seNo = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);",),
            205: ("u16 *ret = SCRIPT_WORK_ReadWorkPointer(vm, work);",),
            206: ("u16 *ret = SCRIPT_WORK_ReadWorkPointer(vm, work);",),
            208: ("u16 *retFirst = SCRIPT_WORK_ReadWorkPointer(vm, work);",
                  "u16 *retSecond = SCRIPT_WORK_ReadWorkPointer(vm, work);"),
            212: ("retMonth = SCRIPT_WORK_ReadWorkPointer(vm, work);",
                  "retDay = SCRIPT_WORK_ReadWorkPointer(vm, work);"),
            256: ("foundOut = SCRIPT_WORK_ReadWorkPointer(vm, work);",),
            259: ("u16 *resultVar = SCRIPT_WORK_ReadWorkPointer(vm, cmdWork);",
                  "int countKind = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);"),
            570: ("u32 counterId = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);",
                  "u32 delta = SCRIPT_WORK_ReadWorkValue(vm, cmdWork);"),
        }

        for name, lines in (("SCRIPT_WORK_ReadWorkPointer", (683, 687)),
                            ("SCRIPT_WORK_ReadWorkValue", (693, 697))):
            body = _c_body("src/game/ov010/script_work_cmd.c", name)
            _assert_line_range(self, "src/game/ov010/script_work_cmd.c", name, lines)
            self.assertEqual(body.count("VM_ReadU16(vm)"), 1)
            _assert_no_cursor_reads(self, body.replace("VM_ReadU16(vm)", ""))
        vm16 = _c_body("src/game/arm9/vm.c", "VM_ReadU16")
        _assert_line_range(self, "src/game/arm9/vm.c", "VM_ReadU16", (336, 347))
        self.assertEqual(vm16.count("*vm->pc"), 2)
        self.assertEqual(vm16.count("vm->pc = vm->pc + 1;"), 2)
        vm32 = _c_body("src/game/arm9/vm.c", "VM_GetU32")
        _assert_line_range(self, "src/game/arm9/vm.c", "VM_GetU32", (349, 372))
        self.assertEqual(vm32.count("*vm->pc"), 4)
        self.assertEqual(vm32.count("vm->pc = vm->pc + 1;"), 4)

        body31 = _c_body("src/game/ov010/script_work_cmd.c", "SCRIPT_WORK_CmdIfJump")
        _assert_line_range(self, "src/game/ov010/script_work_cmd.c",
                           "SCRIPT_WORK_CmdIfJump", (368, 385))
        for statement in reads[31]:
            self.assertIn(statement, body31)
        self.assertEqual(s.OPCODE_EVIDENCE[31][0], 5)
        body76 = _c_body(s.OPCODE_EVIDENCE[76][3], "SCRCMD_BufferPlayerName")
        helper76 = _c_body(s.OPCODE_EVIDENCE[76][3], "ScriptVm_ReadU8")
        _assert_line_range(self, s.OPCODE_EVIDENCE[76][3],
                           "SCRCMD_BufferPlayerName", (176, 187))
        _assert_line_range(self, s.OPCODE_EVIDENCE[76][3], "ScriptVm_ReadU8", (167, 173))
        self.assertEqual(body76.count("ScriptVm_ReadU8(vm)"), 1)
        self.assertEqual(helper76.count("*vm->pc"), 1)
        self.assertEqual(helper76.count("vm->pc++;"), 1)

        for op, expected_width in expected.items():
            width, _address, name, source = s.OPCODE_EVIDENCE[op]
            with self.subTest(op=op, name=name):
                self.assertEqual(width, expected_width)
                evidence = s.DIRECT_WIDTH_EVIDENCE.get(op)
                if evidence is not None:
                    self.assertEqual(evidence["width"], expected_width)
                    _assert_line_range(self, source, name, evidence["lines"])
                body = _c_body(source, name)
                remaining = body
                for statement in reads[op]:
                    self.assertEqual(body.count(statement), 1)
                    remaining = remaining.replace(statement, "")
                _assert_no_cursor_reads(self, remaining)

                helpers = list(evidence.get("helpers", ())) if evidence else []
                callbacks = list(evidence.get("callbacks", ())) if evidence else []
                if op == 101:
                    callbacks.append(("SCRCMD_FLDMMDL_CheckAnimeTasksDone", (258, 264)))
                for helper_name, lines in helpers:
                    helper = _c_body(source, helper_name)
                    _assert_line_range(self, source, helper_name, lines)
                    _assert_no_cursor_reads(self, helper)
                    if op == 166:
                        self.assertIn("ScriptWork *scriptWork", helper)
                for callback_name, lines in callbacks:
                    callback = _c_body(source, callback_name)
                    _assert_line_range(self, source, callback_name, lines)
                    _assert_no_cursor_reads(self, callback)
                if not callbacks:
                    self.assertNotIn("VM_SetWait", _compact(body))

    def test_matched_c_distinguishes_healing_from_recovery(self):
        with open(os.path.join(ALETHEIA, "src/game/ov010/scrcmd_proc.c")) as handle:
            proc = handle.read()
        with open(os.path.join(ALETHEIA, "src/game/ov021/event_recovery.c")) as handle:
            recovery = handle.read()
        with open(os.path.join(ALETHEIA, "src/game/arm9/poke_tool_ext.c")) as handle:
            heal = handle.read()
        self.assertIn("POKE_TOOL_HealParty(party);", proc)
        self.assertNotIn("POKE_TOOL_HealParty", recovery)
        self.assertIn("POKE_TOOL_SetPartyValue(pp, 0xA0", heal)
        self.assertIn("POKE_TOOL_SetPartyValue(pp, 0x9D, 0);", heal)
        self.assertIn("POKE_TOOL_RestorePP(pp, i, 0x7F);", heal)


@unittest.skipUnless(os.path.exists(s.ROM_PATH), "local White ROM is required")
class RomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = s.inspect_zone_npc()

    def test_zone_range_and_entry_golden(self):
        r = self.report
        self.assertEqual((r["zone"], r["npc_index"], r["event_id"]), (398, 1, 2100))
        self.assertEqual((r["event_data_id"], r["script_arc_id"]), (398, 796))
        self.assertEqual(r["npc_offset"], 0x68)
        self.assertEqual(r["npc_sha256"],
                         "5707ead5ea0b272b716cf3e36713018382d1a33a450db4fe39c573f05b3cd779")
        self.assertEqual((r["range_row"], r["range_first"], r["range_last"]), (44, 2100, 2199))
        self.assertEqual((r["file_id"], r["entry"], r["entry_offset"]), (855, 0, 0x56))
        self.assertEqual((r["entry_count"], r["terminator_offset"], r["script_size"]), (9, 0x24, 0x980))
        self.assertEqual(r["script_sha256"],
                         "759cc0fcab91929cf1cd384c981ca00cfc82a14e65258a334d4fa24e5e8a51b6")

    def test_white_addresses_hashes_and_heal_chain_golden(self):
        r = self.report
        self.assertEqual(r["white_addresses"], {
            "range_table": 0x021701C8, "command_count": 0x021705F8,
            "command_table": 0x0217064C, "create_vm": s.CREATE_VM,
            "get_script_file_id": s.GET_SCRIPT_FILE_ID,
        })
        self.assertEqual(r["command_count"], 609)
        self.assertEqual(r["white_hashes"], {
            "range_table": "06cc751197c2326fb568a8339bc1eb0f4fcaef1acb0e04cdf4c380c4763ce89a",
            "command_table": "1435239c77f36c9e42539b4e5070c5f246cff183993e0b658ef82ae278b3679f",
            "create_vm": "c12185aea45eda4e684e6ea5573f349601aa21b4e23044b1d29cb4b57e62179c",
            "get_script_file_id": "0c7ce34c5e03d8b015f8248d1872dcb4cdb7aea108bedb5ab4b884b6d53159ea",
            "heal_handler": "0d3c66f32f7e86fccc5ec96b040593cd6fbc1ae8821a16abb939e4799ac0fbf4",
        })
        self.assertEqual(r["heal_chain"], {
            "valid": True, "opcode": 260,
            "handler": "SCRCMD_PROC_HealParty", "handler_address": 0x0215B5C8,
            "callee": "POKE_TOOL_HealParty", "callee_address": 0x0201BA50,
        })

    def test_opcode_76_rom_table_and_matched_handler(self):
        rom = s.g5rom._Rom(s.ROM_PATH)
        try:
            white = s.load_white_evidence(rom)
            image, base = s._load_overlay(rom, 21)
        finally:
            rom.f.close()
        self.assertEqual(white["handlers"][76], 0x021AF77D)
        raw = s._read_virtual(image, base, 0x021AF77C, 56)
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "33bf67c014adb7564e8670d40f97a3d496eeb0d0acc98453ce95adf320258eae")
        with open(os.path.join(ALETHEIA, "layout/matched_white/ov021.json")) as handle:
            rows = json.load(handle)["functions"]
        row = next(row for row in rows if row["name"] == "SCRCMD_BufferPlayerName")
        self.assertEqual(int(row["white_address"], 16), 0x021AF77C)
        self.assertEqual((row["size"], row["status"]), (56, "EXACT"))

    def test_trace_continues_after_opcode_76_but_conditional_heal_is_unknown(self):
        r = self.report
        self.assertEqual(r["status"], "unknown")
        self.assertEqual(r["direct_heal_offsets"], [0x14A])
        self.assertEqual(r["conditional_offset"], 0x8A)
        self.assertEqual(r["recovery_animation_offsets"], [0x347])
        self.assertEqual([(b["code"], b["offset"]) for b in r["blockers"]],
                         [("conditional_heal", 0x56)])
        instructions = {ins["offset"]: ins for ins in r["instructions"]}
        self.assertEqual((instructions[0x8A]["op"], instructions[0x8A]["name"],
                          instructions[0x8A]["operand"]),
                         (31, "SCRIPT_WORK_CmdIfJump", "ff0c000000"))
        self.assertEqual(instructions[0x14A]["name"], "SCRCMD_PROC_HealParty")
        self.assertEqual(instructions[0x14A]["handler"], 0x0215B5C8)
        self.assertEqual(instructions[0x347]["name"],
                         "SCRCMD_SCREENEFFECTS_StartRecoveryBallsEvent")
        for offset in (0xDF, 0x2DA):
            self.assertEqual((instructions[offset]["op"], instructions[offset]["width"],
                              instructions[offset]["operand"], instructions[offset]["handler"]),
                             (76, 1, "00", 0x021AF77C))
        self.assertEqual(len(instructions), 132)
        self.assertEqual(len(r["terminals"]), 6)


class MissingEvidenceTests(unittest.TestCase):
    def test_missing_rom_returns_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            report = s.inspect_zone_npc(os.path.join(directory, "missing.nds"))
        self.assertEqual(report["status"], "unknown")
        self.assertEqual(report["blockers"][-1]["code"], "evidence_error")


if __name__ == "__main__":
    unittest.main()
