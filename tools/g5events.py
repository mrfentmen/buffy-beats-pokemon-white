"""Offline Pokémon White event, trainer, and EventWork decoders.

Layouts follow the matched C in /tmp/aletheia. No emulator or live input.
The RAM block reader is dependency-injected and fails closed. Malformed records
raise ValueError. ID readers return {valid, value}; invalid reads have value
None, distinct from a valid zero.
"""
import struct

ZONE_HEADER_SIZE = 0x30
EVENT_DATA_ID_OFFSET = 0x16
BG_EVENT_SIZE = 0x14
NPC_SIZE = 0x24
CONNECT_SIZE = 0x14
POSITION_TRIGGER_SIZE = 0x16
TRAINER_RECORD_SIZE = 0x14
TRAINER_ID_MIN = 1  # a/0/9/2 member 0 is a null 0x10-byte record.
PARTY_STRIDES = (8, 16, 10, 18)

EVENT_WORK_BLOCK = 0x2D
EVENT_WORK_SIZE = 0x3EA
EVENT_WORK_BLOCK_SIZE = (EVENT_WORK_SIZE + 3) & ~3  # SAVEDATA_QueryBlockSize alignment.
EVENT_FLAG_OFFSET = 0x27C
EVENT_FLAG_MIN = 1
EVENT_FLAG_MAX = 0xB5F
EVENT_WORK_MIN = 0x4000
EVENT_WORK_MAX = 0x413D
DEFEAT_FLAG_BASE = 1420  # Decimal; 0x58C.


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _u32(raw, offset):
    return struct.unpack_from("<I", raw, offset)[0]


def _exact_size(raw, size, label):
    if len(raw) != size:
        raise ValueError("%s must be 0x%X bytes, got 0x%X" % (label, size, len(raw)))


def _result(valid, value=None):
    return {"valid": bool(valid), "value": value if valid else None}


def zone_event_member(headers, members, zone):
    """Return (eventDataId, member), using the zone header rather than zone id."""
    if not headers or len(headers) % ZONE_HEADER_SIZE:
        raise ValueError("invalid zone header table")
    if type(zone) is not int or not 0 <= zone < len(headers) // ZONE_HEADER_SIZE:
        raise ValueError("invalid zone id")
    event_data_id = _u16(headers, zone * ZONE_HEADER_SIZE + EVENT_DATA_ID_OFFSET)
    if event_data_id >= len(members):
        raise ValueError("eventDataId outside event member table")
    return event_data_id, members[event_data_id]


def decode_npc(raw):
    """Decode one 0x24-byte MmdlHeader, including its position union."""
    _exact_size(raw, NPC_SIZE, "NPC record")
    v = struct.unpack_from("<10HhhI", raw, 0)
    if v[12] not in (0, 1):
        raise ValueError("invalid NPC posType")
    out = {
        "obj_id": v[0], "obj_code": v[1], "move_code": v[2],
        "event_type": v[3], "event_flag": v[4], "event_id": v[5],
        "dir_header": v[6], "params": list(v[7:10]),
        "move_limit_x": v[10], "move_limit_z": v[11], "pos_type": v[12],
    }
    if v[12] == 0:
        x, z, y = struct.unpack_from("<HHi", raw, 0x1C)
        out["position"] = {"kind": "grid", "x": x, "z": z, "y": y}
    else:
        rail, line, width = struct.unpack_from("<HHh", raw, 0x1C)
        out["position"] = {
            "kind": "rail", "rail_index": rail, "line_grid": line, "width_grid": width,
        }
    return out


def decode_position_trigger(raw):
    """Decode one 0x16-byte EventRec and its raw work gate and position."""
    _exact_size(raw, POSITION_TRIGGER_SIZE, "position trigger")
    script, work_value, work_id, check_type, pos_type = struct.unpack_from("<5H", raw, 0)
    if pos_type not in (0, 1):
        raise ValueError("invalid position trigger posType")
    area = struct.unpack_from("<6H", raw, 0x0A)
    out = {
        "script_id": script, "work_value": work_value, "work_id": work_id,
        "work_id_valid": work_id == 0 or EVENT_WORK_MIN <= work_id <= EVENT_WORK_MAX,
        "check_type": check_type, "pos_type": pos_type,
    }
    if pos_type == 0:
        out["position"] = {
            "kind": "grid", "x": area[0], "z": area[1],
            "size_x": area[2], "size_z": area[3],
            "y": struct.unpack_from("<h", raw, 0x12)[0], "spare": area[5],
        }
    else:
        out["position"] = {
            "kind": "rail", "rail_index": area[0], "line_grid": area[1],
            "width_grid": struct.unpack_from("<h", raw, 0x0E)[0],
            "line_size": area[3], "width_size": area[4], "spare": area[5],
        }
    return out


