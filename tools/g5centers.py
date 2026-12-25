"""Offline, read-only talk geometry for explicitly selected field NPCs.

This module does not classify scripts as healing and never reads live state.  The
caller must supply both the event IDs to inspect and evidence for static move
codes.  In particular, event ID 2100 has no special meaning here.

Geometry follows FIELD_EVENT_CHECK_SearchGridFrontMddl: the player looks at the
front tile, or one tile beyond a counter.  Direct geometry accepts a static NPC
as the front occupant on a non-counter tile.  Counter geometry additionally
requires blocked terrain 0xD4.  Approach tiles must be free and reachable by BFS
from an explicit arrival tile.  dir_header is recorded as header metadata only;
it is never treated as live facing.

Collision is complete only for one fully decoded permission section per map
cell.  Unknown formats, multiple height sections, conflicting overlaps, and
missing terrain/blocked arrays fail closed.  NPC height uses the matched C
expression (posY >> 4) / 4096, decoded from the raw record rather than the
rounded convenience position decoder.  The shift is arithmetic and happens
before C division truncates toward zero.

Public API:
  derive_profiles(game, zone, arrival_tile, *, healing_event_ids,
                  static_move_codes=(), arrival_height=None)

healing_event_ids is required and has no default; its name records the caller's
classification, which this module does not independently verify.  A zone call
returns a profile only when exactly one approach survives and there are no
blockers.  Multiple approaches, moving/unproven NPCs, unevaluated nonzero spawn
 gates, height mismatches, and incomplete evidence return blockers, not a guess.
"""

from collections import deque
import struct

import g5events
import g5graph

COUNTER_TERRAIN = 0xD4
NPC_SIZE = 0x24
BG_SIZE = 0x14
DIRECTIONS = (
    ("up", (0, -1)),
    ("down", (0, 1)),
    ("left", (-1, 0)),
    ("right", (1, 0)),
)


class EvidenceError(Exception):
    """Offline evidence is absent, ambiguous, or unsupported."""


def _blocker(code, message, **details):
    return {"code": code, "message": message, **details}


def _result(zone, arrival, event_ids, profiles, blockers, rejected):
    return {
        "ok": not blockers and len(profiles) == 1,
        "zone": zone,
        "arrival_tile": arrival,
        "caller_event_ids": sorted(event_ids),
        "profiles": profiles,
        "blockers": blockers,
        "rejected": rejected,
    }


def _id_set(values, name, maximum):
    if isinstance(values, (str, bytes)) or values is None:
        raise EvidenceError("%s must be an explicit collection of integers" % name)
    try:
        result = set(values)
    except TypeError as exc:
        raise EvidenceError("%s must be an iterable collection" % name) from exc
    if any(isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= maximum for v in result):
        raise EvidenceError("%s contains an invalid integer" % name)
    return result


def _arrival(value, height):
    if not isinstance(value, (tuple, list)) or len(value) not in (2, 3):
        raise EvidenceError("arrival_tile must be (x, z) or (x, z, height)")
    if any(isinstance(v, bool) or not isinstance(v, int) for v in value):
        raise EvidenceError("arrival_tile contains a non-integer")
    x, z = value[:2]
    if x < 0 or z < 0:
        raise EvidenceError("arrival_tile coordinates must be nonnegative")
    tuple_height = value[2] if len(value) == 3 else None
    if tuple_height is not None and height is not None and tuple_height != height:
        raise EvidenceError("arrival height arguments conflict")
    return (x, z), (height if height is not None else tuple_height)


