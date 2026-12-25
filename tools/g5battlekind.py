"""Fail-closed wild/trainer classification for Pokémon White IRAO.

The reader accepts only an injected object with ``bytes(address, size)``.  It
never opens an emulator, MCP session, ROM, screenshot, or input device.  No
species, encounter table, message, OCR, or event ``isScripted`` flag is used.

The chain is the matched White chain, not gen5ram.battle_state()::

    gBtlvEff @ 0x0220AF40 -> BtlvEff
      +0x1e4 -> BtlMain
        +0x00 -> BattleSetupParam (0xf0 bytes)
        +0x04 -> BtlvCore; core+0x00 must point back to BtlMain
        core+0x180 -> BtlvAuxView
          +0x9c/+0xa0 -> core/main backlinks
          +0xb0 -> BtlvInput; input+0x58 must be a known screen

BattleSetupParam.competitor is 0 for SetupWild, 1 for SetupTrainerBase, and
2 after BTL_SETUP_ChangeToSubway.  Only local modes 0, 1, and 2 are classified;
link mode 3, demo mode 4, replay/owned slots, and unknown states are
unsupported.  Trainer IDs come from trainerData[] and are cross-checked against
the independent BtlMain trainer-slot copies.  Thus a scripted wild battle is
still wild, while a scripted/local trainer battle is trainer.

Final outcome bytes are read independently from BattleSetupParam.outcome at
+0x8c.  BtlMain.outcome at +0x444 is used only to arbitrate the matched
BTL_MAIN_JudgeResult branches; it is never substituted for the setup value.
A final value also requires the matched post-JudgeResult BtlServer handler at
main+0x08/server+0x00, with server+0x0c pointing back to main.  This rejects
the InitCommon victory default (1) and stale setup values as final.  In
particular, this module does not call or trust gen5ram.battle_state()["outcome"].

Offset evidence is from /tmp/aletheia matched C and matched_white records.
No unproven derived offset is used.  The root address is White address evidence
from gen5ram/ROM overlay 94, rather than a matched_white function record.  The
conservative resultValue[0] <= 6 check is a derived bound, not a live-verified
capture-vector claim; larger values fail closed.  Actual live chain and outcome
transitions remain unverified until captured on hardware/emulator evidence.
"""

import struct

RAM_BASE = 0x02000000
RAM_SIZE = 0x400000
BATTLE_EFFECT_GLOBAL = 0x0220AF40

# Read spans needed by the typed chain.  EFFECT_CHAIN_SIZE ends after the
# battle pointer; it is deliberately not presented as sizeof(BtlvEff).
EFFECT_CHAIN_SIZE = 0x1E8
MAIN_SIZE = 0x474
SETUP_SIZE = 0xF0
CORE_SIZE = 0x188
AUX_SIZE = 0xB4
INPUT_SIZE = 0x2E0
SERVER_SIZE = 0x10
TRAINER_DATA_SIZE = 0x28
MAIN_TRAINER_SLOT_SIZE = 0x28

EFFECT_MODE_OFFSET = 0x1BC
EFFECT_COMPETITOR_OFFSET = 0x1C0
EFFECT_MULTI_OFFSET = 0x1DC
EFFECT_BATTLE_OFFSET = 0x1E4
MAIN_SETUP_OFFSET = 0x00
MAIN_CORE_OFFSET = 0x04
MAIN_SERVER_OFFSET = 0x08
MAIN_TRAINERS_OFFSET = 0x20
MAIN_OUTCOME_OFFSET = 0x444
MAIN_ESCAPED_COUNT_OFFSET = 0x448
MAIN_ESCAPED_IDS_OFFSET = 0x44C
MAIN_OWN_CLIENT_OFFSET = 0x46C
MAIN_FLAGS_OFFSET = 0x473
CORE_CONTEXT_OFFSET = 0x00
CORE_AUX_OFFSET = 0x180
AUX_CORE_OFFSET = 0x9C
AUX_MAIN_OFFSET = 0xA0
AUX_INPUT_OFFSET = 0xB0
INPUT_SCREEN_OFFSET = 0x58
SERVER_HANDLER_OFFSET = 0x00
SERVER_MAIN_OFFSET = 0x0C
SETUP_COMPETITOR_OFFSET = 0x00
SETUP_RULE_OFFSET = 0x04
SETUP_NET_HANDLE_OFFSET = 0x1C
SETUP_COMM_POS_OFFSET = 0x20
SETUP_NET_ID_OFFSET = 0x21
SETUP_MULTI_MODE_OFFSET = 0x22
SETUP_OWNS_SLOTS_OFFSET = 0x23
SETUP_TRAINER_DATA_OFFSET = 0x48
SETUP_OUTCOME_OFFSET = 0x8C
SETUP_RESULT_VALUE_OFFSET = 0x90
TRAINER_ID_OFFSET = 0x00
TRAINER_TYPE_OFFSET = 0x04
MAIN_TRAINER_TYPE_OFFSET = 0x08
MAIN_TRAINER_ID_OFFSET = 0x0A

