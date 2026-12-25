"""Bounded read-only opcode-100 ACMD list evidence.

Raw list framing is proven by fldmmdl_acmd.c: entries are (u16 code, u16
count), and code 0xFE ends the list. ListStateNext checks only the next
entry's code, so a terminator's count is recorded but not interpreted.
Unknown target/dispatch semantics block authorization, not raw inventory.

All addresses are offsets in the selected a/0/5/7 member, not RAM addresses.
No input, live work state, emulator, or runtime model lookup is used.
"""
import hashlib
import struct

import g5rom
import g5scripts

ACMD_LIST_END = 0xFE
ACMD_NONE = 0xFF
MAX_LIST_ENTRIES = 64
OP100_HANDLER = g5scripts.OPCODE_EVIDENCE[100][1]
OP100_NAME = g5scripts.OPCODE_EVIDENCE[100][2]
# White d_021D5F58/d_021D624C code dispatch tables are not pinned here.
PROVEN_DISPATCH = {}


class AcmdError(ValueError):
    """Invalid or missing offline ACMD evidence."""


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _blocker(code, reason, **fields):
    out = {"code": code, "reason": reason}
    out.update(fields)
    return out


def _base_report(zone, npc_index, expected_event_id):
    return {
        "status": "unknown", "zone": zone, "npc_index": npc_index,
        "expected_event_id": expected_event_id, "event_id": None,
        "script_status": None, "script_blockers": [],
        "script_file_id": None, "script_entry": None,
        "script_entry_offset": None, "script_size": None,
        "script_sha256": None, "address_space": "script-file-relative",
        "instruction_offsets": [], "target_ids": [], "lists": [],
        "blockers": [], "target_kind": "unknown", "movement_class": "unknown",
        "position_static": None, "static_move_code_authorized": False,
        "counts": {"op100": 0, "lists": 0, "entries": 0,
                   "terminators": 0, "blockers": 0},
    }


def _counts(report):
    report["counts"] = {
        "op100": len(report["instruction_offsets"]),
        "lists": len(report["lists"]),
        "entries": sum(len(item["entries"]) for item in report["lists"]),
        "terminators": sum(bool(item["terminated"]) for item in report["lists"]),
        "blockers": len(report["blockers"]),
    }
    return report


def parse_operand(operand, instruction_offset):
    """Parse raw target u16 + signed list offset; PC is after the 8-byte instruction."""
    if type(instruction_offset) is not int or instruction_offset < 0:
        raise AcmdError("invalid opcode-100 instruction offset")
    if not isinstance(operand, (bytes, bytearray)) or len(operand) != 6:
        raise AcmdError("opcode-100 operand must be exactly six bytes")
    raw = bytes(operand)
    raw_target = struct.unpack_from("<H", raw, 0)[0]
    list_offset = struct.unpack_from("<i", raw, 2)[0]
    pc_after = instruction_offset + 2 + len(raw)
    return {
        "instruction_offset": instruction_offset,
        "operand_raw": raw.hex(), "operand_sha256": _sha(raw),
        "raw_target": raw_target, "list_offset": list_offset,
        "pc_after": pc_after, "list_address": pc_after + list_offset,
    }


def _finish_list(script_raw, address, raw_end, result):
    if 0 <= address <= len(script_raw) and raw_end >= address:
        raw = script_raw[address:min(raw_end, len(script_raw))]
    else:
        raw = b""
    result["raw_hex"] = raw.hex()
    result["raw_sha256"] = _sha(raw)
    classes = {entry["movement_class"] for entry in result["entries"]
               if not entry.get("terminator") and not entry.get("invalid_terminator")}
    if not result["blockers"] and len(classes) == 1:
        result["movement_class"] = next(iter(classes))
    return result


