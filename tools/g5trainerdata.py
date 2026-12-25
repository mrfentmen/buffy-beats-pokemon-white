"""Offline, read-only Pokémon White trainer metadata and battle layouts.

Proven inputs are the local IRAO ROM and matched C in /tmp/aletheia:
* a/0/9/2 member N is a 0x14-byte trainer record; a/0/9/3 member N is its
  party. Party strides are 8/16/10/18 for basic/moves/item/item+moves.
  Member 0 is the 16-byte/6-byte null sentinel, not a real trainer.
* battleType is 0 single, 1 double, 2 triple, 3 rotation. `field_rule` is
  that FIELD_ENCOUNT_SetupTrainerBattle selector; `rule`/`setup_rule` is the
  actual BattleSetupParam.rule written by the selected BTL_SETUP builder.
  The shared local gate covers single/double/triple/rotation/tag/multi.
  Network-only local modes 1/2 and contradictory or incomplete layouts are
  UNKNOWN/BLOCKED or unsupported, never assigned a convenient rule.
* Script opcodes 133/134 are White SCRCMD_StartTrainerBattle and
  SCRCMD_StartMultiTrainerBattle. Catalog identities require exact party,
  instruction, entry, and zone-event matches; trainer names/roles come from
  docs/BEAT_PLAN.md, not from the incompletely decoded trainer-name bank.
  Optional species/move/item display names come from local gen5data.json
  (NDS-Ironmon-Tracker constants); numeric IDs and offsets remain the ROM
  evidence, and missing display names stay UNKNOWN.
* Iris requires the file-242 version branch: White version 20 does not equal
  the scripted Black value 21 and takes the ID-133 fallthrough. ID 132 stays
  on the Black branch. No name or party-order guess selects between them.

UNKNOWN is explicit for unproven name/class/gender/word semantics, defeat or
spawn flags, RAM addresses, and live presence. This module has no emulator,
RAM, input, network, or live-readiness API. Script offsets are ROM member
offsets, never RAM addresses.
"""

import copy
import json
import os
import struct

import g5events
import g5rom
import g5scripts

HERE = os.path.dirname(os.path.abspath(__file__))
ROM_PATH = g5rom.ROM_PATH
GEN5DATA_PATH = os.path.join(HERE, "gen5data.json")
SUPPORTED = "supported"
UNSUPPORTED = "unsupported"
BLOCKED = "blocked"
UNKNOWN = "UNKNOWN"

TRAINER_ARCHIVE = "a/0/9/2"
PARTY_ARCHIVE = "a/0/9/3"
SCRIPT_ARCHIVE = "a/0/5/7"
EVENT_ARCHIVE = "a/1/2/5"
TRAINER_RECORD_SIZE = g5events.TRAINER_RECORD_SIZE
NULL_RECORD_SIZE = 0x10
NULL_PARTY_SIZE = 6
PARTY_STRIDES = g5events.PARTY_STRIDES
PARTY_LAYOUTS = ("basic", "moves", "item", "item_moves")
BATTLE_TYPE_LABELS = ("single", "double", "triple", "rotation")
START_TRAINER_BATTLE = 133
START_MULTI_TRAINER_BATTLE = 134
GET_ROM_VERSION = 224
WHITE_VERSION_ID = 20
BLACK_VERSION_ID = 21

IRIS_SCRIPT_FILE = 242
IRIS_WHITE_CALL_OFFSET = 0xBD
IRIS_BLACK_CALL_OFFSET = 0x224
IRIS_VERSION_OFFSET = 0x7F
IRIS_BRANCH_OFFSET = 0x89
IRIS_JUMP_OFFSET = 0x95
IRIS_JUMP_DISPLACEMENT = 0x167
IRIS_BRANCH_TARGET = 0x203

_BYTES = (bytes, bytearray, memoryview)
UNKNOWN_FIELDS = (
    "name", "class_name", "gender", "words", "word0c", "defeat_flag",
    "live_flag", "ram_address", "live_presence",
)


# (BattleSetupParam.rule, multiMode) -> (label, required trainer slots, builder).
# These are local, zero-net constructors only; comm-only modes are not guessed.
LOCAL_TRAINER_LAYOUTS = {
    (0, 0): ("single", frozenset((1,)), "BTL_SETUP_SetupTrainerSingle"),
    (1, 0): ("double", frozenset((1,)), "BTL_SETUP_SetupTrainerDouble"),
    (2, 0): ("triple", frozenset((1,)), "BTL_SETUP_SetupTrainerTriple"),
    (3, 0): ("rotation", frozenset((1,)), "BTL_SETUP_SetupTrainerRotation"),
    (1, 3): ("multi", frozenset((1, 2, 3)), "BTL_SETUP_SetupTrainerMulti"),
    (1, 4): ("tag", frozenset((1, 3)), "BTL_SETUP_SetupTrainerTag"),
}
UNPROVEN_LOCAL_MULTI_MODES = {
    1: "multiMode 1 is proven for SetupCommMulti/network play; a zero-net local constructor is UNKNOWN/BLOCKED",
    2: "multiMode 2 is proven for SetupCommAiMulti with network fields; a zero-net local constructor is UNKNOWN/BLOCKED",
}
LAYOUT_SOURCE = (
    "matched C: FIELD_ENCOUNT_SetupTrainerBattle White 0x021AA5EC; "
    "BTL_SETUP builders White 0x020134F4..0x02013734; "
    "BTL_MAIN_TaskSetupMulti White 0x021B6DF0"
)


