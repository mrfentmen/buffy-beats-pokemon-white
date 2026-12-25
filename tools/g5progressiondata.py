"""Fail-closed, offline progression metadata catalog for Pokémon White (IRAO).

This module only reads local evidence. It never opens an emulator, controller,
save, MCP session, network socket, or live RAM. Every returned field is either a
value traced to a local source or the explicit ``UNKNOWN`` sentinel; an item
whose sources disagree is ``BLOCKED`` rather than silently resolved.

Evidence sources (each observation carries its source id and locator):

* ``gen5data.json`` -> ``items``: id -> name map from the NDS-Ironmon-Tracker
  Black/White table (``source`` field inside the JSON). Placeholder names are
  absent from that table; their absence is not treated as a name claim.
* ``g5items`` -> ROM ``a/0/2/4`` record N (u16 price @+0x00, pocket/battle bits
  @+0x08, item type @+0x0D), ``a/0/0/2`` member 0x36 name N, and ``a/2/3/2``
  battle-pocket byte N. ``g5items.decode_record`` is the authority; a blocked
  or mismatched ROM row stays blocked here.
* ``g5capture.py`` -> ``BALL_IDS``: the 26 capture ball ids used by capture.
* ``g5shop.py`` -> ``POCKET_LAYOUT``/``decode_shop_task``: live ShopTask and
  MyItem decoders. No static shop-inventory table exists locally, so every
  ``inventory`` field stays ``UNKNOWN``.
* ``docs/GAME_INFO.md`` and ``docs/BEAT_PLAN.md`` -> HM names, the one required
  HM, badge order/leader/city, shop unlock badge thresholds, and documented
  TM prices. Only claims written in those files are used.

Unknown keys, malformed observations, and conflicting duplicates fail closed:
``lookup`` returns a blocked ``Entry`` with explicit blockers, never a guess.
"""
import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import g5capture  # noqa: E402
import g5items  # noqa: E402
import g5rom  # noqa: E402

DATA_PATH = os.path.join(HERE, "gen5data.json")
ROM_PATH = g5rom.ROM_PATH

KINDS = ("item", "ball", "hm", "badge", "shop")
SUPPORTED = "SUPPORTED"
BLOCKED = "BLOCKED"
SOURCE_IDS = {
    "gen5data.json": "tools/gen5data.json items map (NDS-Ironmon-Tracker)",
    "g5items": "ROM a/0/2/4, a/0/0/2:0x36, a/2/3/2",
    "g5capture.py": "tools/g5capture.py BALL_IDS",
    "GAME_INFO.md": "docs/GAME_INFO.md",
    "BEAT_PLAN.md": "docs/BEAT_PLAN.md",
    "g5shop.py": "tools/g5shop.py (live ShopTask only, no static inventory)",
}


class _Unknown:
    __slots__ = ()

    def __repr__(self):
        return "UNKNOWN"


UNKNOWN = _Unknown()


@dataclass(frozen=True)
class Source:
    id: str
    locator: str


@dataclass(frozen=True)
class Observation:
    source: Source
    fields: Mapping

    def __post_init__(self):
        object.__setattr__(self, "fields", MappingProxyType(dict(self.fields)))


@dataclass(frozen=True)
class Block:
    source: Source
    reason: str


@dataclass(frozen=True)
class Entry:
    kind: str
    key: object
    fields: Mapping
    sources: tuple
    status: str
    blockers: tuple

    def __post_init__(self):
        object.__setattr__(self, "fields", MappingProxyType(dict(self.fields)))
        object.__setattr__(self, "sources", tuple(self.sources))
        object.__setattr__(self, "blockers", tuple(self.blockers))

    def get(self, name, default=UNKNOWN):
        return self.fields.get(name, default)

    @property
    def supported(self):
        return self.status == SUPPORTED


SCHEMAS = {
    "item": ("key", "name", "price", "pocket", "max_stack", "machine",
             "item_type", "is_ball", "story_required"),
    "ball": ("key", "name", "price", "is_ball", "battle_ball", "item_type"),
    "hm": ("key", "name", "move", "item_id", "field_move", "story_required"),
    "badge": ("key", "order", "name", "leader", "city"),
    "shop": ("key", "name", "unlock_badges", "items", "inventory"),
}
STR_FIELDS = frozenset(("name", "pocket", "move", "leader", "city"))
INT_FIELDS = frozenset(("price", "max_stack", "item_type", "item_id",
                        "unlock_badges", "order"))
