"""Read-only, fail-closed evidence for one Gen 5 field-script entry.

The default report resolves zone 398 NPC 1 / event 2100 in the local White ROM.
It does not drive the game, scan other zones, or infer healing from names/text.
Only opcode 260 is direct healing: matched C shows it calls POKE_TOOL_HealParty.
Recovery opcodes 293/303 only start ball/machine animations (event_recovery.c),
and opcode 329 opens a shop; neither is healing evidence.

White table addresses are derived from ov010 literal pools. Handler names and
widths below are pinned to the EXACT matched White/C inventory in /tmp/aletheia.
Opcode 76 has width 1 from SCRCMD_BufferPlayerName's single ScriptVm_ReadU8.
Unknown widths and all other blockers still make the report "unknown".
"""
import hashlib
import struct

import g5events
import g5rom

ROM_PATH = g5rom.ROM_PATH
SCRIPT_ARCHIVE = "a/0/5/7"
RANGE_COUNT = 46
RANGE_SIZE = 10
COMMAND_COUNT = 609
TERMINATOR = 0xFD13
HEAL_OP = 260
RECOVERY_OPS = (293, 303)
SHOP_OP = 329
SEMANTIC_OPS = (HEAL_OP,) + RECOVERY_OPS + (SHOP_OP,)
CONTROL_OPS = (4, 30, 31)
TERMINAL_OPS = (2, 5)

CREATE_VM = 0x02158C1C
GET_SCRIPT_FILE_ID = 0x02158CF0
COMMAND_LDR_SITE = 0x02158C54
COUNT_LDR_SITE = 0x02158C5A
RANGE_LDR_SITE = 0x02158CFA
POKE_TOOL_HEAL_PARTY = 0x0201BA50

# Direct matched-C operand proof. Line ranges are in the catalog's source file.
# Shared readers: script_work_cmd.c:683-687 and 693-697 each call one
# VM_ReadU16; arm9/vm.c:336-347 shows its two raw one-byte pc increments.
# "extra raw = 0" means no unaccounted ReadByte/raw-pc/callback stream read.
DIRECT_WIDTH_EVIDENCE = {
    61: {"width": 8, "lines": (1136, 1155),
         "consumption": "1142-1145: 4x ReadWorkValue = 8; callback 1105-1117 = 0; extra raw = 0",
         "callbacks": (("SCRCMD_MSGWIN_WaitBalloonWin", (1105, 1117)),)},
    62: {"width": 0, "lines": (1206, 1211),
         "consumption": "direct = 0; helper 994-1000 = 0; callback 983-991 = 0; extra raw = 0",
         "helpers": (("SCRCMD_MSGWIN_StartCloseTalkWin", (994, 1000)),),
         "callbacks": (("SCRCMD_MSGWIN_WaitTalkWinClose", (983, 991)),)},
    117: {"width": 2, "lines": (646, 660),
          "consumption": "653: VM_ReadU16 = 2; callback 637-643 = 0; extra raw = 0",
          "callbacks": (("SCRCMD_FLDMMDL_CheckPlayerFormChangeDone", (637, 643)),)},
    166: {"width": 2, "lines": (830, 839),
          "consumption": "832: ReadWorkValue = 2; helpers 776-788/791-796 = 0; no callback; extra raw = 0",
          "helpers": (("SCRCMD_ClearFinishedSeSlots", (776, 788)),
                      ("SCRCMD_MarkSeSlot", (791, 796)))},
    205: {"width": 2, "lines": (809, 815),
          "consumption": "812: ReadWorkPointer = 2; no callback; extra raw = 0"},
    206: {"width": 2, "lines": (801, 807),
          "consumption": "804: ReadWorkPointer = 2; no callback; extra raw = 0"},
    208: {"width": 4, "lines": (825, 833),
          "consumption": "828-829: 2x ReadWorkPointer = 4; no callback; extra raw = 0"},
    212: {"width": 4, "lines": (853, 864),
          "consumption": "858-859: 2x ReadWorkPointer = 4; no callback; extra raw = 0"},
    256: {"width": 2, "lines": (896, 914),
          "consumption": "903: ReadWorkPointer = 2; loop 907-912 = 0; no callback; extra raw = 0"},
    570: {"width": 4, "lines": (1938, 1946),
          "consumption": "1941-1942: 2x ReadWorkValue = 4; no callback; extra raw = 0"},
}

