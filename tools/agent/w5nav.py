"""Offline connect routing for Pokémon White.

Graph edges come from g5graph.zone_connects, so zone headers select event
members by eventDataId. Only grid walk/door/front connects with decoded
one-axis geometry and zero height are routed. Approach validation uses the
existing w5ram collision grid; it does not read RAM or send input.

Door type 1 crosses from its source tile toward the faced blocked front tile.
Front types 2/3/4 cross from the tile behind the source toward that source
tile. Walk types 0/5/6 step from an adjacent free tile onto the source tile.
These trigger distinctions follow field_event_check.c; entrance animation and
live arrival behavior remain runtime checks, not offline guarantees.
"""
from collections import deque

import g5graph

DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
FACING_BY_EXIT_DIR = {2: "up", 1: "down", 4: "left", 3: "right"}
SUPPORTED_CLASSES = frozenset(("walk", "door", "front"))

# shortcut: Two-axis, oversized, and nonzero-height connects stay blocked until verified.
def _area_blocker(area):
    if area.get("kind") != "grid":
        return "non-grid connect area"
    size_x, size_z = area["size_x"], area["size_z"]
    if size_x <= 0 or size_z <= 0:
        return "non-positive connect size"
    if size_x > 15 or size_z > 15:
        return "connect size exceeds packed four-bit offset"
    if size_x > 1 and size_z > 1:
        return "two-axis multi-cell connect is unproven"
    if (area["x"] - 8) % 16 or (area["z"] - 8) % 16:
        return "connect tile center is not aligned"
    return None


def _skip(skipped, source, reason, target=None, tile=None):
    record = {
        "source_zone": source["source_zone"],
        "connect_index": source["index"],
        "event_data_id": source["event_data_id"],
        "target_zone": source["zone_id"],
        "target_exit": source["exit_id"],
        "class": source["class"],
        "reason": reason,
    }
    if target is not None:
        record["target_class"] = target["class"]
    if tile is not None:
        record["source_tile"] = tile
    skipped.append(record)