BOOL_FIELDS = frozenset(("machine", "is_ball", "battle_ball", "field_move",
                         "story_required"))
SEQ_FIELDS = frozenset(("items", "inventory"))
INT_BOUNDS = {
    "price": (0, None), "max_stack": (1, None), "item_type": (0, 0xFF),
    "item_id": (0, g5items.ITEM_LAST), "unlock_badges": (0, 8), "order": (1, 8),
}


def _validate_key(kind, key):
    if kind in ("item", "ball"):
        if type(key) is not int or not 0 <= key <= g5items.ITEM_LAST:
            raise ValueError("invalid %s key %r (expected int 0..%d)" %
                             (kind, key, g5items.ITEM_LAST))
    elif kind == "hm":
        if type(key) is not int or not 1 <= key <= 6:
            raise ValueError("invalid hm key %r (expected int 1..6)" % (key,))
    elif kind in ("badge", "shop"):
        if type(key) is not str or not key:
            raise ValueError("invalid %s key %r (expected non-empty str)" % (kind, key))
    else:
        raise ValueError("unknown catalog kind %r" % (kind,))
    return key


def decode_observation(kind, raw, source_id, locator):
    """Validate one raw observation; malformed or truncated input raises ValueError."""
    if kind not in SCHEMAS:
        raise ValueError("unknown catalog kind %r" % (kind,))
    if not isinstance(raw, Mapping):
        raise ValueError("%s observation is not a mapping" % kind)
    schema = set(SCHEMAS[kind])
    extra = set(raw) - schema
    if extra:
        raise ValueError("unexpected %s fields %s" % (kind, sorted(extra)))
    if "key" not in raw:
        raise ValueError("%s observation is missing key" % kind)
    fields = {"key": _validate_key(kind, raw["key"])}
    for name, value in raw.items():
        if name == "key" or value is UNKNOWN:
            if name != "key":
                fields[name] = UNKNOWN
            continue
        if name in STR_FIELDS:
            if type(value) is not str or not value:
                raise ValueError("%s field %s is not a non-empty str" % (kind, name))
        elif name in INT_FIELDS:
            if type(value) is not int:
                raise ValueError("%s field %s is not an int" % (kind, name))
            low, high = INT_BOUNDS[name]
            if value < low or (high is not None and value > high):
                raise ValueError("%s field %s is out of range" % (kind, name))
        elif name in BOOL_FIELDS:
            if type(value) is not bool:
                raise ValueError("%s field %s is not a bool" % (kind, name))
        elif name in SEQ_FIELDS:
            if not isinstance(value, tuple):
                raise ValueError("%s field %s is not a tuple" % (kind, name))
        else:  # pragma: no cover - schema and field sets are static
            raise ValueError("unsupported field %r" % name)
        fields[name] = value
    return Observation(Source(source_id, locator), fields)


def resolve(kind, key, observations):
    """Merge observations; any disagreement or block makes the entry BLOCKED."""
    if kind not in SCHEMAS:
        raise ValueError("unknown catalog kind %r" % (kind,))
    key = _validate_key(kind, key)
    sources, blockers, merged = [], [], {}
    seen = {}
    has_evidence = False
    for item in observations:
        if isinstance(item, Block):
            sources.append(item.source)
            blockers.append("%s: %s" % (item.source.id, item.reason))
            continue
        if not isinstance(item, Observation):
            raise ValueError("observation must be Observation or Block")
        if item.fields["key"] != key:
            blockers.append("key mismatch from %s" % item.source.id)
            continue
        has_evidence = True
        sources.append(item.source)
        for name, value in item.fields.items():
            if name == "key" or value is UNKNOWN:
                continue
            seen.setdefault(name, []).append((item.source.id, value))
    for name, claims in seen.items():
        distinct = {repr(value) for _sid, value in claims}
        if len(distinct) > 1:
            blockers.append("conflicting %s: %s" % (
                name, ", ".join("%s=%r" % claim for claim in claims)))
            merged[name] = UNKNOWN
        else:
            merged[name] = claims[0][1]
    if not has_evidence and not blockers:
        blockers.append("no evidence for %s %r" % (kind, key))
    if not sources:
        sources.append(Source("catalog", "no evidence"))
    status = BLOCKED if blockers else SUPPORTED
    if blockers:
        # Fail closed: a blocked entry must not supply any usable metadata.
        merged = {name: UNKNOWN for name in SCHEMAS[kind] if name != "key"}
    else:
        for name in SCHEMAS[kind]:
            if name != "key" and name not in merged:
                merged[name] = UNKNOWN
    return Entry(kind, key, merged, tuple(sources), status, tuple(blockers))


