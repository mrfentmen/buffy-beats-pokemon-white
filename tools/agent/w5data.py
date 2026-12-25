"""On-demand read-only Pokémon White data commands over injected RAM.

Thin wiring between the live driver helpers (gen5ram, g5rom) and the reviewed
offline modules: g5capture (bag/balls/money/storage), g5encounters (wild
encounters, trainer classification), g5battlekind (live battle classification),
g5shop (shop task), g5items (offline ROM item metadata) and g5events (EventWork,
zone NPC records). Every reader takes
an injected ram with ``bytes(address, size)``; nothing here sends input, opens
MCP, or touches storage unless the caller explicitly asks for it. Full 24-box
storage is only read by ``storage_state``; ``w5ram.state()`` never calls these
readers.

Trainer joins use zone + object_id confirmed by event_id/event_flag; missing
or duplicate joins raise DataError. Spawn eligibility, defeat state and live
presence stay distinct fields; dir_header is never treated as live dirDisp.
Shop state is read only when the normalized script wait is White StepShopTask;
anything else raises NOT_SHOP. Shop rows carry additive g5items metadata; a
per-row affordable_quantity is computed only in list/quantity states with a
decoded currency, from the row's final shop price and the proven metadata
pocket/max_stack, and every unprovable row gets an explicit blocker instead.
Bag state cross-checks the ROM ball table against g5capture.BALL_IDS and
raises BALL_TABLE_MISMATCH on disagreement. The ROM item table is cached and
loaded only by these on-demand commands, never by state() polls. No purchase,
capture, touch, or key input exists in this module.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)

import g5battlekind  # noqa: E402
import g5capture  # noqa: E402
import g5encounters  # noqa: E402
import g5events  # noqa: E402
import g5items  # noqa: E402
import g5rom  # noqa: E402
import g5shop  # noqa: E402
import gen5ram  # noqa: E402

_ROM_TABLES = None


class DataError(ValueError):
    """A typed, fail-closed command error with a stable code."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _rom_tables():
    """Cached (zone headers, a/1/2/5 members, a/1/2/6 members, trainer count)."""
    global _ROM_TABLES
    if _ROM_TABLES is None:
        game = g5rom.load()
        rom = g5rom._Rom()
        try:
            encounters = g5rom.narc(rom.file(rom.path("a/1/2/6")))
            trainer_count = len(g5rom.narc(rom.file(rom.path("a/0/9/2"))))
        finally:
            rom.f.close()
        _ROM_TABLES = (game.headers, game.zone_events, encounters, trainer_count)
    return _ROM_TABLES


def _item_table():
    """Cached offline ROM item metadata; on-demand commands only, never state()."""
    return g5items.load()


def bag_state(ram):
    """All bag pockets, the ball inventory, and money via validated save blocks.

    Additive ``ball_metadata`` comes from the cached ROM item table; a
    disagreement with g5capture.BALL_IDS fails closed before any RAM read.
    """
    table = _item_table()
    if tuple(table.ball_ids) != tuple(g5capture.BALL_IDS):
        raise DataError(
            "BALL_TABLE_MISMATCH",
            "ROM ball ids %r disagree with g5capture.BALL_IDS %r" % (
                tuple(table.ball_ids), tuple(g5capture.BALL_IDS)))
    return {
        "bag": g5capture.read_bag(ram),
        "balls": g5capture.ball_inventory(ram),
        "money": g5capture.read_money(ram),
        "ball_metadata": {
            "ball_ids": list(table.ball_ids),
            "battle_ball_ids": list(table.battle_ball_ids),
        },
    }


def _public_mon(mon):
    """Typed PK5 evidence without the raw record bytes (JSON-safe)."""
    out = {key: mon[key] for key in (
        "exists", "species_id", "pid", "tid", "sid", "party_decoded",
        "box_decoded", "checksum_failed", "checksum_valid", "egg", "bad_egg",
        "species_param", "species_or_egg")}
    if "party_stats" in mon:
        out["party_stats"] = mon["party_stats"]
    return out


def storage_state(ram):
    """Full party + all 24 boxes. Explicit on-demand only; never from state()."""
    storage = g5capture.read_storage(ram)
    party = storage["party"]
    boxes = storage["boxes"]
    return {
        "party": {
            "capacity": party["capacity"],
            "count": party["count"],
            "slots": [_public_mon(mon) for mon in party["slots"]],
        },
        "boxes": {
            "current": boxes["current"],
            "usable": boxes["usable"],
            "slots": [[_public_mon(mon) for mon in box] for box in boxes["slots"]],
        },
    }