class EvidenceError(ValueError):
    """Malformed, duplicate, conflicting, or unproven offline evidence."""


def _as_bytes(raw, label):
    if not isinstance(raw, _BYTES):
        raise EvidenceError("%s must be bytes-like" % label)
    return bytes(raw)


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _name(mapping, value):
    if not isinstance(mapping, dict):
        return UNKNOWN
    item = mapping.get(str(value), mapping.get(value, UNKNOWN))
    if isinstance(item, dict):
        item = item.get("name", UNKNOWN)
    return item if isinstance(item, str) and item else UNKNOWN


def _blocked(key, blocker):
    return {
        "status": "unsupported", "supported": False, "key": key,
        "value": None, "blocker": blocker,
    }


def _supported(value):
    return {
        "status": "supported", "supported": True, "key": None,
        "value": value, "blocker": None,
    }


def decode_trainer_record(trainer_id, record_raw, party_raw, species_names=None,
                          move_names=None, item_names=None):
    """Decode one real trainer and party, preserving member-relative offsets.

    Malformed input raises EvidenceError. Fields whose semantics are not
    proven remain UNKNOWN; in particular no defeat flag or RAM address is
    derived from the trainer ID here.
    """
    if type(trainer_id) is not int or trainer_id < 1:
        raise EvidenceError("real trainer ID must be a positive int, got %r" %
                            (trainer_id,))
    record = _as_bytes(record_raw, "trainer %d record" % trainer_id)
    party_raw = _as_bytes(party_raw, "trainer %d party" % trainer_id)
    try:
        trainer = g5events.decode_trainer(record)
        if not 1 <= trainer["party_count"] <= 6:
            raise EvidenceError("real trainer partyCount must be 1..6")
        party = g5events.decode_party(
            party_raw, trainer["party_type"], trainer["party_count"])
    except EvidenceError:
        raise
    except (ValueError, TypeError, struct.error) as exc:
        raise EvidenceError("trainer %d record/party is malformed: %s" %
                            (trainer_id, exc)) from exc

    stride = PARTY_STRIDES[trainer["party_type"]]
    mons = []
    for slot, mon in enumerate(party):
        moves = mon.get("moves", UNKNOWN)
        mons.append({
            "slot": slot,
            "offset": slot * stride,
            "stride": stride,
            "dv": mon["dv"],
            "ability_flags": mon["ability"],
            "level": mon["level"],
            "species": mon["species"],
            "species_name": _name(species_names, mon["species"]),
            "form": mon["form"],
            "item": mon.get("item", UNKNOWN),
            "item_name": (_name(item_names, mon["item"])
                          if "item" in mon else UNKNOWN),
            "moves": moves,
            "move_names": ([_name(move_names, move) for move in moves]
                           if isinstance(moves, list) else UNKNOWN),
        })
    return {
        "supported": True,
        "trainer_id": trainer_id,
        "name": UNKNOWN,
        "trainer_class_id": trainer["gender_class"],
        "class_name": UNKNOWN,
        "gender": UNKNOWN,
        "party_type": trainer["party_type"],
        "party_layout": PARTY_LAYOUTS[trainer["party_type"]],
        "battle_type": trainer["battle_type"],
        "battle_type_label": BATTLE_TYPE_LABELS[trainer["battle_type"]],
        "party_count": trainer["party_count"],
        "heal_after": trainer["heal_after"],
        "money_rate": trainer["money_rate"],
        "gift_item": trainer["gift_item"],
        "words": UNKNOWN,
        "word0c": UNKNOWN,
        "defeat_flag": UNKNOWN,
        "live_flag": UNKNOWN,
        "ram_address": UNKNOWN,
        "live_presence": UNKNOWN,
        "party": mons,
        "source": {
            "record": {
                "archive": TRAINER_ARCHIVE, "member": trainer_id,
                "offset": 0, "size": len(record),
            },
            "party": {
                "archive": PARTY_ARCHIVE, "member": trainer_id,
                "offset": 0, "size": len(party_raw), "stride": stride,
            },
        },
    }


