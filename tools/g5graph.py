"""Offline Pokémon White map ConnectData and arrival parsing.

The layouts and arithmetic follow the matched C in /tmp/aletheia.  Event
members are selected by the zone header's eventDataId (+0x16), not by zone id.
`connect_exit_offset` takes an FX32 grid position (or a rail-location dict).
`arrival_tile` returns a tagged dict: grid arrivals include a tile, while
special, rail, disabled, and fallback arrivals stay explicit.

Classification is for offline handling, not a claim about live triggering.
Walk types are 0/5/6 and door type is 1, as in field_event_check.c. Front
types 2/3/4 use the faced front tile and have distinct entrance animations.
Other ExitTypes are `fallback` here because their trigger rules are not
verified by this parser.  No RAM, emulator, collision, or input code.
"""
import struct

ZONE_HEADER_SIZE = 0x30
EVENT_DATA_ID_OFFSET = 0x16
BG_EVENT_SIZE = 0x14
NPC_SIZE = 0x24
CONNECT_SIZE = 0x14
SPECIAL_EXIT_ID = 0x100
DISABLED_ID = 0xFFFF
WALK_EXIT_TYPES = frozenset((0, 5, 6))
DOOR_EXIT_TYPE = 1
FRONT_EXIT_TYPES = frozenset((2, 3, 4))

_MASK32 = 0xFFFFFFFF


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _c_div(numerator, denominator):
    """Signed C division: truncate toward zero, unlike Python //."""
    if denominator == 0:
        raise ValueError("division by zero")
    quotient = abs(numerator) // abs(denominator)
    return -quotient if (numerator < 0) != (denominator < 0) else quotient


def _s32(value):
    value &= _MASK32
    return value - 0x100000000 if value & 0x80000000 else value


def _s16(value):
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def _as_connect(connect):
    if isinstance(connect, (bytes, bytearray, memoryview)):
        return decode_connect(connect)
    return connect


def _area(connect):
    return connect.get("area", connect.get("position", connect))


def zone_event_member(headers, members, zone):
    """Return (eventDataId, member), selecting through the zone header."""
    if not headers or len(headers) % ZONE_HEADER_SIZE:
        raise ValueError("invalid zone header table")
    if type(zone) is not int or not 0 <= zone < len(headers) // ZONE_HEADER_SIZE:
        raise ValueError("invalid zone id")
    event_data_id = _u16(headers, zone * ZONE_HEADER_SIZE + EVENT_DATA_ID_OFFSET)
    if event_data_id >= len(members):
        raise ValueError("eventDataId outside event member table")
    return event_data_id, members[event_data_id]


def classify_connect(connect):
    """Return disabled/special/rail/walk/door/front/fallback for offline handling.

    `fallback` means that this module has no verified trigger rule for the
    record; it does not mean that the game disables the connect.
    """
    connect = _as_connect(connect)
    if connect["zone_id"] == DISABLED_ID or connect["exit_id"] == DISABLED_ID:
        return "disabled"
    if connect["exit_id"] == SPECIAL_EXIT_ID:
        return "special"
    if connect["pos_type"] == 1:
        return "rail"
    if connect["exit_type"] in WALK_EXIT_TYPES:
        return "walk"
    if connect["exit_type"] == DOOR_EXIT_TYPE:
        return "door"
    if connect["exit_type"] in FRONT_EXIT_TYPES:
        return "front"
    return "fallback"


def decode_connect(raw):
    """Decode one 20-byte grid or rail ConnectData record."""
    if len(raw) != CONNECT_SIZE:
        raise ValueError("ConnectData must be 0x14 bytes")
    zone_id, exit_id, exit_dir, exit_type, pos_type = struct.unpack_from("<HHBBH", raw, 0)
    if pos_type not in (0, 1):
        raise ValueError("invalid ConnectData posType")
    out = {
        "zone_id": zone_id,
        "exit_id": exit_id,
        "exit_dir": exit_dir,
        "exit_type": exit_type,
        "pos_type": pos_type,
    }
    if pos_type == 0:
        x, y, z, size_x, size_z, spare = struct.unpack_from("<hhhHHH", raw, 8)
        area = {
            "kind": "grid", "x": x, "y": y, "z": z,
            "size_x": size_x, "size_z": size_z, "spare": spare,
        }
    else:
        rail_index, line_grid, width_grid, line_size, width_size, flip_mode = \
            struct.unpack_from("<HHhHHH", raw, 8)
        area = {
            "kind": "rail", "rail_index": rail_index, "line_grid": line_grid,
            "width_grid": width_grid, "line_size": line_size,
            "width_size": width_size, "flip_mode": flip_mode,
        }
    out["area"] = area
    # Keep the same nested-position spelling as the other offline decoders.
    out["position"] = area
    out["class"] = classify_connect(out)
    return out


# A natural alternative spelling for callers that use parse_* decoders.
parse_connect = decode_connect


