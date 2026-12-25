#!/usr/bin/env python3
"""Map tool for Pokémon White: explore the current zone tile by tile using RAM
position, save walkable/blocked tiles to tools/maps/<zone>.json, render ASCII.

  python3 tools/gen5map.py explore [--seconds 35] [--max 400]  # add walls/tiles
  python3 tools/gen5map.py show [--r 14]                       # ASCII around player
  python3 tools/gen5map.py note X Y "label"                    # label a tile
  python3 tools/gen5map.py goto X Y                            # path over known map
"""
import argparse
import json
import os
import sys
import time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import g5nav  # noqa: E402

MAP_DIR = os.path.join(HERE, "maps")
DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
OPP = {"up": "down", "down": "up", "left": "right", "right": "left"}
LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def _path(zone):
    return os.path.join(MAP_DIR, f"{zone}.json")


def load(zone):
    try:
        with open(_path(zone), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return {"zone": zone, "walk": [], "blocked": [], "notes": {}}


def save(m):
    _legacy_disabled()
    os.makedirs(MAP_DIR, exist_ok=True)
    with open(_path(m["zone"]), "w", encoding="utf-8") as f:
        json.dump(m, f)


def _route(start, goal, walk):
    """Shortest dir list over known walkable tiles from start to goal, or None."""
    if start == goal:
        return []
    q = deque([start])
    prev = {start: None}
    while q:
        cur = q.popleft()
        for d, (dx, dy) in DIRS.items():
            nb = (cur[0] + dx, cur[1] + dy)
            if nb in walk and nb not in prev:
                prev[nb] = (cur, d)
                if nb == goal:
                    out = []
                    node = nb
                    while prev[node]:
                        p, dd = prev[node]
                        out.append(dd)
                        node = p
                    return out[::-1]
                q.append(nb)
    return None


def explore(max_tiles=400, verbose=True, max_seconds=35.0):
    """Grow the zone map around the player until fully known or out of time."""
    _legacy_disabled()
    l = g5nav.loc()
    z = l["zone"]
    m = load(z)
    walk = set(tuple(p) for p in m["walk"])
    blocked = set(tuple(p) for p in m["blocked"])
    doors = set((p[0], p[1], p[2]) for p in m.get("doors", []))
    walk.add((l["x"], l["y"]))
    t0 = time.time()
    new = 0
    while time.time() - t0 < max_seconds:
        l = g5nav.loc()
        if l["zone"] != z:
            print(f"zone change {z} -> {l['zone']} at ({l['x']},{l['y']})")
            break
        cur = (l["x"], l["y"])
        seen = {cur}
        q = deque([cur])
        frontier = None
        while q and frontier is None:
            node = q.popleft()
            for d, (dx, dy) in DIRS.items():
                if (node[0], node[1], d) in doors:
                    continue
                nb = (node[0] + dx, node[1] + dy)
                if nb in walk:
                    if nb not in seen:
                        seen.add(nb)
                        q.append(nb)
                elif nb not in blocked:
                    frontier = (node, d, nb)
                    break
        if frontier is None:
            if verbose:
                print("zone fully explored:", len(walk), "walkable")
            break
        if len(walk) + len(blocked) >= max_tiles:
            if verbose:
                print("max_tiles reached")
            break
        node, d, nb = frontier
        route = _route(cur, node, walk) if node != cur else []
        if route is None:
            break
        for d2 in route:
            ok, nz, nx, ny = g5nav.step(d2, why="map walk")
            if nz != z:
                print(f"zone change during walk {z} -> {nz} at ({nx},{ny})")
                m["walk"] = sorted([list(p) for p in walk])
                m["blocked"] = sorted([list(p) for p in blocked])
                save(m)
                return m
            if not ok:
                dx, dy = DIRS[d2]
                blocked.add((nx + dx, ny + dy))
                break
        cx, cy = g5nav._xy()[1:]
        if cur in blocked:
            blocked.discard(cur)
        if cur not in walk:
            walk.add(cur)
        if (cx, cy) != node:
            continue
        ok, nz, nx, ny = g5nav.step(d, why="map probe")
        if nz != z:
            print(f"zone change during probe {z} -> {nz} at ({nx},{ny})")
            m["walk"] = sorted([list(p) for p in walk])
            m["blocked"] = sorted([list(p) for p in blocked])
            save(m)
            return m
        if ok and (nx, ny) == nb:
            walk.add(nb)
            blocked.discard(nb)
            new += 1
        else:
            blocked.add(nb)
    m["walk"] = sorted([list(p) for p in walk])
    m["blocked"] = sorted([list(p) for p in blocked])
    save(m)
    if verbose:
        print(f"zone {z}: {len(walk)} walkable, {len(blocked)} blocked, +{new} new, {time.time()-t0:.0f}s")
    return m


def render(m=None, radius=14, loc=None):
    """Render offline around an explicit location; never read live RAM."""
    if loc is None:
        _legacy_disabled()
    l = loc
    if m is None:
        m = load(l["zone"])
    walk = set(tuple(p) for p in m["walk"])
    blocked = set(tuple(p) for p in m["blocked"])
    notes = m.get("notes", {})
    xs = [p[0] for p in walk] + [p[0] for p in blocked] + [l["x"]]
    ys = [p[1] for p in walk] + [p[1] for p in blocked] + [l["y"]]
    if not xs:
        return "(map empty)"
    x0, x1 = max(min(xs), l["x"] - radius), min(max(xs), l["x"] + radius)
    y0, y1 = max(min(ys), l["y"] - radius), min(max(ys), l["y"] + radius)
    out = []
    for y in range(y0, y1 + 1):
        row = []
        for x in range(x0, x1 + 1):
            key = f"{x},{y}"
            if (x, y) == (l["x"], l["y"]):
                row.append("P")
            elif key in notes:
                row.append(notes[key][:1].upper())
            elif (x, y) in walk:
                row.append(".")
            elif (x, y) in blocked:
                row.append("#")
            else:
                row.append(" ")
        out.append(f"{y:4d} " + "".join(row))
    return "\n".join(out)


def note(x, y, label):
    _legacy_disabled()
    z = g5nav.loc()["zone"]
    m = load(z)
    m.setdefault("notes", {})[f"{x},{y}"] = label
    save(m)
    return m


def goto(x, y):
    """Walk to (x, y) over the known map; stops at first unknown tile."""
    _legacy_disabled()
    l = g5nav.loc()
    z = l["zone"]
    m = load(z)
    walk = set(tuple(p) for p in m["walk"])
    cur = (l["x"], l["y"])
    route = _route(cur, (x, y), walk)
    if route is None:
        print("no known path", cur, "->", (x, y))
        return False
    for d in route:
        ok, nz, nx, ny = g5nav.step(d, why="map goto")
        if nz != z:
            print(f"zone change -> {nz} at ({nx},{ny})")
            return False
        if not ok:
            print(f"blocked at ({nx},{ny}) following map (stale?)")
            return False
    return True


def main(argv=None):
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("explore")
    e.add_argument("--max", type=int, default=400)
    e.add_argument("--seconds", type=float, default=35.0)
    s = sub.add_parser("show")
    s.add_argument("--r", type=int, default=14)
    n = sub.add_parser("note")
    n.add_argument("x", type=int)
    n.add_argument("y", type=int)
    n.add_argument("label")
    g = sub.add_parser("goto")
    g.add_argument("x", type=int)
    g.add_argument("y", type=int)
    a = p.parse_args(argv)
    if a.cmd == "explore":
        explore(max_tiles=a.max, max_seconds=a.seconds)
    elif a.cmd == "show":
        print(render(radius=a.r))
    elif a.cmd == "note":
        note(a.x, a.y, a.label)
        print("noted", a.x, a.y, a.label)
    elif a.cmd == "goto":
        goto(a.x, a.y)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