def _blocked(kind, key, reason):
    return Entry(kind, key, {}, (Source("catalog", "lookup"),), BLOCKED, (reason,))


def _read_json_items(path):
    """Return {id: name}; placeholders and malformed/truncated files are rejected."""
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("items"), dict):
        raise ValueError("gen5data.json lacks an items object")
    out = {}
    for key, name in data["items"].items():
        if type(key) is not str or not key.isdigit():
            raise ValueError("non-numeric item key %r" % (key,))
        item_id = int(key)
        if not 0 <= item_id <= g5items.ITEM_LAST:
            raise ValueError("item key %d is outside 0..%d" % (item_id, g5items.ITEM_LAST))
        if type(name) is not str or not name:
            raise ValueError("item %d has a non-string name" % item_id)
        if name in ("", "???", "None", "---"):
            continue
        if item_id in out:
            raise ValueError("duplicate item id %d" % item_id)
        out[item_id] = name
    return out


def _rom_locator(item_id):
    return ("a/0/2/4:record %d(+0x00 u16 price,+0x08 flags,+0x0D type); "
            "a/2/3/2:byte %d; a/0/0/2:0x36[%d]" % (item_id, item_id, item_id))


def _rom_item_observation(row, item_id):
    source = "g5items"
    if not row["supported"]:
        return Block(Source(source, _rom_locator(item_id)),
                     row["blocker"] or "unsupported item record")
    fields = {"key": item_id}
    if row["name"] is not None:
        fields["name"] = row["name"]
    fields.update(price=row["price"], pocket=row["pocket"],
                  max_stack=row["max_stack"], machine=row["machine"],
                  item_type=row["item_type"], is_ball=row["is_ball"])
    return decode_observation("item", fields, source, _rom_locator(item_id))


def _rom_ball_observation(row, item_id):
    source = "g5items"
    if not row["supported"]:
        return Block(Source(source, _rom_locator(item_id)),
                     row["blocker"] or "unsupported ball record")
    fields = {"key": item_id, "is_ball": row["is_ball"],
              "battle_ball": row["is_battle_ball"], "item_type": row["item_type"]}
    if row["name"] is not None:
        fields["name"] = row["name"]
    if row["price"] is not None:
        fields["price"] = row["price"]
    return decode_observation("ball", fields, source, _rom_locator(item_id))


# HM number -> (item id, move, locator). Only HM01-04 have a locally documented
# number-to-move mapping; HM05/HM06 move names stay explicitly unproven.
HM_EVIDENCE = {
    1: (420, "Cut", "BEAT_PLAN.md:86-88; GAME_INFO.md:54,57-58"),
    2: (421, "Fly", "BEAT_PLAN.md:146; GAME_INFO.md:54,57,59"),
    3: (422, "Surf", "BEAT_PLAN.md:163; GAME_INFO.md:54,57,59"),
    4: (423, "Strength", "BEAT_PLAN.md:128; GAME_INFO.md:54,57,59"),
    5: (424, UNKNOWN, "GAME_INFO.md:57 (HM name only; number mapping unproven)"),
    6: (425, UNKNOWN, "GAME_INFO.md:57 (HM name only; number mapping unproven)"),
}

