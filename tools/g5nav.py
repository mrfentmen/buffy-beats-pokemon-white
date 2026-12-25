#!/usr/bin/env python3
"""Walk helper for Pokémon White: move tile-by-tile using the RAM position.

Gen 5 turns in place when you press a direction you are not facing, so one
press may not move. `step()` presses until the position changes (1 tile).
"""
import argparse
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import white  # noqa: E402
import gen5ram  # noqa: E402

DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
OPP = {"up": "down", "down": "up", "left": "right", "right": "left"}
LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def _xy():
    """Fast position read: one read_memory of the map-position block (zone, X, Y)."""
    _legacy_disabled()
    raw = gen5ram.mcp_read_memory(gen5ram.MAP_POS, 16)
    return (
        struct.unpack_from("<H", raw, 0)[0],
        struct.unpack_from("<H", raw, 6)[0],
        struct.unpack_from("<H", raw, 14)[0],
    )


def loc():
    _legacy_disabled()
    z, x, y = _xy()
    return {"zone": z, "zone_name": gen5ram.LOCATIONS.get(str(z)), "x": x, "y": y}


def step(direction, max_press=3, why="walk"):
    """Move 1 tile in `direction`. Returns (moved, zone, x, y)."""
    _legacy_disabled()
    z0, x0, y0 = _xy()
    for _ in range(max_press):
        white.act("press_" + direction, why=why)
        z, x, y = _xy()
        if (z, x, y) != (z0, x0, y0):
            return True, z, x, y
    return False, z0, x0, y0


def goto(tx, ty, max_steps=120, verbose=True, budget=30.0):
    """Step toward (tx, ty) one tile at a time. Stops on arrival, zone change, block or budget (s)."""
    _legacy_disabled()
    z, x, y = _xy()
    steps = 0
    deadline = time.time() + budget
    for _ in range(max_steps):
        if x == tx and y == ty:
            break
        if time.time() > deadline:
            if verbose:
                print(f"budget {budget:.0f}s hit at ({x},{y})")
            break
        if abs(tx - x) >= abs(ty - y) and x != tx:
            order = ("right" if tx > x else "left", "down" if ty > y else "up")
        elif y != ty:
            order = ("down" if ty > y else "up", "right" if tx > x else "left")
        else:
            order = ("right" if tx > x else "left",)
        moved = False
        for d in order:
            if (d == "right" and tx <= x) or (d == "left" and tx >= x) or (d == "down" and ty <= y) or (d == "up" and ty >= y):
                continue
            ok, nz, nx, ny = step(d)
            if nz != z:
                if verbose:
                    print(f"zone {z} -> {nz} at ({nx},{ny})")
                return loc()
            if ok:
                z, x, y = nz, nx, ny
                steps += 1
                moved = True
                break
        if not moved:
            if verbose:
                print(f"blocked at ({x},{y}) target ({tx},{ty})")
            break
    if verbose:
        print(f"at zone {z} ({x},{y}) [{steps} steps]")
    return loc()


def travel(tx, ty, max_steps=300, verbose=True):
    """Walk to world tile (tx, ty) over the ROM collision grid (BFS path via g5rom)."""
    _legacy_disabled()
    import g5rom
    z, x, y = _xy()
    p = g5rom.path(z, (x, y), (tx, ty))
    if p is None:
        if verbose:
            print(f"no ROM path in zone {z}: ({x},{y}) -> ({tx},{ty})")
        return loc()
    dirs = {(0, -1): "up", (0, 1): "down", (-1, 0): "left", (1, 0): "right"}
    for i in range(1, min(len(p), max_steps + 1)):
        d = dirs[(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1])]
        ok, nz, nx, ny = step(d, why="rom travel")
        if nz != z:
            if verbose:
                print(f"zone change {z} -> {nz} at ({nx},{ny})")
            return loc()
        if not ok:
            if verbose:
                print(f"blocked at ({nx},{ny}) (ROM path step {i}: {d})")
            return loc()
    if verbose:
        print(f"at zone {z} ({_xy()[1]},{_xy()[2]}) [{min(len(p) - 1, max_steps)} steps]")
    return loc()


def probe(direction):
    """True if a step in direction moves (leaves the player there)."""
    _legacy_disabled()
    ok, z, x, y = step(direction)
    return ok


def main(argv=None):
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("goto")
    g.add_argument("x", type=int)
    g.add_argument("y", type=int)
    g.add_argument("--max", type=int, default=120)
    s = sub.add_parser("step")
    s.add_argument("dir", choices=list(DIRS))
    t = sub.add_parser("travel")
    t.add_argument("x", type=int)
    t.add_argument("y", type=int)
    sub.add_parser("pos")
    a = p.parse_args(argv)
    if a.cmd == "pos":
        l = loc()
        print(f"zone {l['zone']} ({l['zone_name']}) x={l['x']} y={l['y']}")
    elif a.cmd == "goto":
        goto(a.x, a.y, max_steps=a.max)
    elif a.cmd == "step":
        print(step(a.dir))
    elif a.cmd == "travel":
        travel(a.x, a.y)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
