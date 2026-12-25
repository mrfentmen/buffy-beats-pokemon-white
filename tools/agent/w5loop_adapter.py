"""Injectable public-driver adapter for :func:`w5loop.run_iteration`.

Building the mapping performs no RAM read, ROM read, or input.  Snapshots use a
fresh public ``w5ram.state`` view plus an independent ``gen5ram.Ram`` status
read.  Battle classification uses that same fresh RAM object and the injected
classifier; no legacy screen/result integer is treated as proof.  Full box
storage is never read.  Routing is offline ROM/collision preflight only.
Fight/Run bindings remain direct driver calls.  Every input method remains
injectable through ``driver`` and ``wait`` for offline tests.  This module
deliberately has no farm-iteration execution command.
"""
from collections import deque
from collections.abc import Mapping
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)

import g5battlekind  # noqa: E402
import g5rom  # noqa: E402
import gen5ram  # noqa: E402
import w5loop  # noqa: E402
import w5nav  # noqa: E402
import w5ram  # noqa: E402


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


def _route_position(value, goal=False):
    """Return a zero-height integer position, or None for unsafe evidence."""
    if not isinstance(value, Mapping):
        return None
    if type(value.get("zone")) is not int:
        return None
    has_x, has_y = "x" in value, "y" in value
    if goal and not has_x and not has_y:
        x = y = None
    elif has_x and has_y and type(value["x"]) is int and type(value["y"]) is int:
        x, y = value["x"], value["y"]
    else:
        return None
    height = value.get("height", 0 if goal else None)
    if type(height) is not int or height != 0:
        return None
    return {"zone": value["zone"], "x": x, "y": y, "height": 0}


def _local_path(collision, start, goal):
    """Bounded BFS over complete decoded collision; None means not verified."""
    try:
        map_info, matrix = collision
        cells, blocked, _warps = map_info
        blocked = set(blocked)
        if not cells or matrix.get("collision_complete") is not True:
            return None
        if matrix.get("fmt") not in (0, 1):
            return None
        if matrix.get("fmt") == 0 and (matrix.get("w", 0) * matrix.get("h", 0) != 1
                                       or len(cells) != 1):
            return None

        def inside(tile):
            x, y = tile
            return any(cx * 32 <= x < cx * 32 + 32 and
                       cy * 32 <= y < cy * 32 + 32 for cx, cy, _chunk in cells)

        if not inside(start) or not inside(goal) or goal in blocked:
            return None
        # Arrival tiles can be blocked transition tiles; public movement may leave them.
        if start == goal:
            return [start]
        previous = {start: None}
        queue = deque([start])
        while queue:
            if len(previous) > 20000:
                return None
            current = queue.popleft()
            if current == goal:
                path = []
                while current is not None:
                    path.append(current)
                    current = previous[current]
                return path[::-1]
            for dx, dy in w5nav.DIRS.values():
                neighbor = (current[0] + dx, current[1] + dy)
                if (neighbor not in previous and inside(neighbor)
                        and neighbor not in blocked):
                    previous[neighbor] = current
                    queue.append(neighbor)
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    return None


def _default_graph():
    game = g5rom.load()
    graph, _skipped = w5nav.build_graph(game.headers, game.zone_events, game.n_zones)
    return graph