COMPETITOR_WILD = 0
COMPETITOR_TRAINER = 1
COMPETITOR_SUBWAY = 2
COMPETITOR_LINK = 3
COMPETITOR_DEMO = 4
MAIN_OUTCOME_PENDING = 7
RESULT_VALUE_NO_CAPTURE = 6
CLIENT_ID_NONE = 4
TRAINER_ID_MAX = 0xFFFE  # u16 copy bound; not a claim about every ROM table.

# Normalized White Thumb handler addresses.  SelectEnding calls JudgeResult
# before installing any of these post-result handlers.
BTL_SERVER_STEP_SELECT_COMMANDS = 0x021BACCC
BTL_SERVER_STEP_WAIT_END = 0x021BB340
BTL_SERVER_STEP_SEND_WILD_WIN = 0x021BB388
BTL_SERVER_STEP_SEND_WILD_LOSE_OR_DRAW = 0x021BB3D0
BTL_SERVER_STEP_SEND_COMM_RESULT = 0x021BB418
BTL_SERVER_STEP_SEND_TRAINER_RESULT = 0x021BB45C
BTL_SERVER_STEP_SEND_SUBWAY_RESULT = 0x021BB4A4
POST_JUDGE_RESULT_HANDLERS = frozenset((
    BTL_SERVER_STEP_WAIT_END,
    BTL_SERVER_STEP_SEND_WILD_WIN,
    BTL_SERVER_STEP_SEND_WILD_LOSE_OR_DRAW,
    BTL_SERVER_STEP_SEND_COMM_RESULT,
    BTL_SERVER_STEP_SEND_TRAINER_RESULT,
    BTL_SERVER_STEP_SEND_SUBWAY_RESULT,
))

OUTCOME_NAMES = {
    0: "DEFEAT",
    1: "VICTORY",
    2: "DRAW",
    3: "FLEE",
    4: "FLEE_FOE",
    5: "CAPTURE",
    6: "COMM_ERROR",
}

# White addresses are the EXACT matched_white addresses, not Black addresses.
WHITE_MATCHED_ADDRESSES = {
    "BTL_SETUP_Create": 0x02013090,
    "BTL_SETUP_SetTrainer": 0x02013284,
    "BTL_SETUP_InitCommon": 0x02013360,
    "BTL_SETUP_SetupWild": 0x0201347C,
    "BTL_SETUP_SetupTrainerBase": 0x020134F4,
    "BTL_SETUP_ChangeToSubway": 0x0201394C,
    "BTL_MAIN_ProcInit": 0x021B6120,
    "BTL_MAIN_JudgeResult": 0x021BA56C,
    "BTL_MAIN_InitFirstTwoTrainerSlots": 0x021B6A1C,
    "BTL_MAIN_IsSameTeamClient": 0x021B904C,
    "BTL_TRAINER_SLOT_InitPlayer": 0x021B9E58,
    "BTL_TRAINER_SLOT_InitFromData": 0x021B9E9C,
    "BTL_MAIN_GetTrainerId": 0x021BA024,
    "BTL_MAIN_GetTrainerType": 0x021BA040,
    "BTL_CLIENT_SET_Clear": 0x021D8250,
    "BTL_CLIENT_SET_JudgeResult": 0x021D8290,
    "BTL_SERVER_Create": 0x021BA9E8,
    "BTL_SERVER_StepSelectCommands": 0x021BACCC,
    "BTL_SERVER_StepSelectEnding": 0x021BB2A0,
    "BTL_SERVER_StepWaitEnd": 0x021BB340,
    "BTL_SERVER_StepSendWildWin": 0x021BB388,
    "BTL_SERVER_StepSendWildLoseOrDraw": 0x021BB3D0,
    "BTL_SERVER_StepSendCommResult": 0x021BB418,
    "BTL_SERVER_StepSendTrainerResult": 0x021BB45C,
    "BTL_SERVER_StepSendSubwayResult": 0x021BB4A4,
    "BTLV_EFFECT_CreateSetupFromBattleMain": 0x021F747C,
    "BTLV_EFFECT_GetBattleMain": 0x021F8774,
    "FIELD_ENCOUNT_SetupWildBattle": 0x021AA4B0,
    "FIELD_ENCOUNT_SetupTrainerBattle": 0x021AA5EC,
    "EVENT_BATTLE_CreateEncounterTask": 0x0216E838,
    "FLD_BTL_INST_TOOL_CreateBtlSetup": 0x021681E8,
}

