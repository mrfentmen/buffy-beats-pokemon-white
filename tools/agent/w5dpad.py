#!/usr/bin/env python3
"""D-pad driver for the Pokémon White battle command menu (Gen 5).

Whoopsie fixed: the BW battle command menu remembers the last command used
(BAG after one stray down+A while the menu was still opening).  Quick taps
sent during the open animation get eaten, so the cursor never moved back to
FIGHT and A re-opened the BAG — where A on a Poké Ball would waste it.

Fix: wait for the menu, press up twice with a real settle (hold 4 / settle 24),
then A, and confirm by OCR that the move list appeared (bottom screen shows
"PP nn/nn").  Fallback: tap the FIGHT! banner on the touch screen.

Usage:
  python3 tools/agent/w5dpad.py fight   # command menu -> move list (prints OCR)
  python3 tools/agent/w5dpad.py turn    # one battle turn: FIGHT -> best move
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import w5bot  # noqa: E402
import w5game  # noqa: E402

FIGHT_TAP = (128, 78)  # bottom screen (256x192): the FIGHT! banner
LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def wait(frames):
    _legacy_disabled()
    return w5bot.act({'type': 'wait', 'frames': frames}, 'wait')


def is_move_list(s):
    b = (s['bottom'] or '').lower()
    return 'pp' in b and ('/' in b or any(k in b for k in ('tack', 'ember', 'tail', 'leer', 'odor', 'whip')))


def is_bag(s):
    b = (s['bottom'] or '').lower()
    return any(k in b for k in ('restore', 'balls', 'battle items'))


def open_fight(max_try=3):
    """From the battle command menu open the FIGHT move list; snapshot or None."""
    _legacy_disabled()
    for _ in range(max_try):
        s = w5bot.snapshot()
        if is_move_list(s):
            return s
        if is_bag(s):
            w5bot.press('b', 2, 20, 'back out of bag')
            time.sleep(0.25)
            continue
        if s['kind'] != 'battle_command':
            continue
        wait(45)
        w5bot.press('up', 4, 24, 'dpad to FIGHT')
        w5bot.press('up', 4, 24, 'dpad to FIGHT')
        w5bot.press('a', 2, 30, 'confirm FIGHT')
        time.sleep(0.25)
        s = w5bot.snapshot()
        if is_move_list(s):
            return s
        if is_bag(s):
            w5bot.press('b', 2, 20, 'back out of bag')
            time.sleep(0.25)
            # cursor still not on FIGHT: tap the FIGHT! banner instead
            w5bot.act({'type': 'touch', 'x': FIGHT_TAP[0], 'y': FIGHT_TAP[1], 'settle': 30}, 'tap FIGHT')
            time.sleep(0.25)
            s = w5bot.snapshot()
            if is_move_list(s):
                return s
    return None


def pick_move(idx, settle=30):
    """Move list is a 2x2 grid: 0=top-left, 1=top-right, 2=bottom-left, 3=bottom-right.

    Anchor on the top-left slot (left x2, up), then step to the wanted slot and
    confirm A.  Down from the bottom-left slot is the back arrow - never press it
    blind (that was the 'script just presses the back button' bug).
    """
    _legacy_disabled()
    w5bot.press('left', 2, 14, 'anchor left')
    w5bot.press('left', 2, 14, 'anchor left')
    w5bot.press('up', 2, 14, 'anchor top')
    if idx == 1:
        w5bot.press('right', 2, 14, 'to slot 1')
    elif idx == 2:
        w5bot.press('down', 2, 14, 'to slot 2')
    elif idx == 3:
        w5bot.press('down', 2, 14, 'to slot 3')
        w5bot.press('right', 2, 14, 'to slot 3')
    w5bot.press('a', 2, settle, 'use move')


def turn(log=True):
    """One battle turn from the command menu: FIGHT -> best move."""
    _legacy_disabled()
    s = w5bot.snapshot()
    if s['kind'] != 'battle_command':
        if log:
            print('turn: not at battle command menu (%s)' % s['kind'], flush=True)
        return s
    foe = w5game.find_species(s['top'] or '')
    idx, mv = w5game.choose_move(s['ram'], w5game.types_of(foe) if foe else [])
    lst = open_fight()
    if lst is None:
        if log:
            print('turn: could not open the FIGHT move list', flush=True)
        return w5bot.snapshot()
    pick_move(idx)
    time.sleep(0.4)
    out = w5bot.snapshot()
    if log:
        print('turn: FIGHT -> %s (slot %d) foe=%s => %s | %r' % (
            mv, idx, w5game.SPECIES.get(str(foe), '?'), out['kind'], (out['top'] or '')[:70]), flush=True)
    return out


if __name__ == '__main__':
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'turn'
    if cmd == 'fight':
        r = open_fight()
        print('move list:', r['bottom'][:200] if r else None)
    else:
        print(w5bot.summary(turn()))
