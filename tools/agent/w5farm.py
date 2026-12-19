#!/usr/bin/env python3
"""Route 2 farm loop + Accumula Pokémon Center heal trip (RAM only, no screenshots).

farm() : bounce back and forth on a grass line; a step that doesn't move = wild
         battle -> spam A (FIGHT -> last-used move = Ember) for a fixed count.
heal() : 319 Route 2 -> gate 320 -> 397 Accumula -> Center 398 -> nurse -> back.

CLI: w5farm.py heal | farm [seconds] | battle
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import g5rom  # noqa: E402
import w5fast as f  # noqa: E402

OPP = {'right': 'left', 'left': 'right', 'up': 'down', 'down': 'up'}
GRASS = (748, 642)          # a grass tile on Route 2


def step_tile(d):
    """Press a direction until the RAM position changes (3 tries)."""
    st = f.pos()
    for _ in range(3):
        f.white.act('press_' + d)
        p = f.pos()
        if p != st:
            return True, p
    return False, st


def battle(presses=44):
    """Spam A: FIGHT -> last-used move (Ember) -> advance battle text."""
    for _ in range(presses):
        f.press('a', settle=16)


def hp_full():
    return all(m['hp'] == m['max_hp'] for m in f.party())


def warps(zone):
    return g5rom.load().events(zone)['warps']


def wait_zone(want, timeout=4.0):
    """Poll the position until the zone is `want` (warp transitions are delayed)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        p = f.pos()
        if p[0] == want:
            return p
        time.sleep(0.12)
    return f.pos()


def hop(zone, want):
    """Walk onto the warp in `zone` that goes to `want`; returns pos after the warp.

    Warp tiles are marked blocked in the ROM collision grid, so BFS stops next to
    them: walk to a free neighbour and step into the warp tile.
    """
    for w in warps(zone):
        if w['target_zone'] != want:
            continue
        wx, wy = w['x'], w['y']
        for dx, dy, d in ((1, 0, 'right'), (-1, 0, 'left'), (0, 1, 'down'), (0, -1, 'up')):
            ax, ay = wx - dx, wy - dy
            if not f._free(zone, ax, ay):
                continue
            _, loc = f.goto(ax, ay)
            if loc[0] == zone and (loc[1], loc[2]) == (ax, ay):
                _, p = f.step(d)
                p = wait_zone(want)
                if p[0] == want:
                    return p
    return None


def heal():
    """Route 2 -> Accumula Center -> nurse heal -> back to Route 2."""
    z = f.pos()[0]
    if z == 319:
        hop(319, 320)
        z = f.pos()[0]
    if z == 320:
        hop(320, 397)
        z = f.pos()[0]
    if z == 397:
        f.goto(796, 658)
        if f.pos()[0] == 397:
            step_tile('up')            # door tile (796,657) -> warp to 398
            wait_zone(398)
        z = f.pos()[0]
    if z != 398:
        print('heal: could not enter the Center, at', f.pos(), flush=True)
        return False
    f.goto(7, 12)
    f.press('up', settle=14)           # face the counter
    f.press('a', settle=20)
    for _ in range(25):
        f.press('a', settle=16)
        if hp_full():
            break
    ok = hp_full()
    print('healed' if ok else 'heal failed', f.state(), flush=True)
    f.goto(7, 19)
    step_tile('down')                  # exit warp -> 397
    z = wait_zone(397)[0]
    if z == 397:
        hop(397, 320)
    if f.pos()[0] == 320:
        hop(320, 319)
    print('back at', f.pos(), flush=True)
    return ok


def farm(seconds=60, grass=GRASS):
    """Bounce on the grass line; battle every wild encounter."""
    f.goto(*grass)
    t0 = time.time()
    d = 'left'
    battles = 0
    while time.time() - t0 < seconds:
        ok, p = step_tile(d)
        if not ok:
            battles += 1
            print('battle', battles, f.pos(), flush=True)
            battle()
            continue
        d = OPP[d]
    print('farm done: %d battles' % battles, f.state(), flush=True)
    return battles


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'state'
    if cmd == 'heal':
        heal()
    elif cmd == 'farm':
        farm(int(sys.argv[2]) if len(sys.argv) > 2 else 60)
    elif cmd == 'battle':
        battle()
    else:
        print(f.state())