OFFSET_PROOFS = {
    "gBtlvEff root 0x0220af40": "gen5ram White constant and ROM ov94 boundary; no matched_white function record; live root unverified",
    "BtlvEff.setup.battle+0x1e4": "matched ov094 BTLV_EFFECT_GetBattleMain; White 0x021F8774",
    "BtlMain.setup+0x00": "matched ov093 BTL_MAIN_ProcInit; White 0x021B6120",
    "BtlMain.viewCore+0x04": "matched ov093 BtlMain layout and ProcInit",
    "BtlMain.server+0x08": "matched ov093 BtlMain layout and local setup tasks",
    "BtlServer.handler+0x00/main+0x0c": "matched ov093 BtlServer layout/Create/SetHandler",
    "post-JudgeResult server handlers": "matched ov093 StepSelectEnding; White 0x021BB2A0",
    "BtlvCore.context+0x00/auxView+0x180": "matched ov093 BTLV_CORE_Create",
    "BtlvAuxView.core+0x9c/main+0xa0/input+0xb0": "matched ov095 BTLV_SCD_Create/CreateInput",
    "BtlvInput.screen+0x58": "matched ov094 BtlvInput layout",
    "BattleSetupParam.trainerData+0x48": "matched arm9 BTL_SETUP_SetTrainer; White 0x02013284",
    "BattleTrainerData.id+0x00/type+0x04": "matched arm9 BTL_SETUP_CreateTrainerData/SetTrainer",
    "BtlMain.trainers+0x20/handle+0x00/type+0x08/id+0x0a": "matched ov093 trainer accessors/InitPlayer/InitFromData; White 0x021B9E58/0x021B9E9C/0x021BA024/0x021BA040",
    "BattleSetupParam.outcome+0x8c": "matched arm9 InitCommon and ov093 JudgeResult; White 0x021BA56C",
    "BattleSetupParam.resultValue+0x90": "matched ov093 ProcInit/JudgeResult",
    "BtlMain.outcome+0x444/escaped+0x448/ownClient+0x46c": "matched ov093 ProcInit/JudgeResult; client-set White 0x021D8250/0x021D8290",
}
UNPROVEN_DERIVED_OFFSETS = {}


class EvidenceError(ValueError):
    """Malformed, inconsistent, or unproven battle evidence."""

    def __init__(self, message, evidence=None):
        super().__init__(message)
        self.evidence = dict(evidence or {})


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _u32(raw, offset):
    return struct.unpack_from("<I", raw, offset)[0]


def _s32(raw, offset):
    return struct.unpack_from("<i", raw, offset)[0]


def _valid_range(address, size):
    return (type(address) is int and type(size) is int and size > 0 and
            address >= RAM_BASE and address + size <= RAM_BASE + RAM_SIZE)


def _pointer(value, size, label):
    if type(value) is not int or value == 0:
        raise EvidenceError("null or non-integer %s pointer %r" % (label, value))
    if value & 3 or not _valid_range(value, size):
        raise EvidenceError("invalid %s pointer %#x/%#x" % (label, value, size))
    return value


def _read(ram, address, size, label):
    if not _valid_range(address, size):
        raise EvidenceError("invalid %s RAM range %r/%r" % (label, address, size))
    try:
        raw = ram.bytes(address, size)
    except Exception as exc:
        raise EvidenceError("unreadable %s at %#x/%#x: %s" %
                            (label, address, size, exc)) from exc
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise EvidenceError("non-bytes %s read at %#x" % (label, address))
    if len(raw) != size:
        raise EvidenceError("short %s read at %#x: got %d, expected %d" %
                            (label, address, len(raw), size))
    return bytes(raw)


def _read_ptr(ram, value, size, label):
    address = _pointer(value, size, label)
    return _read(ram, address, size, label)


def decode_battle_outcome(raw):
    """Decode exactly four little-endian bytes from setup+0x8c, independently."""
    if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) != 4:
        raise EvidenceError("final battle outcome must be four RAM bytes")
    value = struct.unpack("<I", bytes(raw))[0]
    if value not in OUTCOME_NAMES:
        raise EvidenceError("invalid final battle outcome %d; expected integer 0..6" % value)
    return value


