"""Pokémon White RAM-only driver with SoulSilver-style typed actions.

No get_state, OCR, Vision, screenshot decoding, or image files. Raw MCP act
replies are checked for text errors only; image content is discarded.
Public battle and farm automation is disabled. Read-only state and battle_kind
remain available; screen outcome integers are raw data, not outcome proof.

CLI:
  python3 tools/agent/w5ram.py state
  python3 tools/agent/w5ram.py go_to 5,6
  python3 tools/agent/w5ram.py go_to person:0
  python3 tools/agent/w5ram.py interact person:0
  python3 tools/agent/w5ram.py advance --max 40
  python3 tools/agent/w5ram.py choose option:yes
  python3 tools/agent/w5ram.py set-options
  python3 tools/agent/w5ram.py attack 0  # disabled blocker
  python3 tools/agent/w5ram.py run       # disabled blocker
  python3 tools/agent/w5ram.py save
  python3 tools/agent/w5ram.py bag        # on-demand read-only data commands
  python3 tools/agent/w5ram.py storage    # full party + 24 boxes, on demand only
  python3 tools/agent/w5ram.py encounters
  python3 tools/agent/w5ram.py trainers
  python3 tools/agent/w5ram.py battle_kind
  python3 tools/agent/w5ram.py shop
  python3 tools/agent/w5ram.py shop_buy '{"row_index": 0, "quantity": 1, "hold": 6, "settle": 25}'
  python3 tools/agent/w5ram.py capture    # fail-closed blocker report
  python3 tools/agent/w5ram.py farm_iteration '{"max_grass_steps": 8}'  # disabled blocker
"""
import argparse
from collections import deque
from collections.abc import Mapping
from copy import deepcopy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import gen5ram  # noqa: E402
import g5graph  # noqa: E402
import g5rom  # noqa: E402
import mcp_client as mc  # noqa: E402
import w5battle  # noqa: E402
import w5data  # noqa: E402
import w5menu  # noqa: E402
import w5nav  # noqa: E402
import w5options  # noqa: E402
import w5shopinput  # noqa: E402
import w5loop  # noqa: E402
import w5loop_adapter  # noqa: E402

DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
DIR_BY_DELTA = {v: k for k, v in DIRS.items()}
OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left"}
_MAP_CACHE = {}
_ZONE_GRAPH = None
_ZONE_SKIPPED = []
_LEARNED_BLOCKED = set()
MAX_NO_PROGRESS = 3
TRACE = os.environ.get("W5_TRACE") == "1"

FARM_OPTION_CAPS = {
    "max_grass_steps": 32,
    "max_battle_turns": 16,
    "max_battle_polls": 240,
    "max_dialogue_polls": 240,
    "max_route_steps": 300,
    "wait_frames": 30,
}
FARM_OPTION_KEYS = frozenset(FARM_OPTION_CAPS) | frozenset(
    ("grass_tiles", "grass_directions", "battle_command"))
_FARM_OPTIONS_UNSET = object()

SHOP_BUY_OPTION_CAPS = {
    "row_index": 39,
    "quantity": 99,
    "hold": 30,
    "settle": 60,
    "max_polls": 240,
    "wait_frames": 30,
}
SHOP_BUY_REQUIRED = frozenset(("row_index", "quantity", "hold", "settle"))
SHOP_BUY_DEFAULTS = {"max_polls": 240, "wait_frames": 30}
SHOP_BUY_OPTION_KEYS = frozenset(SHOP_BUY_OPTION_CAPS)
_SHOP_OPTIONS_UNSET = object()


class ShopBuyError(ValueError):
    """Invalid public shop_buy options or JSON, with a stable machine code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class FarmIterationError(ValueError):
    """Invalid public farm options or JSON, with a stable machine code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _farm_options(options):
    if options is _FARM_OPTIONS_UNSET:
        options = {}
    if not isinstance(options, Mapping):
        raise FarmIterationError("INVALID_CONFIG", "options must be a mapping")
    unknown = set(options) - FARM_OPTION_KEYS
    if unknown:
        raise FarmIterationError(
            "INVALID_CONFIG", "unknown options: %s" % sorted(str(key) for key in unknown))
    if any(callable(value) for value in options.values()):
        raise FarmIterationError("INVALID_CONFIG", "options must contain data, not callables")
    for name, cap in FARM_OPTION_CAPS.items():
        if name not in options:
            continue
        value = options[name]
        if type(value) is not int:
            raise FarmIterationError("INVALID_CONFIG", "%s must be an integer" % name)
        minimum = 0 if name == "wait_frames" else 1
        if value < minimum:
            raise FarmIterationError(
                "INVALID_CONFIG", "%s must be %s" % (
                    name, "non-negative" if minimum == 0 else "positive"))
        if value > cap:
            raise FarmIterationError(
                "INVALID_CONFIG", "%s exceeds public cap %d" % (name, cap))
    return options


def _farm_json_options(raw):
    try:
        return json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise FarmIterationError(
            "INVALID_JSON", "invalid farm_iteration options JSON: %s" % exc) from exc


def _shop_options(options):
    """Validate data-only shop options before any RAM read or game input."""
    if options is _SHOP_OPTIONS_UNSET:
        options = {}
    if not isinstance(options, Mapping) or callable(options):
        raise ShopBuyError("INVALID_CONFIG", "options must be a data mapping")
    unknown = set(options) - SHOP_BUY_OPTION_KEYS
    if unknown:
        raise ShopBuyError(
            "INVALID_CONFIG", "unknown shop_buy options: %s" %
            sorted(str(key) for key in unknown))
    missing = SHOP_BUY_REQUIRED - set(options)
    if missing:
        raise ShopBuyError(
            "INVALID_CONFIG", "missing required shop_buy options: %s" %
            sorted(missing))
    if any(callable(value) for value in options.values()):
        raise ShopBuyError("INVALID_CONFIG", "options must contain data, not callables")
    cfg = dict(SHOP_BUY_DEFAULTS)
    cfg.update(options)
    minimums = {"row_index": 0, "quantity": 1, "hold": 1,
                "settle": 0, "max_polls": 1, "wait_frames": 0}
    for name, cap in SHOP_BUY_OPTION_CAPS.items():
        value = cfg[name]
        if type(value) is not int:
            raise ShopBuyError("INVALID_CONFIG", "%s must be an integer" % name)
        minimum = minimums[name]
        if value < minimum:
            raise ShopBuyError(
                "INVALID_CONFIG", "%s must be at least %d" % (name, minimum))
        if value > cap:
            raise ShopBuyError(
                "INVALID_CONFIG", "%s exceeds public cap %d" % (name, cap))
    return {name: cfg[name] for name in (
        "row_index", "quantity", "hold", "settle", "max_polls", "wait_frames")}


def _shop_json_options(raw):
    try:
        return json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ShopBuyError(
            "INVALID_JSON", "invalid shop_buy options JSON: %s" % exc) from exc


def _trace(event, force=False, **fields):
    if TRACE or force:
        print(json.dumps({"event": event, **fields}, separators=(",", ":")), file=sys.stderr, flush=True)


def _call(name, args):
    res = mc._with_session(
        lambda: mc._rpc("tools/call", {"name": name, "arguments": args}, session=mc._load_session())
    )
    texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
    if res.get("isError"):
        raise RuntimeError(" ".join(texts)[:500])
    for text in texts:
        try:
            payload = json.loads(text)
        except (TypeError, ValueError):
            continue
        if isinstance(payload, dict) and payload.get("ok") is False:
            raise RuntimeError(str(payload.get("problem") or text)[:500])
    return "\n".join(texts)