def _layout_input(rule, partner_id, trainer_id1, trainer_id2):
    values = (rule, partner_id, trainer_id1, trainer_id2)
    if any(type(value) is not int or not 0 <= value <= 0xFFFF
           for value in values):
        return "layout rule and trainer IDs must be u16 integers"
    if rule not in range(4):
        return "layout rule %d is outside 0..3" % rule
    for label, value in (("partner", partner_id), ("trainer1", trainer_id1),
                         ("trainer2", trainer_id2)):
        if value == 0xFFFF:
            return "%s trainer ID 0xFFFF is a sentinel" % label
    if trainer_id1 == 0:
        return "trainer1 ID 0 is null"
    if partner_id == 0xFFFF or trainer_id2 == 0xFFFF:
        return "sentinel trainer ID is not a battle participant"
    return None


def validate_setup_layout(rule, multi_mode, trainer_slots):
    """Validate actual BattleSetupParam rule/multiMode and trainer IDs.

    This is the single slot gate shared with g5eventsdata. `rule` here is
    the setup field written by BTL_SETUP_SetupTrainerBase, not the selector
    passed to FIELD_ENCOUNT_SetupTrainerBattle. Modes 1/2 are BLOCKED because
    matched C proves network constructors, not a zero-net local constructor.
    """
    out = {
        "status": UNSUPPORTED, "supported": False,
        "rule": rule, "multi_mode": multi_mode,
        "layout": UNKNOWN, "required_slots": UNKNOWN,
        "builder": UNKNOWN, "blocker": None,
    }
    if (type(rule) is not int or type(multi_mode) is not int or
            not isinstance(trainer_slots, dict)):
        out["blocker"] = "setup rule/multiMode must be ints and trainer_slots a dict"
        return out
    if multi_mode in UNPROVEN_LOCAL_MULTI_MODES:
        out.update(status=BLOCKED,
                   blocker=UNPROVEN_LOCAL_MULTI_MODES[multi_mode])
        return out
    selected = LOCAL_TRAINER_LAYOUTS.get((rule, multi_mode))
    if selected is None:
        out["blocker"] = (
            "no matched-C zero-net local builder for BattleSetupParam "
            "rule/multiMode %d/%d" % (rule, multi_mode))
        return out
    label, required, builder = selected
    for slot, trainer_id in trainer_slots.items():
        if (type(slot) is not int or not 0 <= slot <= 3 or
                type(trainer_id) is not int or not 0 <= trainer_id < 0xFFFF):
            out["blocker"] = "invalid trainer slot/ID %r/%r" % (slot, trainer_id)
            return out
    for slot in range(4):
        trainer_id = trainer_slots.get(slot, 0)
        if slot == 0 and trainer_id:
            out["blocker"] = "player slot 0 has nonzero trainerId %d" % trainer_id
            return out
        if slot in required and not trainer_id:
            out["blocker"] = (
                "rule/multiMode %d/%d requires nonzero trainerId in slot %d" %
                (rule, multi_mode, slot))
            return out
        if slot not in required and slot != 0 and trainer_id:
            out["blocker"] = (
                "rule/multiMode %d/%d contradicts nonzero trainerId in slot %d; "
                "required slots are %s" %
                (rule, multi_mode, slot, tuple(sorted(required))))
            return out
    out.update(status=SUPPORTED, supported=True, layout=label,
               required_slots=tuple(sorted(required)), builder=builder)
    return out


def decode_trainer_layout(rule, partner_id, trainer_id1, trainer_id2):
    """Transcribe FIELD_ENCOUNT_SetupTrainerBattle without conflating rules.

    `field_rule` is the input selector (the trainer record battleType).
    `rule` and its compatibility alias `setup_rule` are the actual
    BattleSetupParam.rule written by the selected builder. Thus field rule 0
    with trainerId2 selects tag, then writes setup rule 1/multiMode 4/slots
    1 and 3. No field is a live RAM read.
    """
    error = _layout_input(rule, partner_id, trainer_id1, trainer_id2)
    out = {
        "status": UNSUPPORTED, "supported": False,
        "field_rule": rule, "rule": UNKNOWN, "setup_rule": UNKNOWN,
        "partner_id": partner_id, "trainer_id1": trainer_id1,
        "trainer_id2": trainer_id2, "layout": UNKNOWN,
        "multi_mode": UNKNOWN, "required_slots": UNKNOWN,
        "builder": UNKNOWN, "trainer_slots": {}, "blocker": error,
        "source": LAYOUT_SOURCE,
    }
    if error:
        return out

    setup_rule = multi_mode = None
    trainer_slots = {}
    if rule == 0 and partner_id:
        error = "field rule 0 does not accept a nonzero partner ID"
    elif rule == 0:
        if trainer_id2:
            setup_rule, multi_mode = 1, 4
            trainer_slots = {1: trainer_id1, 3: trainer_id2}
        else:
            setup_rule, multi_mode = 0, 0
            trainer_slots = {1: trainer_id1}
    elif rule == 1 and not partner_id:
        if trainer_id2:
            error = "solo double has an unexpected second trainer ID"
        else:
            setup_rule, multi_mode = 1, 0
            trainer_slots = {1: trainer_id1}
    elif rule == 1:
        if not trainer_id2:
            error = "multi double lacks trainer2 for slot 3"
        else:
            setup_rule, multi_mode = 1, 3
            trainer_slots = {2: partner_id, 1: trainer_id1, 3: trainer_id2}
    elif partner_id or trainer_id2:
        error = "%s layout does not accept partner_id or trainer_id2" % (
            BATTLE_TYPE_LABELS[rule])
    else:
        setup_rule, multi_mode = rule, 0
        trainer_slots = {1: trainer_id1}

    if error:
        out["blocker"] = error
        return out
    gate = validate_setup_layout(setup_rule, multi_mode, trainer_slots)
    if gate["status"] != SUPPORTED:
        out.update(status=gate["status"], blocker=gate["blocker"])
        return out
    out.update(
        status=SUPPORTED, supported=True, rule=setup_rule,
        setup_rule=setup_rule, multi_mode=multi_mode,
        trainer_slots=trainer_slots, layout=gate["layout"],
        required_slots=gate["required_slots"], builder=gate["builder"],
        blocker=None)
    return out