# op: (operand byte count, White handler, matched name, matched source).
# None is an unknown width. The catalog is intentionally limited to opcodes
# reached by the bounded target plus the recovery/shop semantic controls.
OPCODE_EVIDENCE = {
    2: (0, 0x02159268, "SCRIPT_WORK_CmdHalt", "src/game/ov010/script_work.c"),
    4: (4, 0x021592A4, "SCRIPT_WORK_CmdCall", "src/game/ov010/script_work.c"),
    5: (0, 0x021592BC, "SCRIPT_WORK_CmdReturn", "src/game/ov010/script_work.c"),
    8: (2, 0x021593FC, "SCRIPT_WORK_CmdPushConst", "src/game/ov010/script_work_cmd.c"),
    9: (2, 0x02159410, "SCRIPT_WORK_CmdPushWorkValue", "src/game/ov010/script_work_cmd.c"),
    16: (2, 0x021594D0, "SCRIPT_WORK_CmdPushEventFlag", "src/game/ov010/script_work_cmd.c"),
    17: (2, 0x02159500, "SCRIPT_WORK_CmdCompareStack", "src/game/ov010/script_work_cmd.c"),
    25: (4, 0x021593B8, "SCRIPT_WORK_CmdCompareWorkConst", "src/game/ov010/script_work_cmd.c"),
    30: (4, 0x02159678, "SCRIPT_WORK_CmdJump", "src/game/ov010/script_work_cmd.c"),
    31: (5, 0x02159690, "SCRIPT_WORK_CmdIfJump", "src/game/ov010/script_work_cmd.c"),
    35: (2, 0x02159748, "SCRIPT_WORK_CmdSetEventFlag", "src/game/ov010/script_work_cmd.c"),
    40: (4, 0x021598B4, "SCRIPT_WORK_CmdLoadWorkConst", "src/game/ov010/script_work_cmd.c"),
    46: (0, 0x02159904, "SCRIPT_WORK_CmdCallFieldCommand", "src/game/ov010/script_work_cmd.c"),
    47: (0, 0x0215990C, "SCRIPT_WORK_CmdPopAllBgm", "src/game/ov010/script_work_cmd.c"),
    48: (0, 0x02159954, "SCRIPT_WORK_CmdCallScriptEvent", "src/game/ov010/script_work_cmd.c"),
    50: (0, 0x021599B8, "SCRIPT_WORK_CmdWaitKeyAny", "src/game/ov010/script_work_cmd.c"),
    61: (DIRECT_WIDTH_EVIDENCE[61]["width"], 0x021B0D94, "SCRCMD_MSGWIN_CmdBalloonWinMsgTarget", "src/game/ov021/scrcmd_msgwin.c"),
    62: (DIRECT_WIDTH_EVIDENCE[62]["width"], 0x021B0EFC, "SCRCMD_MSGWIN_CmdCloseTalkWin", "src/game/ov021/scrcmd_msgwin.c"),
    71: (2, 0x021B0150, "SCRCMD_MSGWIN_CmdYesNoWin", "src/game/ov021/scrcmd_msgwin.c"),
    76: (1, 0x021AF77C, "SCRCMD_BufferPlayerName", "src/game/ov021/scrcmd_wordset_warp.c"),
    100: (6, 0x021B16B8, "SCRCMD_FLDMMDL_StartMmdlAnime", "src/game/ov021/scrcmd_fldmmdl.c"),
    101: (0, 0x021B1710, "SCRCMD_FLDMMDL_WaitAnimeTasks", "src/game/ov021/scrcmd_fldmmdl.c"),
    116: (0, 0x021B1C14, "SCRCMD_FLDMMDL_TurnTargetMmdlToPlayer", "src/game/ov021/scrcmd_fldmmdl.c"),
    117: (DIRECT_WIDTH_EVIDENCE[117]["width"], 0x021B1D40, "SCRCMD_FLDMMDL_StartPlayerFormChangeAndWait", "src/game/ov021/scrcmd_fldmmdl.c"),
    166: (DIRECT_WIDTH_EVIDENCE[166]["width"], 0x021AF2B4, "SCRCMD_PlaySe", "src/game/ov021/scrcmd_trainer_audio_item.c"),
    205: (DIRECT_WIDTH_EVIDENCE[205]["width"], 0x0215AB38, "SCRCMD_WORK_CmdGetTimeZone", "src/game/ov010/scrcmd_work.c"),
    206: (DIRECT_WIDTH_EVIDENCE[206]["width"], 0x0215AB14, "SCRCMD_WORK_CmdGetTrainerCardStars", "src/game/ov010/scrcmd_work.c"),
    208: (DIRECT_WIDTH_EVIDENCE[208]["width"], 0x0215AB80, "SCRCMD_WORK_CmdGetMonthAndDay", "src/game/ov010/scrcmd_work.c"),
    212: (DIRECT_WIDTH_EVIDENCE[212]["width"], 0x0215AC0C, "SCRCMD_WORK_CmdGetBirthday", "src/game/ov010/scrcmd_work.c"),
    256: (DIRECT_WIDTH_EVIDENCE[256]["width"], 0x021B629C, "SCRCMD_POKEMON_FLD_CheckPartyFlagged", "src/game/ov021/scrcmd_pokemon_fld.c"),
    259: (4, 0x0215B8A8, "SCRCMD_PROC_GetPartyCount", "src/game/ov010/scrcmd_proc.c"),
    260: (0, 0x0215B5C8, "SCRCMD_PROC_HealParty", "src/game/ov010/scrcmd_proc.c"),
    293: (0, 0x021B2AD0, "SCRCMD_SCREENEFFECTS_StartRecoveryPartyEvent", "src/game/ov021/scrcmd_screeneffects.c"),
    303: (2, 0x021B2AFC, "SCRCMD_SCREENEFFECTS_StartRecoveryBallsEvent", "src/game/ov021/scrcmd_screeneffects.c"),
    329: (4, 0x021B2FF8, "SCRCMD_SHOP_StartShop", "src/game/ov021/scrcmd_shop.c"),
    570: (DIRECT_WIDTH_EVIDENCE[570]["width"], 0x021D2AF4, "SCRCMD_AddTrainerRecordValue", "src/game/ov021/scrcmd_misc.c"),
}


