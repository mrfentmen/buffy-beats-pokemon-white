#!/usr/bin/env python3
"""NPC-aware tile walking for Pokémon White.

g5rom.path() BFS only knows the ROM collision grid; a trainer/NPC standing on a
tile (or the door tile of a gate, which is marked blocked) breaks the route.
This BFS treats npc_positions(zone) as blocked and walks the path one
g5nav.step at a time.
"""
import os
import sys
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import g5nav  # noqa: E402
import g5rom  # noqa: E402

DIRS = {(0, -1): 'up', (0, 1): 'down', (-1, 0): 'left', (1, 0): 'right'}
LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def bfs(zone, start, goal, avoid_npc=True):
    """Shortest tile path [start, ..., goal] over free tiles (None if unreachable)."""
    cells = g5rom.zone_cells(zone)
    npc = set(g5rom.npc_positions(zone)) if avoid_npc else set()

    def inside(x, y):
        return any(cx * 32 <= x < cx * 32 + 32 and cy * 32 <= y < cy * 32 + 32 for cx, cy, _ in cells)

    if start == goal:
        return [start]
    prev = {start: None}
    q = deque([start])
    while q:
        cur = q.popleft()
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            nb = (cur[0] + dx, cur[1] + dy)
            if nb in prev or not inside(*nb):
                continue
            if g5rom.blocked(zone, *nb) or nb in npc:
                continue
            prev[nb] = cur
            if nb == goal:
                q.clear()
                break
            q.append(nb)
    if goal not in prev:
        return None
    out = []
    cur = goal
    while cur:
        out.append(cur)
        cur = prev[cur]
    return out[::-1]


def walk(path, zone=None, log=True):
    """Step along a bfs path; stops early on zone change or a blocked step. -> (reached, loc)"""
    _legacy_disabled()
    zone = g5nav.loc()['zone'] if zone is None else zone
    for i in range(1, len(path)):
        d = DIRS[(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1])]
        ok, z, x, y = g5nav.step(d)
        if z != zone or not ok:
            if log:
                print('  walk stop at step %d want %s got (%s,%s,%s) via %s' % (i, path[i], z, x, y, d), flush=True)
            return False, g5nav.loc()
    return True, g5nav.loc()


def goto(zone, tx, ty, log=True):
    """BFS + walk from the current tile to (tx, ty). -> (reached, loc)"""
    _legacy_disabled()
    loc = g5nav.loc()
    p = bfs(zone, (loc['x'], loc['y']), (tx, ty))
    if p is None:
        if log:
            print('  no npc-aware path (%s,%s) -> (%s,%s) in zone %s' % (loc['x'], loc['y'], tx, ty, zone), flush=True)
        return False, loc
    return walk(p, zone, log=log)