def encounter_state(ram, zone=None, season=0):
    """Current-zone wild encounter table from ROM a/1/2/6 via the zone header."""
    headers, _events, members, _trainer_count = _rom_tables()
    if zone is None:
        field = gen5ram.game_system(ram)
        zone = field.get("zone") if field else None
    if type(zone) is not int:
        return {
            "status": "unsupported", "supported": False, "value": None,
            "blocker": "current zone unavailable", "zone": None,
            "encounter_id": None,
        }
    return g5encounters.zone_encounter(headers, members, zone, season)


def _zone_npcs(headers, event_members, zone):
    try:
        _event_data_id, member = g5events.zone_event_member(headers, event_members, zone)
        return g5events.decode_zone_events(member)["npcs"]
    except ValueError as exc:
        raise DataError("BAD_ZONE_EVENTS", str(exc)) from exc


def trainer_state(ram, zone=None):
    """Classify current-zone ROM NPCs joined to live field models.

    Join key is zone + object_id, confirmed by event_id/event_flag equality.
    Missing or duplicate joins raise DataError. ROM NPCs without a live model
    are reported under ``absent_npcs`` with their own classification, so spawn
    eligibility, defeat state, and live presence stay distinct.
    """
    headers, event_members, _encounters, trainer_count = _rom_tables()
    field = gen5ram.game_system(ram)
    if field is None:
        raise DataError("NO_FIELD", "trainer classification requires the field system")
    if zone is None:
        zone = field.get("zone")
    if type(zone) is not int:
        raise DataError("NO_ZONE", "current zone unavailable")
    npcs = _zone_npcs(headers, event_members, zone)
    work = g5events.read_event_work_block(
        ram,
        save_control_address=gen5ram.SAVE_CONTROL,
        game_system_address=gen5ram.GAME_SYSTEM_GLOBAL,
    )
    event_work = work["raw"] if work["valid"] else None
    models = [m for m in gen5ram.field_models(ram, field) if m["object_id"] != 255]
    by_object = {}
    for npc in npcs:
        by_object.setdefault(npc["obj_id"], []).append(npc)

    def classify(npc):
        return g5encounters.classify_trainer(npc, event_work, trainer_count)

    def npc_public(npc):
        return {key: npc[key] for key in (
            "obj_id", "event_type", "event_id", "event_flag", "dir_header", "params")}

    trainers = []
    joined = set()
    for model in models:
        candidates = by_object.get(model["object_id"], [])
        confirmed = [npc for npc in candidates
                     if npc["event_id"] == model["event_id"]
                     and npc["event_flag"] == model["event_flag"]]
        if len(confirmed) > 1:
            raise DataError(
                "DUPLICATE_JOIN",
                "object_id %d confirms %d ROM NPCs" % (model["object_id"], len(confirmed)))
        if not confirmed:
            raise DataError(
                "MISSING_JOIN",
                "live object_id %d (event_id %d, event_flag %d) has no confirmed ROM NPC"
                % (model["object_id"], model["event_id"], model["event_flag"]))
        npc = confirmed[0]
        if id(npc) in joined:
            raise DataError(
                "DUPLICATE_JOIN",
                "object_id %d joins one ROM NPC twice" % model["object_id"])
        joined.add(id(npc))
        trainers.append({
            "object_id": model["object_id"],
            "present": True,
            "live": {key: model[key] for key in ("x", "y", "dir_disp", "facing")},
            "npc": npc_public(npc),
            "classification": classify(npc),
        })
    absent = [{
        "object_id": npc["obj_id"],
        "present": False,
        "live": None,
        "npc": npc_public(npc),
        "classification": classify(npc),
    } for npc in npcs if id(npc) not in joined]
    return {
        "zone": zone,
        "trainer_count": trainer_count,
        "event_work": {"valid": work["valid"], "address": work["address"]},
        "trainers": trainers,
        "absent_npcs": absent,
    }


# LIST_POLL, QUANTITY_ENTER, QUANTITY_STEP: the only states where g5shop
# accepts an affordable-quantity computation.
SHOP_QUANTITY_STATES = frozenset((1, 2, 3))


def _shop_quantity_blocker(shop):
    """Return why per-row affordable quantities are unavailable, or None."""
    if shop.get("task_state") != 4 or shop.get("shop_state") not in SHOP_QUANTITY_STATES:
        return "shop is not in a list/quantity state"
    if not isinstance(shop.get("currency"), dict):
        return "shop currency is not decoded"
    return None


