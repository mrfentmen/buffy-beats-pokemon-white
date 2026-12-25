"""Fail-closed, read-only menu-state descriptions for Pokémon White.

Scope: the bottom-screen X menu (field_menu), Bag, party, and shop navigation.
Evidence is local repo code/docs only: gen5ram.py, g5capture.py, g5shop.py,
g5items.py, w5menu.py, test_w5menu.py, test_touch_coordinates.py,
w5shopinput.py and docs/GAME_INFO.md.  No emulator, controller, live RAM, OCR, vision, network,
ROM writes, save edits, or input output.  Nothing here presses a button or
produces a touch coordinate for the four in-scope screens.

No in-scope screen has proven touch regions in local evidence.  Every layout
therefore reports ``regions=UNKNOWN`` and ``centers=UNKNOWN`` unless a caller
supplies its own regions to ``resolve_region``.  Unknown layout IDs and
unsupported screens are explicit UNKNOWN/BLOCKED, never guessed.
"""
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

AGENT = os.path.join(HERE, "agent")
if AGENT not in sys.path:
    sys.path.insert(0, AGENT)

import gen5ram  # noqa: E402  (typed field-menu/party constants)
import g5shop  # noqa: E402  (typed shop/bag constants)
import w5shopinput as _w5shopinput  # noqa: E402  (shared state constants only)

UNKNOWN = "UNKNOWN"
BLOCKED = "BLOCKED"
SUPPORTED = "SUPPORTED"

NATIVE_WIDTH = 256
NATIVE_HEIGHT = 192

FIELD_BUTTONS = dict(gen5ram.FIELD_MENU_BUTTONS)
PARTY_CAP = gen5ram.PARTY_CAP
SHOP_STATES = tuple(g5shop.SHOP_STATES)
POCKETS = tuple(g5shop.POCKET_LAYOUT)
# Documented on-screen case order. gen5ram.bag()/g5shop.POCKET_LAYOUT use a
# different save-block order; never infer the visible order from dict order.
BAG_CASE_ORDER = ("items", "medicine", "tmhm", "berries", "key_items")

# Offline-safe shared constant: w5shopinput imports only local decoder modules
# and defines no input, RAM, MCP, or network action at import time.
AUTOMATIC_SHOP_STATES = _w5shopinput.AUTOMATIC_STATES

SOURCE = {
    "field_menu": "gen5ram.field_menu / FIELD_MENU_BUTTONS",
    "bag": ("GAME_INFO.md §4; gen5ram.bag (occupied id/name/count rows); "
            "g5capture.read_bag (full physical id/qty slots); "
            "g5shop.decode_bag (occupied slot/id/qty rows); "
            "g5shop.POCKET_LAYOUT; g5items.POCKET_NAMES"),
    "party": "gen5ram.decode_mon / state['party']; GAME_INFO.md §4",
    "shop": "g5shop.read_shop / decode_list_menu; w5shopinput._state/_cursor/_busy",
}

BLOCKED_SCREENS = {
    "cggear": "GAME_INFO.md §4 puts C-Gear on the bottom screen, but no typed decoder or touch layout is local evidence",
    "battle": "battle menus belong to w5menu; outside this decoder",
    "save": "save/report screens belong to gen5ram.report_from_event; outside this decoder",
    "report": "save/report screens belong to gen5ram.report_from_event; outside this decoder",
    "yes_no": "script YES/NO screens belong to gen5ram/w5shopinput; outside this decoder",
    "options": "ov068 options belong to gen5ram.options; outside this decoder",
}

NO_REGIONS = "no in-scope bottom-screen touch region is proven in local evidence"


class DecodeError(ValueError):
    """Malformed or ambiguous typed input; never treated as a valid state."""