def zone_connects(headers, members, zone):
    """Decode every connect in a zone, including disabled and intra-zone ones."""
    event_data_id, raw = zone_event_member(headers, members, zone)
    if len(raw) < 8:
        raise ValueError("truncated zone event header")
    bg_count, npc_count, connect_count, _position_count = raw[4:8]
    offset = 8 + bg_count * BG_EVENT_SIZE + npc_count * NPC_SIZE
    end = offset + connect_count * CONNECT_SIZE
    if len(raw) < end:
        raise ValueError("truncated zone connect section")
    out = []
    for index in range(connect_count):
        start = offset + index * CONNECT_SIZE
        connect = decode_connect(raw[start:start + CONNECT_SIZE])
        connect.update(source_zone=zone, event_data_id=event_data_id, index=index)
        out.append(connect)
    return out


connects_for_zone = zone_connects


def connect_exit_dir(connect):
    """Map ConnectData.exitDir with EVENTDATA_SYSTEM_ConnectExitDirToDir."""
    connect = _as_connect(connect)
    return {1: 0, 2: 1, 3: 2, 4: 3}.get(connect["exit_dir"], 1)


def _grid_position(position):
    if isinstance(position, dict):
        return position["x"], position.get("y", 0), position["z"]
    if len(position) == 2:
        return position[0], 0, position[1]
    if len(position) == 3:
        return position
    raise ValueError("grid position must be (x, z) or (x, y, z)")


def _rail_position(position):
    if isinstance(position, dict):
        return position["rail_index"], position["line_grid"], position["width_grid"]
    if len(position) == 3:
        return position
    raise ValueError("rail position must be (rail_index, line_grid, width_grid)")


def connect_exit_offset(connect, position):
    """Return the C u16 packed size/offset/direction for a trigger position.

    Grid positions are FX32 vectors.  Rail positions contain integer rail
    index, line grid, and signed width grid values.  The rail index is not
    consulted by the matched C offset calculation.
    """
    connect = _as_connect(connect)
    area = _area(connect)
    direction = connect_exit_dir(connect)
    if connect["pos_type"] == 0:
        x, _y, z = _grid_position(position)
        if area["size_x"] > 1:
            size = area["size_x"]
            offset = _c_div((x >> 12) - area["x"], 16)
        elif area["size_z"] > 1:
            size = area["size_z"]
            offset = _c_div((z >> 12) - area["z"], 16)
        else:
            return (direction << 8) | 0x10
    elif connect["pos_type"] == 1:
        _rail_index, line_grid, width_grid = _rail_position(position)
        flip_line = area["flip_mode"] in (0, 2)
        flip_width = area["flip_mode"] in (1, 2)
        if area["width_size"] > 1:
            size = area["width_size"]
            offset = width_grid - area["width_grid"]
            if flip_width:
                offset = size - 1 - offset
        elif area["line_size"] > 1:
            size = area["line_size"]
            offset = line_grid - area["line_grid"]
            if flip_line:
                offset = size - 1 - offset
        else:
            return (direction << 8) | 0x10
    else:
        raise ValueError("invalid ConnectData posType")
    return ((size << 4) | offset | (direction << 8)) & 0xFFFF


def _recenter(offset, half_arrival, half_size, subtract_one=False):
    """Evaluate the C unsigned expression, then assign it to a signed int."""
    first = (half_arrival - (1 if subtract_one else 0)) & _MASK32
    delta = ((offset & _MASK32) - (half_size & _MASK32)) & _MASK32
    return _s32(first + delta)


def calc_exit_offset(exit_info, player_dir, is_rail=0, flip_mode=0, arrival_size=1):
    """Transcribe EVENTDATA_SYSTEM_CalcExitOffset, including its u16 result."""
    if exit_info == 0:
        return 0
    arrival_size &= 0xFFFF  # The C parameter is u16.
    size = (exit_info & 0xF0) >> 4
    offset = exit_info & 0x0F
    exit_dir = (exit_info & 0xF00) >> 8
    if ((exit_dir == 0 and player_dir == 3)
            or (exit_dir == 1 and player_dir == 2)
            or (exit_dir == 3 and player_dir == 0)
            or (exit_dir == 2 and player_dir == 1)):
        offset = (size - 1) - offset
    if is_rail:
        if flip_mode == 0 and exit_dir in (2, 3):
            offset = (size - 1) - offset
        elif flip_mode == 1 and exit_dir in (0, 1):
            offset = (size - 1) - offset
        elif flip_mode == 2:
            offset = (size - 1) - offset

    arrival_width = arrival_size
    half_size = size // 2
    size_diff = arrival_width - size
    half_arrival = arrival_width // 2
    if size_diff != 0:
        if size_diff % 2 != 0:
            if arrival_width % 2 != 0:
                # These are unsigned comparisons in the matched C.
                if (offset & _MASK32) < half_size:
                    half_size = (half_size - 1) & _MASK32
                    offset = _recenter(offset, half_arrival, half_size)
                else:
                    offset = _recenter(offset, half_arrival, half_size)
            else:
                if (offset & _MASK32) <= half_size:
                    offset = _recenter(offset, half_arrival, half_size, True)
                else:
                    offset = _recenter(offset, half_arrival, half_size)
        else:
            offset = _recenter(offset, half_arrival, half_size)
    if offset < 0:
        offset = 0
    elif offset >= arrival_size:
        offset = arrival_width - 1
    return offset & 0xFFFF


