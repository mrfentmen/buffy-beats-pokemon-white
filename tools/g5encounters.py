"""Offline Pokémon White wild-encounter and trainer classification readers.

Proven layouts come from the matched C in /tmp/aletheia:
* EVENTDATA_SYSTEM_Create opens a/1/2/6 as archive 0x7E.
* ZONEDATA_GetEncountId returns the full u16 at zone header +0x14.  ROM
  members are exact 0xE8-byte rows, one or four per member; the loader
  selects a row by season index.  No season names are inferred here.
* EncountData has seven rates/flags followed by 56 four-byte slots in the
  method order below.  Species is 11 bits and form is the high five bits.
* Trainer-eye sight uses FLDMMDL_NormalizeEventType, param0 as a signed
  16-bit range, directions 0=up/1=down/2=left/3=right, and g5events' trainer
  ID/defeat-flag mapping.  Spawn eligibility is separate:
  eventId==0xFFFF or !CheckEventFlag(EventWork, ROM.eventFlag).

No emulator, live RAM, input, collision, path, or live-presence check is used.
NPC `dir_header` is not live `dirDisp`; scripted battle bodies and named
seasons are not decoded.  Unknown data returns an explicit unsupported result.
"""
import struct

import g5events

ZONE_HEADER_SIZE = g5events.ZONE_HEADER_SIZE
ENCOUNT_ID_OFFSET = 0x14
NO_ENCOUNTER = 0xFFFF
ENCOUNTER_BLOCK_SIZE = 0xE8
SPECIES_MASK = 0x7FF
FORM_SHIFT = 11

# label, first slot, slot count; rate index is the tuple index.
METHODS = (
    ("grass", 0, 12),
    ("double_grass", 12, 12),       # field_encount_types.h: dark grass
    ("shaking_grass", 24, 12),      # rustling grass or dust cloud
    ("surf", 36, 5),
    ("rippling_water", 41, 5),
    ("fishing", 46, 5),
    ("rippling_fishing", 51, 5),
)
DIRECTION_LABELS = ("up", "down", "left", "right")
FACING_EVENT_TYPES = frozenset((4, 5, 6, 7, 8, 11, 12, 13))
_BYTES = (bytes, bytearray, memoryview)


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _result(status, value=None, blocker=None):
    return {
        "status": status,
        "supported": status == "supported",
        "value": value,
        "blocker": blocker,
    }


def _unsupported(blocker):
    return _result("unsupported", blocker=blocker)


def decode_encounter_member(raw, season=0):
    """Decode one selected row of an a/1/2/6 member.

    One-row members ignore `season`, as the loader does.  Four-row members
    accept only indices 0..3.  Every slot is preserved, including all-zero
    slots; this reader does not invent empty-slot or random-form rules.
    """
    if not isinstance(raw, _BYTES):
        return _unsupported("encounter member must be bytes-like")
    raw = bytes(raw)
    size = len(raw)
    if size not in (ENCOUNTER_BLOCK_SIZE, 4 * ENCOUNTER_BLOCK_SIZE):
        return _unsupported(
            "a/1/2/6 member size 0x%X is not one or four 0xE8-byte rows" % size)
    if type(season) is not int:
        return _unsupported("season index must be an int, got %r" % (season,))
    row_count = size // ENCOUNTER_BLOCK_SIZE
    selected = 0 if row_count == 1 else season
    if not 0 <= selected < row_count:
        return _unsupported(
            "season index %d outside 0..%d for %d-row member" %
            (selected, row_count - 1, row_count))
    base = selected * ENCOUNTER_BLOCK_SIZE
    flags = raw[base + 7]
    effect_kind = flags & 0x7F
    if effect_kind > 2:
        return _unsupported(
            "row %d effectKind %d is outside the proven 0..2 range" %
            (selected, effect_kind))

    methods = {}
    for label, start, count in METHODS:
        slots = []
        for index in range(count):
            offset = base + 8 + 4 * (start + index)
            species_form, min_level, max_level = struct.unpack_from("<HBB", raw, offset)
            slots.append({
                "slot": index,
                "species": species_form & SPECIES_MASK,
                "form": species_form >> FORM_SHIFT,
                "min_level": min_level,
                "max_level": max_level,
            })
        methods[label] = slots
    table = {
        "member_size": size,
        "row_count": row_count,
        "season_index": selected,
        "rates": {label: raw[base + rate]
                  for rate, (label, _start, _count) in enumerate(METHODS)},
        "flags": flags,
        "effect_kind": effect_kind,
        "enabled_bit": bool(flags & 0x80),
        "methods": methods,
    }
    return _result("supported", table)