def _resolve_chain(ram, effect_global):
    evidence = {"effect_global": effect_global, "pointers": {}}
    try:
        effect_global = _pointer(effect_global, 4, "gBtlvEff root")
        evidence["effect_global"] = effect_global
        effect = _u32(_read(ram, effect_global, 4, "gBtlvEff root"), 0)
        evidence["effect"] = effect
        evidence["pointers"]["gBtlvEff"] = effect
        effect_raw = _read_ptr(ram, effect, EFFECT_CHAIN_SIZE, "gBtlvEff object")

        main = _u32(effect_raw, EFFECT_BATTLE_OFFSET)
        evidence["main"] = main
        evidence["pointers"]["BtlMain"] = main
        main_raw = _read_ptr(ram, main, MAIN_SIZE, "BtlMain")

        setup = _u32(main_raw, MAIN_SETUP_OFFSET)
        core = _u32(main_raw, MAIN_CORE_OFFSET)
        server = _u32(main_raw, MAIN_SERVER_OFFSET)
        evidence.update(setup=setup, core=core, server=server)
        evidence["pointers"].update(BattleSetupParam=setup, BtlvCore=core, BtlServer=server)
        setup_raw = _read_ptr(ram, setup, SETUP_SIZE, "BattleSetupParam")
        core_raw = _read_ptr(ram, core, CORE_SIZE, "BtlvCore")
        server_raw = _read_ptr(ram, server, SERVER_SIZE, "BtlServer")
        if _u32(core_raw, CORE_CONTEXT_OFFSET) != main:
            raise EvidenceError("BtlvCore.context does not point back to BtlMain")
        if _u32(server_raw, SERVER_MAIN_OFFSET) != main:
            raise EvidenceError("BtlServer.main does not point back to BtlMain")
        handler_raw = _u32(server_raw, SERVER_HANDLER_OFFSET)
        handler = handler_raw & ~1
        if not handler_raw & 1 or not _valid_range(handler, 1):
            raise EvidenceError("invalid BtlServer.handler %#x; expected a White Thumb RAM address" %
                                handler_raw)
        evidence.update(server_handler_raw=handler_raw, server_handler=handler,
                        server_handler_address=server + SERVER_HANDLER_OFFSET)

        aux = _u32(core_raw, CORE_AUX_OFFSET)
        evidence["aux"] = aux
        evidence["pointers"]["BtlvAuxView"] = aux
        aux_raw = _read_ptr(ram, aux, AUX_SIZE, "BtlvAuxView")
        if _u32(aux_raw, AUX_CORE_OFFSET) != core:
            raise EvidenceError("BtlvAuxView.core does not point back to BtlvCore")
        if _u32(aux_raw, AUX_MAIN_OFFSET) != main:
            raise EvidenceError("BtlvAuxView.mainModule does not point back to BtlMain")

        input_address = _u32(aux_raw, AUX_INPUT_OFFSET)
        evidence["input"] = input_address
        evidence["pointers"]["BtlvInput"] = input_address
        input_raw = _read_ptr(ram, input_address, INPUT_SIZE, "BtlvInput")
        screen = _s32(input_raw, INPUT_SCREEN_OFFSET)
        if screen not in range(7):
            raise EvidenceError("invalid BtlvInput.screen %d; expected 0..6" % screen)

        competitor = _u32(setup_raw, SETUP_COMPETITOR_OFFSET)
        rule = _u32(setup_raw, SETUP_RULE_OFFSET)
        multi_mode = setup_raw[SETUP_MULTI_MODE_OFFSET]
        if competitor > COMPETITOR_DEMO:
            raise EvidenceError("invalid BattleSetupParam.competitor %d" % competitor)
        if rule > 3:
            raise EvidenceError("invalid BattleSetupParam.rule %d" % rule)
        if multi_mode > 4:
            raise EvidenceError("invalid BattleSetupParam.multiMode %d" % multi_mode)
        if main_raw[MAIN_OWN_CLIENT_OFFSET] > 3:
            raise EvidenceError("invalid BtlMain.ownClientId %d" %
                                main_raw[MAIN_OWN_CLIENT_OFFSET])
        if _u32(effect_raw, EFFECT_MODE_OFFSET) != rule:
            raise EvidenceError("BtlvEff.setup.mode contradicts BattleSetupParam.rule")
        if _u32(effect_raw, EFFECT_COMPETITOR_OFFSET) != competitor:
            raise EvidenceError("BtlvEff.setup.competitor contradicts BattleSetupParam.competitor")
        if _u32(effect_raw, EFFECT_MULTI_OFFSET) != int(bool(multi_mode)):
            raise EvidenceError("BtlvEff.setup.isMultiMode contradicts BattleSetupParam.multiMode")

        evidence.update(
            competitor=competitor, rule=rule, multi_mode=multi_mode, screen=screen,
            setup_outcome_address=setup + SETUP_OUTCOME_OFFSET,
            main_outcome_address=main + MAIN_OUTCOME_OFFSET,
            trainer_data_addresses=[setup + SETUP_TRAINER_DATA_OFFSET + i * 4
                                    for i in range(4)],
            main_trainer_addresses=[main + MAIN_TRAINERS_OFFSET + i * MAIN_TRAINER_SLOT_SIZE
                                    for i in range(4)],
        )
        return {
            "valid": True, "effect": effect, "effect_raw": effect_raw,
            "main": main, "main_raw": main_raw, "setup": setup, "setup_raw": setup_raw,
            "core": core, "core_raw": core_raw, "server": server,
            "server_raw": server_raw, "server_handler": handler,
            "aux": aux, "aux_raw": aux_raw, "input": input_address, "input_raw": input_raw,
            "competitor": competitor, "rule": rule, "multi_mode": multi_mode,
            "evidence": evidence,
        }
    except EvidenceError as exc:
        exc.evidence = {**evidence, **exc.evidence}
        raise
    except Exception as exc:
        raise EvidenceError("malformed battle pointer chain: %s" % exc, evidence) from exc