class EvidenceError(ValueError):
    """Missing, ambiguous, or contradictory offline evidence."""


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _u32(raw, offset):
    return struct.unpack_from("<I", raw, offset)[0]


def _s32(raw, offset=0):
    return struct.unpack_from("<i", raw, offset)[0]


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _blocker(code, offset, message):
    return {"code": code, "offset": offset, "message": message}


def entry_offset(index, relative):
    """The CreateVm entry calculation: 4*k + 4 + table[k]."""
    if type(index) is not int or type(relative) is not int or index < 0 or relative < 0:
        raise EvidenceError("invalid script entry arithmetic")
    return 4 * index + 4 + relative


def script_entry(raw, index):
    """Validate one selected entry; do not judge sparse/dummy sibling entries."""
    if not isinstance(raw, (bytes, bytearray)) or type(index) is not int or index < 0:
        raise EvidenceError("invalid script entry request")
    terms = [pos for pos in range(0, len(raw) - 1, 4)
             if _u16(raw, pos) == TERMINATOR]
    if len(terms) != 1:
        raise EvidenceError("missing or ambiguous script entry terminator")
    term = terms[0]
    count = term // 4
    if index >= count:
        raise EvidenceError("script entry index outside entry table")
    relative = _u32(raw, 4 * index)
    offset = entry_offset(index, relative)
    code_start = term + 2
    if offset < code_start or offset >= len(raw):
        raise EvidenceError("script entry points outside code")
    return {
        "index": index, "offset": offset, "relative": relative,
        "entry_count": count, "terminator_offset": term,
        "code_start": code_start, "raw_sha256": _sha(raw), "raw_size": len(raw),
    }


def decode_range_table(raw):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != RANGE_COUNT * RANGE_SIZE:
        raise EvidenceError("White script range table is missing or truncated")
    rows = [struct.unpack_from("<5H", raw, i * RANGE_SIZE) for i in range(RANGE_COUNT)]
    if any(len(row) != 5 or row[0] > row[1] for row in rows):
        raise EvidenceError("invalid White script range row")
    return rows