def decode_zone_events(raw):
    """Decode NPC and position sections; trailing special scripts stay raw."""
    if len(raw) < 8:
        raise ValueError("truncated zone event header")
    bg, npc, connect, position = raw[4:8]
    npc_offset = 8 + bg * BG_EVENT_SIZE
    connect_offset = npc_offset + npc * NPC_SIZE
    position_offset = connect_offset + connect * CONNECT_SIZE
    end = position_offset + position * POSITION_TRIGGER_SIZE
    if len(raw) < end:
        raise ValueError("truncated zone event sections")
    init_offset = _u32(raw, 0)
    if 4 + init_offset != end:
        raise ValueError("zone event sections do not meet the trailing offset")
    return {
        "init_offset": init_offset,
        "counts": {"bg": bg, "npc": npc, "connect": connect, "position": position},
        "npcs": [decode_npc(raw[npc_offset + i * NPC_SIZE:npc_offset + (i + 1) * NPC_SIZE])
                 for i in range(npc)],
        "triggers": [decode_position_trigger(raw[position_offset + i * POSITION_TRIGGER_SIZE:
                                                   position_offset + (i + 1) * POSITION_TRIGGER_SIZE])
                     for i in range(position)],
        "special_scripts": raw[end:],
    }


def decode_trainer(raw):
    """Decode one 0x14-byte a/0/9/2 trainer record."""
    _exact_size(raw, TRAINER_RECORD_SIZE, "trainer record")
    party_type, gender_class, battle_type, party_count = raw[:4]
    if party_type not in range(4):
        raise ValueError("invalid trainer partyType")
    if battle_type not in range(4):
        raise ValueError("invalid trainer battleType")
    if party_count > 6:
        raise ValueError("trainer partyCount exceeds 6")
    return {
        "party_type": party_type, "gender_class": gender_class,
        "battle_type": battle_type, "party_count": party_count,
        "words": list(struct.unpack_from("<4H", raw, 4)),
        "word0c": _u32(raw, 0x0C), "trainer_flags": raw[0x10],
        "heal_after": bool(raw[0x10] & 1), "money_rate": raw[0x11],
        "gift_item": _u16(raw, 0x12),
    }


def decode_party(raw, party_type, party_count):
    """Decode a/0/9/3 entries using the partyType-dependent stride."""
    if type(party_type) is not int or party_type not in range(4):
        raise ValueError("invalid trainer partyType")
    if type(party_count) is not int or not 0 <= party_count <= 6:
        raise ValueError("invalid trainer partyCount")
    stride = PARTY_STRIDES[party_type]
    _exact_size(raw, party_count * stride, "trainer party")
    out = []
    for i in range(party_count):
        offset = i * stride
        dv, ability, level, species, form = struct.unpack_from("<BBHHH", raw, offset)
        entry = {
            "dv": dv, "ability": ability, "level": level,
            "species": species, "form": form,
        }
        if party_type in (2, 3):
            entry["item"] = _u16(raw, offset + 8)
        if party_type in (1, 3):
            move_offset = offset + (10 if party_type == 3 else 8)
            entry["moves"] = list(struct.unpack_from("<4H", raw, move_offset))
        out.append(entry)
    return out


def decode_trainer_party(record_raw, party_raw):
    trainer = decode_trainer(record_raw)
    return {
        "trainer": trainer,
        "party": decode_party(party_raw, trainer["party_type"], trainer["party_count"]),
    }


def _ram_u32(ram, address):
    try:
        value = ram.u32(address)
    except (RuntimeError, ValueError, struct.error, KeyError, IndexError):
        return None
    return value if type(value) is int else None


def _ram_pointer(value):
    return type(value) is int and value > 0 and value & 3 == 0


