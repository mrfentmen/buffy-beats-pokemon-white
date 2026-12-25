"""Bounded, read-only White move-proc linkage evidence.

The report proves only the ov010 literal -> ov021 pointer-array slot ->
five-word MmdlMoveProcList chain. Proc-list word zero is metadata, not a lookup
or call-chain validity gate. Handler pointers are normalized by clearing the
Thumb bit; handler bodies are not executed or classified here.

Only proven slot 15 is accepted; other move codes fail before ROM open.
Position-static behavior is deliberately unknown. Fixed-direction proc bodies
alone cannot prove it because ACMD, event-type procs, and reposition paths are
independent. Consequently static_move_code_authorized is always False and every
report carries POSITION_EVIDENCE. No whitelist or g5centers default is changed.
"""

import hashlib
import struct

import g5rom
import g5scripts

GETTER_ADDRESS = 0x0216E420
LDR_ADDRESS = 0x0216E422
LDR_OPCODE = 0x4801
LITERAL_ADDRESS = 0x0216E428
PROC_WORD_COUNT = 5
PROC_SIZE = PROC_WORD_COUNT * 4
HANDLER_ROLES = ("init", "move", "remove", "recover")
POSITION_MESSAGE = (
    "Proc linkage and fixed-direction proc bodies alone do not prove "
    "position-static behavior; ACMD, event-type procs, and reposition paths "
    "are independent and were not evaluated"
)


class _ReportError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.blocker = _blocker(code, message, **details)


def _blocker(code, message, **details):
    return {"code": code, "message": message, **details}


def _new_report(move_code):
    return {
        "move_code": move_code,
        "getter_address": GETTER_ADDRESS,
        "instruction_address": LDR_ADDRESS,
        "instruction": None,
        "literal_address": None,
        "table_base": None,
        "entry_address": None,
        "proc_pointer": None,
        "raw_words": [],
        "normalized_handler_pointers": {},
        "linkage_valid": False,
        "word0_matches_move_code": None,
        "position_static": None,
        "static_move_code_authorized": False,
        "blockers": [],
    }


def _record_raw(report, name, raw):
    report[name + "_raw_hex"] = raw.hex()
    report[name + "_sha256"] = hashlib.sha256(raw).hexdigest()


def _read_checked(stage, image, base, address, size):
    """Range-check one virtual read, then reuse the strict overlay reader."""
    if type(base) is not int or not isinstance(image, (bytes, bytearray)):
        raise _ReportError(stage + "_RANGE", "invalid overlay image or base")
    end = base + len(image)
    details = {"address": address, "size": size, "overlay_base": base,
               "overlay_size": len(image)}
    if type(address) is not int or address < base or address >= end:
        raise _ReportError(stage + "_RANGE", "virtual address is outside its overlay", **details)
    if type(size) is not int or size <= 0 or address + size > end:
        raise _ReportError(stage + "_TRUNCATED", "virtual read exceeds its overlay", **details)
    raw = g5scripts._read_virtual(image, base, address, size)
    if len(raw) != size:
        raise _ReportError(stage + "_LENGTH", "virtual read returned the wrong length", **details)
    return raw


def _inspect_linkage(move_code, overlay10, overlay21, report):
    image10, base10 = overlay10
    image21, base21 = overlay21

    instruction_raw = _read_checked("INSTRUCTION", image10, base10, LDR_ADDRESS, 2)
    _record_raw(report, "instruction", instruction_raw)
    instruction = struct.unpack("<H", instruction_raw)[0]
    report["instruction"] = instruction
    if instruction != LDR_OPCODE:
        raise _ReportError("LDR_OPCODE", "unexpected getter LDR opcode",
                           expected=LDR_OPCODE, actual=instruction)

    literal_address = ((LDR_ADDRESS + 4) & ~3) + (instruction & 0xFF) * 4
    report["literal_address"] = literal_address
    if literal_address != LITERAL_ADDRESS:
        raise _ReportError("LDR_LITERAL", "LDR literal does not match the proven site",
                           expected=LITERAL_ADDRESS, actual=literal_address)
    literal_raw = _read_checked("LITERAL", image10, base10, literal_address, 4)
    _record_raw(report, "literal", literal_raw)
    table_base = struct.unpack("<I", literal_raw)[0]
    report["table_base"] = table_base

    entry_address = table_base + 4 * move_code
    report["entry_address"] = entry_address
    entry_raw = _read_checked("ENTRY", image21, base21, entry_address, 4)
    _record_raw(report, "entry", entry_raw)
    proc_pointer = struct.unpack("<I", entry_raw)[0]
    report["proc_pointer"] = proc_pointer

    proc_raw = _read_checked("PROC", image21, base21, proc_pointer, PROC_SIZE)
    _record_raw(report, "proc", proc_raw)
    if len(proc_raw) != PROC_SIZE:
        raise _ReportError("PROC_LENGTH", "MmdlMoveProcList must contain exactly five words",
                           expected=PROC_SIZE, actual=len(proc_raw))
    words = list(struct.unpack("<5I", proc_raw))
    report["raw_words"] = words
    report["normalized_handler_pointers"] = {
        role: word & 0xFFFFFFFE for role, word in zip(HANDLER_ROLES, words[1:])
    }
    report["word0_matches_move_code"] = words[0] == move_code
    report["linkage_valid"] = True


def inspect_move_code(move_code=15, rom_path=g5rom.ROM_PATH):
    """Return bounded offline linkage evidence; all failures fail closed."""
    report = _new_report(move_code)
    rom = None
    try:
        if type(move_code) is not int or not 0 <= move_code <= 0xFFFF:
            raise _ReportError("INVALID_MOVE_CODE",
                               "move_code must be an integer from 0 through 65535")
        if move_code != 15:
            raise _ReportError("UNSUPPORTED_MOVE_CODE",
                               "only proven move-code slot 15 is supported", actual=move_code)
        rom = g5rom._Rom(rom_path)
        if rom.game_code != "IRAO":
            raise _ReportError("ROM_GAME_CODE", "ROM is not Pokémon White IRAO",
                               actual=rom.game_code)
        overlay10 = g5scripts._load_overlay(rom, 10)
        overlay21 = g5scripts._load_overlay(rom, 21)
        _inspect_linkage(move_code, overlay10, overlay21, report)
    except _ReportError as exc:
        report["blockers"].append(exc.blocker)
    except (g5scripts.EvidenceError, ValueError, KeyError, IndexError,
            OSError, struct.error, TypeError) as exc:
        report["blockers"].append(_blocker("EVIDENCE_ERROR", str(exc)))
    finally:
        if rom is not None:
            rom.f.close()
    report["blockers"].append(_blocker("POSITION_EVIDENCE", POSITION_MESSAGE))
    return report