def _pocket_full_blocker(bag, item_id, pocket):
    """Blocker when an unowned item has no free slot in its proven pocket."""
    rows = bag.get(pocket)
    capacity = g5shop.POCKET_LAYOUT.get(pocket)
    if not isinstance(rows, list) or capacity is None:
        return None
    if any(isinstance(row, dict) and row.get("id") == item_id for row in rows):
        return None
    if len(rows) >= capacity[1]:
        return "%s pocket is full; no free slot for item %d" % (pocket, item_id)
    return None


def _row_affordable(shop, bag, row, index, meta):
    """Return (quantity, None) or (None, explicit blocker); never a guess."""
    if not meta.get("supported"):
        return None, meta.get("blocker") or "unsupported item metadata"
    price = row.get("price")
    if type(price) is not int or price <= 0:
        return None, "shop price must be a positive int, got %r" % (price,)
    pocket = meta.get("pocket")
    if pocket is None:
        return None, "item %r metadata has no proven pocket" % (meta.get("id"),)
    if meta.get("max_stack") is None:
        return None, "item %r metadata has no proven max_stack" % (meta.get("id"),)
    try:
        quantity = g5shop.affordable_quantity(
            shop, bag, pocket=pocket, row_index=index, max_stack=meta["max_stack"])
    except ValueError as exc:
        return None, str(exc)
    if quantity == 0:
        # A computed zero stays a quantity; a full pocket is an explicit blocker.
        full = _pocket_full_blocker(bag, meta.get("id"), pocket)
        if full is not None:
            return None, full
    return quantity, None


def _enrich_shop(shop, ram):
    """Additive per-row g5items metadata and fail-closed affordable quantity.

    Existing shop fields are untouched; each item row gains ``metadata``,
    ``affordable_quantity`` and ``affordable_blocker``. The bag is read through
    g5shop.read_bag only when the shop state can prove quantities at all.
    """
    items = shop.get("items")
    if not isinstance(items, list):
        raise ValueError("invalid shop items")
    table = _item_table()
    blocker = _shop_quantity_blocker(shop)
    bag = g5shop.read_bag(ram) if blocker is None else None
    rows = []
    for index, row in enumerate(items):
        if not isinstance(row, dict):
            raise ValueError("invalid shop row")
        meta = table.lookup(row.get("id"))
        if blocker is not None:
            quantity, row_blocker = None, blocker
        else:
            quantity, row_blocker = _row_affordable(shop, bag, row, index, meta)
        enriched = dict(row)
        enriched.update(metadata=meta, affordable_quantity=quantity,
                        affordable_blocker=row_blocker)
        rows.append(enriched)
    shop = dict(shop)
    shop["items"] = rows
    return shop


def shop_script(ram):
    """Derive only ScriptWork and normalized wait from the current event chain.

    The returned addresses are never caller-supplied.  The White StepShopTask
    address is required after normalizing the script wait's Thumb bit.
    """
    field = gen5ram.game_system(ram)
    if field is None:
        raise DataError("NOT_SHOP", "no field system; not in a shop")
    for event in gen5ram.event_chain(ram, field):
        if event["func"] != gen5ram.EVENT_SCRIPT:
            continue
        script = gen5ram.script_from_event(ram, event)
        if script is None:
            continue
        wait = script.get("wait")
        if type(wait) is not int:
            continue
        wait &= ~1
        if wait != g5shop.SHOP_WAIT:
            continue
        script_work = script.get("script_work")
        if type(script_work) is not int:
            raise DataError("BAD_SHOP", "StepShopTask has no typed ScriptWork")
        return {"script_work": script_work, "wait": wait}
    raise DataError("NOT_SHOP", "no active White StepShopTask; not in a shop")


def shop_state(ram):
    """Current shop task, only when the normalized wait is White StepShopTask.

    ScriptWork and the normalized wait come from the existing gen5ram event /
    script helpers; g5shop.read_shop validates the rest. Rows are enriched with
    cached g5items metadata and a per-row affordable quantity or blocker. No
    purchase input.
    """
    script = shop_script(ram)
    try:
        shop = g5shop.read_shop(ram, script["script_work"], script["wait"])
        return _enrich_shop(shop, ram)
    except ValueError as exc:
        raise DataError("BAD_SHOP", str(exc)) from exc


def battle_kind_state(ram):
    """Classify wild/trainer evidence on demand; unsupported is not a success."""
    result = g5battlekind.classify_battle_kind(ram)
    if result.get("supported") is not True or result.get("result") not in ("wild", "trainer"):
        result = dict(result, status="unsupported")
    return result


def capture_state():
    """Fail-closed capture command state; emits no input."""
    return g5capture.capture_command_state()