def resolve_battle_setup(ram, effect_global=BATTLE_EFFECT_GLOBAL):
    """Return a sanitized validated chain, or ``{valid: False, blocker: ...}``."""
    try:
        chain = _resolve_chain(ram, effect_global)
    except EvidenceError as exc:
        return {"valid": False, "blocker": str(exc), "evidence": exc.evidence}
    return {
        "valid": True, "blocker": None,
        "effect": chain["effect"], "main": chain["main"], "setup": chain["setup"],
        "setup_address": chain["setup"], "core": chain["core"], "aux": chain["aux"],
        "server": chain["server"], "server_handler": chain["server_handler"],
        "input": chain["input"], "competitor": chain["competitor"],
        "rule": chain["rule"], "multi_mode": chain["multi_mode"],
        "evidence": chain["evidence"],
    }


def _trainer_rows(chain, rows):
    setup_raw, main_raw = chain["setup_raw"], chain["main_raw"]
    for slot in range(4):
        pointer = _u32(setup_raw, SETUP_TRAINER_DATA_OFFSET + slot * 4)
        main_address = chain["main"] + MAIN_TRAINERS_OFFSET + slot * MAIN_TRAINER_SLOT_SIZE
        row = {
            "slot": slot, "setup_pointer": pointer, "main_address": main_address,
            "main_handle": _u32(main_raw, MAIN_TRAINERS_OFFSET + slot * MAIN_TRAINER_SLOT_SIZE),
            "main_type": _u16(main_raw, MAIN_TRAINERS_OFFSET + slot * MAIN_TRAINER_SLOT_SIZE +
                              MAIN_TRAINER_TYPE_OFFSET),
            "main_id": _u16(main_raw, MAIN_TRAINERS_OFFSET + slot * MAIN_TRAINER_SLOT_SIZE +
                            MAIN_TRAINER_ID_OFFSET),
            "setup_id": None, "setup_type": None,
            "trainer_id_address": None, "trainer_kind_address": None,
            "main_trainer_id_address": main_address + MAIN_TRAINER_ID_OFFSET,
            "main_trainer_kind_address": main_address + MAIN_TRAINER_TYPE_OFFSET,
        }
        if pointer:
            raw = _read_ptr(chain["ram"], pointer, TRAINER_DATA_SIZE,
                            "BattleTrainerData[%d]" % slot)
            row.update(
                setup_id=_u32(raw, TRAINER_ID_OFFSET),
                setup_type=_u32(raw, TRAINER_TYPE_OFFSET),
                trainer_id_address=pointer + TRAINER_ID_OFFSET,
                trainer_kind_address=pointer + TRAINER_TYPE_OFFSET,
            )
        rows.append(row)


def _trainer_id_error(value, slot):
    if value == 0:
        return "sentinel trainerId 0 in slot %d" % slot
    if value in (0xFFFF, 0xFFFFFFFF):
        return "sentinel trainerId %#x in slot %d" % (value, slot)
    if type(value) is not int or not 1 <= value <= TRAINER_ID_MAX:
        return "trainerId %r in slot %d outside 1..%d (u16 copy bound)" % (
            value, slot, TRAINER_ID_MAX)
    return None


