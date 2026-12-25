#!/usr/bin/env python3
"""White agent core — OCR screen classification + RAM state (SoulSilver-agent style).

The SoulSilver run had a typed MCP reader (screen.kind, actions, go_to, attack...).
For Pokémon White the harness exposes only screens + read_memory, so this module adds
the missing layer: RAM state (tools/gen5ram.py) + OCR screen kind (tools/ocr.py via
tools/white.py), plus act/advance helpers.

Usage:
  python3 tools/agent/w5bot.py state       # compact snapshot
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
import white  # noqa: E402
import gen5ram  # noqa: E402
import g5skip  # noqa: E402

LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


BATTLE_TOKEN = re.compile(r'^\s*(FIGHT|FICHT|F1GHT|BAG|POKéMON|POKEMON|POKÉMON|RUN)\s*!?\s*$')
YESNO_TOKEN = re.compile(r'^\s*(?:[•*►>-]\s*)?(YES|NO)\s*$')


def _lines(blob):
    return [l.strip() for l in blob.splitlines() if l.strip()]


def classify(top, bottom=""):
    """-> 'battle_command' | 'yes_no' | 'dialogue' | 'overworld'."""
    lines = _lines(top) + _lines(bottom)
    toks = set()
    for l in lines:
        t = re.sub(r'[^A-Z0-9]', '', l.upper())
        if not t:
            continue
        if t.startswith(('FIGHT', 'FICHT', 'F1GHT')):
            toks.add('FIGHT')
        elif t.startswith('BAG'):
            toks.add('BAG')
        elif t.startswith(('POKMON', 'POKEMON')):  # POKéMON upper -> POKÉMON, É stripped -> POKMON
            toks.add('POKEMON')
        elif t.startswith('RUN'):
            toks.add('RUN')
    if 'FIGHT' in toks and len(toks) >= 2:
        return 'battle_command'
    if sum(1 for l in lines if YESNO_TOKEN.match(l)) >= 2:
        return 'yes_no'
    for l in lines:
        if g5skip.CHROME.match(l):
            continue
        if len(l) >= 14 or len(l.split()) >= 3:
            return 'dialogue'
    return 'overworld'


def yesno_selected(top, bottom=""):
    for l in _lines(top) + _lines(bottom):
        m = re.match(r'^[•*►>-]\s*(YES|NO)\b', l, re.I)
        if m:
            return m.group(1).upper()
    return None


def snapshot(refresh=True):
    """Fresh screenshot OCR + RAM state -> dict(kind, selected, top, bottom, ram)."""
    _legacy_disabled()
    if refresh:
        white.state()
    top, bottom = white.screen_text()
    return {
        'kind': classify(top, bottom),
        'selected': yesno_selected(top, bottom),
        'top': top,
        'bottom': bottom,
        'ram': gen5ram.state(),
    }


def act(action, why='play', then=None):
    _legacy_disabled()
    try:
        return white.act(action, why=why, then=then)
    except Exception as e:  # noqa: BLE001
        return {'ok': False, 'error': str(e)}


def press(button, hold=2, settle=14, why='play', then=None):
    _legacy_disabled()
    return act({'type': 'press', 'button': button, 'hold': hold, 'settle': settle}, why, then)


def summary(s=None):
    if s is None:
        _legacy_disabled()
    s = s or snapshot()
    ram = s['ram']
    loc = ram['location']
    team = ['%s L%d %d/%d' % (m['species'], m['level'], m['hp'], m['max_hp']) for m in ram['party']]
    moves = ['%s %d/%d' % (m['name'], m['pp'], m['max_pp']) for m in (ram['party'][0]['moves'] if ram['party'] else [])]
    return json.dumps({
        'kind': s['kind'],
        'selected': s['selected'],
        'zone': loc['zone'],
        'x': loc['x'],
        'y': loc['y'],
        'money': ram['player']['money'],
        'badges': ram['player']['badges'],
        'team': team,
        'moves0': moves,
        'msg': ' / '.join(ram['message'])[:160],
        'top': s['top'][:120],
        'bottom': s['bottom'][:80],
    }, ensure_ascii=False)


if __name__ == '__main__':
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    print(summary())