def resolve_script(script_id, header, rows):
    """Match SCRIPT_SYS_GetScriptFileId, including its ordered gap behavior."""
    if type(script_id) is not int or not 0 <= script_id <= 0xFFFF:
        raise EvidenceError("invalid script id")
    if not isinstance(header, (bytes, bytearray)) or len(header) < g5events.ZONE_HEADER_SIZE:
        raise EvidenceError("invalid zone header")
    if not isinstance(rows, (list, tuple)) or len(rows) != RANGE_COUNT:
        raise EvidenceError("wrong script range row count")
    for index, row in enumerate(rows):
        if (not isinstance(row, (list, tuple)) or len(row) != 5
                or any(type(value) is not int for value in row) or row[0] > row[1]):
            raise EvidenceError("invalid script range row")
        first, last, file_id, text_bank, text_msg = row
        if script_id < first:
            continue
        if script_id > last:
            raise EvidenceError("script id falls in a range-table gap")
        return {
            "file_id": file_id, "entry": script_id - first,
            "text_bank": text_bank, "text_msg": text_msg,
            "range_row": index, "range_first": first, "range_last": last,
            "fallback": False,
        }
    if script_id >= 1:
        return {
            "file_id": _u16(header, 0x06), "entry": script_id - 1,
            "text_bank": 3, "text_msg": _u16(header, 0x0A),
            "range_row": None, "range_first": None, "range_last": None,
            "fallback": True,
        }
    return {
        "file_id": 0x356, "entry": 0, "text_bank": 3, "text_msg": 0x9E,
        "range_row": None, "range_first": None, "range_last": None,
        "fallback": True,
    }


def _read_virtual(image, base, address, size):
    if type(address) is not int or type(size) is not int or size < 0 or address < base:
        raise EvidenceError("invalid White virtual-address read")
    offset = address - base
    if offset + size > len(image):
        raise EvidenceError("White virtual-address read is truncated")
    return image[offset:offset + size]


def thumb_ldr_literal(image, base, address, expected=None):
    """Derive a Thumb LDR-literal target from White code, not Black addresses."""
    instruction = _u16(_read_virtual(image, base, address, 2), 0)
    if instruction & 0xF800 != 0x4800 or (expected is not None and instruction != expected):
        raise EvidenceError("White literal-pool site does not match")
    literal = ((address + 4) & ~3) + (instruction & 0xFF) * 4
    return _u32(_read_virtual(image, base, literal, 4), 0)


def thumb_bl_target(image, base, address, expected=None):
    """Derive a Thumb BL target; used to pin HealParty -> POKE_TOOL_HealParty."""
    raw = _read_virtual(image, base, address, 4)
    first, second = struct.unpack("<2H", raw)
    if (first & 0xF800 != 0xF000 or second & 0xD000 != 0xD000
            or (expected is not None and (first, second) != expected)):
        raise EvidenceError("White BL site does not match")
    offset = ((first & 0x7FF) << 12) | ((second & 0x7FF) << 1)
    if offset & (1 << 22):
        offset -= 1 << 23
    return ((address + 4) & ~3) + offset


def _blz_decompress(data, expected_size=None):
    """Strict NitroSDK BLZ decode for the local overlay; stdlib only."""
    if len(data) < 8:
        raise EvidenceError("short BLZ footer")
    inc_len = _u32(data, len(data) - 4)
    word = _u32(data, len(data) - 8)
    enc_len, hdr_len = word & 0x00FFFFFF, word >> 24
    if inc_len == 0:
        if expected_size is not None and len(data) != expected_size:
            raise EvidenceError("stored overlay size mismatch")
        return bytes(data)
    dec_len = len(data) - enc_len
    pak_len = enc_len - hdr_len
    raw_len = dec_len + enc_len + inc_len
    if not (0 < hdr_len <= enc_len <= len(data)) or dec_len < 0 or pak_len < 0:
        raise EvidenceError("invalid BLZ footer")
    if expected_size is not None and raw_len != expected_size:
        raise EvidenceError("BLZ overlay size mismatch")
    out = bytearray(raw_len)
    out[:dec_len] = data[:dec_len]
    stream = data[dec_len:dec_len + pak_len][::-1]
    produced = bytearray()
    want = raw_len - dec_len
    sp = mask = flags = 0
    while len(produced) < want:
        if mask == 0:
            if sp >= len(stream):
                raise EvidenceError("short BLZ flags")
            flags, sp, mask = stream[sp], sp + 1, 0x80
        if flags & mask:
            if sp + 1 >= len(stream):
                raise EvidenceError("short BLZ token")
            token = (stream[sp] << 8) | stream[sp + 1]
            sp += 2
            length, disp = (token >> 12) + 3, (token & 0xFFF) + 3
            if disp > len(produced):
                raise EvidenceError("invalid BLZ displacement")
            length = min(length, want - len(produced))
            base = len(produced) - disp
            for index in range(length):
                produced.append(produced[base + index])
        else:
            if sp >= len(stream):
                raise EvidenceError("short BLZ literal")
            produced.append(stream[sp])
            sp += 1
        mask >>= 1
    if sp != len(stream):
        raise EvidenceError("trailing BLZ stream bytes")
    out[dec_len:] = produced[::-1]
    return bytes(out)