def _classify_local(chain, rows):
    setup_raw, main_raw = chain["setup_raw"], chain["main_raw"]
    competitor = chain["competitor"]
    multi_mode = chain["multi_mode"]
    net_handle = _u32(setup_raw, SETUP_NET_HANDLE_OFFSET)
    comm_pos = setup_raw[SETUP_COMM_POS_OFFSET]
    net_id = setup_raw[SETUP_NET_ID_OFFSET]
    owns_slots = setup_raw[SETUP_OWNS_SLOTS_OFFSET]
    own_client = main_raw[MAIN_OWN_CLIENT_OFFSET]

    if competitor not in (COMPETITOR_WILD, COMPETITOR_TRAINER, COMPETITOR_SUBWAY):
        raise EvidenceError("competitor %d is link/demo/undefined; only local wild/trainer modes are supported" %
                            competitor)
    if net_handle or comm_pos or net_id or own_client:
        raise EvidenceError("non-local battle state (netHandle=%#x commPos=%d netId=%d ownClient=%d)" %
                            (net_handle, comm_pos, net_id, own_client))
    if owns_slots:
        raise EvidenceError("owned/replay BattleSetupParam slots are not proven for classification")
    if competitor == COMPETITOR_WILD and (multi_mode != 0 or chain["rule"] not in (0, 1)):
        raise EvidenceError("wild competitor with unsupported rule/multiMode %d/%d" %
                            (chain["rule"], multi_mode))
    if competitor != COMPETITOR_WILD and multi_mode not in (0, 1, 2, 3, 4):
        raise EvidenceError("trainer multiMode %d is link/undefined, not a proven local trainer layout" %
                            multi_mode)
    if competitor != COMPETITOR_WILD and multi_mode != 0 and chain["rule"] != 1:
        raise EvidenceError("trainer multiMode %d requires double rule 1, got %d" %
                            (multi_mode, chain["rule"]))

    _trainer_rows(chain, rows)
    for row in rows:
        slot = row["slot"]
        setup_id, setup_type = row["setup_id"], row["setup_type"]
        if setup_id is not None:
            error = _trainer_id_error(setup_id, slot) if setup_id else None
            if setup_id and error:
                raise EvidenceError(error)
            if setup_type is not None and not 0 <= setup_type <= 0xFFFF:
                raise EvidenceError("trainerType %#x in slot %d exceeds u16 copy" %
                                    (setup_type, slot))
            if not setup_id and setup_type:
                raise EvidenceError("zero trainerId with nonzero trainerType in slot %d" % slot)

        if slot == 0:
            if setup_id:
                raise EvidenceError("player slot 0 unexpectedly has trainerId %d" % setup_id)
            if row["main_id"]:
                raise EvidenceError("player slot 0 has nonzero main trainerId")
            if row["main_type"] not in (0, 1):
                raise EvidenceError("player slot 0 trainerType %d is not a gender flag" %
                                    row["main_type"])
            _pointer(row["main_handle"], 1, "BtlMain player handle")
            continue

        if setup_id:
            if row["main_handle"] != 0:
                raise EvidenceError("trainer slot %d has a player handle despite NPC trainerData" % slot)
            if row["main_id"] != setup_id or row["main_type"] != setup_type:
                raise EvidenceError("trainer slot %d setup/main ID or kind mismatch" % slot)
        else:
            if row["main_id"] or row["main_type"] or row["main_handle"]:
                raise EvidenceError("empty trainer slot %d has contradictory BtlMain state" % slot)

    if competitor == COMPETITOR_WILD:
        for row in rows[1:]:
            if row["setup_id"]:
                raise EvidenceError("wild battle has nonzero trainerId %d in slot %d" %
                                    (row["setup_id"], row["slot"]))
        return "wild", None

    required = {1} if multi_mode == 0 else ({1, 3} if multi_mode == 4 else {1, 2, 3})
    for row in rows[1:]:
        slot = row["slot"]
        if slot in required and not row["setup_id"]:
            raise EvidenceError("trainer competitor %d lacks nonzero trainerId in required slot %d" %
                                (competitor, slot))
        if slot not in required and row["setup_id"]:
            raise EvidenceError("unexpected trainerId %d in slot %d for multiMode %d" %
                                (row["setup_id"], slot, multi_mode))
    return "trainer", rows[1]


def _escaped_clients(chain):
    raw = chain["main_raw"]
    count = _u32(raw, MAIN_ESCAPED_COUNT_OFFSET)
    ids = list(raw[MAIN_ESCAPED_IDS_OFFSET:MAIN_ESCAPED_IDS_OFFSET + 4])
    if count > 4 or any(value > CLIENT_ID_NONE for value in ids):
        raise EvidenceError("invalid escaped-client set count/IDs %d/%r" % (count, ids))
    if any(value == CLIENT_ID_NONE for value in ids[:count]) or any(
            value != CLIENT_ID_NONE for value in ids[count:]):
        raise EvidenceError("escaped-client count does not match its packed IDs")
    if len(set(ids[:count])) != count:
        raise EvidenceError("duplicate client ID in escaped-client set")
    return count, ids


def _escape_outcome(ids, count, own_client, competitor):
    friend = False
    foe = False
    for client in ids[:count]:
        if client == own_client or client == ((own_client + 2) & 3):
            friend = True
        else:
            foe = True
    if friend and foe:
        return 3 if competitor <= 1 else 2
    return 3 if friend else 4