def build_graph(headers, members, zone_count):
    """Return ({zone: [edge]}, skipped_records) using header eventDataId."""
    graph = {zone: [] for zone in range(zone_count)}
    skipped = []
    cache = {}

    def connects(zone):
        if zone not in cache:
            cache[zone] = g5graph.zone_connects(headers, members, zone)
        return cache[zone]

    for zone in range(zone_count):
        try:
            sources = connects(zone)
        except (ValueError, IndexError) as exc:
            skipped.append({"source_zone": zone, "connect_index": None,
                            "reason": "invalid zone event data: %s" % exc})
            continue
        for source in sources:
            source_class = g5graph.classify_connect(source)
            if source_class not in SUPPORTED_CLASSES:
                reason = {
                    "disabled": "disabled connect",
                    "special": "special connect needs runtime location",
                    "rail": "rail connect is unsupported",
                    "fallback": "unknown exit type %d" % source["exit_type"],
                }.get(source_class, "unsupported connect class " + source_class)
                _skip(skipped, source, reason)
                continue
            if source["exit_dir"] not in FACING_BY_EXIT_DIR:
                _skip(skipped, source, "unknown source exit_dir %d" % source["exit_dir"])
                continue
            target_zone = source["zone_id"]
            if target_zone not in graph:
                _skip(skipped, source, "target zone outside header table")
                continue
            area = source["area"]
            blocker = _area_blocker(area)
            if blocker is None and area["y"] != 0:
                blocker = "nonzero source height is unsupported"
            if blocker:
                _skip(skipped, source, blocker)
                continue
            try:
                targets = connects(target_zone)
            except (ValueError, IndexError) as exc:
                _skip(skipped, source, "destination event data unavailable: %s" % exc)
                continue
            if source["exit_id"] >= len(targets):
                _skip(skipped, source, "destination connect missing; zone-start fallback is unsupported")
                continue
            target = targets[source["exit_id"]]
            target_class = g5graph.classify_connect(target)
            if target_class not in SUPPORTED_CLASSES:
                _skip(skipped, source, "unsupported destination class " + target_class, target)
                continue
            if target["exit_dir"] not in FACING_BY_EXIT_DIR:
                _skip(skipped, source, "unknown destination exit_dir %d" % target["exit_dir"], target)
                continue
            blocker = _area_blocker(target["area"])
            if blocker is None and target["area"]["y"] != 0:
                blocker = "nonzero destination height is unsupported"
            if blocker:
                _skip(skipped, source, "destination " + blocker, target)
                continue

            crossings = []
            size_x, size_z = area["size_x"], area["size_z"]
            for offset in range(max(size_x, size_z)):
                raw_x = area["x"] + (offset * 16 if size_x > 1 else 0)
                raw_z = area["z"] + (offset * 16 if size_z > 1 else 0)
                source_tile = ((raw_x - 8) // 16, (raw_z - 8) // 16)
                position = (raw_x << 12, area["y"] << 12, raw_z << 12)
                exit_info = g5graph.connect_exit_offset(source, position)
                arrival = g5graph.arrival_tile(target, exit_info)
                if arrival["kind"] != "grid" or arrival.get("tile") is None:
                    _skip(skipped, source, "destination arrival is " + arrival["kind"],
                          target, source_tile)
                    continue
                if arrival.get("height") != 0:
                    _skip(skipped, source, "nonzero arrival height is unsupported",
                          target, source_tile)
                    continue
                if (target_zone == zone and tuple(arrival["tile"]) == source_tile
                        and arrival.get("height") == 0):
                    _skip(skipped, source, "intra-zone no-op arrival cannot be verified",
                          target, source_tile)
                    continue
                arrival = dict(arrival, zone_id=target_zone,
                               connect_index=source["exit_id"])
                crossings.append({
                    "source_tile": source_tile,
                    "position": position,
                    "exit_info": exit_info,
                    "arrival": arrival,
                })
            if not crossings:
                if not any(record["connect_index"] == source["index"]
                           and record["source_zone"] == zone for record in skipped):
                    _skip(skipped, source, "no verified crossing tiles")
                continue
            graph[zone].append({
                "source_zone": zone,
                "connect_index": source["index"],
                "event_data_id": source["event_data_id"],
                "target_zone": target_zone,
                "target_exit": source["exit_id"],
                "class": source_class,
                "exit_dir": source["exit_dir"],
                "exit_type": source["exit_type"],
                "area": area,
                "source_tile": ((area["x"] - 8) // 16, (area["z"] - 8) // 16),
                "crossings": crossings,
            })
    return graph, skipped


def zone_path(graph, start, goal):
    """Return connect edges for a zone route; retain but do not follow self loops."""
    if start == goal:
        return []
    previous = {start: None}
    queue = deque([start])
    while queue:
        zone = queue.popleft()
        for edge in graph.get(zone, ()):
            target = edge["target_zone"]
            if target == zone or target in previous or target not in graph:
                continue
            previous[target] = (zone, edge)
            if target == goal:
                queue.clear()
                break
            queue.append(target)
    if goal not in previous:
        return None
    route = []
    current = goal
    while previous[current] is not None:
        parent, edge = previous[current]
        route.append(edge)
        current = parent
    return route[::-1]


def exit_view(edge, index):
    """Keep the legacy public warp shape and raw connect index."""
    x, y = edge["source_tile"]
    return {
        "target_zone": edge["target_zone"], "target_warp": edge["target_exit"],
        "dir": edge["exit_dir"], "transition": edge["exit_type"],
        "x": x, "y": y, "w": edge["area"]["size_x"],
        "h": edge["area"]["size_z"], "id": "warp:%d" % index,
    }


def source_exit_view(source, index):
    """Public view for an unroutable connect; null tiles never guide input."""
    area = source["area"]
    grid = area.get("kind") == "grid" and not ((area["x"] - 8) % 16 or
                                               (area["z"] - 8) % 16)
    x, y = ((area["x"] - 8) // 16, (area["z"] - 8) // 16) if grid else (None, None)
    return {
        "target_zone": source["zone_id"], "target_warp": source["exit_id"],
        "dir": source["exit_dir"], "transition": source["exit_type"],
        "x": x, "y": y,
        "w": area["size_x"] if grid else None,
        "h": area["size_z"] if grid else None,
        "id": "warp:%d" % index,
    }


# shortcut: Multi-cell fmt-0 and incomplete permissions stay blocked until map decoding is verified.
def plan_approaches(edge, map_info, matrix):
    """Return (verified approach plans, collision/format blockers).

    map_info is w5ram's existing (cells, blocked, warps) tuple. No collision
    rules are changed here. Multi-cell fmt-0 matrices fail closed because the
    existing local map loader only exposes their first chunk.
    """
    cells, blocked, _warps = map_info
    blockers = []

    def block(reason, tile=None):
        record = {"source_zone": edge["source_zone"],
                  "connect_index": edge["connect_index"], "reason": reason}
        if tile is not None:
            record["source_tile"] = tile
        blockers.append(record)

    if matrix.get("fmt") not in (0, 1):
        block("unknown matrix format %s" % matrix.get("fmt"))
        return [], blockers
    if matrix.get("fmt") == 0 and (matrix.get("w", 0) * matrix.get("h", 0) != 1
                                   or len(cells) != 1):
        block("multi-cell fmt-0 collision is unsupported")
        return [], blockers
    if not cells:
        block("zone has no decoded collision cells")
        return [], blockers
    if matrix.get("collision_complete") is False:
        block("map permissions are missing or invalid")
        return [], blockers

    def inside(tile):
        x, y = tile
        return any(cx * 32 <= x < cx * 32 + 32 and
                   cy * 32 <= y < cy * 32 + 32 for cx, cy, _chunk in cells)

    def free(tile):
        return inside(tile) and tile not in blocked

    def blocked_tile(tile):
        return inside(tile) and tile in blocked

    plans = []
    for crossing in edge["crossings"]:
        tile = crossing["source_tile"]
        if edge["class"] == "walk":
            if not free(tile):
                block("walk source tile is blocked or outside collision", tile)
                continue
            for facing, (dx, dy) in DIRS.items():
                approach = (tile[0] - dx, tile[1] - dy)
                if free(approach):
                    plans.append({"crossing": crossing, "class": "walk",
                                  "approach_tile": approach, "facing": facing,
                                  "step_tile": tile})
            continue

        facing = FACING_BY_EXIT_DIR[edge["exit_dir"]]
        dx, dy = DIRS[facing]
        if edge["class"] == "door":
            approach = tile
            step_tile = (tile[0] + dx, tile[1] + dy)
        else:
            approach = (tile[0] - dx, tile[1] - dy)
            step_tile = tile
        if not free(approach):
            block("approach tile is blocked or outside collision", tile)
            continue
        if not blocked_tile(step_tile):
            block("crossing front tile is not a decoded blocked tile", tile)
            continue
        plans.append({"crossing": crossing, "class": edge["class"],
                      "approach_tile": approach, "facing": facing,
                      "step_tile": step_tile})
    return plans, blockers