def _load_overlay(rom, overlay_id):
    rom.f.seek(0)
    header = rom.f.read(0x200)
    if len(header) != 0x200:
        raise EvidenceError("truncated NDS header")
    table_offset, table_size = struct.unpack_from("<II", header, 0x50)
    if table_size % 0x20:
        raise EvidenceError("invalid overlay table size")
    rom.f.seek(table_offset)
    table = rom.f.read(table_size)
    if len(table) != table_size:
        raise EvidenceError("truncated overlay table")
    records = [struct.unpack_from("<8I", table, pos)
               for pos in range(0, table_size, 0x20)]
    selected = [record for record in records if record[0] == overlay_id]
    if len(selected) != 1:
        raise EvidenceError(f"White overlay {overlay_id} is missing or ambiguous")
    _oid, base, ram_size, _bss, _init0, _init1, file_id, _flags = selected[0]
    image = _blz_decompress(rom.file(file_id), ram_size)
    if len(image) != ram_size:
        raise EvidenceError(f"White overlay {overlay_id} size mismatch")
    return image, base


def load_white_evidence(rom):
    """Derive and validate all White data/code addresses needed by the report."""
    image, base = _load_overlay(rom, 10)
    range_address = thumb_ldr_literal(image, base, RANGE_LDR_SITE, 0x4E24)
    command_address = thumb_ldr_literal(image, base, COMMAND_LDR_SITE, 0x481D)
    count_address = thumb_ldr_literal(image, base, COUNT_LDR_SITE, 0x481D)
    count = _u32(_read_virtual(image, base, count_address, 4), 0)
    if count != COMMAND_COUNT:
        raise EvidenceError("White script command count is not 609")
    range_raw = _read_virtual(image, base, range_address, RANGE_COUNT * RANGE_SIZE)
    command_raw = _read_virtual(image, base, command_address, COMMAND_COUNT * 4)
    handlers = [_u32(command_raw, op * 4) for op in range(COMMAND_COUNT)]
    for op in SEMANTIC_OPS:
        width, address, name, _source = OPCODE_EVIDENCE[op]
        if handlers[op] != (address | 1):
            raise EvidenceError("missing or unpinned White semantic handler %d" % op)
    heal_address = OPCODE_EVIDENCE[HEAL_OP][1]
    heal_raw = _read_virtual(image, base, heal_address, 20)
    callee = thumb_bl_target(image, base, heal_address + 0x0C, (0xF6C0, 0xFA3C))
    if callee != POKE_TOOL_HEAL_PARTY:
        raise EvidenceError("HealParty does not branch to POKE_TOOL_HealParty")
    return {
        "image": image, "base": base, "handlers": handlers,
        "range_raw": range_raw, "range_address": range_address,
        "command_address": command_address, "count_address": count_address,
        "command_count": count, "command_sha256": _sha(command_raw),
        "range_sha256": _sha(range_raw),
        "create_vm_sha256": _sha(_read_virtual(image, base, CREATE_VM, 184)),
        "get_script_file_id_sha256": _sha(_read_virtual(image, base, GET_SCRIPT_FILE_ID, 168)),
        "heal_handler_sha256": _sha(heal_raw),
        "heal_chain": {
            "valid": True, "opcode": HEAL_OP,
            "handler": "SCRCMD_PROC_HealParty", "handler_address": heal_address,
            "callee": "POKE_TOOL_HealParty", "callee_address": callee,
        },
    }


def _unconditional_heal(start, instructions):
    """Conservative positive proof: heal before the first branch/call/loop."""
    by_offset = {ins["offset"]: ins for ins in instructions}
    pos = start
    seen = set()
    healed = False
    while pos in by_offset and pos not in seen:
        seen.add(pos)
        ins = by_offset[pos]
        if ins["op"] == HEAL_OP:
            healed = True
        if ins["op"] in CONTROL_OPS or ins["op"] in TERMINAL_OPS:
            return healed
        pos += 2 + ins["width"]
    return healed