def _allowed_final_handlers(chain, outcome):
    """Handlers reachable after StepSelectEnding judged this exact result."""
    competitor = chain["competitor"]
    wait_end = frozenset((BTL_SERVER_STEP_WAIT_END,))
    if competitor == COMPETITOR_WILD:
        if outcome == 1:
            return frozenset((BTL_SERVER_STEP_SEND_WILD_WIN, BTL_SERVER_STEP_WAIT_END))
        if outcome in (0, 2):
            return frozenset((BTL_SERVER_STEP_SEND_WILD_LOSE_OR_DRAW,
                              BTL_SERVER_STEP_WAIT_END))
        return wait_end
    if competitor == COMPETITOR_TRAINER:
        return frozenset((BTL_SERVER_STEP_SEND_TRAINER_RESULT, BTL_SERVER_STEP_WAIT_END))
    if competitor == COMPETITOR_SUBWAY:
        if chain["setup_raw"][SETUP_COMM_POS_OFFSET] == 0:
            return frozenset((BTL_SERVER_STEP_SEND_SUBWAY_RESULT, BTL_SERVER_STEP_WAIT_END))
        return frozenset((BTL_SERVER_STEP_SEND_SUBWAY_RESULT,))
    if competitor == COMPETITOR_LINK:
        return frozenset((BTL_SERVER_STEP_SEND_COMM_RESULT,))
    return wait_end  # Demo competitor 4 takes StepSelectEnding's default branch.


def _outcome_state(chain):
    setup_raw, main_raw = chain["setup_raw"], chain["main_raw"]
    setup_outcome = decode_battle_outcome(
        setup_raw[SETUP_OUTCOME_OFFSET:SETUP_OUTCOME_OFFSET + 4])
    main_outcome = _u32(main_raw, MAIN_OUTCOME_OFFSET)
    if main_outcome > MAIN_OUTCOME_PENDING:
        raise EvidenceError("invalid BtlMain.outcome %d; expected 0..7" % main_outcome)
    result_value = setup_raw[SETUP_RESULT_VALUE_OFFSET]
    if result_value > RESULT_VALUE_NO_CAPTURE:
        raise EvidenceError("resultValue[0] %d exceeds derived 0..6 bound; capture vector unproven" %
                            result_value)
    escaped_count, escaped_ids = _escaped_clients(chain)
    comm_lost = bool(main_raw[MAIN_FLAGS_OFFSET] & 1)
    competitor = chain["competitor"]
    own_client = main_raw[MAIN_OWN_CLIENT_OFFSET]
    state = {
        "setup_outcome": setup_outcome, "main_outcome": main_outcome,
        "result_value": result_value, "escaped_count": escaped_count,
        "escaped_ids": escaped_ids, "comm_lost": comm_lost,
        "server_handler": chain["server_handler"], "finality_handler": None,
        "status": "pending", "outcome": None, "outcome_raw": None,
        "blocker": "final outcome has not been written by BTL_MAIN_JudgeResult",
        "branch": "pending",
    }

    # This is the exact branch order in matched BTL_MAIN_JudgeResult.
    if competitor == COMPETITOR_DEMO:
        branch, expected = "demo", 1
    elif comm_lost:
        branch, expected = "comm_error", 6
    elif result_value != RESULT_VALUE_NO_CAPTURE:
        branch, expected = "capture", 5
    elif escaped_count:
        branch, expected = "escape", _escape_outcome(
            escaped_ids, escaped_count, own_client, competitor)
    else:
        branch, expected = "main", None
    state["branch"] = branch

    if branch == "main":
        if main_outcome == MAIN_OUTCOME_PENDING:
            if setup_outcome != 1:
                raise EvidenceError("BtlMain outcome is pending but setup outcome is %d, not initial 1" %
                                    setup_outcome)
            return state
        if setup_outcome != main_outcome:
            raise EvidenceError("final setup/main outcome mismatch %d/%d" %
                                (setup_outcome, main_outcome))
    else:
        # A special branch can override main+0x444.  Setup value 1 remains the
        # InitCommon default until JudgeResult writes it, even if main was set early.
        if setup_outcome == 1 and expected != 1:
            return state
        if setup_outcome != expected:
            raise EvidenceError("%s branch requires setup outcome %d, got %d (main outcome %d)" %
                                (branch, expected, setup_outcome, main_outcome))

    handler = chain["server_handler"]
    allowed = _allowed_final_handlers(chain, setup_outcome)
    if handler not in allowed:
        if handler in POST_JUDGE_RESULT_HANDLERS:
            raise EvidenceError(
                "contradictory post-JudgeResult handler %#x for competitor %d outcome %d" %
                (handler, competitor, setup_outcome))
        state["blocker"] = (
            "final outcome lacks post-JudgeResult handler evidence for competitor %d "
            "outcome %d (BtlServer.handler %#x)" % (competitor, setup_outcome, handler))
        return state

    state.update(status="final", outcome=setup_outcome,
                 outcome_raw=setup_raw[SETUP_OUTCOME_OFFSET:SETUP_OUTCOME_OFFSET + 4],
                 finality_handler=handler, blocker=None)
    return state


def _public_row(row):
    return {key: value for key, value in row.items() if not key.startswith("_")}