def decode_list(script_raw, list_address, *, max_entries=MAX_LIST_ENTRIES, dispatch_map=None):
    """Decode raw entries through 0xFE; unknown dispatch blocks semantic use only."""
    dispatch_map = PROVEN_DISPATCH if dispatch_map is None else dispatch_map
    result = {
        "list_address": list_address, "entries": [], "raw_hex": "",
        "raw_sha256": _sha(b""), "terminated": False, "blockers": [],
        "movement_class": "unknown",
    }
    if (not isinstance(script_raw, (bytes, bytearray))
            or type(list_address) is not int or type(max_entries) is not int
            or max_entries <= 0 or not isinstance(dispatch_map, dict)):
        result["blockers"].append(_blocker("ACMD_EVIDENCE", "invalid-list-request",
                                           list_address=list_address))
        return _finish_list(script_raw if isinstance(script_raw, (bytes, bytearray)) else b"",
                            list_address if type(list_address) is int else -1, -1, result)
    if not 0 <= list_address < len(script_raw):
        result["blockers"].append(_blocker("ACMD_EVIDENCE", "out-of-range-list",
                                           list_address=list_address))
        return _finish_list(script_raw, list_address, list_address, result)

    raw_end = list_address
    for index in range(max_entries):
        pos = list_address + 4 * index
        if pos == len(script_raw):
            result["blockers"].append(_blocker("ACMD_EVIDENCE", "missing-terminator",
                                               raw_offset=pos))
            raw_end = pos
            break
        if pos < 0 or pos > len(script_raw):
            result["blockers"].append(_blocker("ACMD_EVIDENCE", "out-of-range-list",
                                               raw_offset=pos))
            raw_end = min(max(pos, list_address), len(script_raw))
            break
        if pos + 4 > len(script_raw):
            result["blockers"].append(_blocker("ACMD_EVIDENCE", "truncated-list",
                                               raw_offset=pos))
            raw_end = len(script_raw)
            break

        code, count = struct.unpack_from("<HH", script_raw, pos)
        raw_entry = script_raw[pos:pos + 4]
        raw_end = pos + 4
        entry = {
            "code": code, "count": count, "raw_offset": pos,
            "raw_hex": raw_entry.hex(), "terminator": False,
            "movement_class": "unknown",
        }
        if code == ACMD_LIST_END:
            entry["terminator"] = True
            entry["count_ignored"] = True
            result["terminated"] = True
            result["entries"].append(entry)
            break
        if code == ACMD_NONE:
            entry["invalid_terminator"] = True
            result["entries"].append(entry)
            result["blockers"].append(_blocker("ACMD_EVIDENCE", "invalid-terminator",
                                               raw_offset=pos, acmd_code=code))
            break

        movement = dispatch_map.get(code)
        if movement is not None:
            entry["movement_class"] = movement
        else:
            result["blockers"].append(_blocker("ACMD_EVIDENCE", "unknown-dispatch",
                                               raw_offset=pos, acmd_code=code))
        result["entries"].append(entry)
    else:
        result["blockers"].append(_blocker("ACMD_EVIDENCE", "excessive-entries",
                                           raw_offset=list_address + 4 * max_entries,
                                           max_entries=max_entries))
        raw_end = list_address + 4 * max_entries
    return _finish_list(script_raw, list_address, raw_end, result)


def _target_evidence(raw_target):
    """Return (target_id, target_kind, lookup, blocker), without runtime lookup."""
    if raw_target == 0xF1:
        return (None, "unknown", "special-talk-target-unresolved",
                _blocker("TARGET_EVIDENCE", "special-talk-target", raw_target=raw_target))
    if raw_target == 0xF2:
        return (None, "unknown", "special-move-code-0x30-lookup",
                _blocker("TARGET_EVIDENCE", "special-move-code-target", raw_target=raw_target))
    if 0x4000 <= raw_target < 0xC000:
        return (None, "unknown", "work-value-lookup",
                _blocker("TARGET_EVIDENCE", "indirect-work-target", raw_target=raw_target))
    # script_work.c:298-315 returns an immediate id when no work pointer exists;
    # scrcmd_fldmmdl.c:223-236 proves the lookup mechanism, not runtime existence/kind.
    return (None, "unknown", "direct-object-lookup",
            _blocker("TARGET_EVIDENCE", "direct-target-unresolved", raw_target=raw_target))