def _first_control_before_heal(start, instructions):
    """First decoded control instruction on the entry prefix, if heal follows."""
    by_offset = {ins["offset"]: ins for ins in instructions}
    pos = start
    seen = set()
    while pos in by_offset and pos not in seen:
        seen.add(pos)
        ins = by_offset[pos]
        if ins["op"] == HEAL_OP or ins["op"] in TERMINAL_OPS:
            return None
        if ins["op"] in CONTROL_OPS:
            return pos
        pos += 2 + ins["width"]
    return None


def trace_script(raw, start, handlers, code_start=None, catalog=None):
    """Trace reachable straight-line/call/jump paths, stopping at any unknown."""
    catalog = OPCODE_EVIDENCE if catalog is None else catalog
    out = {
        "status": "unknown", "instructions": [], "blockers": [],
        "direct_heal_offsets": [], "recovery_animation_offsets": [],
        "shop_offsets": [], "terminals": [], "conditional_offset": None,
    }
    valid = (isinstance(raw, (bytes, bytearray))
             and isinstance(handlers, (list, tuple)) and len(handlers) == COMMAND_COUNT
             and type(start) is int)
    if valid:
        # Without the container's true code start, be conservative and do not
        # allow branches before the selected entry (including into its table).
        code_start = start if code_start is None else code_start
        valid = (type(code_start) is int and 0 <= code_start
                 and code_start <= start < len(raw))
    if not valid:
        offset = start if type(start) is int else -1
        out["blockers"].append(_blocker("invalid_entry", offset, "invalid script trace entry"))
        return out
    pending = [start]
    visited = set()
    steps = 0
    while pending:
        pos = pending.pop()
        while True:
            if pos in visited:
                break
            if pos < code_start or pos + 2 > len(raw):
                out["blockers"].append(_blocker("truncated", pos, "opcode is outside script code"))
                break
            offset = pos
            op = _u16(raw, pos)
            pos += 2
            visited.add(offset)
            steps += 1
            if steps > 4096:
                out["blockers"].append(_blocker("trace_bound", offset, "script trace step bound"))
                pending.clear()
                break
            if op >= COMMAND_COUNT or op not in catalog:
                out["blockers"].append(_blocker("unknown_opcode", offset, "unpinned opcode/width %d" % op))
                break
            width, address, name, source = catalog[op]
            pointer = handlers[op]
            if pointer == 0:
                out["blockers"].append(_blocker("null_handler", offset, "NULL handler for opcode %d" % op))
                break
            if pointer != (address | 1):
                out["blockers"].append(_blocker("unpinned_handler", offset, "handler mismatch for opcode %d" % op))
                break
            if width is None:
                out["blockers"].append(_blocker("unknown_width", offset, "unknown width for opcode %d" % op))
                break
            if pos + width > len(raw):
                out["blockers"].append(_blocker("truncated", offset, "truncated opcode %d operand" % op))
                break
            operand = raw[pos:pos + width]
            pos += width
            out["instructions"].append({
                "offset": offset, "op": op, "width": width, "operand": operand.hex(),
                "handler": address, "name": name, "source": source,
            })
            if op == HEAL_OP:
                out["direct_heal_offsets"].append(offset)
            if op in RECOVERY_OPS:
                out["recovery_animation_offsets"].append(offset)
            if op == SHOP_OP:
                out["shop_offsets"].append(offset)
            if op in TERMINAL_OPS:
                out["terminals"].append({"offset": offset, "op": op})
                break
            if op not in CONTROL_OPS:
                continue
            if op == 30:
                targets = [pos + _s32(operand)]
            elif op == 31:
                targets = [pos + _s32(operand, 1), pos]
            else:
                targets = [pos + _s32(operand), pos]
            for target in targets:
                if target < code_start or target >= len(raw):
                    out["blockers"].append(_blocker("invalid_target", offset, "control-flow target outside code"))
                elif target not in visited:
                    pending.append(target)
            break
    out["instructions"].sort(key=lambda ins: ins["offset"])
    out["blockers"].sort(key=lambda item: (item["offset"], item["code"]))
    for key in ("direct_heal_offsets", "recovery_animation_offsets", "shop_offsets"):
        out[key] = sorted(set(out[key]))
    if out["direct_heal_offsets"]:
        out["conditional_offset"] = _first_control_before_heal(start, out["instructions"])
    if not out["blockers"]:
        if _unconditional_heal(start, out["instructions"]):
            out["status"] = "nurse"
        else:
            code = "conditional_heal" if out["direct_heal_offsets"] else "no_direct_heal"
            out["blockers"].append(_blocker(code, start, "direct unconditional healing is not proven"))
    return out