def _raw_act(action):
    # Do not decode, save, or inspect image content in the reply.
    _call("act", {"action": action, "reasoning": "RAM-only Pokémon White driver"})


def press(button, hold=6, settle=25):
    _raw_act({"type": "press", "button": button, "hold": hold, "settle": settle})


def hold(button, frames, settle=25):
    _raw_act({"type": "hold", "button": button, "frames": frames, "settle": settle})


def touch(x, y, settle=25):
    if not (0 <= int(x) < 256 and 0 <= int(y) < 192):
        raise ValueError("touch coordinates must be native bottom-screen pixels")
    _raw_act({"type": "touch", "x": int(x), "y": int(y), "settle": settle})


def _wait_frames(frames):
    while frames > 0:
        part = min(frames, 600)
        _raw_act({"type": "wait", "frames": part})
        frames -= part


def screen():
    return gen5ram.screen_state(gen5ram.Ram())


def _battle_screen():
    return screen()


def _models():
    ram = gen5ram.Ram()
    field = gen5ram.game_system(ram)
    return gen5ram.field_models(ram, field) if field else []


def _public_model(mon):
    return {
        "id": "player" if mon["object_id"] == 255 else "person:%d" % mon["object_id"],
        "object_id": mon["object_id"], "object_code": mon["object_code"],
        "event_id": mon["event_id"], "x": mon["x"], "y": mon["y"],
        "height": mon["height"], "facing": mon["facing"],
    }


def _actions(kind, awaiting):
    if kind == "overworld":
        return ["go_to", "interact", "set_options", "save_game", "wait"]
    if kind.startswith("battle"):
        return ["battle_kind"]
    if kind in ("dialogue", "save", "report") and awaiting in ("printing", "a"):
        return ["advance_dialogue", "wait"]
    if awaiting == "choice":
        return ["choose", "wait"]
    return ["wait"]


def state():
    """Full typed state assembled only from RAM and ROM map data."""
    ram = gen5ram.Ram()
    base = gen5ram.state(ram)
    field = gen5ram.game_system(ram)
    # Screen outcome integers are raw data, not proof of battle outcome.
    scr = gen5ram.screen_state(ram, field)
    pos = gen5ram.position(ram)
    models = gen5ram.field_models(ram, field) if field else []
    people = [_public_model(m) for m in models if m["object_id"] != 255]
    exits, objects = [], []
    if pos:
        exits = [{k: v for k, v in warp.items() if not k.startswith("_")}
                 for warp in _map_info(pos["zone"])[2]]
        objects = g5rom.interactables(pos["zone"])
    team = base.pop("party")
    base.update({
        "screen": scr, "position": pos, "location": pos,
        "team": team, "money": base["player"]["money"],
        "badges": base["player"]["badges"], "message": scr.get("pages", []),
        "people": people, "exits": exits, "objects": objects,
        "field": {"people": people, "exits": exits, "objects": objects},
        "actions": _actions(scr.get("kind"), scr.get("awaiting")),
    })
    base["extras"]["facing"] = pos.get("facing") if pos else None
    return base


def _done(ok, **extra):
    current = state()
    result = dict(extra)
    result.update({
        "ok": ok, "position": current.get("position"),
        "screen": current.get("screen"), "state": current,
    })
    return result


def _error(code, message, **extra):
    return _done(False, error={"code": code, "message": message}, **extra)


def _plain_error(code, message):
    """Return a blocker without the state() RAM read performed by _error()."""
    return {"ok": False, "error": {"code": code, "message": message}}


def wait(frames=30):
    _wait_frames(max(1, int(frames)))
    return _done(True)


def _quick_kind():
    ram = gen5ram.DirectRam()
    if ram.u16(gen5ram.BATTLE_STATUS) in (0x2100, 0x2101):
        return gen5ram.screen_state(ram).get("kind", "unknown")
    field = gen5ram.game_system(ram)
    if not field:
        return "loading"
    if field.get("event") or field.get("main_state") != 1:
        return gen5ram.screen_state(ram, field).get("kind", "unknown")
    return "overworld"