def _single(key, name, role, trainer_id, party, file_id, offset, zone, event,
            entry_offset, entry=None, version_proof=False):
    return {
        "key": key, "name": name, "role": role, "required": True,
        "trainer_id": trainer_id, "party": tuple(party), "party_type": 1,
        "file": file_id, "offset": offset, "opcode": START_TRAINER_BATTLE,
        "args": (trainer_id, 0, 0), "zone": zone, "event": event,
        "entry": (event[2] - 1 if entry is None and event is not None else entry),
        "entry_offset": entry_offset, "version_proof": version_proof,
    }


KNOWN_BATTLES = (
    _single("cress", "Cress", "gym_leader", 13,
            ((506, 0, 12), (515, 0, 14)), 14, 0x982, 7, ("npc", 2, 4), 2356),
    _single("lenora", "Lenora", "gym_leader", 21,
            ((507, 0, 18), (505, 0, 20)), 38, 0xC8, 19, ("npc", 0, 2), 20),
    _single("burgh", "Burgh", "gym_leader", 22,
            ((544, 0, 21), (557, 0, 21), (542, 0, 23)),
            58, 0x249, 29, ("npc", 9, 20), 465),
    _single("elesa", "Elesa", "gym_leader", 23,
            ((587, 0, 25), (587, 0, 25), (523, 0, 27)),
            126, 0x19A, 63, ("npc", 5, 1), 255),
    _single("clay", "Clay", "gym_leader", 24,
            ((552, 0, 29), (536, 0, 29), (530, 0, 31)),
            194, 0x9F, 97, ("npc", 0, 1), 112),
    _single("skyla", "Skyla", "gym_leader", 25,
            ((528, 0, 33), (521, 0, 33), (581, 0, 35)),
            216, 0x1F2, 108, ("npc", 1, 5), 451),
    _single("brycen", "Brycen", "gym_leader", 131,
            ((583, 0, 37), (615, 0, 37), (614, 0, 39)),
            228, 0x69, 114, ("npc", 11, 1), 58),
    _single("iris", "Iris", "gym_leader", 133,
            ((611, 0, 41), (621, 0, 41), (612, 0, 43)),
            242, IRIS_WHITE_CALL_OFFSET, 121, ("npc", 4, 1), 113,
            version_proof=True),
    _single("shauntal", "Shauntal", "elite_four", 228,
            ((563, 0, 48), (593, 0, 48), (623, 0, 48), (609, 0, 50)),
            280, 0xD2, 140, ("npc", 0, 1), 142),
    _single("marshal", "Marshal", "elite_four", 229,
            ((538, 0, 48), (539, 0, 48), (534, 0, 48), (620, 0, 50)),
            284, 0xE2, 142, ("npc", 0, 1), 158),
    _single("grimsley", "Grimsley", "elite_four", 230,
            ((560, 0, 48), (510, 0, 48), (553, 0, 48), (625, 0, 50)),
            282, 0xE2, 141, ("npc", 0, 1), 158),
    _single("caitlin", "Caitlin", "elite_four", 231,
            ((579, 0, 48), (518, 0, 48), (561, 0, 48), (576, 0, 50)),
            286, 0xD4, 143, ("npc", 0, 1), 142),
    _single("n_final", "N", "final_n", 586,
            ((643, 0, 52), (565, 0, 50), (584, 0, 50),
             (567, 0, 50), (571, 0, 50), (601, 0, 50)),
            556, 0x973, 278, None, 2350, entry=13),
    _single("ghetsis", "Ghetsis", "final_ghetsis", 232,
            ((563, 0, 52), (626, 0, 52), (537, 0, 52),
             (625, 0, 52), (604, 0, 52), (635, 0, 54)),
            556, 0x1186, 278, ("trigger", 3, 16), 4183),
    _single("n_accumula", "N", "early_n", 64, ((509, 0, 7),),
            794, 0xCE4, 397, ("npc", 28, 15), 1664),
)