def _default_collision(zone):
    """Build the same complete collision view used by public connect movement."""
    game = g5rom.load()
    cells = g5rom.zone_cells(zone)
    blocked = set()
    complete = bool(cells)
    for cx, cy, chunk in cells:
        try:
            permissions = game.permissions(chunk)
        except (IndexError, TypeError, ValueError):
            permissions = []
        if not permissions:
            complete = False
            continue
        permission = permissions[0]
        width, height, bits = (permission["w"], permission["h"], permission["blocked"])
        for index, bit in enumerate(bits):
            if bit:
                blocked.add((cx * 32 + index % width, cy * 32 + index // width))
    matrix = dict(game.zone_map(zone)["matrix"])
    matrix["collision_complete"] = complete
    return (cells, blocked, ()), matrix


def _supported_wild(value):
    if not isinstance(value, Mapping):
        return False
    if value.get("kind") == "wild":
        return True
    if value.get("kind") in ("trainer", "unsupported"):
        return False
    return value.get("battle_kind") == "wild" or value.get("wild") is True


def _yes_no(screen):
    entries = screen.get("entries")
    if not isinstance(entries, (list, tuple)) or len(entries) != 2:
        return False
    if any(not isinstance(entry, Mapping) for entry in entries):
        return False
    by_id = {entry.get("id"): entry for entry in entries}
    yes, no = by_id.get("option:yes"), by_id.get("option:no")
    return (yes is not None and no is not None
            and str(yes.get("label", "")).casefold() == "yes"
            and str(no.get("label", "")).casefold() == "no"
            and yes.get("enabled", True) is True and no.get("enabled", True) is True)


def build_adapters(driver=None, ram_factory=None, classifier=None, wait=None,
                   graph_loader=None, collision_loader=None):
    """Return the mapping required by ``w5loop.run_iteration``.

    ``collision_loader(zone)`` may inject ``((cells, blocked, warps), matrix)``
    for offline tests. ``graph_loader`` returns a w5nav graph. Both default to
    read-only offline ROM decoding and are cached within this mapping.
    """
    driver = w5ram if driver is None else driver
    ram_factory = gen5ram.Ram if ram_factory is None else ram_factory
    classifier = g5battlekind.classify_battle_kind if classifier is None else classifier
    wait_fn = driver.wait if wait is None else wait
    graph_cache = []
    collision_cache = {}

    def graph():
        if not graph_cache:
            loader = _default_graph if graph_loader is None else graph_loader
            graph_cache.append(loader())
        return graph_cache[0]

    def collision(zone):
        if zone not in collision_cache:
            loader = _default_collision if collision_loader is None else collision_loader
            collision_cache[zone] = loader(zone)
        return collision_cache[zone]

    def snapshot():
        raw = driver.state()
        if not isinstance(raw, Mapping):
            raise ValueError("public state did not return a mapping")
        fresh = ram_factory()
        status = fresh.u16(gen5ram.BATTLE_STATUS)
        if type(status) is not int:
            raise ValueError("BATTLE_STATUS did not decode to an integer")
        position = raw.get("position")
        if position is None:
            position = raw.get("location")
        team = raw.get("team")
        if team is None:
            team = raw.get("party")
        result = {
            "screen": raw.get("screen"), "position": position, "team": team,
            "battle_status": status,
        }
        if "outcome" in raw:
            result["outcome"] = raw["outcome"]
        if status in w5loop.BATTLE_STATUSES:
            # Status and classification deliberately share this exact RAM object.
            result["battle_kind"] = classifier(fresh)
        return result

    def plan(start, goal):
        """Preflight every connect and local tile; return public go_to targets."""
        try:
            current = _route_position(start)
            destination = _route_position(goal, goal=True)
            if current is None or destination is None:
                return None
            if (current["zone"] == destination["zone"] and
                    (destination["x"] is None or
                     (current["x"], current["y"]) == (destination["x"], destination["y"]))):
                return {"verified": True, "targets": []}
            edges = w5nav.zone_path(graph(), current["zone"], destination["zone"])
            if edges is None or len(edges) > 16:
                return None
            for edge in edges:
                source = edge["source_zone"]
                target = edge["target_zone"]
                if source != current["zone"]:
                    return None
                evidence = collision(source)
                map_info, matrix = evidence
                plans, blockers = w5nav.plan_approaches(edge, map_info, matrix)
                if not plans or blockers:
                    return None

                def distance(candidate):
                    x, y = candidate["approach_tile"]
                    return (abs(x - current["x"]) + abs(y - current["y"]),
                            candidate["crossing"]["source_tile"], (x, y))

                selected = None
                for candidate in sorted(plans, key=distance):
                    approach = candidate["approach_tile"]
                    if (not isinstance(approach, (list, tuple)) or len(approach) != 2
                            or any(type(value) is not int for value in approach)):
                        continue
                    approach = tuple(approach)
                    if _local_path(evidence, (current["x"], current["y"]), approach) is not None:
                        selected = candidate, approach
                        break
                if selected is None:
                    return None
                candidate, _approach = selected
                arrival = candidate["crossing"]["arrival"]
                tile = arrival.get("tile")
                if (arrival.get("kind") != "grid" or arrival.get("height") != 0
                        or arrival.get("zone_id", target) != target
                        or not isinstance(tile, (list, tuple)) or len(tile) != 2
                        or any(type(value) is not int for value in tile)):
                    return None
                current = {"zone": target, "x": tile[0], "y": tile[1], "height": 0}

            if current["zone"] != destination["zone"]:
                return None
            if destination["x"] is not None:
                evidence = collision(destination["zone"])
                if _local_path(evidence, (current["x"], current["y"]),
                               (destination["x"], destination["y"])) is None:
                    return None
            target = {"zone": destination["zone"]}
            if destination["x"] is not None:
                target.update(x=destination["x"], y=destination["y"])
            return {"verified": True, "targets": [target]}
        except Exception:
            return None

    def is_wild(value):
        try:
            if not isinstance(value, Mapping):
                return False
            if value.get("battle_status") not in w5loop.BATTLE_STATUSES:
                return False
            screen = value.get("screen")
            if (not isinstance(screen, Mapping)
                    or not str(screen.get("kind", "")).startswith("battle_")):
                return False
            supplied = value.get("battle_kind")
            if supplied is not None and not _supported_wild(supplied):
                return False
            fresh = ram_factory()
            status = fresh.u16(gen5ram.BATTLE_STATUS)
            if type(status) is not int or status not in w5loop.BATTLE_STATUSES:
                return False
            return _supported_wild(classifier(fresh))
        except Exception:
            return False

    def at_nurse(value):
        position = _route_position(value.get("position"))
        raw_position = value.get("position")
        return (position == {"zone": w5loop.CENTER_ZONE, "x": 7, "y": 12, "height": 0}
                and isinstance(raw_position, Mapping)
                and raw_position.get("facing") == w5loop.NURSE_PROFILE["facing"]
                and type(value.get("battle_status")) is int
                and value["battle_status"] not in w5loop.BATTLE_STATUSES)

    def nurse_interact(profile):
        if profile != w5loop.NURSE_PROFILE:
            return _error("NURSE_PROFILE_UNSUPPORTED",
                          "only the proven zone-398 counter profile is allowed")
        current = snapshot()
        screen = current["screen"]
        if (not at_nurse(current) or not isinstance(screen, Mapping)
                or screen.get("kind") != "overworld"):
            return _error("NURSE_COUNTER_NOT_VERIFIED",
                          "fresh RAM is not at the proven zone-398 counter")
        return driver.interact()

    def advance():
        current = snapshot()
        screen = current["screen"]
        if not isinstance(screen, Mapping):
            return _error("NOT_DIALOGUE", "no typed dialogue screen")
        kind, awaiting = screen.get("kind"), screen.get("awaiting")
        if kind in ("battle_message", "battle_end", "battle_level_up"):
            if (current["battle_status"] not in w5loop.BATTLE_STATUSES
                    or awaiting not in ("printing", "a")):
                return _error("NOT_DIALOGUE", "battle dialogue is not ready")
            return driver.advance_dialogue()
        if (not at_nurse(current) or kind != "dialogue"
                or awaiting not in ("printing", "a")
                or screen.get("script_id") != w5loop.NURSE_PROFILE["script_id"]):
            return _error("WRONG_NURSE_SCREEN", "nurse script 2100 was not decoded")
        return driver.advance_dialogue()

    def choose(entry):
        current = snapshot()
        screen = current["screen"]
        if (not at_nurse(current) or not isinstance(screen, Mapping)
                or screen.get("kind") != "yes_no"
                or screen.get("awaiting") != "choice"
                or screen.get("script_id") != w5loop.NURSE_PROFILE["script_id"]):
            return _error("WRONG_NURSE_SCREEN", "nurse script 2100 was not decoded")
        if entry != "option:yes" or not _yes_no(screen):
            return _error("MISSING_YES_PROMPT", "YES/NO entries were not fully decoded")
        return driver.choose(entry)

    return {
        "current_state": snapshot,
        "fresh_ram": snapshot,
        "routing": {"plan": plan},
        "movement": {"go_to": driver.go_to, "step": driver.step},
        "battle": {"supported": False, "is_wild": is_wild,
                   "fight": driver.attack, "run": driver.run},
        "nurse": {"interact": nurse_interact, "profile": dict(w5loop.NURSE_PROFILE)},
        "dialogue": {"advance": advance, "choose": choose},
        "wait": wait_fn,
    }