def _tile_from_fx(value):
    """Convert as FLDMMDL_InitPosition: (value >> 4) / 4096 in C."""
    return _c_div(value >> 4, 4096)


def arrival_tile(connect, exit_info):
    """Resolve a destination ConnectData to an explicit tagged arrival.

    Grid `tile` is (x, z), with height kept separate.  Rail arrivals return
    rail coordinates, never a fabricated x/z tile.  Special arrivals need the
    runtime special location; a missing connect is the zone-start fallback.
    """
    if connect is None:
        return {"kind": "fallback", "tile": None,
                "reason": "destination connect missing; game uses zone start"}
    connect = _as_connect(connect)
    if classify_connect(connect) == "disabled":
        return {"kind": "disabled", "tile": None}
    if connect["exit_id"] == SPECIAL_EXIT_ID:
        return {"kind": "special", "tile": None,
                "reason": "runtime special location required"}
    area = _area(connect)
    direction = connect_exit_dir(connect)
    if connect["pos_type"] == 1:
        line_grid = area["line_grid"]
        width_grid = area["width_grid"]
        if area["width_size"] > 1:
            offset = calc_exit_offset(exit_info, direction, 1,
                                      area["flip_mode"], area["width_size"])
            width_grid = _s16(width_grid + _s16(offset))
        elif area["line_size"] > 1:
            offset = calc_exit_offset(exit_info, direction, 1,
                                      area["flip_mode"], area["line_size"])
            line_grid = (line_grid + offset) & 0xFFFF
        return {
            "kind": "rail", "tile": None, "rail_index": area["rail_index"],
            "line_grid": line_grid, "width_grid": width_grid,
            "dir": connect["exit_dir"],
        }

    x = area["x"] << 12
    y = area["y"] << 12
    z = area["z"] << 12
    if area["size_x"] > 1:
        x += calc_exit_offset(exit_info, direction, 0, 0, area["size_x"]) << 16
    elif area["size_z"] > 1:
        z += calc_exit_offset(exit_info, direction, 0, 0, area["size_z"]) << 16
    return {
        "kind": "grid", "tile": (_tile_from_fx(x), _tile_from_fx(z)),
        "height": _tile_from_fx(y), "fixed": (x, y, z),
        "dir": connect["exit_dir"], "connect_class": classify_connect(connect),
    }


def resolve_arrival(headers, members, source_zone, connect_index, position=None):
    """Resolve one source connect through the destination zone's event member.

    This is offline data resolution only.  A missing destination exit is
    labelled fallback; this module does not guess the zone-start/rail location.
    An omitted position selects the C caller's explicit zero exitOffset path.
    """
    sources = zone_connects(headers, members, source_zone)
    if type(connect_index) is not int or not 0 <= connect_index < len(sources):
        return {"kind": "fallback", "arrival": {
            "kind": "fallback", "tile": None, "reason": "source connect missing"}}
    source = sources[connect_index]
    result = {
        "source_zone": source_zone, "connect_index": connect_index,
        "target_zone": source["zone_id"], "target_exit": source["exit_id"],
        "source_class": classify_connect(source),
    }
    if result["source_class"] == "disabled":
        result["arrival"] = {"kind": "disabled", "tile": None}
        result["kind"] = "disabled"
        return result
    if position is not None:
        result["exit_info"] = connect_exit_offset(source, position)
    else:
        result["exit_info"] = 0
    if source["exit_id"] == SPECIAL_EXIT_ID:
        result["arrival"] = {"kind": "special", "tile": None,
                             "reason": "runtime special location required"}
        result["kind"] = "special"
        return result
    try:
        targets = zone_connects(headers, members, source["zone_id"])
    except (ValueError, IndexError):
        result["arrival"] = {"kind": "fallback", "tile": None,
                             "reason": "destination event member unavailable; game uses zone start"}
        result["kind"] = "fallback"
        return result
    if source["exit_id"] >= len(targets):
        result["arrival"] = {"kind": "fallback", "tile": None,
                             "reason": "destination exit missing; game uses zone start"}
        result["kind"] = "fallback"
        return result
    target = targets[source["exit_id"]]
    arrival = arrival_tile(target, result["exit_info"])
    arrival.update(zone_id=source["zone_id"], connect_index=source["exit_id"])
    result["arrival"] = arrival
    result["target_class"] = classify_connect(target)
    result["kind"] = arrival["kind"]
    return result