def _collision_info(game, zone, cells):
    """Keep local collision unchanged, but mark incomplete data fail-closed."""
    blocked = set()
    complete = True
    for cx, cy, chunk in cells:
        try:
            perms = game.permissions(chunk)
        except (IndexError, TypeError, ValueError):
            perms = []
        if not perms:
            complete = False
            continue
        perm = perms[0]
        w, h, bits = perm["w"], perm["h"], perm["blocked"]
        for i, bit in enumerate(bits):
            if bit:
                blocked.add((cx * 32 + i % w, cy * 32 + i // w))
    matrix = dict(game.zone_map(zone)["matrix"])
    matrix["collision_complete"] = complete
    return matrix, blocked


def _map_info(zone):
    if zone in _MAP_CACHE:
        return _MAP_CACHE[zone]
    game = g5rom.load()
    cells = g5rom.zone_cells(zone)
    matrix, blocked = _collision_info(game, zone, cells)
    graph = _zone_graph()
    edges = {edge["connect_index"]: edge for edge in graph.get(zone, ())}
    skipped = {}
    for record in _ZONE_SKIPPED:
        if record.get("source_zone") == zone and record.get("connect_index") is not None:
            skipped.setdefault(record["connect_index"], []).append(record)
    try:
        sources = g5graph.zone_connects(game.headers, game.zone_events, zone)
    except (ValueError, IndexError):
        sources = []
    warps = []
    for source in sources:
        index = source["index"]
        edge = edges.get(index)
        blockers = list(skipped.get(index, ()))
        approaches = []
        if edge is not None:
            approaches, approach_blockers = w5nav.plan_approaches(
                edge, (cells, blocked, ()), matrix)
            blockers.extend(approach_blockers)
        if edge is not None and approaches:
            warp = w5nav.exit_view(edge, index)
            warp["_edge"] = edge
        else:
            warp = w5nav.source_exit_view(source, index)
        if blockers:
            warp["_blockers"] = blockers
        warps.append(warp)
    info = (cells, blocked, warps)
    _MAP_CACHE[zone] = info
    return info


def _inside(cells, x, y):
    return any(cx * 32 <= x < cx * 32 + 32 and cy * 32 <= y < cy * 32 + 32 for cx, cy, _chunk in cells)


def _bfs(zone, start, goals, dynamic_blocked=(), allowed_blocked=()):
    cells, rom_blocked, _warps = _map_info(zone)
    goals = set(goals)
    dynamic_blocked = set(dynamic_blocked)
    allowed_blocked = set(allowed_blocked)
    if start in goals:
        return [start]
    if not goals or not _inside(cells, *start):
        return None
    prev = {start: None}
    queue = deque([start])
    while queue and len(prev) < 20000:
        cur = queue.popleft()
        for dx, dy in DIRS.values():
            nb = (cur[0] + dx, cur[1] + dy)
            if nb in prev or not _inside(cells, *nb):
                continue
            if nb in dynamic_blocked or ((zone, nb[0], nb[1]) in _LEARNED_BLOCKED
                                         and nb not in goals and nb not in allowed_blocked):
                continue
            if nb in rom_blocked and nb not in allowed_blocked:
                continue
            prev[nb] = cur
            if nb in goals:
                queue.clear()
                break
            queue.append(nb)
    if not any(goal in prev for goal in goals):
        return None
    goal = next(goal for goal in goals if goal in prev)
    path = []
    cur = goal
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    return path[::-1]


def position():
    return gen5ram.position(gen5ram.DirectRam())


def step(direction, attempts=2, start=None):
    """One verified tile step; dropped input is retried, never assumed."""
    if direction not in DIRS:
        raise ValueError("bad direction " + str(direction))
    start = start or position()
    if not start:
        return False, None
    current = start
    for attempt in range(max(1, attempts)):
        if attempt and _quick_kind() != "overworld":
            return False, None
        _trace("step_press", direction=direction, attempt=attempt + 1, start=start)
        press(direction, hold=6, settle=25)
        current = position()
        kind = _quick_kind()
        changed = bool(current and (current["zone"], current["x"], current["y"]) !=
                       (start["zone"], start["x"], start["y"]))
        _trace("step_result", direction=direction, attempt=attempt + 1,
               position=current, kind=kind, moved=changed)
        if kind != "overworld":
            return False, None
        if changed:
            return True, current
        if not current:
            _wait_frames(30)
            current = position()
            kind = _quick_kind()
            changed = bool(current and (current["zone"], current["x"], current["y"]) !=
                           (start["zone"], start["x"], start["y"]))
            _trace("step_retry_result", direction=direction, attempt=attempt + 1,
                   position=current, kind=kind, moved=changed)
            if kind != "overworld":
                return False, None
            if not current:
                return False, None
            if changed:
                return True, current
    return False, current or start


def _zone_number(value):
    if isinstance(value, int):
        return value
    text = str(value)
    if text.isdigit():
        return int(text)
    for zone, name in gen5ram.LOCATIONS.items():
        if name and name.lower() == text.lower():
            return int(zone)
    raise ValueError("unknown zone " + text)


def _resolve_target(target, current):
    pos = current.get("position")
    if not pos:
        raise ValueError("field position unavailable")
    zone = pos["zone"]
    models = [_public_model(m) for m in _models()]
    if isinstance(target, dict):
        if "target" in target:
            return _resolve_target(target["target"], current)
        if "x" in target and "y" in target:
            return {"kind": "tile", "zone": _zone_number(target.get("zone", zone)),
                    "x": int(target["x"]), "y": int(target["y"])}
        if "zone" in target and not any(k in target for k in ("id", "name")):
            return {"kind": "zone", "zone": _zone_number(target["zone"])}
        target = target.get("id") or target.get("name")
    if isinstance(target, (tuple, list)):
        if len(target) == 2:
            return {"kind": "tile", "zone": zone, "x": int(target[0]), "y": int(target[1])}
        if len(target) == 3:
            return {"kind": "tile", "zone": _zone_number(target[0]), "x": int(target[1]), "y": int(target[2])}
    text = str(target)
    lower = text.lower()
    if lower.startswith(("person:", "npc:")):
        object_id = int(text.split(":", 1)[1])
        mon = next((m for m in models if m["object_id"] == object_id), None)
        if not mon:
            raise ValueError("person not in current zone: %d" % object_id)
        x, y = mon["x"], mon["y"]
        goals = {(x + dx, y + dy) for dx, dy in DIRS.values()}
        return {"kind": "person", "zone": zone, "x": x, "y": y,
                "object_id": object_id, "goals": goals}
    if lower.startswith(("bg:", "sign:", "item:", "hidden_item:")):
        index = int(text.split(":", 1)[1])
        obj = g5rom.interactables(zone)[index]
        x, y = obj["x"], obj["y"]
        return {"kind": "bg", "zone": zone, "x": x, "y": y,
                "goals": {(x + dx, y + dy) for dx, dy in DIRS.values()}, "object": obj}
    if lower.startswith("warp:"):
        index = int(text.split(":", 1)[1])
        warps = _map_info(zone)[2]
        if not 0 <= index < len(warps):
            raise IndexError("warp index outside decoded exits")
        warp = warps[index]
        if "_edge" not in warp:
            return {"kind": "unsupported_warp", "zone": zone,
                    "target_zone": warp["target_zone"], "warp_index": index,
                    "blockers": warp.get("_blockers", [])}
        edge = warp["_edge"]
        goals = {crossing["source_tile"] for crossing in edge["crossings"]}
        return {"kind": "warp", "zone": zone, "target_zone": warp["target_zone"],
                "warp_index": index, "goals": goals, "allowed": goals,
                "edge": edge}
    if lower.startswith("zone:"):
        return {"kind": "zone", "zone": _zone_number(text.split(":", 1)[1])}
    if "," in text:
        parts = text.split(",")
        if len(parts) == 2:
            return {"kind": "tile", "zone": zone, "x": int(parts[0]), "y": int(parts[1])}
        if len(parts) == 3:
            return {"kind": "tile", "zone": _zone_number(parts[0]), "x": int(parts[1]), "y": int(parts[2])}
    return {"kind": "zone", "zone": _zone_number(text)}


def _person_goals(info):
    """Refresh a moving NPC and return its current adjacent interaction tiles."""
    mon = next((m for m in _models() if m["object_id"] == info["object_id"]), None)
    if not mon:
        return None
    x, y = mon["x"], mon["y"]
    goals = {(x + dx, y + dy) for dx, dy in DIRS.values()}
    info.update(x=x, y=y, goals=goals)
    return goals


def _face_target(info):
    pos = position()
    if not pos:
        return False
    dx, dy = info["x"] - pos["x"], info["y"] - pos["y"]
    direction = DIR_BY_DELTA.get((dx, dy))
    if not direction:
        return False
    if pos["facing"] == direction:
        return True
    press(direction, hold=3, settle=10)
    after = position()
    return bool(after and after["facing"] == direction and
                (after["x"], after["y"]) == (pos["x"], pos["y"]))


def _straight_chunk(path, index, max_tiles=8, stop_tiles=()):
    """Hold straight runs, but verify goals and warp tiles with single steps."""
    direction = None
    chunk = []
    x, y = path[index - 1]
    for i in range(index, min(len(path), index + max_tiles)):
        nx, ny = path[i]
        step_direction = DIR_BY_DELTA[(nx - x, ny - y)]
        if direction is None:
            direction = step_direction
        if step_direction != direction:
            break
        if (nx, ny) in stop_tiles:
            if not chunk:
                chunk.append((i, nx, ny))
            break
        chunk.append((i, nx, ny))
        x, y = nx, ny
    return direction, chunk


def _go_local(info, max_steps=150):
    zone = info["zone"]
    goals = set(info.get("goals") or {(info["x"], info["y"])})
    allowed = set(info.get("allowed", ()))
    last_direction = None
    pos = None
    path = None
    path_index = 1
    steps_used = 0
    iterations = 0
    position_misses = 0
    warp_pending = False
    no_progress = 0
    max_iterations = max_steps * 4 + 16

    def interrupted(kind):
        return _done(False, error={"code": "INTERRUPTED", "message": kind}, interruption=kind)

    while iterations < max_iterations:
        iterations += 1
        kind = _quick_kind()
        if kind != "overworld":
            if info["kind"] == "warp" and kind in ("event", "loading"):
                warp_pending = True
                _wait_frames(30)
                pos = None
                path = None
                continue
            return interrupted(kind)
        if not pos:
            pos = position()
            if not pos:
                position_misses += 1
                if position_misses >= 5:
                    return _error("NO_POSITION", "field position unavailable")
                _wait_frames(30)
                continue
            # A fresh position read can race an encounter or warp transition.
            kind = _quick_kind()
            if kind != "overworld":
                pos = None
                path = None
                if info["kind"] == "warp" and kind in ("event", "loading"):
                    warp_pending = True
                    _wait_frames(30)
                    continue
                return interrupted(kind)
        position_misses = 0
        if info["kind"] == "warp" and warp_pending:
            if pos["zone"] == info.get("target_zone"):
                return _done(True, detail="warped", zone=pos["zone"])
            # Old and transient zone pointers stay pending; never cross twice.
            pos = None
            path = None
            _wait_frames(30)
            continue
        if pos["zone"] != zone:
            if info["kind"] == "warp" and pos["zone"] == info.get("target_zone"):
                return _done(True, detail="warped", zone=pos["zone"])
            return _done(False, error={"code": "ZONE_CHANGE", "message": "left target zone"}, zone=pos["zone"])
        if info["kind"] == "person" and (path is None or (pos["x"], pos["y"]) in goals):
            refreshed = _person_goals(info)
            if refreshed is None:
                return _error("TARGET_GONE", "interaction target left the current zone")
            if refreshed != goals:
                goals = refreshed
                path = None
                path_index = 1
        if (pos["x"], pos["y"]) in goals:
            if info["kind"] != "warp":
                if info["kind"] in ("person", "bg") and not _face_target(info):
                    return _error("FACE_FAILED", "could not face interaction target")
                return _done(True, detail="at_target")
            if steps_used >= max_steps:
                return _error("MAX_STEPS", "walking step budget exhausted")
            # Cross the warp's outer edge with one verified step.
            direction = last_direction or pos.get("facing")
            if direction not in DIRS:
                return _error("BAD_DIRECTION", "unknown warp approach direction")
            _trace("warp_cross", direction=direction, position=pos)
            moved, new_pos = step(direction, start=pos)
            if not new_pos:
                pos = None
                path = None
                continue
            kind = _quick_kind()
            if kind != "overworld":
                pos = None
                path = None
                if kind in ("event", "loading"):
                    warp_pending = True
                    continue
                return interrupted(kind)
            if new_pos["zone"] != zone:
                pos = new_pos
                path = None
                warp_pending = True
                if new_pos["zone"] == info.get("target_zone"):
                    return _done(True, detail="warped", zone=new_pos["zone"])
                continue
            if not moved:
                return _error("WARP_FAILED", "door tile did not transition")
            steps_used += 1
            pos = new_pos
            path = None
            last_direction = direction
            continue
        if steps_used >= max_steps:
            return _error("MAX_STEPS", "walking step budget exhausted")
        if (path is None or path_index >= len(path) or
                (pos["x"], pos["y"]) != path[path_index - 1]):
            dynamic = {(m["x"], m["y"]) for m in _models() if m["object_id"] != 255}
            path = _bfs(zone, (pos["x"], pos["y"]), goals, dynamic, allowed)
            path_index = 1
            if not path or len(path) < 2:
                return _error("NO_PATH", "no walkable path to target")
            _trace("path", zone=zone, start=(pos["x"], pos["y"]),
                   goals=sorted(goals), path=path)
        remaining = max_steps - steps_used
        stop_tiles = set(goals)
        for warp in _map_info(zone)[2]:
            x, y, w, h = (warp.get("x"), warp.get("y"),
                          warp.get("w"), warp.get("h"))
            if (None in (x, y, w, h) or w <= 0 or h <= 0 or
                    w > 15 or h > 15 or (w > 1 and h > 1)):
                continue
            stop_tiles.update((x + dx, y + dy)
                              for dx in range(w) for dy in range(h))
        direction, chunk = _straight_chunk(path, path_index, min(8, remaining), stop_tiles)
        if not chunk:
            return _error("NO_PATH", "empty walk chunk")
        start_tile = (pos["x"], pos["y"])
        for attempt in range(1 if len(chunk) == 1 else 2):
            mode = "step" if len(chunk) == 1 or attempt == 1 else "hold"
            _trace("chunk", direction=direction, start=start_tile, mode=mode,
                   attempt=attempt + 1, tiles=[(x, y) for _i, x, y in chunk])
            if len(chunk) == 1 or attempt == 1:
                _moved, new_pos = step(direction, start=pos)
            else:
                hold(direction, len(chunk) * 15)
                new_pos = position()
            kind = _quick_kind()
            _trace("chunk_result", position=new_pos, kind=kind)
            if kind != "overworld":
                pos = None
                path = None
                if info["kind"] == "warp" and kind in ("event", "loading"):
                    warp_pending = True
                    break
                return interrupted(kind)
            if new_pos and new_pos["zone"] != zone:
                no_progress = 0
                pos = new_pos
                path = None
                if info["kind"] == "warp":
                    warp_pending = True
                    if new_pos["zone"] == info.get("target_zone"):
                        return _done(True, detail="warped", zone=new_pos["zone"])
                break
            advanced = None
            for i, x, y in chunk:
                if new_pos and new_pos["zone"] == zone and (new_pos["x"], new_pos["y"]) == (x, y):
                    advanced = i
            if advanced is not None:
                no_progress = 0
                steps_used += advanced - path_index + 1
                pos = new_pos
                path_index = advanced + 1
                last_direction = direction
                break
            if new_pos and (new_pos["x"], new_pos["y"]) != start_tile:
                distance = abs(new_pos["x"] - start_tile[0]) + abs(new_pos["y"] - start_tile[1])
                if distance > remaining:
                    return _error("MAX_STEPS", "movement exceeded the remaining verified tile budget")
                no_progress = 0
                steps_used += distance
                pos = new_pos
                path = None
                break
            if not new_pos:
                pos = None
                path = None
                break
            pos = new_pos
        else:
            # Dropped input and collision are ambiguous; never learn a wall from one failure.
            no_progress += 1
            _trace("no_progress", count=no_progress, direction=direction,
                   start=start_tile, position=new_pos)
            if no_progress >= MAX_NO_PROGRESS:
                return _error("STUCK", "no movement after %d replans" % no_progress,
                              direction=direction, start=start_tile)
            pos = new_pos
            path = None

    # Do not lose an arrival reached on the final permitted iteration.
    pos = position()
    kind = _quick_kind()
    if kind == "overworld" and pos:
        if info["kind"] == "warp" and pos["zone"] == info.get("target_zone"):
            return _done(True, detail="warped", zone=pos["zone"])
        if info["kind"] == "person":
            refreshed = _person_goals(info)
            if refreshed is None:
                return _error("TARGET_GONE", "interaction target left the current zone")
            goals = refreshed
        if info["kind"] != "warp" and pos["zone"] == zone and (pos["x"], pos["y"]) in goals:
            if info["kind"] in ("person", "bg") and not _face_target(info):
                return _error("FACE_FAILED", "could not face interaction target")
            return _done(True, detail="at_target")
    return _error("MAX_ITERATIONS", "walking iteration budget exhausted", steps=steps_used)

def _zone_graph():
    global _ZONE_GRAPH, _ZONE_SKIPPED
    if _ZONE_GRAPH is not None:
        return _ZONE_GRAPH
    game = g5rom.load()
    _ZONE_GRAPH, _ZONE_SKIPPED = w5nav.build_graph(
        game.headers, game.zone_events, game.n_zones)
    return _ZONE_GRAPH


def _zone_path(start, goal):
    return w5nav.zone_path(_zone_graph(), start, goal)


def _connect_error(edge, code, message, **extra):
    return _error(code, message, source_zone=edge["source_zone"],
                  connect_index=edge["connect_index"],
                  target_zone=edge["target_zone"], **extra)


def _finish_connect(edge, plan, start, new_pos, saw_transition=False):
    """Wait for a real arrival; predictions only annotate the RAM result."""
    crossing = plan["crossing"]
    arrival = crossing["arrival"]
    predicted = {"zone": edge["target_zone"], "tile": tuple(arrival["tile"]),
                 "height": arrival.get("height")}
    start_location = (start["zone"], start["x"], start["y"])
    pending = new_pos
    misses = 0
    for _ in range(40):
        kind = _quick_kind()
        if kind in ("event", "loading"):
            saw_transition = True
            pending = None
            misses = 0
            _wait_frames(30)
            continue
        if kind != "overworld":
            return _connect_error(edge, "INTERRUPTED", kind, interruption=kind)
        current = pending if pending is not None else position()
        pending = None
        if not current:
            _wait_frames(30)
            continue
        if current["zone"] not in _zone_graph():
            # Old and transient zone pointers are not arrivals.
            _wait_frames(30)
            continue
        if current["zone"] not in (start["zone"], edge["target_zone"]):
            misses += 1
            if misses >= 3:
                return _connect_error(edge, "WRONG_ZONE", "connect arrived in an unexpected zone",
                                      actual_zone=current["zone"])
            _wait_frames(30)
            continue
        location = (current["zone"], current["x"], current["y"])
        ordinary_step = (current["zone"] == start["zone"] and
                         (current["x"], current["y"]) == plan["step_tile"] and
                         not saw_transition)
        unverified_same_zone = current["zone"] == start["zone"] and not saw_transition
        if location == start_location or ordinary_step or unverified_same_zone:
            if saw_transition:
                _wait_frames(30)
                continue
            misses += 1
            if misses >= 3:
                return _connect_error(edge, "WARP_FAILED",
                                      "connect arrival was not verified")
            _wait_frames(30)
            continue
        actual = {"zone": current["zone"], "tile": (current["x"], current["y"]),
                  "height": current.get("height")}
        fields = {"source_zone": edge["source_zone"],
                  "connect_index": edge["connect_index"],
                  "source_tile": crossing["source_tile"],
                  "predicted": predicted, "actual": actual}
        if actual != predicted:
            _trace("arrival_mismatch", force=True, **fields)
        else:
            _trace("connect_arrival", **fields)
        return _done(True, detail="warped", zone=current["zone"])
    return _connect_error(edge, "ARRIVAL_TIMEOUT", "warp arrival was not verified")


def _go_connect(edge, max_steps=150):
    """Walk to a decoded approach, then send one verified crossing step."""
    kind = _quick_kind()
    if kind != "overworld":
        return _connect_error(edge, "INTERRUPTED", kind, interruption=kind)
    pos = position()
    if not pos:
        return _connect_error(edge, "NO_POSITION", "field position unavailable")
    if pos["zone"] != edge["source_zone"]:
        return _connect_error(edge, "ROUTE_INTERRUPTED", "connect route changed zone unexpectedly",
                              zone=pos["zone"])
    if pos.get("height") != 0:
        return _connect_error(edge, "UNSUPPORTED_EDGE", "nonzero RAM height is unsupported")
    if max_steps < 1:
        return _connect_error(edge, "MAX_STEPS", "walking step budget exhausted")
    map_info = _map_info(edge["source_zone"])
    matrix, _blocked = _collision_info(g5rom.load(), edge["source_zone"], map_info[0])
    plans, blockers = w5nav.plan_approaches(edge, map_info, matrix)
    if not plans:
        return _connect_error(edge, "UNSUPPORTED_EDGE",
                              "no verified approach for connect", blockers=blockers)

    def distance(plan):
        x, y = plan["approach_tile"]
        return (abs(x - pos["x"]) + abs(y - pos["y"]),
                plan["crossing"]["source_tile"], (x, y))

    last_no_path = None
    for plan in sorted(plans, key=distance):
        approach = plan["approach_tile"]
        if (pos["x"], pos["y"]) != approach:
            result = _go_local({"kind": "tile", "zone": edge["source_zone"],
                                "x": approach[0], "y": approach[1],
                                "goals": {approach}}, max_steps - 1)
            if not result["ok"]:
                if (result.get("error") or {}).get("code") == "NO_PATH":
                    last_no_path = result
                    continue
                return result
        pos = position()
        if not pos:
            return _connect_error(edge, "NO_POSITION", "field position unavailable")
        if (pos["zone"] != edge["source_zone"] or
                (pos["x"], pos["y"]) != approach):
            return _connect_error(edge, "ROUTE_INTERRUPTED",
                                  "verified approach tile was not reached", zone=pos["zone"])
        if pos.get("height") != 0:
            return _connect_error(edge, "UNSUPPORTED_EDGE", "nonzero RAM height is unsupported")
        facing = plan["facing"]
        if plan["class"] in ("door", "front") and pos.get("facing") != facing:
            _trace("connect_face", direction=facing, position=pos)
            press(facing, hold=3, settle=10)
            after = position()
            after_kind = _quick_kind()
            if after_kind not in ("overworld", "event", "loading"):
                return _connect_error(edge, "INTERRUPTED", after_kind, interruption=after_kind)
            same_place = bool(after and
                              (after["zone"], after["x"], after["y"], after.get("height")) ==
                              (pos["zone"], pos["x"], pos["y"], pos.get("height")))
            if not same_place or after_kind != "overworld":
                # The facing input itself crossed; never send a second crossing input.
                return _finish_connect(edge, plan, pos, after,
                                       saw_transition=after_kind in ("event", "loading"))
            if after.get("facing") != facing:
                return _connect_error(edge, "FACE_FAILED", "could not face connect crossing")
            pos = after
        _trace("connect_cross", direction=facing, position=pos,
               connect_index=edge["connect_index"], connect_class=plan["class"])
        moved, new_pos = step(facing, attempts=1, start=pos)
        _trace("connect_cross_result", moved=moved, position=new_pos)
        return _finish_connect(edge, plan, pos, new_pos)
    if last_no_path is not None:
        return last_no_path
    return _connect_error(edge, "NO_PATH", "no walkable approach to connect")


def go_to(target, max_steps=150):
    current = state()
    if current["screen"].get("kind") != "overworld":
        return _error("NOT_OVERWORLD", "go_to requires overworld")
    if not current.get("position"):
        return _error("NO_POSITION", "go_to requires a field position")
    try:
        info = _resolve_target(target, current)
    except (ValueError, IndexError) as exc:
        return _error("BAD_TARGET", str(exc))
    pos = current["position"]
    if info["kind"] == "unsupported_warp":
        return _error("UNSUPPORTED_EDGE", "warp connect has no verified approach",
                      source_zone=info["zone"], connect_index=info["warp_index"],
                      target_zone=info["target_zone"], blockers=info["blockers"])
    if info["kind"] == "zone" and info["zone"] != pos["zone"]:
        start_zone = pos["zone"]
        route = _zone_path(start_zone, info["zone"])
        if route is None:
            blockers = [record for record in _ZONE_SKIPPED
                        if start_zone in (record.get("source_zone"), record.get("target_zone"))
                        or info["zone"] in (record.get("source_zone"), record.get("target_zone"))]
            return _error("NO_ROUTE", "no verified g5graph connect route to target zone",
                          blockers=blockers)
        if len(route) > 16:
            return _error("ROUTE_TOO_LONG", "warp route exceeds 16 zones")
        for edge in route:
            pos = position()
            if not pos or pos["zone"] != edge["source_zone"]:
                return _error("ROUTE_INTERRUPTED", "warp route changed zone unexpectedly")
            result = _go_connect(edge, max_steps)
            if not result["ok"]:
                return result
        current = state()
        pos = current["position"]
        if not pos or info["zone"] != pos["zone"]:
            return _error("ROUTE_INTERRUPTED", "did not reach target zone")
        return _done(True, detail="at_zone")
    if info["kind"] == "zone":
        return _done(True, detail="at_zone")
    if info.get("edge") is not None:
        return _go_connect(info["edge"], max_steps)
    if info["zone"] != pos["zone"]:
        zone_result = go_to({"zone": info["zone"]}, max_steps)
        if not zone_result["ok"]:
            return zone_result
        current = state()
        try:
            info = _resolve_target(target, current)
        except (ValueError, IndexError) as exc:
            return _error("BAD_TARGET", str(exc))
    return _go_local(info, max_steps)


def interact(target=None):
    current = state()
    if current["screen"].get("kind") != "overworld":
        return _error("NOT_OVERWORLD", "interact requires overworld")
    if target is None:
        press("a", hold=6, settle=30)
        return _done(True)
    try:
        info = _resolve_target(target, current)
    except (ValueError, IndexError) as exc:
        return _error("BAD_TARGET", str(exc))
    if info["kind"] not in ("person", "bg"):
        return _error("BAD_TARGET", "interact target must be person or bg")
    result = _go_local(info)
    if not result["ok"]:
        return result
    if info["kind"] == "person":
        if _person_goals(info) is None:
            return _error("TARGET_GONE", "interaction target left the current zone")
        if not _face_target(info):
            return _error("TARGET_MOVED", "interaction target moved before confirmation")
    press("a", hold=6, settle=30)
    return _done(True)


def _advance_screen(scr):
    awaiting = scr.get("awaiting")
    if awaiting == "printing":
        press("a", hold=30, settle=5)
    elif awaiting == "a":
        # Fast like the old spam script, but only when RAM says text can advance.
        press("a", hold=6, settle=10)
    else:
        _wait_frames(30)


def advance_dialogue():
    current = state()
    scr = current["screen"]
    if str(scr.get("kind") or "").startswith("battle_"):
        return _plain_error("BATTLE_AUTOMATION_DISABLED", "battle dialogue automation is disabled")
    if (scr.get("kind") not in ("dialogue", "save", "report")
            or scr.get("awaiting") not in ("printing", "a")):
        return _error("NOT_DIALOGUE", "no dialogue to advance")
    _advance_screen(scr)
    return _done(True)


def settle(max_steps=40):
    """Advance field text until overworld or a decision; never auto-choose.

    Battle screens are rejected before input. An unchanged read after A returns
    INPUT_NOT_CONFIRMED instead of pressing A again.
    """
    pre_input_screen = None
    for _ in range(max_steps):
        scr = screen()
        kind, awaiting = scr.get("kind"), scr.get("awaiting")
        if str(kind or "").startswith("battle_"):
            return _plain_error("BATTLE_AUTOMATION_DISABLED", "battle settle automation is disabled")
        if kind == "overworld" or awaiting == "choice":
            return _done(True)
        if kind in ("dialogue", "save", "report") and awaiting in ("printing", "a"):
            if pre_input_screen is not None and scr == pre_input_screen:
                return _plain_error("INPUT_NOT_CONFIRMED", "screen did not change after dialogue input")
            pre_input_screen = deepcopy(scr)
            _advance_screen(scr)
        else:
            pre_input_screen = None
            _wait_frames(30)
    return _error("MAX_STEPS", "dialogue settle budget exhausted")


def _entry_index(scr, entry):
    entries = scr.get("entries") or []
    if isinstance(entry, int):
        return entry if 0 <= entry < len(entries) else None
    text = str(entry).lower()
    for i, item in enumerate(entries):
        values = (item.get("id"), item.get("label"), item.get("value"), item.get("index"),
                  item.get("button_id"), item.get("slot"), item.get("move_id"), item.get("view_pos"))
        if any(value is not None and text == str(value).lower() for value in values):
            return i
        if text in ("yes", "option:yes") and item.get("id") == "option:yes":
            return i
        if text in ("no", "option:no") and item.get("id") == "option:no":
            return i
        if text in ("save", "button:save") and item.get("button_id") == 5:
            return i
    return None


def _choose(scr, entry):
    index = _entry_index(scr, entry)
    if index is None:
        return _error("BAD_CHOICE", "choice not present: %s" % entry)
    kind = scr.get("kind")
    if kind == "field_menu":
        target = scr["entries"][index]
        for _ in range(16):
            scr = screen()
            if scr.get("kind") != "field_menu":
                return _error("MENU_CLOSED", "field menu closed before choice")
            if scr.get("awaiting") != "choice":
                _wait_frames(30)
                continue
            current = next((e for e in scr["entries"] if e["slot"] == scr.get("cursor")), None)
            if current and current["slot"] == target["slot"]:
                press("a", hold=6, settle=25)
                return _done(True)
            if not current:
                direction = "down"
            elif current["col"] != target["col"]:
                direction = "right" if target["col"] > current["col"] else "left"
            else:
                direction = "down" if target["row"] > current["row"] else "up"
            press(direction, hold=6, settle=15)
        return _error("MENU_STUCK", "field menu cursor did not reach target")
    for _ in range(len(scr.get("entries") or []) + 2):
        scr = screen()
        if scr.get("awaiting") != "choice":
            return _error("MENU_CLOSED", "menu closed before choice")
        cursor = scr.get("cursor")
        if cursor == index:
            press("a", hold=6, settle=25)
            return _done(True)
        press("down" if cursor is None or index > cursor else "up", hold=6, settle=15)
    return _error("MENU_STUCK", "menu cursor did not reach target")


class _BattleError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _battle_input(menus=None):
    # w5menu has action/move/choice tables only; missing target tables fail closed.
    return w5battle.BattleInput(w5menu if menus is None else menus, _battle_screen, touch)


def _battle_touch(controller, scr, role, selector, menu_name):
    """Send one touch, then poll for a new screen without sending another."""
    try:
        selection = controller.select(scr, role, selector, menu_name)
    except w5battle.BattleInputError as exc:
        raise _BattleError(exc.code, str(exc)) from exc
    expected = (scr.get("screen"), scr.get("kind"))
    current = selection.screen
    for _ in range(16):
        if (current.get("screen"), current.get("kind")) != expected:
            return current, selection
        _wait_frames(15)
        current = _battle_screen()
    if (current.get("screen"), current.get("kind")) != expected:
        return current, selection
    raise _BattleError("INPUT_DROPPED", "battle selection was not accepted after one verified touch")


def _confirmed_battle_action(scr, move_id, message):
    for _ in range(8):
        action = scr.get("action") or {}
        if action.get("kind") == 1 and action.get("move_id") == move_id:
            return scr
        _wait_frames(15)
        scr = _battle_screen()
    action = scr.get("action") or {}
    if action.get("kind") == 1 and action.get("move_id") == move_id:
        return scr
    raise _BattleError("ACTION_NOT_CONFIRMED", message)


def _confirmed_battle_target(scr, view_pos):
    if type(view_pos) is not int or view_pos < 0:
        raise _BattleError("TARGET_NOT_CONFIRMED", "selected target has no valid view position")
    for _ in range(8):
        action = scr.get("action") or {}
        target_pos = action.get("target_pos")
        if scr.get("target_chosen") is True:
            if target_pos == view_pos:
                return scr
            if target_pos != 6:
                raise _BattleError("TARGET_NOT_CONFIRMED", "RAM target position does not match the selected view position")
        _wait_frames(15)
        scr = _battle_screen()
    action = scr.get("action") or {}
    if scr.get("target_chosen") is True and action.get("target_pos") == view_pos:
        return scr
    raise _BattleError("TARGET_NOT_CONFIRMED", "target selection was not confirmed")


def choose(entry):
    """Choose non-battle menus; generic battle choice is disabled."""
    current = state()
    scr = current["screen"]
    if str(scr.get("kind", "")).startswith("battle"):
        return _plain_error(
            "BATTLE_CHOICE_UNSUPPORTED",
            "generic battle choose is disabled; use a future separately validated choice flow")
    if scr.get("awaiting") != "choice" and scr.get("kind") != "field_menu":
        return _error("NOT_MENU", "no choice menu is active")
    return _choose(scr, entry)


def attack(move=0, target=None, max_steps=120):
    """Return the battle-automation blocker before any RAM read or input."""
    return _plain_error("BATTLE_AUTOMATION_DISABLED", "battle attack automation is disabled")


def run(max_steps=60):
    """Return the battle-automation blocker before any RAM read or input."""
    return _plain_error("BATTLE_AUTOMATION_DISABLED", "battle run automation is disabled")


def save_game():
    current = state()
    if current["screen"].get("kind") != "overworld":
        return _error("NOT_OVERWORLD", "save requires overworld")
    press("x", hold=6, settle=30)
    for _ in range(12):
        scr = screen()
        if scr.get("kind") == "field_menu" and scr.get("awaiting") == "choice":
            break
        _wait_frames(30)
    result = choose("button:5")
    if not result["ok"]:
        return result
    saw_saved = False
    for _ in range(60):
        scr = screen()
        kind, seq = scr.get("kind"), scr.get("state")
        if kind == "save":
            if seq == 4:
                result = choose("option:yes")
                if not result["ok"]:
                    return result
                continue
            if seq in (10, 11, 12, 16, 19, 20):
                saw_saved = True
            if seq == 13:
                return _error("SAVE_FAILED", "game reported save failure")
            if scr.get("awaiting") in ("printing", "a") and seq not in (15, 16):
                _advance_screen(scr)
            else:
                _wait_frames(60)
            continue
        if kind == "overworld":
            if saw_saved:
                return _done(True, detail="save_confirmed")
            return _error("SAVE_NOT_CONFIRMED", "returned to field without SAVED state")
        _wait_frames(60)
    return _error("SAVE_TIMEOUT", "save did not finish within frame budget")


def set_options():
    """Apply FAST/OFF/SET through the verified ov068 flow and return to overworld."""
    try:
        result = w5options.set_options(
            read_screen=screen,
            read_options=lambda: w5options.options_screen(gen5ram.Ram()),
            read_config=lambda: gen5ram.options(gen5ram.Ram()),
            press=press,
            touch=lambda x, y: touch(x, y, settle=1),
            wait=_wait_frames,
            choose=choose,
        )
    except w5options.OptionsError as exc:
        return _error(exc.code, str(exc), changes=exc.changes)
    return _done(True, options=result)


def _on_demand(fn, error_code):
    """Run one read-only w5data command on a fresh RAM view; never sends input."""
    try:
        payload = fn(gen5ram.Ram())
    except w5data.DataError as exc:
        return _error(exc.code, str(exc))
    except ValueError as exc:
        return _error(error_code, str(exc))
    if payload.get("status") == "unsupported":
        return _error(error_code, payload.get("blocker") or "unsupported read", **payload)
    if payload.get("event_work", {}).get("valid") is False:
        return _error("EVENT_WORK_INVALID", "EventWork chain did not validate", **payload)
    return _done(True, **payload)


def bag():
    """On-demand bag pockets, ball inventory, and money (validated save blocks)."""
    return _on_demand(w5data.bag_state, "BAD_BAG")


def storage():
    """On-demand full party + all 24 boxes; never read during state() polls."""
    return _on_demand(w5data.storage_state, "BAD_STORAGE")


def encounters():
    """On-demand current-zone wild encounter table from ROM a/1/2/6."""
    return _on_demand(w5data.encounter_state, "BAD_ENCOUNTERS")


def trainers():
    """On-demand current-zone trainer classification (ROM NPCs joined to live models)."""
    return _on_demand(w5data.trainer_state, "BAD_TRAINERS")


def battle_kind():
    """On-demand wild/trainer classification; unsupported evidence fails closed."""
    return _on_demand(w5data.battle_kind_state, "BAD_BATTLE_KIND")


def shop():
    """On-demand current shop state; NOT_SHOP unless the wait is StepShopTask."""
    return _on_demand(w5data.shop_state, "BAD_SHOP")


def _shop_buy_error(code, message, shop=None, input_sent=False):
    """Format a fail-closed public result without another state/RAM read."""
    snapshot = shop if isinstance(shop, Mapping) else {}
    state = snapshot.get("shop_state_name")
    state_known = isinstance(state, str)
    pending = (state_known and state in w5shopinput.AUTOMATIC_STATES) or (
        bool(input_sent) and state_known and state in (
            w5shopinput.QUANTITY_ENTER, w5shopinput.QUANTITY_STEP,
            w5shopinput.YESNO_POLL))
    result = {
        "ok": False, "completed": False, "purchase_verified": False,
        "error": {"code": code, "message": message},
        "pending": pending, "input_sent": bool(input_sent),
        "state": state, "shop_state": state,
        "row_index": None, "quantity": None, "buttons": [],
        "money_before": None, "money_after": None, "money_delta": None,
        "item_before": None, "item_after": None, "item_delta": None,
        "bag_delta": None,
    }
    if snapshot:
        result.update(shop=dict(snapshot), after=dict(snapshot))
    return result


def _shop_buy_result(result):
    """Convert ShopResult without discarding pending or independent evidence."""
    if isinstance(result, Mapping):
        return result
    after = result.after if isinstance(result.after, Mapping) else {}
    completed = bool(result.purchase_verified and not result.pending)
    payload = {
        "ok": completed,
        "completed": completed,
        "action": result.action,
        "pending": result.pending,
        "input_sent": bool(result.buttons),
        "purchase_verified": result.purchase_verified,
        "row_index": result.row_index,
        "quantity": result.quantity,
        "buttons": list(result.buttons),
        "state": result.state,
        "shop_state": result.state,
        "before": result.before,
        "after": result.after,
        "shop": after,
        "money_before": result.money_before,
        "money_after": result.money_after,
        "money_delta": result.money_delta,
        "item_before": result.item_before,
        "item_after": result.item_after,
        "item_delta": result.item_delta,
        "bag_delta": result.bag_delta,
    }
    if result.blocker is not None:
        payload["blocker"] = result.blocker
    if not completed:
        code = result.blocker or (
            w5shopinput.PURCHASE_PENDING if result.pending
            else w5shopinput.PURCHASE_NOT_VERIFIED)
        message = ("purchase remains pending; no completion claimed" if result.pending
                   else "independent final purchase evidence is missing")
        payload["error"] = {"code": code, "message": message}
    return payload


def shop_buy(options=_SHOP_OPTIONS_UNSET):
    """Explicitly buy one row/quantity through verified ShopInput transitions."""
    cfg = _shop_options(options)
    try:
        # Only this current event-chain lookup supplies ScriptWork and wait.
        script = w5data.shop_script(gen5ram.Ram())
        controller = w5shopinput.ShopInput.from_ram(
            gen5ram.Ram, script["script_work"], script["wait"],
            lambda button: press(
                button, hold=cfg["hold"], settle=cfg["settle"]))
        result = controller.buy(
            cfg["row_index"], cfg["quantity"], max_polls=cfg["max_polls"],
            wait_frames=cfg["wait_frames"], wait=wait)
    except w5data.DataError as exc:
        return _shop_buy_error(exc.code, str(exc))
    except w5shopinput.ShopInputError as exc:
        return _shop_buy_error(exc.code, str(exc), exc.shop, exc.input_sent)
    except (TypeError, ValueError) as exc:
        return _shop_buy_error("BAD_SHOP", str(exc))
    return _shop_buy_result(result)


def capture():
    """Fail-closed capture command blocker report; emits no input."""
    state = w5data.capture_state()
    return _error("CAPTURE_BLOCKED", state["blocker"], available=state["available"])


def farm_iteration(options=_FARM_OPTIONS_UNSET):
    """Validate data only, then return the blocker before adapters, RAM, or input."""
    options = _farm_options(options)
    try:
        w5loop._options(options)
    except w5loop.LoopBlocked as exc:
        raise FarmIterationError(exc.code, str(exc)) from exc
    return _plain_error("FARM_AUTOMATION_DISABLED", "farm automation is disabled")


def act(action, why="play"):
    """Dispatch a SoulSilver-shaped action dictionary."""
    del why  # Raw MCP reasoning is fixed; high-level callers need not repeat it.
    if isinstance(action, str):
        action = {"type": action}
    kind = action.get("type")
    if kind == "go_to":
        return go_to(action.get("target"), action.get("max_steps", 150))
    if kind == "interact":
        return interact(action.get("target"))
    if kind == "advance_dialogue":
        return advance_dialogue()
    if kind == "settle":
        return settle(action.get("max_steps", 40))
    if kind == "choose":
        return choose(action.get("entry"))
    if kind == "save_game":
        return save_game()
    if kind == "set_options":
        return set_options()
    if kind == "attack":
        return attack(action.get("move", 0), action.get("target"), action.get("max_steps", 120))
    if kind == "run":
        return run(action.get("max_steps", 60))
    if kind == "wait":
        return wait(action.get("frames", 30))
    if kind == "step":
        moved, pos = step(action.get("direction"))
        return _done(moved, position_after=pos)
    if kind == "bag":
        return bag()
    if kind == "storage":
        return storage()
    if kind == "encounters":
        return encounters()
    if kind == "trainers":
        return trainers()
    if kind == "battle_kind":
        return battle_kind()
    if kind == "shop_buy":
        unknown = set(action) - {"type", "options"}
        if unknown:
            raise ShopBuyError(
                "INVALID_CONFIG", "unknown shop_buy action keys: %s" %
                sorted(str(key) for key in unknown))
        return shop_buy(action.get("options", _SHOP_OPTIONS_UNSET))
    if kind == "shop":
        return shop()
    if kind == "capture":
        return capture()
    if kind == "farm_iteration":
        unknown = set(action) - {"type", "options"}
        if unknown:
            raise FarmIterationError(
                "INVALID_CONFIG", "unknown farm_iteration action keys: %s" %
                sorted(str(key) for key in unknown))
        return farm_iteration(action.get("options", {}))
    return _error("UNSUPPORTED", "unsupported action: %s" % kind)


def _json_default(value):
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    raise TypeError("%s is not JSON serializable" % type(value).__name__)


def _print_result(result):
    print(json.dumps({k: v for k, v in result.items() if k != "state"},
                     ensure_ascii=False, indent=2, default=_json_default))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("state")
    sub.add_parser("screen")
    go = sub.add_parser("go_to")
    go.add_argument("target")
    go.add_argument("--max-steps", type=int, default=150)
    it = sub.add_parser("interact")
    it.add_argument("target", nargs="?")
    adv = sub.add_parser("advance")
    adv.add_argument("--max", type=int, default=40)
    ch = sub.add_parser("choose")
    ch.add_argument("entry")
    sub.add_parser("set-options")
    at = sub.add_parser("attack")
    at.add_argument("move", nargs="?", default=0)
    at.add_argument("--target")
    at.add_argument("--max-steps", type=int, default=120)
    sub.add_parser("run")
    sub.add_parser("save")
    for name in ("bag", "storage", "encounters", "trainers", "battle_kind", "shop", "capture"):
        sub.add_parser(name)
    farm = sub.add_parser("farm_iteration")
    farm.add_argument("options", nargs="?", default="{}")
    farm.add_argument("--options", dest="options_flag")
    buy_parser = sub.add_parser("shop_buy")
    buy_parser.add_argument("options", nargs="?", default="{}")
    buy_parser.add_argument("--options", dest="options_flag")
    wa = sub.add_parser("wait")
    wa.add_argument("frames", type=int, default=30)
    st = sub.add_parser("step")
    st.add_argument("direction", choices=list(DIRS))
    ac = sub.add_parser("act")
    ac.add_argument("action")
    args = parser.parse_args(argv)
    if args.cmd == "state":
        print(json.dumps(state(), ensure_ascii=False, indent=2))
    elif args.cmd == "screen":
        print(json.dumps(screen(), ensure_ascii=False, indent=2))
    elif args.cmd == "go_to":
        target = json.loads(args.target) if args.target.startswith(("{", "[", '"')) else args.target
        _print_result(go_to(target, args.max_steps))
    elif args.cmd == "interact":
        _print_result(interact(args.target))
    elif args.cmd == "advance":
        _print_result(settle(args.max))
    elif args.cmd == "choose":
        _print_result(choose(args.entry))
    elif args.cmd == "set-options":
        _print_result(set_options())
    elif args.cmd == "attack":
        _print_result(attack(args.move, args.target, args.max_steps))
    elif args.cmd == "run":
        _print_result(run())
    elif args.cmd == "save":
        _print_result(save_game())
    elif args.cmd in ("bag", "storage", "encounters", "trainers", "battle_kind", "shop", "capture"):
        command = {"bag": bag, "storage": storage, "encounters": encounters,
                   "trainers": trainers, "battle_kind": battle_kind,
                   "shop": shop, "capture": capture}[args.cmd]
        _print_result(command())
    elif args.cmd == "farm_iteration":
        raw_options = args.options_flag if args.options_flag is not None else args.options
        _print_result(farm_iteration(_farm_json_options(raw_options)))
    elif args.cmd == "shop_buy":
        raw_options = args.options_flag if args.options_flag is not None else args.options
        _print_result(shop_buy(_shop_json_options(raw_options)))
    elif args.cmd == "wait":
        _print_result(wait(args.frames))
    elif args.cmd == "step":
        moved, pos = step(args.direction)
        print(json.dumps({"ok": moved, "position": pos}, ensure_ascii=False))
    elif args.cmd == "act":
        try:
            action = json.loads(args.action)
        except (TypeError, ValueError) as exc:
            raise ShopBuyError("INVALID_JSON", "invalid act JSON: %s" % exc) from exc
        _print_result(act(action))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