def _double(key, name, zone, file_id, event, entry_offset, enemy_group, variants):
    return {
        "key": key, "name": name, "role": "required_double", "required": True,
        "zone": zone, "file": file_id, "event": event,
        "entry": event[2] - 1, "entry_offset": entry_offset,
        "enemy_group": enemy_group, "variants": variants,
    }


DOUBLE_BATTLES = (
    _double("wellspring_cave", "Wellspring Cave required double", 324, 648,
            ("trigger", 0, 1), 6, "Team Plasma Grunts", (
                {"key": "wellspring_56", "offset": 0x24D, "args": (56, 62, 63, 0)},
                {"key": "wellspring_57", "offset": 0x2B6, "args": (57, 62, 63, 0)},
                {"key": "wellspring_58", "offset": 0x30C, "args": (58, 62, 63, 0)},
            )),
    _double("route5", "Route 5 required double", 329, 658,
            ("trigger", 0, 1), 111, "Preschoolers", (
                {"key": "route5_90", "offset": 0x463, "args": (90, 401, 402, 0)},
                {"key": "route5_91", "offset": 0x486, "args": (91, 401, 402, 0)},
                {"key": "route5_92", "offset": 0x496, "args": (92, 401, 402, 0)},
            )),
)


def validate_specs(specs):
    """Reject duplicate keys and duplicate/conflicting single-trainer IDs."""
    keys = set()
    identities = {}
    for spec in specs:
        key = spec["key"]
        trainer_id = spec["trainer_id"]
        if key in keys:
            raise EvidenceError("duplicate catalog key %r" % key)
        keys.add(key)
        identity = (spec["name"], spec["role"], spec["party"], spec["file"],
                    spec["offset"], spec["args"])
        if trainer_id in identities:
            previous_key, previous = identities[trainer_id]
            kind = "duplicate" if identity == previous else "conflicting"
            raise EvidenceError("%s trainer ID %d for keys %r and %r" %
                                (kind, trainer_id, previous_key, key))
        identities[trainer_id] = (key, identity)


def validate_double_specs(specs):
    keys = set()
    variant_keys = set()
    for spec in specs:
        if spec["key"] in keys:
            raise EvidenceError("duplicate double catalog key %r" % spec["key"])
        keys.add(spec["key"])
        for variant in spec["variants"]:
            if variant["key"] in variant_keys:
                raise EvidenceError("duplicate double variant key %r" %
                                    variant["key"])
            variant_keys.add(variant["key"])
            if len(variant["args"]) != 4 or variant["args"][3] != 0:
                raise EvidenceError("double variant %r has unproven options %r" %
                                    (variant["key"], variant["args"]))


def _party_signature(row):
    return tuple((mon["species"], mon["form"], mon["level"])
                 for mon in row["party"])


def _instruction(scripts, spec):
    file_id, offset = spec["file"], spec["offset"]
    if type(file_id) is not int or not 0 <= file_id < len(scripts):
        raise EvidenceError("%s has invalid script file %r" %
                            (spec["key"], file_id))
    raw = _as_bytes(scripts[file_id], "script file %d" % file_id)
    args = tuple(spec["args"])
    expected = struct.pack("<H", spec["opcode"]) + struct.pack(
        "<%dH" % len(args), *args)
    if type(offset) is not int or offset < 0 or offset + len(expected) > len(raw):
        raise EvidenceError("%s script instruction is truncated at %#x" %
                            (spec["key"], offset))
    if raw[offset:offset + len(expected)] != expected:
        raise EvidenceError(
            "%s script mismatch at file %d offset %#x: expected %s, got %s" %
            (spec["key"], file_id, offset, expected.hex(),
             raw[offset:offset + len(expected)].hex()))
    return {
        "archive": SCRIPT_ARCHIVE, "file": file_id, "offset": offset,
        "opcode": spec["opcode"], "operands": args,
    }