# slug -> (order, badge name, leader, city, locator)
BADGE_EVIDENCE = {
    "trio": (1, "Trio Badge", "Cress", "Striaton City", "BEAT_PLAN.md:84-85; GAME_INFO.md:148"),
    "basic": (2, "Basic Badge", "Lenora", "Nacrene City", "BEAT_PLAN.md:97-99; GAME_INFO.md:149"),
    "insect": (3, "Insect Badge", "Burgh", "Castelia City", "BEAT_PLAN.md:113-115; GAME_INFO.md:150"),
    "bolt": (4, "Bolt Badge", "Elesa", "Nimbasa City", "BEAT_PLAN.md:131-134; GAME_INFO.md:151"),
    "quake": (5, "Quake Badge", "Clay", "Driftveil City", "BEAT_PLAN.md:143-145; GAME_INFO.md:152"),
    "jet": (6, "Jet Badge", "Skyla", "Mistralton City", "BEAT_PLAN.md:155-158; GAME_INFO.md:153"),
    "freeze": (7, "Freeze Badge", "Brycen", "Icirrus City", "BEAT_PLAN.md:166-168; GAME_INFO.md:154"),
    "legend": (8, "Legend Badge", "Iris", "Opelucid City", "BEAT_PLAN.md:179-182; GAME_INFO.md:155"),
}

# slug -> (name, unlock badges, documented items, locator)
SHOP_EVIDENCE = {
    "potion": ("Potion", 0, (), "GAME_INFO.md:76"),
    "super_potion": ("Super Potion", 1, (), "GAME_INFO.md:76"),
    "hyper_potion": ("Hyper Potion", 3, (), "GAME_INFO.md:76-77"),
    "revive": ("Revive", 3, (), "GAME_INFO.md:76-77"),
    "max_potion": ("Max Potion", 7, (), "GAME_INFO.md:77"),
    "full_restore": ("Full Restore", 8, (), "GAME_INFO.md:77"),
    "pokemart_nimbasa": ("Nimbasa City PokéMart", UNKNOWN,
                         (("TM27 Return", 10000),), "GAME_INFO.md:112"),
    "pokemart_icirrus": ("Icirrus City PokéMart", UNKNOWN,
                         (("TM14 Blizzard", 70000), ("TM25 Thunder", 70000),
                          ("TM38 Fire Blast", 70000)), "GAME_INFO.md:121"),
}