def _inventory(script_report, script_raw, *, dispatch_map=None):
    out = _base_report(script_report.get("zone", 398),
                       script_report.get("npc_index", 1),
                       script_report.get("expected_event_id", 2100))
    out.update({
        "event_id": script_report.get("event_id"),
        "script_status": script_report.get("status"),
        "script_blockers": script_report.get("blockers", []),
        "script_file_id": script_report.get("file_id"),
        "script_entry": script_report.get("entry"),
        "script_entry_offset": script_report.get("entry_offset"),
        "script_size": len(script_raw), "script_sha256": _sha(script_raw),
    })
    fatal = [blocker for blocker in out["script_blockers"]
             if blocker.get("code") != "conditional_heal"]
    if fatal:
        out["blockers"].append(_blocker("ACMD_EVIDENCE", "script-evidence",
                                        script_blockers=fatal))
        return _counts(out)

    for instruction in script_report.get("instructions", []):
        if instruction.get("op") != 100:
            continue
        offset = instruction.get("offset", -1)
        out["instruction_offsets"].append(offset)
        if (instruction.get("width") != 6
                or instruction.get("handler") != OP100_HANDLER
                or instruction.get("name") != OP100_NAME):
            out["blockers"].append(_blocker("ACMD_EVIDENCE", "invalid-op100-dispatch",
                                            instruction_offset=offset))
            continue
        try:
            operand = bytes.fromhex(instruction.get("operand", ""))
            parsed = parse_operand(operand, offset)
        except (AcmdError, TypeError, ValueError) as exc:
            out["blockers"].append(_blocker("ACMD_EVIDENCE", "invalid-operand",
                                            instruction_offset=offset, message=str(exc)))
            continue

        target_id, target_kind, lookup, target_blocker = _target_evidence(parsed["raw_target"])
        if parsed["raw_target"] not in out["target_ids"]:
            out["target_ids"].append(parsed["raw_target"])
        decoded = decode_list(script_raw, parsed["list_address"], dispatch_map=dispatch_map)
        record = dict(parsed)
        record.update(decoded)
        record.update({
            "target_id": target_id, "target_kind": target_kind,
            "target_lookup": lookup, "target_exists": None,
        })
        record["blockers"] = (([target_blocker] if target_blocker else [])
                              + decoded["blockers"])
        out["lists"].append(record)
        out["blockers"].extend(record["blockers"])

    classes = {item["movement_class"] for item in out["lists"]}
    if not out["blockers"] and out["lists"] and len(classes) == 1:
        out["movement_class"] = next(iter(classes))
    return _counts(out)


def inspect_acmd_lists(rom_path=g5rom.ROM_PATH, zone=398, npc_index=1, expected_event_id=2100):
    """Resolve one script entry and inventory its existing opcode-100 evidence."""
    out = _base_report(zone, npc_index, expected_event_id)
    rom = None
    try:
        script_report = g5scripts.inspect_zone_npc(rom_path, zone, npc_index, expected_event_id)
        out.update({
            "event_id": script_report.get("event_id"),
            "script_status": script_report.get("status"),
            "script_blockers": script_report.get("blockers", []),
            "script_file_id": script_report.get("file_id"),
            "script_entry": script_report.get("entry"),
            "script_entry_offset": script_report.get("entry_offset"),
            "script_size": script_report.get("script_size"),
            "script_sha256": script_report.get("script_sha256"),
        })
        fatal = [blocker for blocker in out["script_blockers"]
                 if blocker.get("code") != "conditional_heal"]
        if fatal:
            out["blockers"].append(_blocker("ACMD_EVIDENCE", "script-evidence",
                                            script_blockers=fatal))
            return _counts(out)

        rom = g5rom._Rom(rom_path)
        if rom.game_code != "IRAO":
            raise AcmdError("ROM is not Pokémon White IRAO")
        scripts = g5rom.narc(rom.file(rom.path(g5scripts.SCRIPT_ARCHIVE)))
        file_id = script_report["file_id"]
        if not 0 <= file_id < len(scripts):
            raise AcmdError("script file id outside archive")
        script_raw = scripts[file_id]
        if (len(script_raw) != script_report.get("script_size")
                or _sha(script_raw) != script_report.get("script_sha256")):
            raise AcmdError("selected script member hash/size mismatch")
        entry = g5scripts.script_entry(script_raw, script_report["entry"])
        if entry["offset"] != script_report.get("entry_offset"):
            raise AcmdError("selected script entry offset mismatch")
        return _inventory(script_report, script_raw, dispatch_map=PROVEN_DISPATCH)
    except (AcmdError, OSError, ValueError, KeyError, IndexError, TypeError, struct.error) as exc:
        out["blockers"].append(_blocker("ACMD_EVIDENCE", "script-evidence", message=str(exc)))
        return _counts(out)
    finally:
        if rom is not None:
            rom.f.close()