def _zone_cells(game, zone):
    """Return (cell_x, cell_z, chunk) without using the module-global ROM."""
    info = game.zone_map(zone)
    matrix = info["matrix"]
    fmt, w, h = matrix["fmt"], matrix["w"], matrix["h"]
    if w <= 0 or h <= 0 or len(matrix["cells"]) != w * h:
        raise EvidenceError("invalid matrix dimensions")
    if fmt == 0:
        if w * h != 1:
            raise EvidenceError("multi-cell fmt-0 collision is not proven")
        cell = info.get("cell") or (0, 0)
        chunk = info.get("chunk")
        if chunk is None:
            chunk = matrix["cells"][0]
        return [(cell[0], cell[1], chunk)]
    if fmt == 1:
        zones = matrix.get("zones")
        if zones is None or len(zones) != w * h:
            raise EvidenceError("fmt-1 zone ownership is incomplete")
        cells = [
            (i % w, i // w, matrix["cells"][i])
            for i, owner in enumerate(zones)
            if owner == zone
        ]
        if not cells:
            raise EvidenceError("zone has no fmt-1 map cell")
        return cells
    raise EvidenceError("unknown matrix format %r" % (fmt,))


def _load_tiles(game, zone):
    """Decode one unambiguous terrain/blockied value for every available tile."""
    tiles = {}
    for cx, cz, chunk in _zone_cells(game, zone):
        try:
            sections = game.permissions(chunk)
        except Exception as exc:
            raise EvidenceError("permission decode failed for chunk %r" % (chunk,)) from exc
        # shortcut: one permission section per cell; decode height layers before relaxing this.
        if len(sections) != 1:
            raise EvidenceError(
                "chunk %r has %d permission sections; exactly one is required"
                % (chunk, len(sections))
            )
        section = sections[0]
        try:
            w, h = section["w"], section["h"]
            blocked, terrain = section["blocked"], section["terrain"]
        except (KeyError, TypeError) as exc:
            raise EvidenceError("chunk %r lacks terrain/blockied evidence" % (chunk,)) from exc
        if (
            isinstance(w, bool)
            or isinstance(h, bool)
            or not isinstance(w, int)
            or not isinstance(h, int)
            or not 0 < w <= 32
            or not 0 < h <= 32
            or len(blocked) != w * h
            or len(terrain) != w * h
        ):
            raise EvidenceError("chunk %r has inconsistent permission dimensions" % (chunk,))
        for i in range(w * h):
            if blocked[i] not in (0, 1) or isinstance(terrain[i], bool) or not isinstance(terrain[i], int):
                raise EvidenceError("chunk %r has an invalid permission tile" % (chunk,))
            pos = (cx * 32 + i % w, cz * 32 + i // w)
            value = (bool(blocked[i]), terrain[i])
            if pos in tiles and tiles[pos] != value:
                raise EvidenceError("conflicting collision overlap at %r" % (pos,))
            tiles[pos] = value
    if not tiles:
        raise EvidenceError("zone has no decoded collision tiles")
    return tiles


def _free(tiles, pos):
    return pos in tiles and not tiles[pos][0]


def _bfs(tiles, start, goal, occupied=()):
    # shortcut: only the selected static NPC occupancy is proven; model other NPCs when decoded.
    if start in occupied or goal in occupied or not _free(tiles, start) or not _free(tiles, goal):
        return None
    queue = deque([start])
    previous = {start: None}
    while queue:
        pos = queue.popleft()
        if pos == goal:
            path = []
            while pos is not None:
                path.append(pos)
                pos = previous[pos]
            path.reverse()
            return path
        x, z = pos
        for _, (dx, dz) in DIRECTIONS:
            nxt = (x + dx, z + dz)
            if nxt not in previous and nxt not in occupied and _free(tiles, nxt):
                previous[nxt] = pos
                queue.append(nxt)
    return None


def _fx_height(value):
    """Matched C: arithmetic (value >> 4), then C division by 4096."""
    return g5graph._c_div(value >> 4, 4096)


def _selected_npcs(game, zone, event_ids):
    event_data_id = game.header(zone)["entities"]
    raw = game.zone_events[event_data_id]
    decoded = g5events.decode_zone_events(raw)
    bg_count, npc_count = raw[4], raw[5]
    base = 8 + bg_count * BG_SIZE
    if len(decoded["npcs"]) != npc_count or len(raw) < base + npc_count * NPC_SIZE:
        raise EvidenceError("NPC count/raw records are inconsistent")
    selected = []
    for index, npc in enumerate(decoded["npcs"]):
        if npc["event_id"] not in event_ids:
            continue
        offset = base + index * NPC_SIZE
        record = raw[offset:offset + NPC_SIZE]
        height_fx = struct.unpack_from("<i", record, 0x20)[0]
        item = dict(npc)
        item["npc_index"] = index
        item["height_fx"] = height_fx
        item["height"] = _fx_height(height_fx)
        selected.append(item)
    return selected


def _spawn_gate(npc):
    flag = npc["event_flag"]
    if flag == 0:
        return {"event_flag": 0, "required": False, "eligible": True, "value": 0}, None
    gate = {"event_flag": flag, "required": True, "eligible": None, "value": None}
    return gate, _blocker(
        "SPAWN_GATE",
        "nonzero event_flag requires offline spawn eligibility evidence; EventWork was not read",
        event_id=npc["event_id"],
        npc_index=npc["npc_index"],
        spawn_gate=gate,
    )


def _rejection(candidate, npc):
    return {
        "code": "UNREACHABLE",
        "event_id": npc["event_id"],
        "npc_index": npc["npc_index"],
        "kind": candidate["kind"],
        "nurse_tile": candidate["nurse"],
        "front_tile": candidate["front"],
        "approach_tile": candidate["approach"],
        "facing": candidate["facing"],
    }


def _profile(candidate, npc, arrival, arrival_height):
    gate, _ = _spawn_gate(npc)
    return {
        "zone": candidate["zone"],
        "event_id": npc["event_id"],
        "npc_index": npc["npc_index"],
        "obj_id": npc["obj_id"],
        "kind": candidate["kind"],
        "nurse_tile": candidate["nurse"],
        "front_tile": candidate["front"],
        "counter_tile": candidate["front"] if candidate["kind"] == "counter" else None,
        "approach_tile": candidate["approach"],
        "facing": candidate["facing"],
        "arrival_tile": arrival,
        "arrival_height": arrival_height,
        "npc_height": npc["height"],
        "npc_height_fx": npc["height_fx"],
        "path": candidate["path"],
        "event_flag": npc["event_flag"],
        "spawn_gate": gate,
        "move_code": npc["move_code"],
        "move_limit_x": npc["move_limit_x"],
        "move_limit_z": npc["move_limit_z"],
        "dir_header": npc["dir_header"],
        "dir_header_used_as_facing": False,
    }


def derive_profiles(game, zone, arrival_tile, *, healing_event_ids, static_move_codes=(), arrival_height=None):
    """Derive one fail-closed direct/counter profile from offline ROM data only."""
    blockers, rejected = [], []
    try:
        arrival, height = _arrival(arrival_tile, arrival_height)
        event_ids = _id_set(healing_event_ids, "healing_event_ids", 0xFFFF)
        move_codes = _id_set(static_move_codes, "static_move_codes", 0xFF)
        if not event_ids:
            raise EvidenceError("healing_event_ids must not be empty")
    except EvidenceError as exc:
        arrival = arrival_tile if isinstance(arrival_tile, tuple) else None
        return _result(zone, arrival, set(), [], [_blocker("INVALID_ARGUMENT", str(exc))], rejected)

    if height is None or isinstance(height, bool) or not isinstance(height, int):
        blockers.append(_blocker("HEIGHT_EVIDENCE", "an explicit integer arrival_height is required"))
    try:
        tiles = _load_tiles(game, zone)
    except EvidenceError as exc:
        blockers.append(_blocker("INCOMPLETE_COLLISION", str(exc)))
        return _result(zone, arrival, event_ids, [], blockers, rejected)
    except (KeyError, IndexError, TypeError, ValueError, struct.error) as exc:
        blockers.append(_blocker("INCOMPLETE_COLLISION", "zone map evidence could not be decoded: %s" % exc))
        return _result(zone, arrival, event_ids, [], blockers, rejected)
    if not _free(tiles, arrival):
        code = "ARRIVAL_BLOCKED" if arrival in tiles else "INCOMPLETE_COLLISION"
        blockers.append(_blocker(code, "arrival tile is blocked or has no decoded collision", arrival_tile=arrival))
        return _result(zone, arrival, event_ids, [], blockers, rejected)

    try:
        npcs = _selected_npcs(game, zone, event_ids)
    except (EvidenceError, KeyError, IndexError, struct.error, ValueError) as exc:
        blockers.append(_blocker("EVENT_DECODE", "selected NPC evidence could not be decoded: %s" % exc))
        return _result(zone, arrival, event_ids, [], blockers, rejected)
    if not npcs:
        blockers.append(_blocker("NO_MATCHING_NPC", "no grid/rail NPC record has a caller-supplied event ID"))
        return _result(zone, arrival, event_ids, [], blockers, rejected)

    valid = []
    for npc in npcs:
        event_id, index = npc["event_id"], npc["npc_index"]
        if npc["position"]["kind"] != "grid" or npc.get("pos_type") != 0:
            blockers.append(_blocker("UNSUPPORTED_NPC_KIND", "only static grid NPC geometry is supported",
                                     event_id=event_id, npc_index=index,
                                     kind=npc["position"]["kind"]))
            continue
        if npc["move_limit_x"] != 0 or npc["move_limit_z"] != 0:
            blockers.append(_blocker("MOVING_NPC", "nonzero move limits are not static geometry",
                                     event_id=event_id, npc_index=index,
                                     move_limit_x=npc["move_limit_x"], move_limit_z=npc["move_limit_z"]))
            continue
        if npc["move_code"] not in move_codes:
            blockers.append(_blocker("MOVE_EVIDENCE", "move_code lacks caller-supplied static evidence",
                                     event_id=event_id, npc_index=index, move_code=npc["move_code"]))
            continue
        gate, gate_blocker = _spawn_gate(npc)
        if gate_blocker is not None:
            blockers.append(gate_blocker)
            continue
        if height is None or isinstance(height, bool) or not isinstance(height, int):
            continue
        # shortcut: exact equality is narrower than C's one-unit search; keep until height evidence improves.
        if npc["height"] != height:
            blockers.append(_blocker("HEIGHT_MISMATCH", "NPC and arrival heights differ",
                                     event_id=event_id, npc_index=index,
                                     npc_height=npc["height"], arrival_height=height,
                                     npc_height_fx=npc["height_fx"]))
            continue
        nurse = (npc["position"]["x"], npc["position"]["z"])
        if nurse not in tiles:
            blockers.append(_blocker("INCOMPLETE_COLLISION", "NPC tile has no decoded collision",
                                     event_id=event_id, npc_index=index, nurse_tile=nurse))
            continue

        for facing, (dx, dz) in DIRECTIONS:
            nx, nz = nurse
            # Direct: approach -> front/nurse.  NPC occupancy is distinct from terrain.
            approach = (nx - dx, nz - dz)
            front = nurse
            if tiles[front][1] != COUNTER_TERRAIN and _free(tiles, approach):
                path = _bfs(tiles, arrival, approach, occupied={nurse})
                candidate = {"zone": zone, "kind": "direct", "nurse": nurse, "front": front,
                             "approach": approach, "facing": facing, "path": path,
                             "event_id": event_id, "npc_index": index}
                if path is None:
                    rejected.append(_rejection(candidate, npc))
                else:
                    valid.append((candidate, npc))
            # Counter: approach -> blocked 0xD4 front -> nurse one tile beyond.
            front = (nx - dx, nz - dz)
            approach = (nx - 2 * dx, nz - 2 * dz)
            if (front in tiles and tiles[front][0] and tiles[front][1] == COUNTER_TERRAIN
                    and _free(tiles, approach)):
                path = _bfs(tiles, arrival, approach, occupied={nurse})
                candidate = {"zone": zone, "kind": "counter", "nurse": nurse, "front": front,
                             "approach": approach, "facing": facing, "path": path,
                             "event_id": event_id, "npc_index": index}
                if path is None:
                    rejected.append(_rejection(candidate, npc))
                else:
                    valid.append((candidate, npc))

    if len(valid) > 1:
        candidates = [
            {"event_id": npc["event_id"], "npc_index": npc["npc_index"], "kind": candidate["kind"],
             "approach_tile": candidate["approach"], "facing": candidate["facing"]}
            for candidate, npc in valid
        ]
        blockers.append(_blocker("AMBIGUOUS_APPROACHES", "multiple valid approaches; no approach was selected",
                                 candidates=candidates))
    elif valid and not blockers:
        candidate, npc = valid[0]
        profile = _profile(candidate, npc, arrival, height)
        return _result(zone, arrival, event_ids, [profile], [], rejected)
    elif not valid and not blockers:
        blockers.append(_blocker("NO_VALID_APPROACH", "no free, reachable, geometrically valid approach",
                                 rejected_count=len(rejected)))
    return _result(zone, arrival, event_ids, [], blockers, rejected)
