#!/usr/bin/env python3
"""RAM-only driver for Pokémon White — no get_state, no OCR.

pos()   : one 16-byte read_memory.
msg()   : one 1 KiB read of the message buffer.
state() : pos + money + badges + party HP + message  (5 small reads).
step()  : press a direction, verify the position in RAM.
goto()  : BFS over the ROM grid with a learned overlay of blocked tiles; a failed
          step marks the tile blocked and re-plans, so it never bumps the same wall twice.

CLI: w5fast.py pos | state | msg | step DIR | goto X Y
"""
import argparse
import os
import struct
import sys
import time
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import gen5ram  # noqa: E402
import g5rom  # noqa: E402
import white  # noqa: E402

DIRS = {'up': (0, -1), 'down': (0, 1), 'left': (-1, 0), 'right': (1, 0)}
STEP_DIR = {(0, -1): 'up', (0, 1): 'down', (-1, 0): 'left', (1, 0): 'right'}
BLOCK_FILE = os.path.join(HERE, '.w5_blocked.txt')
LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def READ(address, size):
    _legacy_disabled()
    return gen5ram.mcp_read_memory(address, size)


class _Shim:
    """gen5ram.message() wants obj.bytes(address, size)."""
    def bytes(self, address, size):
        _legacy_disabled()
        return READ(address, size)


def pos():
    """(zone, x, y) — one 16-byte read."""
    _legacy_disabled()
    raw = READ(gen5ram.MAP_POS, 16)
    return (
        struct.unpack_from('<H', raw, 0)[0],
        struct.unpack_from('<H', raw, 6)[0],
        struct.unpack_from('<H', raw, 14)[0],
    )


def msg():
    """Dialogue pages from the message buffer (text stays after a box closes)."""
    _legacy_disabled()
    return gen5ram.message(_Shim())


def party():
    _legacy_disabled()
    count = struct.unpack('<I', READ(gen5ram.PARTY_COUNT, 4))[0]
    if not (0 < count <= gen5ram.PARTY_CAP):
        return []
    blob = READ(gen5ram.PARTY_MONS, count * gen5ram.PK5_SIZE)
    out = []
    for i in range(count):
        mon = gen5ram.decode_mon(blob[i * gen5ram.PK5_SIZE:(i + 1) * gen5ram.PK5_SIZE], i + 1)
        if mon:
            out.append(mon)
    return out


def state():
    _legacy_disabled()
    z, x, y = pos()
    return {
        'zone': z, 'x': x, 'y': y,
        'money': struct.unpack('<I', READ(gen5ram.MONEY, 4))[0],
        'badges': READ(gen5ram.BADGES, 1)[0],
        'party': [(m['species'], m['level'], m['hp'], m['max_hp']) for m in party()],
        'msg': msg(),
    }


def press(button, hold=2, settle=8):
    _legacy_disabled()
    return white.act({'type': 'press', 'button': button, 'hold': hold, 'settle': settle})


def step(direction, settle=8):
    """Move 1 tile: (moved, (zone, x, y)). A blocked tile still turns us to face it."""
    _legacy_disabled()
    start = pos()
    for _ in range(3):
        press(direction, settle=settle)
        p = pos()
        if p != start:
            return True, p
    return False, start


def _load_blocks():
    try:
        with open(BLOCK_FILE) as f:
            for line in f:
                a, b, c = line.strip().split(',')
                _blocked.add((int(a), int(b), int(c)))
    except FileNotFoundError:
        pass


_blocked = set()
_load_blocks()


def _learn(zone, x, y):
    _legacy_disabled()
    if (zone, x, y) not in _blocked:
        _blocked.add((zone, x, y))
        with open(BLOCK_FILE, 'a') as f:
            f.write('%d,%d,%d\n' % (zone, x, y))


def _free(zone, x, y):
    return (zone, x, y) not in _blocked and not g5rom.blocked(zone, x, y)


def _bfs(zone, start, goal):
    if start == goal:
        return [start]
    prev = {start: None}
    q = deque([start])
    while q:
        cx, cy = q.popleft()
        for dx, dy in DIRS.values():
            nb = (cx + dx, cy + dy)
            if nb in prev or not _free(zone, *nb):
                continue
            prev[nb] = (cx, cy)
            if nb == goal:
                q.clear()
                break
            q.append(nb)
    if goal not in prev:
        return None
    path = []
    cur = goal
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    return path[::-1]


def goto(tx, ty, max_steps=150, budget=40.0, log=False):
    """Walk to (tx, ty) -> (reached, (zone, x, y)). Stops on zone change."""
    _legacy_disabled()
    deadline = time.time() + budget
    z, x, y = pos()
    for _ in range(max_steps):
        if (x, y) == (tx, ty):
            return True, (z, x, y)
        if time.time() > deadline:
            break
        path = _bfs(z, (x, y), (tx, ty))
        if not path or len(path) < 2:
            break
        nx, ny = path[1]
        moved, p = step(STEP_DIR[(nx - x, ny - y)])
        if p[0] != z:                      # door warp / zone change
            return (p[1] == tx and p[2] == ty), p
        if not moved:
            _learn(z, nx, ny)              # remember and re-plan, never retry blindly
            if log:
                print('  learned block (%d,%d) in zone %d' % (nx, ny, z), flush=True)
            continue
        z, x, y = p
    return (x == tx and y == ty), (z, x, y)


def main(argv=None):
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('pos')
    sub.add_parser('state')
    sub.add_parser('msg')
    g = sub.add_parser('goto')
    g.add_argument('x', type=int)
    g.add_argument('y', type=int)
    s = sub.add_parser('step')
    s.add_argument('dir', choices=list(DIRS))
    a = ap.parse_args(argv)
    if a.cmd == 'pos':
        print(pos())
    elif a.cmd == 'state':
        print(state())
    elif a.cmd == 'msg':
        print(msg())
    elif a.cmd == 'step':
        print(step(a.dir))
    elif a.cmd == 'goto':
        print(goto(a.x, a.y, log=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