def zone_encounter(headers, members, zone, season=0):
    """Resolve zone -> full encountId u16 -> a/1/2/6 member -> selected row.

    The matched accessor does not mask encountId.  In particular, high bits
    are not discarded using g5rom.header()'s display mask, and +0x1A (place
    name) is never used as an encounter index.
    """
    if not isinstance(headers, _BYTES) or not headers or len(headers) % ZONE_HEADER_SIZE:
        return _unsupported("invalid zone header table")
    zone_count = len(headers) // ZONE_HEADER_SIZE
    if type(zone) is not int or not 0 <= zone < zone_count:
        return _unsupported("invalid zone id %r for %d zones" % (zone, zone_count))
    try:
        member_count = len(members)
    except TypeError:
        return _unsupported("encounter members must be a sized sequence")
    encounter_id = _u16(headers, zone * ZONE_HEADER_SIZE + ENCOUNT_ID_OFFSET)
    if encounter_id == NO_ENCOUNTER:
        result = _result(
            "no_table", blocker="zone %d encountId is 0xFFFF (no encounter member)" % zone)
    elif encounter_id >= member_count:
        result = _unsupported(
            "zone %d encountId %d outside a/1/2/6 member count %d" %
            (zone, encounter_id, member_count))
    else:
        result = decode_encounter_member(members[encounter_id], season)
    result.update(zone=zone, encounter_id=encounter_id)
    return result


def normalize_event_type(event_type):
    """Transcribe FLDMMDL_NormalizeEventType."""
    return 1 if event_type in FACING_EVENT_TYPES else event_type


def _signed16(value):
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def _spawn_flag_result(event_id, event_flag, event_work, block_id):
    """Evaluate the matched spawn rule without conflating it with defeat.

    `spawn_flag_valid` means the matched rule is evaluable, not that storage
    exists.  Flag zero has a null address and CheckEventFlag returns clear;
    it therefore needs no EventWork read.  The eventId sentinel also bypasses
    the flag read.  Other flags require a valid g5events EventWork read.
    """
    if event_id == 0xFFFF:
        return {"spawn_flag_required": False, "spawn_flag_valid": True,
                "spawn_flag_value": None, "spawn_eligible": True}
    if event_flag == 0:
        return {"spawn_flag_required": False, "spawn_flag_valid": True,
                "spawn_flag_value": 0, "spawn_eligible": True}
    flag = g5events.read_event_flag(event_work, event_flag, block_id)
    return {
        "spawn_flag_required": True,
        "spawn_flag_valid": flag["valid"],
        "spawn_flag_value": flag["value"],
        "spawn_eligible": None if not flag["valid"] else flag["value"] == 0,
    }


def _npc_unsupported(blocker):
    return {
        "status": "unsupported", "class": "unsupported",
        "eye_candidate": None, "eye_active": None,
        "spawn_flag_required": None, "spawn_flag_valid": False,
        "spawn_flag_value": None, "spawn_eligible": None, "blocker": blocker,
    }


def _trainer_unsupported(out, blocker):
    out.update(status="unsupported", **{"class": "unsupported"},
               eye_candidate=None, eye_active=None, blocker=blocker)
    return out