@dataclass(frozen=True)
class Region:
    top: int
    bottom: int
    left: int
    right: int

    def center(self):
        return ((self.left + self.right) // 2, (self.top + self.bottom) // 2)


@dataclass(frozen=True)
class LayoutDescription:
    screen: str
    status: str
    source: str
    regions: Any = UNKNOWN
    centers: Any = UNKNOWN
    reason: str = ""


@dataclass(frozen=True)
class DecodedState:
    screen: str
    status: str
    summary: Mapping
    region: Any = UNKNOWN
    reason: str = ""
    source: str = ""


@dataclass(frozen=True)
class Navigation:
    screen: str
    action: str
    status: str
    description: Any = UNKNOWN
    source: str = ""
    reason: str = ""


def _supported(screen):
    return LayoutDescription(screen, SUPPORTED, SOURCE[screen], UNKNOWN,
                             UNKNOWN, NO_REGIONS)


LAYOUTS = {name: _supported(name)
           for name in ("field_menu", "bag", "party", "shop")}


def layout(screen):
    """Fail-closed layout lookup. Never raises; always returns explicit status."""
    if not isinstance(screen, str):
        return LayoutDescription(repr(screen), UNKNOWN, "", UNKNOWN, UNKNOWN,
                                 "screen is not a string")
    if screen in LAYOUTS:
        return LAYOUTS[screen]
    if screen in BLOCKED_SCREENS:
        return LayoutDescription(screen, BLOCKED, "", BLOCKED, BLOCKED,
                                 BLOCKED_SCREENS[screen])
    return LayoutDescription(screen, UNKNOWN, "", UNKNOWN, UNKNOWN,
                             "no local evidence for screen")


def _mapping(value, label):
    if not isinstance(value, Mapping):
        raise DecodeError("malformed %s" % label)
    return value


def _integer(value, label, minimum=None, maximum=None):
    if type(value) is not int:
        raise DecodeError("malformed %s" % label)
    if minimum is not None and value < minimum:
        raise DecodeError("%s is too small" % label)
    if maximum is not None and value > maximum:
        raise DecodeError("%s is too large" % label)
    return value


def decode_field_menu(snapshot):
    s = _mapping(snapshot, "field menu snapshot")
    if s.get("kind") != "field_menu":
        raise DecodeError("snapshot is not a field_menu")
    state = _integer(s.get("state"), "field menu state", 0, 10)
    awaiting = s.get("awaiting")
    if awaiting not in ("choice", "animation"):
        raise DecodeError("invalid field menu awaiting")
    layout_raw = _integer(s.get("layout"), "field menu layout byte", 0, 255)
    cursor = s.get("cursor")
    if cursor is not None:
        _integer(cursor, "field menu cursor", 0, 6)
    chosen = s.get("chosen_button")
    if chosen is not None:
        _integer(chosen, "chosen button", 0, 6)
        if state not in (5, 6, 8):
            raise DecodeError("chosen button outside a selection state")
    entries = s.get("entries")
    if not isinstance(entries, (list, tuple)) or not entries:
        raise DecodeError("field menu has no entries")
    rows = []
    seen = set()
    for entry in entries:
        entry = _mapping(entry, "field menu entry")
        button = _integer(entry.get("button_id"), "button id", 0, 6)
        label = FIELD_BUTTONS[button]
        if entry.get("label") != label:
            raise DecodeError("field menu label mismatch")
        expected_id = "back" if button == 0 else "button:%d" % button
        if entry.get("id") != expected_id:
            raise DecodeError("field menu entry id mismatch")
        slot = _integer(entry.get("slot"), "entry slot", 0, 6)
        if slot in seen:
            raise DecodeError("duplicate field menu slot")
        seen.add(slot)
        col = _integer(entry.get("col"), "entry col", 0, 1)
        row = _integer(entry.get("row"), "entry row", 0, 3)
        if (col, row) != (slot % 2, slot // 2):
            raise DecodeError("field menu entry grid mismatch")
        rows.append((button, label, slot))
    summary = {
        "state": state, "awaiting": awaiting,
        "layout_id": UNKNOWN, "layout_raw": layout_raw,
        "cursor": cursor, "chosen_button": chosen, "entries": tuple(rows),
    }
    return DecodedState("field_menu", SUPPORTED, summary, UNKNOWN, "",
                        SOURCE["field_menu"])


def _bag_row(row, pocket, capacity, physical):
    """Return (shape, item_id, quantity, slot) for one proven row schema."""
    keys = set(row)
    if keys == {"slot", "id", "qty"}:
        slot = _integer(row["slot"], "bag slot", 0, capacity - 1)
        item_id = _integer(row["id"], "bag item id", 1, g5shop.ITEM_LAST)
        quantity = _integer(row["qty"], "bag quantity", 1, g5shop.BAG_STACK_MAX)
        if pocket == "tmhm" and quantity != 1:
            raise DecodeError("TM/HM stack exceeds one")
        return "shop", item_id, quantity, slot
    if keys == {"id", "qty"}:
        if not physical:
            raise DecodeError("ambiguous bag row: physical pockets must be full")
        item_id = _integer(row["id"], "bag item id", 0, g5shop.ITEM_LAST)
        quantity = _integer(row["qty"], "bag quantity", 0, g5shop.BAG_STACK_MAX)
        if (item_id == 0) != (quantity == 0):
            raise DecodeError("contradictory empty physical bag slot")
        if item_id and pocket == "tmhm" and quantity != 1:
            raise DecodeError("TM/HM stack exceeds one")
        return "physical", item_id, quantity, None
    if keys in ({"id", "count"}, {"id", "name", "count"}):
        if "name" in row and not isinstance(row["name"], str):
            raise DecodeError("malformed bag item name")
        item_id = _integer(row["id"], "bag item id", 1, g5shop.ITEM_LAST)
        quantity = _integer(row["count"], "bag count", 1, g5shop.BAG_STACK_MAX)
        if pocket == "tmhm" and quantity != 1:
            raise DecodeError("TM/HM stack exceeds one")
        return "driver", item_id, quantity, None
    raise DecodeError("ambiguous or mixed bag row schema")


def decode_bag(snapshot):
    """Decode only unmixed gen5ram, g5capture, or g5shop bag shapes.

    ``gen5ram.bag`` supplies occupied ``id/name/count`` rows.  ``g5shop``
    supplies occupied ``slot/id/qty`` rows.  ``g5capture.read_bag`` supplies a
    full physical ``id/qty`` slot list, including ``0/0`` empties.  Empty
    occupied-row pockets are compatible with either occupied-row source, but
    an entirely empty untyped bag and partial no-slot ``qty`` rows are
    ambiguous and rejected rather than guessed.
    """
    s = _mapping(snapshot, "bag snapshot")
    has_wrapper = "bag" in s
    has_pockets = any(pocket in s for pocket in POCKETS)
    if has_wrapper and has_pockets:
        raise DecodeError("ambiguous bag snapshot: wrapper and pockets both present")
    if has_wrapper:
        bag = _mapping(s["bag"], "bag pockets")
    elif has_pockets:
        bag = s
    else:
        raise DecodeError("bag snapshot has no recognized pocket mapping")
    if set(bag) != set(POCKETS):
        raise DecodeError("bag pocket set mismatch")

    counts = {}
    pocket_shapes = {}
    observed_shapes = set()
    owners = set()
    for pocket in POCKETS:
        rows = bag[pocket]
        if not isinstance(rows, (list, tuple)):
            raise DecodeError("malformed %s pocket" % pocket)
        capacity = g5shop.POCKET_LAYOUT[pocket][1]
        if len(rows) > capacity:
            raise DecodeError("%s pocket exceeds capacity" % pocket)
        if not rows:
            pocket_shapes[pocket] = None
            counts[pocket] = 0
            continue
        physical = len(rows) == capacity
        shape = None
        previous_slot = -1
        occupied = 0
        for row in rows:
            row = _mapping(row, "bag row")
            row_shape, item_id, quantity, slot = _bag_row(
                row, pocket, capacity, physical)
            if shape is None:
                shape = row_shape
            elif shape != row_shape:
                raise DecodeError("mixed bag row shapes in %s" % pocket)
            if row_shape == "shop":
                if slot <= previous_slot:
                    raise DecodeError("unsorted or duplicate bag slot")
                previous_slot = slot
            if item_id:
                occupied += 1
                if item_id in owners:
                    raise DecodeError("duplicate item id across pockets")
                owners.add(item_id)
        pocket_shapes[pocket] = shape
        observed_shapes.add(shape)
        counts[pocket] = occupied

    if len(observed_shapes) > 1:
        raise DecodeError("mixed bag pocket shapes")
    if not observed_shapes:
        raise DecodeError("ambiguous empty bag shape")
    shape = next(iter(observed_shapes))
    if shape == "physical" and any(
            pocket_shapes[pocket] != "physical" for pocket in POCKETS):
        raise DecodeError("physical bag requires every pocket to be full")
    summary = {
        "case_order": BAG_CASE_ORDER, "counts": counts, "layout_id": UNKNOWN,
    }
    return DecodedState("bag", SUPPORTED, summary, UNKNOWN, "", SOURCE["bag"])


def decode_party(snapshot):
    s = _mapping(snapshot, "party snapshot")
    party = s.get("party")
    if not isinstance(party, (list, tuple)) or len(party) > PARTY_CAP:
        raise DecodeError("malformed party")
    rows = []
    seen = set()
    for mon in party:
        mon = _mapping(mon, "party member")
        slot = _integer(mon.get("slot"), "party slot", 1, PARTY_CAP)
        if slot in seen:
            raise DecodeError("duplicate party slot")
        seen.add(slot)
        species = _integer(mon.get("species_id"), "species id", 1)
        level = _integer(mon.get("level"), "level", 1)
        hp = _integer(mon.get("hp"), "hp", 0)
        max_hp = _integer(mon.get("max_hp"), "max hp", 1)
        if hp > max_hp:
            raise DecodeError("party hp exceeds max hp")
        rows.append({"slot": slot, "species_id": species, "level": level,
                     "hp": hp, "max_hp": max_hp})
    summary = {
        "count": len(rows), "members": tuple(rows),
        "fainted": sum(row["hp"] == 0 for row in rows), "layout_id": UNKNOWN,
    }
    return DecodedState("party", SUPPORTED, summary, UNKNOWN, "",
                        SOURCE["party"])


def _shop_busy(shop):
    if any(shop.get(key) for key in ("busy", "input_locked", "choice_made")):
        return True
    if shop.get("input_enabled") is False or shop.get("ready") is False:
        return True
    if shop.get("pending") not in (None, -1):
        return True
    if shop.get("printerBusy") not in (None, 0, False):
        return True
    return shop.get("awaiting") not in (None, "choice", "input", "ready")


def decode_shop(snapshot):
    s = _mapping(snapshot, "shop snapshot")
    name = s.get("shop_state_name")
    number = s.get("shop_state")
    if name is None and type(number) is int and 0 <= number < len(SHOP_STATES):
        name = SHOP_STATES[number]
    if name not in SHOP_STATES:
        raise DecodeError("unknown shop state")
    if number is not None:
        _integer(number, "shop state number", 0, len(SHOP_STATES) - 1)
        if SHOP_STATES[number] != name:
            raise DecodeError("shop state name/number mismatch")
    if s.get("task_state", 4) != 4 or s.get("task_state_name", "SHOP") != "SHOP":
        raise DecodeError("shop task is not active SHOP")
    items = s.get("items")
    if not isinstance(items, (list, tuple)) or not items:
        raise DecodeError("shop has no item rows")
    count = s.get("item_count", len(items))
    if type(count) is not int or count != len(items) or \
            not 0 < count <= g5shop.MAX_SHOP_ITEMS:
        raise DecodeError("shop item count is inconsistent")
    for row in items:
        row = _mapping(row, "shop item row")
        _integer(row.get("id"), "shop item id", 1, g5shop.ITEM_LAST)
        price = row.get("price")
        if type(price) is not int or price <= 0:
            raise DecodeError("shop item price is invalid")
    cursor = _mapping(s.get("cursor"), "shop cursor")
    kind = cursor.get("kind")
    index = _integer(cursor.get("index"), "shop cursor index", 0, count)
    item_index = cursor.get("item_index")
    if kind == "item":
        if index >= count or item_index != index or \
                cursor.get("value", index) != index:
            raise DecodeError("item cursor is ambiguous")
    elif kind == "cancel":
        if index != count or item_index is not None or \
                cursor.get("value", -2) != -2:
            raise DecodeError("cancel cursor is ambiguous")
    else:
        raise DecodeError("unknown shop cursor kind")
    scroll = _integer(cursor.get("scroll", 0), "shop cursor scroll", 0, count)
    row = _integer(cursor.get("row", index), "shop cursor row", 0, count)
    if scroll + row != index:
        raise DecodeError("shop cursor scroll/row is inconsistent")
    visible = min(g5shop.LIST_VISIBLE_ROWS, count + 1)
    if cursor.get("visible_rows", visible) != visible:
        raise DecodeError("shop visible row count is inconsistent")
    interaction = BLOCKED if name in AUTOMATIC_SHOP_STATES or _shop_busy(s) \
        else "READY"
    summary = {
        "state": name, "cursor_kind": kind, "cursor_index": index,
        "visible_rows": visible, "item_count": count,
        "interaction": interaction, "layout_id": UNKNOWN,
    }
    return DecodedState("shop", SUPPORTED, summary, UNKNOWN, "", SOURCE["shop"])


_DECODERS = {
    "field_menu": decode_field_menu,
    "bag": decode_bag,
    "party": decode_party,
    "shop": decode_shop,
}


def decode(screen, snapshot):
    """Decode a typed snapshot; unsupported screens return an explicit marker."""
    desc = layout(screen)
    if desc.status != SUPPORTED:
        return DecodedState(desc.screen, desc.status, {}, desc.regions,
                            desc.reason, desc.source)
    return _DECODERS[desc.screen](snapshot)


# Descriptive only: no button name, coordinate, or callable is produced.
_NAVIGATION = {
    ("field_menu", "cursor"): (
        "entries are button ids 0..6 from gen5ram.FIELD_MENU_BUTTONS; "
        "cursor is a slot 0..6; touch regions UNKNOWN", SOURCE["field_menu"]),
    ("bag", "case"): (
        "documented case order items, medicine, tmhm, berries, key_items; "
        "Left/Right switches case; touch regions UNKNOWN", SOURCE["bag"]),
    ("party", "select"): (
        "party slots 1..6 from gen5ram.state; on-screen layout and "
        "touch regions UNKNOWN", SOURCE["party"]),
    ("shop", "cursor"): (
        "cursor spans item_count item rows plus one cancel row; "
        "scroll/row from g5shop.decode_list_menu; touch regions UNKNOWN",
        SOURCE["shop"]),
}


def navigation(screen, action):
    """Describe a supported navigation concept, or fail closed with BLOCKED."""
    desc = layout(screen)
    if desc.status != SUPPORTED:
        return Navigation(desc.screen, action, desc.status, desc.status, "",
                          desc.reason)
    key = (desc.screen, action)
    if key not in _NAVIGATION:
        return Navigation(desc.screen, action, BLOCKED, BLOCKED, "",
                          "no local evidence for this navigation")
    description, source = _NAVIGATION[key]
    return Navigation(desc.screen, action, SUPPORTED, description, source)


def resolve_region(regions, x, y):
    """Inclusive, read-only hit test -> one index, else UNKNOWN.

    UNKNOWN covers out-of-screen points, dead zones, more than one hit, and
    malformed regions. It never resolves a shared edge by guessing.
    """
    if type(x) is not int or type(y) is not int:
        return UNKNOWN
    if not (0 <= x < NATIVE_WIDTH and 0 <= y < NATIVE_HEIGHT):
        return UNKNOWN
    if isinstance(regions, (str, bytes)) or not isinstance(regions, Sequence) \
            or not regions:
        return UNKNOWN
    parsed = []
    for region in regions:
        if isinstance(region, Region):
            bounds = (region.top, region.bottom, region.left, region.right)
        elif isinstance(region, tuple) and len(region) == 4:
            bounds = region
        else:
            return UNKNOWN
        if not all(type(value) is int for value in bounds):
            return UNKNOWN
        top, bottom, left, right = bounds
        if not (0 <= top <= bottom <= NATIVE_HEIGHT and
                0 <= left <= right <= NATIVE_WIDTH):
            return UNKNOWN
        parsed.append(bounds)
    hits = [index for index, (top, bottom, left, right) in enumerate(parsed)
            if left <= x <= right and top <= y <= bottom]
    return hits[0] if len(hits) == 1 else UNKNOWN