def read_event_work_block(ram, *, save_control_address, game_system_address):
    """Read aligned EventWork after validating both independent pointer chains."""
    out = {"valid": False, "address": None, "block_size": None,
           "crosscheck_address": None, "raw": None}
    save_control = _ram_u32(ram, save_control_address)
    if not _ram_pointer(save_control):
        return out
    main_save = _ram_u32(ram, save_control + 0x10)
    if not _ram_pointer(main_save):
        return out
    table = _ram_u32(ram, main_save + 0x2C)
    svwk = _ram_u32(ram, main_save + 0x34)
    if not _ram_pointer(table) or not _ram_pointer(svwk):
        return out
    layout = _ram_u32(ram, table + 0x14)
    if not _ram_pointer(layout):
        return out
    entry = layout + EVENT_WORK_BLOCK * 12
    block_id = _ram_u32(ram, entry)
    block_size = _ram_u32(ram, entry + 4)
    offset = _ram_u32(ram, entry + 8)
    if block_id != EVENT_WORK_BLOCK or block_size != EVENT_WORK_BLOCK_SIZE or type(offset) is not int:
        return out
    address = svwk + offset
    game_system = _ram_u32(ram, game_system_address)
    if not _ram_pointer(address) or not _ram_pointer(game_system):
        return out
    game_data = _ram_u32(ram, game_system + 0x1C)
    if not _ram_pointer(game_data):
        return out
    crosscheck = _ram_u32(ram, game_data + 0x1AC)
    out.update(address=address, block_size=block_size, crosscheck_address=crosscheck)
    if not _ram_pointer(crosscheck) or crosscheck != address:
        return out
    try:
        raw = ram.bytes(address, block_size)
    except (RuntimeError, ValueError, struct.error, KeyError, IndexError):
        return out
    if len(raw) != block_size or raw[EVENT_WORK_SIZE:] != bytes(block_size - EVENT_WORK_SIZE):
        return out
    out.update(valid=True, raw=raw)
    return out


def _valid_event_work_block(raw, block_id):
    if block_id != EVENT_WORK_BLOCK or not isinstance(raw, (bytes, bytearray)):
        return False
    if len(raw) == EVENT_WORK_SIZE:
        return True
    return (len(raw) == EVENT_WORK_BLOCK_SIZE and
            raw[EVENT_WORK_SIZE:] == bytes(EVENT_WORK_BLOCK_SIZE - EVENT_WORK_SIZE))


def read_event_flag(raw, flag_id, block_id=EVENT_WORK_BLOCK):
    valid = (_valid_event_work_block(raw, block_id) and type(flag_id) is int
             and EVENT_FLAG_MIN <= flag_id <= EVENT_FLAG_MAX)
    if not valid:
        return _result(False)
    byte = raw[EVENT_FLAG_OFFSET + (flag_id >> 3)]
    return _result(True, int(bool(byte & (1 << (flag_id % 8)))))


def read_event_work(raw, work_id, block_id=EVENT_WORK_BLOCK):
    valid = (_valid_event_work_block(raw, block_id) and type(work_id) is int
             and EVENT_WORK_MIN <= work_id <= EVENT_WORK_MAX)
    if not valid:
        return _result(False)
    return _result(True, _u16(raw, 2 * (work_id - EVENT_WORK_MIN)))


def trainer_id_from_event(event_id):
    """Map a trainer-eye eventId; reject the 0xFFFF non-trainer sentinel."""
    valid = type(event_id) is int and 3000 <= event_id < 0xFFFF
    if not valid:
        return _result(False)
    return _result(True, event_id - (3000 if event_id < 5000 else 5000))


def read_trainer_eye(raw, event_id, event_flag, trainer_count, block_id=EVENT_WORK_BLOCK):
    """Read defeat state without conflating NPC eventFlag and defeatFlag.

    value is 0/1 only when the event, trainer, flag, and save block are valid.
    Caller must already identify a trainer-eye NPC; event type/sight are not decoded.
    """
    out = {
        "valid": False, "value": None, "event_id": event_id, "event_flag": event_flag,
        "trainer_id": None, "defeat_flag": None,
    }
    mapped = trainer_id_from_event(event_id)
    if not mapped["valid"]:
        return out
    trainer_id = mapped["value"]
    defeat_flag = trainer_id + DEFEAT_FLAG_BASE
    out.update(trainer_id=trainer_id, defeat_flag=defeat_flag)
    if (type(trainer_count) is not int
            or not TRAINER_ID_MIN <= trainer_id < trainer_count):
        return out
    flag = read_event_flag(raw, defeat_flag, block_id)
    out.update(valid=flag["valid"], value=flag["value"])
    return out