def classify_trainer(npc, event_work, trainer_count,
                     block_id=g5events.EVENT_WORK_BLOCK):
    """Classify one raw or g5events-decoded NPC without live driving.

    Classes are `trainer_eye`, `scripted`, `other`, and `unsupported`.
    `trainer_eye` is a static candidate; `eye_active` is offline eligibility,
    not a live trigger claim, and requires both spawn eligibility and a valid
    defeat read returning zero.  Spawn flag value/validity stays distinct
    from `defeat_flag`/`defeated`.  `scripted` means a valid trainer-script ID
    without positive trainer-eye geometry; its script body remains undecoded
    and is named in `blocker`.  EventWork is required for nonzero spawn flags
    and valid trainer IDs.  Invalid required flags fail closed.  `dir_header`
    is not live `dirDisp`; collision, path, and live presence are not proven.
    """
    if isinstance(npc, _BYTES):
        try:
            npc = g5events.decode_npc(npc)
        except (ValueError, TypeError, struct.error) as exc:
            return _npc_unsupported("invalid NPC record: %s" % exc)
    if not isinstance(npc, dict):
        return _npc_unsupported("NPC must be raw bytes or a decoded dict")
    try:
        event_type = npc["event_type"]
        event_id = npc["event_id"]
        event_flag = npc["event_flag"]
        dir_header = npc["dir_header"]
        range_raw = npc["params"][0]
    except (KeyError, IndexError, TypeError) as exc:
        return _npc_unsupported("incomplete decoded NPC: %s" % exc)
    fields = (event_type, event_id, event_flag, dir_header, range_raw)
    if any(type(value) is not int or not 0 <= value <= 0xFFFF for value in fields):
        return _npc_unsupported("NPC event fields and param0 must be u16 integers")

    normalized = normalize_event_type(event_type)
    sight_range = _signed16(range_raw)
    if normalized == 1:
        sight_kind = "facing"
        direction = dir_header
        scan_directions = (dir_header,) if dir_header < 4 else ()
    elif normalized == 2:
        sight_kind = "all_directions"
        direction = None
        scan_directions = (0, 1, 2, 3)
    else:
        sight_kind = "none"
        direction = None
        scan_directions = ()
    out = {
        "status": "supported", "class": "unsupported",
        "eye_candidate": None, "eye_active": None,
        "event_type": event_type, "normalized_event_type": normalized,
        "event_id": event_id, "event_flag": event_flag,
        "dir_header": dir_header, "sight_kind": sight_kind,
        "direction": direction,
        "direction_label": (DIRECTION_LABELS[direction]
                            if direction is not None and direction < 4 else None),
        "scan_directions": scan_directions,
        "range": sight_range, "range_raw": range_raw,
        "trainer_id": None, "trainer_id_valid": False,
        "defeat_flag": None, "defeat_valid": False, "defeated": None,
        "spawn_flag_required": None, "spawn_flag_valid": False,
        "spawn_flag_value": None, "spawn_eligible": None,
        "blocker": None,
    }
    out.update(_spawn_flag_result(event_id, event_flag, event_work, block_id))
    if not out["spawn_flag_valid"]:
        return _trainer_unsupported(
            out, "spawn flag %d is invalid or EventWork block %r is unreadable" %
            (event_flag, block_id))
    if normalized == 1 and dir_header >= 4:
        return _trainer_unsupported(
            out, "facing trainer-eye dir_header %d is outside 0..3; live dirDisp is unavailable" %
            dir_header)

    mapped = g5events.trainer_id_from_event(event_id)
    trainer_id = mapped["value"]
    count_valid = type(trainer_count) is int
    id_valid = (mapped["valid"] and count_valid and
                g5events.TRAINER_ID_MIN <= trainer_id < trainer_count)
    out.update(trainer_id=trainer_id, trainer_id_valid=id_valid)
    if mapped["valid"]:
        out["defeat_flag"] = trainer_id + g5events.DEFEAT_FLAG_BASE
    if not id_valid:
        if (normalized in (1, 2) or
                (mapped["valid"] and
                 (not count_valid or trainer_count <= g5events.TRAINER_ID_MIN))):
            if not mapped["valid"]:
                blocker = "normalized event type %d has non-trainer eventId %d" % (
                    normalized, event_id)
            elif not count_valid:
                blocker = "trainer_count must be an int, got %r" % (trainer_count,)
            elif trainer_count <= g5events.TRAINER_ID_MIN:
                blocker = "trainer_count %d leaves no valid trainer IDs" % trainer_count
            else:
                blocker = "trainerId %d outside %d..%d" % (
                    trainer_id, g5events.TRAINER_ID_MIN, trainer_count - 1)
            return _trainer_unsupported(out, blocker)
        out.update(**{"class": "other"}, eye_candidate=False, eye_active=False)
        return out

    defeat = g5events.read_trainer_eye(
        event_work, event_id, event_flag, trainer_count, block_id)
    out.update(trainer_id=defeat["trainer_id"], defeat_flag=defeat["defeat_flag"],
               defeat_valid=defeat["valid"], defeated=defeat["value"])
    if not defeat["valid"]:
        return _trainer_unsupported(
            out, "defeat flag %s is invalid or EventWork block %r is malformed" %
            (out["defeat_flag"], block_id))

    if normalized in (1, 2) and sight_range > 0:
        active = (defeat["value"] == 0 and out["spawn_flag_valid"] and
                  out["spawn_eligible"] is True)
        out.update(**{"class": "trainer_eye"}, eye_candidate=True,
                   eye_active=active, blocker=None)
    else:
        out.update(**{"class": "scripted"}, eye_candidate=False, eye_active=False,
                   blocker="non-eye trainer-script candidate; talk/battle script body is not decoded")
    return out