def build_catalog(data_path=DATA_PATH, rom_path=ROM_PATH):
    """Build the catalog from local evidence; failures become explicit blocks."""
    name_source = Source("gen5data.json", "items")
    try:
        names = _read_json_items(data_path)
        name_block = None
    except (OSError, ValueError) as exc:
        names = {}
        name_block = Block(name_source, "item name table unavailable: %s" % exc)

    rows, rom_block = {}, None
    if rom_path is None:
        rom_block = Block(Source("g5items", "not loaded"), "no ROM evidence loaded")
    else:
        try:
            table = g5items.load(rom_path)
            rows = {item_id: table.lookup(item_id) for item_id in range(g5items.ITEM_COUNT)}
        except Exception as exc:
            rom_block = Block(Source("g5items", g5items.ITEM_ARCHIVE),
                              "ROM item table unavailable: %s" % exc)

    entries = []
    for item_id in range(g5items.ITEM_COUNT):
        observations = []
        if name_block is not None:
            observations.append(name_block)
        elif item_id in names:
            observations.append(decode_observation(
                "item", {"key": item_id, "name": names[item_id]},
                "gen5data.json", "items[%d]" % item_id))
        if rom_block is not None:
            observations.append(rom_block)
        else:
            observations.append(_rom_item_observation(rows[item_id], item_id))
        if item_id - 419 in HM_EVIDENCE:
            item_id_evidence, _move, locator = HM_EVIDENCE[item_id - 419]
            required = item_id == HM_EVIDENCE[1][0]
            observations.append(decode_observation(
                "item", {"key": item_id, "story_required": required},
                "GAME_INFO.md", locator + "; item id %d" % item_id_evidence))
        entries.append(resolve("item", item_id, observations))

    for ball_id in g5capture.BALL_IDS:
        observations = []
        if name_block is not None:
            observations.append(name_block)
        elif ball_id in names:
            observations.append(decode_observation(
                "ball", {"key": ball_id, "name": names[ball_id]},
                "gen5data.json", "items[%d]" % ball_id))
        observations.append(decode_observation(
            "ball", {"key": ball_id, "is_ball": True},
            "g5capture.py", "tools/g5capture.py:BALL_IDS[%d]" % ball_id))
        if rom_block is not None:
            observations.append(rom_block)
        else:
            observations.append(_rom_ball_observation(rows[ball_id], ball_id))
        entries.append(resolve("ball", ball_id, observations))

    for number, (item_id, move, locator) in HM_EVIDENCE.items():
        observations = []
        if name_block is not None:
            observations.append(name_block)
        if rom_block is not None:
            observations.append(rom_block)
        else:
            row = rows[item_id]
            if not row["supported"] or row["name"] != "HM%02d" % number:
                observations.append(Block(
                    Source("g5items", _rom_locator(item_id)),
                    "item %d is not the documented HM%02d record" % (item_id, number)))
            else:
                observations.append(decode_observation(
                    "hm", {"key": number, "item_id": item_id},
                    "g5items", _rom_locator(item_id)))
        if move is UNKNOWN:
            observations.append(Block(Source("GAME_INFO.md", "57"),
                                      "HM%02d number-to-move mapping is not proven locally" % number))
        else:
            observations.append(decode_observation(
                "hm", {"key": number, "move": move, "name": move,
                       "field_move": True, "story_required": number == 1},
                "BEAT_PLAN.md", locator))
        entries.append(resolve("hm", number, observations))

    for slug, (order, name, leader, city, locator) in BADGE_EVIDENCE.items():
        entries.append(resolve("badge", slug, (
            decode_observation("badge", {"key": slug, "order": order, "name": name,
                                         "leader": leader, "city": city},
                               "BEAT_PLAN.md", locator),
            decode_observation("badge", {"key": slug, "order": order, "leader": leader},
                               "GAME_INFO.md", "GAME_INFO.md:148-155"),
        )))

    for slug, (name, unlock, documented, locator) in SHOP_EVIDENCE.items():
        observations = [decode_observation(
            "shop", {"key": slug, "name": name, "unlock_badges": unlock,
                     "items": documented, "inventory": UNKNOWN},
            "GAME_INFO.md", locator)]
        if slug in ("hyper_potion", "revive"):
            observations.append(decode_observation(
                "shop", {"key": slug, "unlock_badges": 3},
                "BEAT_PLAN.md", "BEAT_PLAN.md:122"))
        entries.append(resolve("shop", slug, observations))

    return Catalog(entries)


class Catalog:
    """Read-only collection of typed entries; lookups never raise for bad input."""

    def __init__(self, entries):
        self._entries = tuple(entries)
        self._by_key = {(entry.kind, entry.key): entry for entry in self._entries}
        if len(self._by_key) != len(self._entries):
            raise ValueError("duplicate catalog entries")

    def __len__(self):
        return len(self._entries)

    def all(self):
        return self._entries

    def by_kind(self, kind):
        if kind not in KINDS:
            raise ValueError("unknown catalog kind %r" % (kind,))
        return tuple(entry for entry in self._entries if entry.kind == kind)

    def lookup(self, kind, key):
        if kind not in KINDS:
            return _blocked(kind, key, "unknown catalog kind %r" % (kind,))
        try:
            key = _validate_key(kind, key)
        except ValueError as exc:
            return _blocked(kind, key, str(exc))
        entry = self._by_key.get((kind, key))
        if entry is None:
            return _blocked(kind, key, "no local evidence for %s %r" % (kind, key))
        return entry


_CATALOGS = {}


def load(data_path=DATA_PATH, rom_path=ROM_PATH):
    """Load and cache one catalog built only from local files."""
    key = (os.path.abspath(os.fspath(data_path)),
           None if rom_path is None else os.path.abspath(os.fspath(rom_path)))
    if key not in _CATALOGS:
        _CATALOGS[key] = build_catalog(data_path, rom_path)
    return _CATALOGS[key]


def lookup(kind, key):
    """Small read-only API: typed entry or explicit blocker, never a guess."""
    return load().lookup(kind, key)
