#!/usr/bin/env python3
"""White game loops — settle prompts, auto-battle (SoulSilver-agent style).

SoulSilver's tools/agent/game.py had typed battle state (moves with power/types, hp...).
Here the same jobs are done with gen5data.json (species types + move power/type), the
PK5 party RAM reader (gen5ram.py) and OCR screen classification (w5bot.py).

Usage:
  python3 tools/agent/w5game.py settle      # advance dialogue/prompts to overworld/battle
  python3 tools/agent/w5game.py battle      # auto-battle until overworld
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import w5bot  # noqa: E402

TOOLS = w5bot.TOOLS
import white  # noqa: E402,F401
import gen5ram  # noqa: E402,F401
import g5nav  # noqa: E402,F401
import g5rom  # noqa: E402,F401

LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


with open(os.path.join(TOOLS, 'gen5data.json'), encoding='utf-8') as _f:
    DATA = json.load(_f)
SPECIES = DATA['species']
MOVES = DATA['moves']
ITEMS = DATA.get('items', {})
SPECIES_TYPES = DATA.get('species_types', {})

NAME_TO_ID = {}
for _sid, _nm in SPECIES.items():
    if _nm and _nm != '---':
        NAME_TO_ID.setdefault(_nm.lower(), _sid)

# Gen 5 type chart: attacker -> {defender: multiplier}; unlisted = 1x (Fairy unused).
TYPE_CHART = {
    'Normal': {'Rock': .5, 'Steel': .5, 'Ghost': 0},
    'Fire': {'Fire': .5, 'Water': .5, 'Grass': 2, 'Ice': 2, 'Bug': 2, 'Rock': .5, 'Dragon': .5, 'Steel': 2},
    'Water': {'Fire': 2, 'Water': .5, 'Grass': .5, 'Ground': 2, 'Rock': 2, 'Dragon': .5},
    'Electric': {'Water': 2, 'Electric': .5, 'Grass': .5, 'Ground': 0, 'Flying': 2, 'Dragon': .5},
    'Grass': {'Fire': .5, 'Water': 2, 'Grass': .5, 'Poison': .5, 'Ground': 2, 'Flying': .5, 'Bug': .5,
              'Rock': 2, 'Dragon': .5, 'Steel': .5},
    'Ice': {'Fire': .5, 'Water': .5, 'Grass': 2, 'Ice': .5, 'Ground': 2, 'Flying': 2, 'Dragon': 2, 'Steel': .5},
    'Fighting': {'Normal': 2, 'Ice': 2, 'Poison': .5, 'Flying': .5, 'Psychic': .5, 'Bug': .5, 'Rock': 2,
                 'Ghost': 0, 'Dark': 2, 'Steel': 2},
    'Poison': {'Grass': 2, 'Poison': .5, 'Ground': .5, 'Rock': .5, 'Ghost': .5, 'Steel': 0},
    'Ground': {'Fire': 2, 'Electric': 2, 'Grass': .5, 'Poison': 2, 'Flying': 0, 'Bug': .5, 'Rock': 2, 'Steel': 2},
    'Flying': {'Electric': .5, 'Grass': 2, 'Fighting': 2, 'Bug': 2, 'Rock': .5, 'Steel': .5},
    'Psychic': {'Fighting': 2, 'Poison': 2, 'Psychic': .5, 'Dark': 0, 'Steel': .5},
    'Bug': {'Fire': .5, 'Grass': 2, 'Fighting': .5, 'Poison': .5, 'Flying': .5, 'Psychic': 2, 'Ghost': .5,
            'Dark': 2, 'Steel': .5},
    'Rock': {'Fire': 2, 'Ice': 2, 'Fighting': .5, 'Ground': .5, 'Flying': 2, 'Bug': 2, 'Steel': .5},
    'Ghost': {'Normal': 0, 'Psychic': 2, 'Ghost': 2, 'Dark': .5, 'Steel': .5},
    'Dragon': {'Dragon': 2, 'Steel': .5},
    'Dark': {'Fighting': .5, 'Psychic': 2, 'Ghost': 2, 'Dark': .5, 'Steel': .5},
    'Steel': {'Fire': .5, 'Water': .5, 'Electric': .5, 'Ice': 2, 'Rock': 2, 'Steel': .5},
}


def _cap(t):
    return (t or '').capitalize()


def types_of(species_id):
    return [_cap(t) for t in SPECIES_TYPES.get(str(species_id), []) if t]


def find_species(text):
    """Species id of the first species name found in OCR text (longest name wins; fuzzy fallback)."""
    t = (text or '').lower()
    best = None
    for nm, sid in NAME_TO_ID.items():
        if len(nm) >= 3 and nm in t and (best is None or len(nm) > len(best[0])):
            best = (nm, sid)
    if best:
        return best[1]
    import difflib
    names = list(NAME_TO_ID)
    for word in re.findall(r'[a-z]{4,}', t):
        hit = difflib.get_close_matches(word, names, n=1, cutoff=0.72)
        if hit:
            return NAME_TO_ID[hit[0]]
    return None


def active_mon(ram):
    for m in ram['party']:
        if m['hp'] > 0:
            return m
    return None


def score_move(mv, atypes, ftypes):
    info = MOVES.get(str(mv['id']), {})
    if info.get('category') == 'Status' or not info.get('power'):
        return 0
    eff = 1.0
    for ft in ftypes:
        eff *= TYPE_CHART.get(info.get('type'), {}).get(ft, 1.0)
    stab = 1.5 if info.get('type') in atypes else 1.0
    return info['power'] * stab * eff


def choose_move(ram, foe_types):
    """-> (slot index, move name) for the active party mon."""
    mon = active_mon(ram)
    if not mon:
        return 0, None
    atypes = types_of(mon['species_id'])
    best = None
    for i, mv in enumerate(mon['moves']):
        if (mv['pp'] or 0) <= 0:
            continue
        sc = score_move(mv, atypes, foe_types)
        if sc > 0 and (best is None or sc > best[0]):
            best = (sc, i, mv['name'])
    if best:
        return best[1], best[2]
    for i, mv in enumerate(mon['moves']):
        if (mv['pp'] or 0) > 0:
            return i, mv['name']
    return 0, None


def settle(max_steps=40, log=True):
    """Advance dialogue and yes/no prompts; stop at overworld or battle_command."""
    _legacy_disabled()
    for _ in range(max_steps):
        s = w5bot.snapshot()
        k = s['kind']
        if k in ('overworld', 'battle_command'):
            return s
        if k == 'yes_no':
            text = (s['top'] + ' ' + s['bottom']).lower()
            want = 'NO' if 'nickname' in text else 'YES'
            sel = s['selected']
            if sel and sel != want:
                btn = 'up' if (sel == 'NO' and want == 'YES') else 'down'
                w5bot.press(btn, 2, 8, 'choose ' + want)
                continue
            w5bot.press('a', 2, 16, 'confirm ' + want)
            continue
        w5bot.press('a', 2, 14, 'advance')
    return w5bot.snapshot()


def auto_battle(max_turns=60, deadline=None, log=True):
    """Fight until the overworld returns (or the turn cap / deadline hits)."""
    _legacy_disabled()
    deadline = deadline or (time.time() + 300)
    turns = 0
    while time.time() < deadline and turns < max_turns:
        s = w5bot.snapshot()
        k = s['kind']
        if k == 'overworld':
            return s
        if k == 'battle_command':
            import w5dpad  # battle-menu d-pad fix: wait, up x2, A, OCR check
            w5dpad.turn(log=log)
            turns += 1
            continue
        if k == 'yes_no':
            settle(1, log=log)
            continue
        w5bot.press('a', 2, 14, 'battle text')
    return w5bot.snapshot()


# --- SoulSilver-style loops: walk-retry, farm, heal, talk -------------------


def _walkable_to(tx, ty, max_retry=12, verbose=False):
    """g5nav.travel with retries until (tx, ty) is reached (NPCs sometimes block paths)."""
    _legacy_disabled()
    for _ in range(max_retry):
        r = g5nav.travel(tx, ty, max_steps=160, verbose=verbose)
        if (r['x'], r['y']) == (tx, ty):
            return r
        for d in ('up', 'down', 'left', 'right'):
            ok, _z, _x, _y = g5nav.step(d)
            if ok:
                break
    return g5nav.loc()


WILD_HINT = re.compile(r'a wild|wild [a-z]+ appeared|go!', re.I)


def _is_battle_text(st):
    """True when the screen is battle text (wild intro / 'Go! X!'), not a plain dialogue."""
    if st['kind'] == 'battle_command':
        return True
    if st['kind'] != 'dialogue':
        return False
    return bool(WILD_HINT.search(st['top'] or ''))


def farm(waypoints, battles_target=20, deadline_s=900, log=True):
    """Shake the grass: walk waypoints back and forth, auto-fight every wild battle.

    waypoints: [(x, y), ...] tiles inside the grass patch; returns the battle count.
    """
    _legacy_disabled()
    deadline = time.time() + deadline_s
    battles = 0
    while battles < battles_target and time.time() < deadline:
        for (wx, wy) in waypoints:
            if battles >= battles_target or time.time() > deadline:
                break
            _walkable_to(wx, wy)
            st = w5bot.snapshot()
            if _is_battle_text(st):
                out = auto_battle(deadline=min(deadline, time.time() + 240), log=log)
                battles += 1
                if log:
                    print('BATTLE %d done -> %s' % (battles, [(m['species'], m['level'], m['hp'], m['max_hp']) for m in out['ram']['party']]), flush=True)
            elif st['kind'] != 'overworld':
                settle(12, log=log)
    if log:
        print('farm loop end: %d battles' % battles, flush=True)
    return battles


def heal_accumula(log=True):
    """Accumula Pokémon Center full heal: door (796,657) -> nurse (7,12) -> back out.

    Call while in Accumula Town (zone 397). Returns True when the team reads full HP.
    """
    _legacy_disabled()
    if g5nav.loc()['zone'] != 397:
        return False
    _walkable_to(796, 658)
    g5nav.step('up')                       # door tile -> warp to zone 398
    time.sleep(0.5)
    if g5nav.loc()['zone'] != 398:
        _walkable_to(796, 658)
        g5nav.step('up')
        time.sleep(0.5)
    if g5nav.loc()['zone'] != 398:
        return False
    _walkable_to(7, 12)                    # straight in front of the nurse's counter
    g5nav.step('up')                       # turns to face the desk (the desk blocks the tile)
    w5bot.press('a', 2, 24, 'talk to nurse')
    time.sleep(0.3)
    for _ in range(30):
        st = w5bot.snapshot()
        k = st['kind']
        if k == 'yes_no':
            w5bot.press('a', 2, 16, 'yes heal')
            time.sleep(0.25)
            continue
        if k == 'dialogue':
            w5bot.press('a', 2, 16, 'advance')
            time.sleep(0.2)
            continue
        if all(m['hp'] == m['max_hp'] for m in st['ram']['party']):
            break
        time.sleep(0.4)
    healed = all(m['hp'] == m['max_hp'] for m in w5bot.snapshot()['ram']['party'])
    _walkable_to(7, 19)                    # exit mat
    g5nav.step('down')                     # warp back to town
    time.sleep(0.5)
    if log:
        print('heal_accumula ->', healed, 'team', [(m['species'], m['hp'], m['max_hp']) for m in w5bot.snapshot()['ram']['party']], flush=True)
    return healed


def talk_to(x, y, log=True):
    """Stand on a free neighbour tile of NPC (x, y), face it and press A; returns the snapshot."""
    _legacy_disabled()
    zone = g5nav.loc()['zone']
    for (ax, ay), face in (((x, y + 1), 'up'), ((x + 1, y), 'left'), ((x - 1, y), 'right'), ((x, y - 1), 'down')):
        if g5rom.blocked(zone, ax, ay):
            continue
        r = _walkable_to(ax, ay)
        if (r['x'], r['y']) != (ax, ay):
            continue
        g5nav.step(face)
        w5bot.press('a', 2, 20, 'talk')
        time.sleep(0.25)
        st = w5bot.snapshot()
        if log:
            print('talk_to', (x, y), 'from', (ax, ay), '->', st['kind'], repr(st['top'][:80]), flush=True)
        return st
    return None


if __name__ == '__main__':
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'state'
    if cmd == 'settle':
        print(w5bot.summary(settle()))
    elif cmd == 'battle':
        print(w5bot.summary(auto_battle()))
    elif cmd == 'heal':
        print('healed' if heal_accumula() else 'heal failed')
    elif cmd == 'farm':
        pts = [tuple(map(int, a.split(','))) for a in sys.argv[2:]]
        print(farm(pts) if pts else 'usage: farm x,y x,y ...')
    else:
        print(w5bot.summary())