def inspect_zone_npc(rom_path=ROM_PATH, zone=398, npc_index=1, expected_event_id=2100):
    """Return a bounded offline evidence report; all failures fail closed."""
    report = {
        "status": "unknown", "zone": zone, "npc_index": npc_index,
        "expected_event_id": expected_event_id, "blockers": [],
    }
    rom = None
    try:
        rom = g5rom._Rom(rom_path)
        if rom.game_code != "IRAO":
            raise EvidenceError("ROM is not Pokémon White IRAO")
        headers = g5rom.narc(rom.file(rom.path("a/0/1/2")))[0]
        members = g5rom.narc(rom.file(rom.path("a/1/2/5")))
        scripts = g5rom.narc(rom.file(rom.path(SCRIPT_ARCHIVE)))
        event_data_id, member = g5events.zone_event_member(headers, members, zone)
        decoded = g5events.decode_zone_events(member)
        if type(npc_index) is not int or not 0 <= npc_index < len(decoded["npcs"]):
            raise EvidenceError("NPC index outside zone event member")
        npc = decoded["npcs"][npc_index]
        if npc["event_id"] != expected_event_id:
            raise EvidenceError("NPC event id does not match the bounded request")
        npc_offset = (8 + decoded["counts"]["bg"] * g5events.BG_EVENT_SIZE
                      + npc_index * g5events.NPC_SIZE)
        npc_raw = member[npc_offset:npc_offset + g5events.NPC_SIZE]
        header = headers[zone * g5events.ZONE_HEADER_SIZE:(zone + 1) * g5events.ZONE_HEADER_SIZE]
        report.update(
            event_data_id=event_data_id, event_id=npc["event_id"],
            event_member_sha256=_sha(member), npc_offset=npc_offset,
            npc_sha256=_sha(npc_raw), script_arc_id=_u16(header, 0x06),
        )
        white = load_white_evidence(rom)
        rows = decode_range_table(white["range_raw"])
        resolved = resolve_script(npc["event_id"], header, rows)
        if not 0 <= resolved["file_id"] < len(scripts):
            raise EvidenceError("resolved script file id outside archive")
        raw = scripts[resolved["file_id"]]
        entry = script_entry(raw, resolved["entry"])
        report.update(resolved)
        report.update({
            "file_id": resolved["file_id"], "entry": entry["index"],
            "entry_offset": entry["offset"], "entry_count": entry["entry_count"],
            "terminator_offset": entry["terminator_offset"],
            "script_sha256": entry["raw_sha256"], "script_size": entry["raw_size"],
            "white_addresses": {
                "range_table": white["range_address"],
                "command_count": white["count_address"],
                "command_table": white["command_address"],
                "create_vm": CREATE_VM, "get_script_file_id": GET_SCRIPT_FILE_ID,
            },
            "white_hashes": {
                "range_table": white["range_sha256"],
                "command_table": white["command_sha256"],
                "create_vm": white["create_vm_sha256"],
                "get_script_file_id": white["get_script_file_id_sha256"],
                "heal_handler": white["heal_handler_sha256"],
            },
            "command_count": white["command_count"],
            "heal_chain": white["heal_chain"],
        })
        traced = trace_script(raw, entry["offset"], white["handlers"], entry["code_start"])
        report.update(traced)
        report["blockers"] = sorted(report["blockers"], key=lambda item: (item["offset"], item["code"]))
        if report["status"] == "nurse" and not white["heal_chain"]["valid"]:
            report["status"] = "unknown"
    except (EvidenceError, ValueError, KeyError, IndexError, OSError, struct.error) as exc:
        report["status"] = "unknown"
        report["blockers"].append(_blocker("evidence_error", -1, str(exc)))
    finally:
        if rom is not None:
            rom.f.close()
    return report