def _entry_and_zone(headers, event_members, scripts, spec, instruction):
    raw = _as_bytes(scripts[spec["file"]], "script file %d" % spec["file"])
    entry_index = spec["entry"]
    try:
        entry = g5scripts.script_entry(raw, entry_index)
        count = entry["entry_count"]
        offsets = sorted(g5scripts.script_entry(raw, index)["offset"]
                         for index in range(count))
    except (ValueError, TypeError, struct.error) as exc:
        raise EvidenceError("%s has invalid script entry %r: %s" %
                            (spec["key"], entry_index, exc)) from exc
    if entry["offset"] != spec["entry_offset"]:
        raise EvidenceError("%s entry offset %#x does not match proof %#x" %
                            (spec["key"], entry["offset"], spec["entry_offset"]))
    owners = [offset for offset in offsets if offset <= instruction["offset"]]
    if not owners or owners[-1] != entry["offset"]:
        raise EvidenceError("%s instruction %#x is outside entry %d" %
                            (spec["key"], instruction["offset"], entry_index))

    zone = spec["zone"]
    headers = _as_bytes(headers, "zone headers")
    if (type(zone) is not int or len(headers) % g5events.ZONE_HEADER_SIZE or
            not 0 <= zone < len(headers) // g5events.ZONE_HEADER_SIZE):
        raise EvidenceError("%s has invalid zone %r" % (spec["key"], zone))
    header_offset = zone * g5events.ZONE_HEADER_SIZE
    header = headers[header_offset:header_offset + g5events.ZONE_HEADER_SIZE]
    if _u16(header, 0x06) != spec["file"]:
        raise EvidenceError("%s zone %d script file does not match %d" %
                            (spec["key"], zone, spec["file"]))
    source = {
        "entry": entry_index, "entry_offset": entry["offset"],
        "zone": zone, "zone_header_offset": header_offset,
        "zone_script_file": spec["file"], "event_member": UNKNOWN,
        "event_kind": UNKNOWN, "event_index": UNKNOWN,
        "event_id": UNKNOWN, "event_offset": UNKNOWN,
    }
    event = spec["event"]
    if event is None:
        return source
    kind, index, event_id = event
    try:
        member_id, member = g5events.zone_event_member(headers, event_members, zone)
        decoded = g5events.decode_zone_events(member)
        if kind == "npc":
            npc = decoded["npcs"][index]
            actual_id = npc["event_id"]
            event_offset = (8 + decoded["counts"]["bg"] * g5events.BG_EVENT_SIZE +
                            index * g5events.NPC_SIZE)
        elif kind == "trigger":
            trigger = decoded["triggers"][index]
            actual_id = trigger["script_id"]
            event_offset = (8 + decoded["counts"]["bg"] * g5events.BG_EVENT_SIZE +
                            decoded["counts"]["npc"] * g5events.NPC_SIZE +
                            decoded["counts"]["connect"] * g5events.CONNECT_SIZE +
                            index * g5events.POSITION_TRIGGER_SIZE)
        else:
            raise EvidenceError("unsupported event kind %r" % kind)
    except (ValueError, TypeError, KeyError, IndexError, struct.error) as exc:
        raise EvidenceError("%s has invalid zone event: %s" %
                            (spec["key"], exc)) from exc
    if actual_id != event_id or event_id - 1 != entry_index:
        raise EvidenceError("%s zone event/entry mismatch: id %d entry %d" %
                            (spec["key"], actual_id, entry_index))
    source.update(event_member=member_id, event_kind=kind, event_index=index,
                  event_id=actual_id, event_offset=event_offset)
    return source


def _iris_version_proof(scripts):
    raw = _as_bytes(scripts[IRIS_SCRIPT_FILE], "Iris script")
    first = struct.pack("<HH", GET_ROM_VERSION, 0x8023)
    branch = (struct.pack("<HH", 9, 0x8023) +
              struct.pack("<HH", 8, BLACK_VERSION_ID) +
              struct.pack("<HH", 17, 1) + struct.pack("<H", 31) + b"\xFF" +
              struct.pack("<i", IRIS_JUMP_DISPLACEMENT))
    if (raw[IRIS_VERSION_OFFSET:IRIS_VERSION_OFFSET + len(first)] != first or
            raw[IRIS_BRANCH_OFFSET:IRIS_BRANCH_OFFSET + len(branch)] != branch):
        raise EvidenceError("Iris version branch bytes do not match the White proof")
    fallthrough = IRIS_JUMP_OFFSET + 2 + 1 + 4
    target = fallthrough + IRIS_JUMP_DISPLACEMENT
    if (fallthrough != 0x9C or target != IRIS_BRANCH_TARGET or
            not fallthrough < IRIS_WHITE_CALL_OFFSET < target < IRIS_BLACK_CALL_OFFSET):
        raise EvidenceError("Iris version branch targets are inconsistent")
    for offset, trainer_id in ((IRIS_WHITE_CALL_OFFSET, 133),
                               (IRIS_BLACK_CALL_OFFSET, 132)):
        expected = struct.pack("<4H", START_TRAINER_BATTLE, trainer_id, 0, 0)
        if raw[offset:offset + len(expected)] != expected:
            raise EvidenceError("Iris version call %d is missing at %#x" %
                                (trainer_id, offset))
    if WHITE_VERSION_ID == BLACK_VERSION_ID:
        raise EvidenceError("White and Black version IDs are not distinct")
    return {
        "white_version_id": WHITE_VERSION_ID, "black_version_id": BLACK_VERSION_ID,
        "compare_constant": BLACK_VERSION_ID, "fallthrough_offset": fallthrough,
        "branch_target": target, "white_call_offset": IRIS_WHITE_CALL_OFFSET,
        "black_call_offset": IRIS_BLACK_CALL_OFFSET, "selected_trainer_id": 133,
        "alternate_trainer_id": 132,
    }


def _validate_source(headers, event_members, scripts, spec):
    instruction = _instruction(scripts, spec)
    source = _entry_and_zone(headers, event_members, scripts, spec, instruction)
    source["instruction"] = instruction
    if spec.get("version_proof"):
        proof = _iris_version_proof(scripts)
        if proof["selected_trainer_id"] != spec["trainer_id"]:
            raise EvidenceError("Iris version proof selects a different trainer ID")
        source["version_proof"] = proof
    return source


def _decode_archives(records, parties, species_names, move_names, item_names):
    if (isinstance(records, _BYTES) or isinstance(parties, _BYTES) or
            not hasattr(records, "__len__") or not hasattr(parties, "__len__")):
        raise EvidenceError("trainer and party archives must be sized sequences")
    if not records or len(records) != len(parties):
        raise EvidenceError("trainer/party archive counts differ or are empty")
    null_record = _as_bytes(records[0], "null trainer record")
    null_party = _as_bytes(parties[0], "null trainer party")
    if (len(null_record) != NULL_RECORD_SIZE or any(null_record) or
            len(null_party) != NULL_PARTY_SIZE or any(null_party)):
        raise EvidenceError("member 0 is not the proven null trainer/party sentinel")
    rows = {}
    for trainer_id in range(1, len(records)):
        rows[trainer_id] = decode_trainer_record(
            trainer_id, records[trainer_id], parties[trainer_id],
            species_names, move_names, item_names)
    return rows


class TrainerCatalog:
    """Validated immutable-by-copy catalog; construction fails closed."""

    def __init__(self, records, parties, scripts, headers, event_members,
                 species_names=None, move_names=None, item_names=None,
                 specs=KNOWN_BATTLES, double_specs=DOUBLE_BATTLES):
        try:
            validate_specs(specs)
            validate_double_specs(double_specs)
            self._rows = _decode_archives(
                records, parties, species_names, move_names, item_names)
            self._singles = {}
            self._doubles = {}
            self._by_id = {}
            for spec in specs:
                self._add_single(headers, event_members, scripts, spec)
            for spec in double_specs:
                self._add_double(headers, event_members, scripts, spec)
            self._counts = self._make_counts()
        except EvidenceError:
            raise
        except (KeyError, IndexError, TypeError, ValueError, struct.error) as exc:
            raise EvidenceError("invalid trainer catalog: %s" % exc) from exc

    def _associate(self, trainer_id, battle_key):
        if trainer_id not in self._rows:
            raise EvidenceError("battle %r references missing trainer ID %r" %
                                (battle_key, trainer_id))
        entry = self._by_id.setdefault(
            trainer_id, {"row": self._rows[trainer_id], "battle_keys": []})
        if battle_key not in entry["battle_keys"]:
            entry["battle_keys"].append(battle_key)

    def _add_single(self, headers, event_members, scripts, spec):
        trainer_id = spec["trainer_id"]
        if trainer_id not in self._rows:
            raise EvidenceError("%s trainer ID %d is outside the archive" %
                                (spec["key"], trainer_id))
        row = self._rows[trainer_id]
        if row["party_type"] != spec["party_type"]:
            raise EvidenceError("%s partyType %d does not match proof %d" %
                                (spec["key"], row["party_type"], spec["party_type"]))
        signature = _party_signature(row)
        if signature != tuple(spec["party"]):
            raise EvidenceError("%s party %r does not match proof %r" %
                                (spec["key"], signature, spec["party"]))
        source = _validate_source(headers, event_members, scripts, spec)
        args = spec["args"]
        if args[0] != trainer_id:
            raise EvidenceError("%s script trainer ID %d conflicts with record ID %d" %
                                (spec["key"], args[0], trainer_id))
        layout = decode_trainer_layout(row["battle_type"], 0, args[0], args[1])
        if not layout["supported"] or args[2] != 0:
            raise EvidenceError("%s has unsupported trainer layout/options: %s" %
                                (spec["key"], layout["blocker"] or args[2]))
        candidates = tuple(candidate for candidate, candidate_row in self._rows.items()
                           if _party_signature(candidate_row) == tuple(spec["party"]))
        row.update({
            "catalog_key": spec["key"], "name": spec["name"],
            "role": spec["role"], "required": spec["required"],
            "identity_proof": "exact party + White script/zone evidence",
            "party_candidate_ids": candidates, "layout": layout,
        })
        row["source"].update(source)
        self._singles[spec["key"]] = row
        self._associate(trainer_id, spec["key"])

    def _add_double(self, headers, event_members, scripts, spec):
        variants = []
        for variant in spec["variants"]:
            source_spec = dict(spec)
            source_spec.update(variant)
            source_spec["opcode"] = START_MULTI_TRAINER_BATTLE
            source = _validate_source(headers, event_members, scripts, source_spec)
            ally, enemy1, enemy2, options = variant["args"]
            layout = decode_trainer_layout(1, ally, enemy1, enemy2)
            if not layout["supported"] or layout["layout"] != "multi" or options:
                raise EvidenceError("%s has unsupported double layout: %s" %
                                    (variant["key"], layout["blocker"] or options))
            for trainer_id in (ally, enemy1, enemy2):
                self._associate(trainer_id, spec["key"])
                self._associate(trainer_id, variant["key"])
            variants.append({
                "key": variant["key"], "ally_name": "Cheren",
                "ally_trainer_id": ally, "enemy_trainer_ids": (enemy1, enemy2),
                "enemy_group": spec["enemy_group"], "individual_enemy_names": UNKNOWN,
                "layout": layout, "source": source,
            })
        self._doubles[spec["key"]] = {
            "supported": True, "catalog_key": spec["key"], "name": spec["name"],
            "role": spec["role"], "required": spec["required"],
            "zone": spec["zone"], "variants": variants,
            "defeat_flag": UNKNOWN, "live_flag": UNKNOWN,
            "ram_address": UNKNOWN, "live_presence": UNKNOWN,
        }

    def _make_counts(self):
        party_types = {}
        battle_types = {}
        for row in self._rows.values():
            party_types[row["party_type"]] = party_types.get(row["party_type"], 0) + 1
            battle_types[row["battle_type"]] = battle_types.get(row["battle_type"], 0) + 1
        return {
            "archive_members": len(self._rows) + 1,
            "real_records": len(self._rows),
            "single_battles": len(self._singles),
            "gym_leaders": sum(row["role"] == "gym_leader"
                               for row in self._singles.values()),
            "elite_four": sum(row["role"] == "elite_four"
                              for row in self._singles.values()),
            "double_families": len(self._doubles),
            "double_variants": sum(len(row["variants"])
                                   for row in self._doubles.values()),
            "catalog_trainer_ids": len(self._by_id),
            "party_types": party_types,
            "battle_types": battle_types,
        }

    @property
    def counts(self):
        return copy.deepcopy(self._counts)

    def lookup(self, key):
        if not isinstance(key, str):
            return _blocked(key, "trainer/double catalog key must be a string")
        if key in self._singles:
            result = _supported(copy.deepcopy(self._singles[key]))
        elif key in self._doubles:
            result = _supported(copy.deepcopy(self._doubles[key]))
        else:
            return _blocked(key, "unknown trainer/double catalog key %r" % (key,))
        result["key"] = key
        return result

    def lookup_id(self, trainer_id):
        if type(trainer_id) is not int:
            return _blocked(trainer_id, "trainer ID must be an int, got %r" %
                            (trainer_id,))
        if trainer_id not in self._by_id:
            return _blocked(trainer_id, "trainer ID %r is not in the proven catalog" %
                            (trainer_id,))
        entry = self._by_id[trainer_id]
        row = copy.deepcopy(entry["row"])
        row["battle_keys"] = tuple(entry["battle_keys"])
        result = _supported(row)
        result["key"] = trainer_id
        return result

    def all(self):
        rows = list(self._singles.values()) + list(self._doubles.values())
        return tuple(copy.deepcopy(row) for row in sorted(rows,
                     key=lambda row: row["catalog_key"]))


def _read_names(path):
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise EvidenceError("gen5 data must be a JSON object")
    return (data.get("species"), data.get("moves"), data.get("items"))


def load_catalog(rom_path=ROM_PATH, data_path=GEN5DATA_PATH):
    """Build a catalog solely from local files; no live service is contacted."""
    rom = g5rom._Rom(rom_path)
    try:
        if rom.game_code != "IRAO":
            raise EvidenceError("trainer metadata requires Pokémon White IRAO, got %r" %
                                rom.game_code)
        records = g5rom.narc(rom.file(rom.path(TRAINER_ARCHIVE)))
        parties = g5rom.narc(rom.file(rom.path(PARTY_ARCHIVE)))
        scripts = g5rom.narc(rom.file(rom.path(SCRIPT_ARCHIVE)))
        headers = g5rom.narc(rom.file(g5rom.FILE_HEADERS))[0]
        event_members = g5rom.narc(rom.file(rom.path(EVENT_ARCHIVE)))
    finally:
        rom.f.close()
    species_names, move_names, item_names = _read_names(data_path)
    return TrainerCatalog(records, parties, scripts, headers, event_members,
                          species_names, move_names, item_names)


def lookup(key, rom_path=ROM_PATH, data_path=GEN5DATA_PATH):
    """Public fail-closed lookup; malformed/missing evidence returns a blocker."""
    try:
        return load_catalog(rom_path, data_path).lookup(key)
    except (EvidenceError, OSError, ValueError, KeyError, IndexError,
            struct.error, json.JSONDecodeError) as exc:
        return _blocked(key, "trainer catalog unavailable: %s" % exc)


def lookup_id(trainer_id, rom_path=ROM_PATH, data_path=GEN5DATA_PATH):
    try:
        return load_catalog(rom_path, data_path).lookup_id(trainer_id)
    except (EvidenceError, OSError, ValueError, KeyError, IndexError,
            struct.error, json.JSONDecodeError) as exc:
        return _blocked(trainer_id, "trainer catalog unavailable: %s" % exc)