def _result(kind, blocker, chain=None, rows=(), primary=None, outcome=None, error=None):
    evidence = {}
    if chain is not None:
        evidence.update(chain["evidence"])
    if error is not None:
        evidence.update(error.evidence)
    evidence["trainers"] = [_public_row(row) for row in rows]
    evidence["offset_proofs"] = dict(OFFSET_PROOFS)
    evidence["unproven_derived_offsets"] = dict(UNPROVEN_DERIVED_OFFSETS)
    evidence["live_verification"] = "not performed; offline/synthetic evidence only"

    result = {
        "result": kind, "kind": kind, "class": kind,
        "supported": kind in ("wild", "trainer"),
        "classification_basis": "typed BattleSetupParam chain; no species/text/event flag",
        "scripted_event_used": False,
        "trainer_id": None, "trainer_kind": None, "trainer_type": None,
        "trainer_id_valid": None, "trainer_ids": {},
        "competitor": None, "rule": None, "multi_mode": None,
        "outcome": None, "final_outcome": None, "outcome_name": None,
        "final_outcome_name": None, "outcome_status": "unsupported",
        "outcome_raw": None, "setup_outcome": None, "main_outcome": None,
        "outcome_address": None, "main_outcome_address": None,
        "outcome_source": ("BattleSetupParam+0x8c; BtlMain+0x444 arbitrates; "
                           "BtlServer+0x00 proves post-JudgeResult finality"),
        "outcome_blocker": None, "blocker": blocker,
        "effect_address": None, "main_address": None, "setup_address": None,
        "trainer_id_address": None, "trainer_kind_address": None,
        "evidence": evidence,
    }
    if chain is not None:
        setup_raw, main_raw = chain["setup_raw"], chain["main_raw"]
        result.update(
            competitor=chain["competitor"], rule=chain["rule"],
            multi_mode=chain["multi_mode"],
            setup_outcome=_u32(setup_raw, SETUP_OUTCOME_OFFSET),
            main_outcome=_u32(main_raw, MAIN_OUTCOME_OFFSET),
            outcome_address=chain["setup"] + SETUP_OUTCOME_OFFSET,
            main_outcome_address=chain["main"] + MAIN_OUTCOME_OFFSET,
            effect_address=chain["effect"], main_address=chain["main"],
            setup_address=chain["setup"],
        )
    if outcome is not None:
        value = outcome["outcome"]
        result.update(
            outcome=value, final_outcome=value,
            outcome_name=OUTCOME_NAMES.get(value), final_outcome_name=OUTCOME_NAMES.get(value),
            outcome_status=outcome["status"], outcome_raw=outcome["outcome_raw"],
            outcome_blocker=outcome["blocker"],
        )
        result["evidence"]["outcome_branch"] = outcome["branch"]
        result["evidence"]["result_value"] = outcome["result_value"]
        result["evidence"]["escaped_clients"] = outcome["escaped_ids"]
        result["evidence"]["comm_lost"] = outcome["comm_lost"]
        result["evidence"]["outcome_finality_handler"] = outcome["finality_handler"]
    if primary is not None:
        result.update(
            trainer_id=primary["setup_id"], trainer_kind=primary["setup_type"],
            trainer_type=primary["setup_type"],
            trainer_id_address=primary["trainer_id_address"],
            trainer_kind_address=primary["trainer_kind_address"],
        )
    result["trainer_ids"] = {row["slot"]: row["setup_id"] for row in rows
                             if row["setup_id"]}
    if primary is not None:
        result["trainer_id_valid"] = (_trainer_id_error(primary["setup_id"], primary["slot"])
                                      is None)
    return result


def classify_battle_kind(ram, effect_global=BATTLE_EFFECT_GLOBAL):
    """Return explicit ``wild``, ``trainer``, or ``unsupported`` evidence.

    Malformed reads and contradictory states become unsupported results, never
    exceptions or a guessed classification.  A valid pending battle can have a
    wild/trainer result with ``outcome_status == 'pending'`` and no outcome bytes.
    """
    chain = None
    rows = []
    primary = None
    outcome = None
    error = None
    try:
        chain = _resolve_chain(ram, effect_global)
        chain["ram"] = ram
        kind, primary = _classify_local(chain, rows)
        outcome = _outcome_state(chain)
        blocker = None
    except EvidenceError as exc:
        kind, blocker, error = "unsupported", str(exc), exc
    except Exception as exc:
        kind, blocker = "unsupported", "unhandled battle evidence error: %s" % exc
        error = EvidenceError(blocker, chain["evidence"] if chain else {})
    return _result(kind, blocker, chain, rows, primary, outcome, error)


def classify_battle(ram, effect_global=BATTLE_EFFECT_GLOBAL):
    """Alias for callers using the shorter classifier name."""
    return classify_battle_kind(ram, effect_global)
