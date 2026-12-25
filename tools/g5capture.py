"""Fail-closed, offline Pokémon White (IRAO) bag and capture primitives.

Every reader needs an injected object with ``bytes(address, size)``; this module
never opens MCP, an emulator, screenshots, OCR, or touch input. Indices are
zero-based. ``read_bag`` returns every physical slot, including ``{"id": 0,
"qty": 0}`` empties, so slot positions are not lost.

Evidence used here:
* tools/gen5ram.py supplies the verified White save-control root and PK5 crypto.
  evidence/white-route2-level11-ram.bin contains 69 White save-table entries
  (data size and table total 0x23f9c, limit 0x24000): bag 0x19/0x9c0, party
  0x1a/0x534, misc 0x34/0xec, box header 0/0x3e0, and 24 box pages
  1..24/0xff0. Addresses are resolved from that table, not copied from the
  legacy fixed bag/party/money constants.
* /tmp/aletheia/src/game/arm9/myitem_savedata.c supplies pocket offsets,
  capacities and stack limits; box_savedata.c and poke_tool.c supply box/party
  strides. Matched sub_02018E34.c case 0xA9 derives MON_DATA_EXISTS as
  species != 0, and sub_02018DB4.c forwards party 0xA9 to that same accessor;
  there is no independent exists bit. Full 0xdc party records add 0x54 bytes
  of pid-masked stats. Flag bits b0/b1 independently select plaintext party /
  box areas; b2 is the separate sticky checksum-failed flag. Egg and bad-egg
  results remain typed evidence and are not normal capture proof.
  btl_setup_types.h supplies final outcomes 0..6;
  tools/g5battlekind.py supplies the typed wild/trainer chain, final outcome_raw,
  and post-JudgeResult handler evidence; ov092/event_battle_return.c supplies
  full-party box routing.
* rom/white.nds a/0/2/4 supplies item ids 0..626 and the ball records. The
  offline tests check those records and the golden RAM vectors.

``classify_capture`` requires snapshots bracketing one capture attempt and no
other party/box operation. Its optional outcome_raw must be the exact four
little-endian bytes of final BattleSetupParam.outcome at +0x8c, read through
an independently verified typed chain; bare integers are rejected. Do not
substitute gen5ram.battle_state()["outcome"]. Party/box insertion is accepted
only when it is the sole consistent typed change. Text is never read.

No battle-bag/cursor/throw touch prototype has passed independent matched-C
review and live verification. Two offline prototypes were rejected for cursor
dispatch, pre-touch layout, and snapshot-tearing gaps; ``capture_command_state``
keeps all capture input disabled. In contrast, ``g5battlekind`` provides an
offline typed final-outcome chain. ``classify_capture_with_outcome`` freshly
classifies the supplied outcome RAM snapshot, requires a supported wild battle,
final status, immutable outcome_raw bytes, and consistent post-JudgeResult
handler evidence before calling ``classify_capture``. Callers must supply
same-attempt atomic snapshots; temporal ordering, live occupied-box insertion,
and live outcome vectors remain unverified.
"""

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen5ram as _gen5  # noqa: E402
import g5battlekind as _battlekind  # noqa: E402

RAM_BASE = _gen5.RAM_BASE
RAM_SIZE = _gen5.RAM_SIZE
SAVE_CONTROL = _gen5.SAVE_CONTROL
TABLE_BLOCKS = 69

BAG_BLOCK = 0x19
BAG_SIZE = 0x9C0
PARTY_BLOCK = 0x1A
PARTY_SIZE = 0x534
MISC_BLOCK = 0x34
MISC_SIZE = 0xEC
BOX_HEADER_BLOCK = 0
BOX_HEADER_SIZE = 0x3E0
BOX_PAGE_SIZE = 0xFF0
BOX_COUNT = 24
BOX_CAPACITY = 30
BOX_USABLE_OFFSET = 0x3DD

PARTY_CAPACITY = 6
PARTY_MON_SIZE = 0xDC
CORE_SIZE = 0x88
PARTY_STATS_SIZE = 0x54
MON_DATA_EXISTS = 0xA9
PARTY_DECODED_FLAG = 0x1
BOX_DECODED_FLAG = 0x2
CHECKSUM_FAILED_FLAG = 0x4
SPECIES_LAST = 649
ITEM_LAST = 626
MAX_MONEY = 9999999

# name, offset in block 0x19, physical slots, maximum quantity
POCKETS = (
    ("items", 0x000, 0x136, 999),
    ("key_items", 0x4D8, 0x53, 999),
    ("tmhm", 0x624, 0x6D, 1),
    ("medicine", 0x7D8, 0x30, 999),
    ("berries", 0x898, 0x40, 999),
)
POCKET_BY_NAME = {p[0]: p for p in POCKETS}
BALL_IDS = tuple(range(1, 17)) + tuple(range(492, 501)) + (576,)

OUTCOME_OFFSET = 0x8C
OUTCOME_NAMES = {
    0: "DEFEAT",
    1: "VICTORY",
    2: "DRAW",
    3: "FLEE",
    4: "FLEE_FOE",
    5: "CAPTURE",
    6: "COMM_ERROR",
}
CAPTURE_COMMAND_BLOCKER = (
    "Capture touches are disabled: no battle-bag/cursor/throw input chain has "
    "passed independent evidence review and live verification. Offline "
    "final-outcome/storage classification requires classify_capture_with_outcome "
    "with fresh same-attempt atomic RAM snapshots; live vectors and snapshot "
    "binding remain unverified."
)


class EvidenceError(ValueError):
    """RAM evidence is malformed, inconsistent, or uses an unproven layout."""


def _check_range(address, size):
    if (type(address) is not int or type(size) is not int or size <= 0 or
            address < RAM_BASE or address + size > RAM_BASE + RAM_SIZE):
        raise EvidenceError("invalid RAM range %r/%r" % (address, size))


def _read(ram, address, size):
    _check_range(address, size)
    try:
        raw = ram.bytes(address, size)
    except Exception as exc:
        raise EvidenceError(
            "RAM read failed at %#x/%#x: %s" % (address, size, exc)) from exc
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != size:
        raise EvidenceError(
            "short RAM read at %#x: got %d bytes, expected %d" %
            (address, len(raw) if hasattr(raw, "__len__") else -1, size))
    return bytes(raw)


def _u32(ram, address):
    return struct.unpack("<I", _read(ram, address, 4))[0]


class SaveBlocks:
    """Validated White main-save work-area blocks from the live layout table."""

    def __init__(self, ram):
        self.ram = ram
        save_control = _u32(ram, SAVE_CONTROL)
        main_save = _u32(ram, save_control + 0x10)
        table = _u32(ram, main_save + 0x2C)
        self.svwk = _u32(ram, main_save + 0x34)
        self.data_size = _u32(ram, main_save + 0x30)
        _check_range(self.svwk, self.data_size)
        table_blocks = _u32(ram, table + 4)
        if table_blocks != TABLE_BLOCKS:
            raise EvidenceError(
                "save table has %d blocks, expected %d" %
                (table_blocks, TABLE_BLOCKS))
        table_total = _u32(ram, table + 0x0C)
        size_limit = _u32(ram, table + 0x10)
        if self.data_size != table_total or self.data_size > size_limit:
            raise EvidenceError(
                "save data size/table total/limit mismatch %#x/%#x/%#x" %
                (self.data_size, table_total, size_limit))
        layout = _u32(ram, table + 0x14)
        raw = _read(ram, layout, TABLE_BLOCKS * 12)
        self.entries = []
        expected_offset = 0
        for block_id in range(TABLE_BLOCKS):
            found_id, size, offset = struct.unpack_from("<III", raw, block_id * 12)
            if found_id != block_id:
                raise EvidenceError(
                    "save block %#x has id %#x" % (block_id, found_id))
            if (not size or size & 3 or offset != expected_offset or
                    offset + size > self.data_size):
                raise EvidenceError(
                    "save block %#x has invalid size/offset %#x/%#x, expected offset %#x" %
                    (block_id, size, offset, expected_offset))
            self.entries.append((offset, size))
            expected_offset = (offset + size + 4 + 0xFF) & ~0xFF
        if expected_offset > self.data_size:
            raise EvidenceError("save block area exceeds data size %#x" % self.data_size)

    def address(self, block_id, expected_size):
        if type(block_id) is not int or not 0 <= block_id < TABLE_BLOCKS:
            raise ValueError("invalid save block id %r" % (block_id,))
        offset, size = self.entries[block_id]
        if size != expected_size:
            raise EvidenceError(
                "save block %#x has size %#x, expected %#x" %
                (block_id, size, expected_size))
        return self.svwk + offset

    def read(self, block_id, expected_size):
        address = self.address(block_id, expected_size)
        return _read(self.ram, address, expected_size)


def decode_pocket(raw, name):
    """Decode one complete pocket to physical ``{id, qty}`` slots."""
    if name not in POCKET_BY_NAME:
        raise ValueError("unknown bag pocket %r" % (name,))
    _name, _offset, capacity, max_quantity = POCKET_BY_NAME[name]
    try:
        raw = bytes(raw)
    except Exception as exc:
        raise EvidenceError("%s pocket is not bytes: %s" % (name, exc)) from exc
    if len(raw) != capacity * 4:
        raise EvidenceError(
            "%s pocket has %d bytes, expected %d" %
            (name, len(raw), capacity * 4))
    slots = []
    for index in range(capacity):
        item_id, quantity = struct.unpack_from("<HH", raw, index * 4)
        if item_id == 0 and quantity == 0:
            slots.append({"id": 0, "qty": 0})
            continue
        if item_id == 0:
            raise EvidenceError(
                "%s slot %d is empty but has quantity %d" %
                (name, index, quantity))
        if quantity == 0:
            raise EvidenceError("%s slot %d has item %d with zero quantity" %
                                (name, index, item_id))
        if item_id > ITEM_LAST:
            raise EvidenceError(
                "%s slot %d has invalid item id %d" % (name, index, item_id))
        if quantity > max_quantity:
            raise EvidenceError(
                "%s slot %d has quantity %d, maximum %d" %
                (name, index, quantity, max_quantity))
        slots.append({"id": item_id, "qty": quantity})
    return slots


def read_bag(ram):
    """Read all five pockets through validated save block 0x19."""
    raw = SaveBlocks(ram).read(BAG_BLOCK, BAG_SIZE)
    out = {}
    for name, offset, capacity, _maximum in POCKETS:
        out[name] = decode_pocket(raw[offset:offset + capacity * 4], name)
    return out


def ball_inventory(ram):
    """Return per-id counts for all 26 ball records and their total quantity."""
    counts = {item_id: 0 for item_id in BALL_IDS}
    for pocket, slots in read_bag(ram).items():
        for slot in slots:
            item_id = slot["id"]
            if item_id not in counts:
                continue
            if pocket != "items":
                raise EvidenceError(
                    "ball item %d occurs in %s pocket, expected items" %
                    (item_id, pocket))
            counts[item_id] += slot["qty"]
    return {"counts": counts, "total": sum(counts.values())}


def read_money(ram):
    """Read and range-check MiscSave.money at block 0x34 offset zero."""
    value = struct.unpack("<I", SaveBlocks(ram).read(MISC_BLOCK, MISC_SIZE)[:4])[0]
    if value > MAX_MONEY:
        raise EvidenceError("money %d exceeds maximum %d" % (value, MAX_MONEY))
    return value


def mon_data_exists(mon):
    """Validate explicit MON_DATA_EXISTS (0xA9) evidence and return it.

    The matched accessor derives this flag as species != 0; it is not an
    independent stored bit. Contradictory typed evidence is always rejected.
    """
    if not isinstance(mon, dict):
        raise EvidenceError("missing typed MON_DATA_EXISTS evidence")
    species = mon.get("species_id")
    exists = mon.get("exists")
    if (type(species) is not int or not 0 <= species <= SPECIES_LAST or
            type(exists) is not bool):
        raise EvidenceError("invalid typed MON_DATA_EXISTS evidence")
    derived = species != 0
    if exists != derived:
        raise EvidenceError(
            "contradictory MON_DATA_EXISTS (0xa9) %r for species %d" %
            (exists, species))
    return exists


def decode_core(raw):
    """Decode a 0x88 box core or full 0xdc party record with explicit exists.

    b0/b1 independently select plaintext party/box areas. Checksum validation
    is separate from sticky b2. Egg/bad-egg parameters 0x05, 0xAA and 0xAB are
    retained as evidence; MON_DATA_EXISTS remains exactly species != 0.
    """
    if not isinstance(raw, (bytes, bytearray)):
        raise EvidenceError("PK5 record is not bytes")
    raw = bytes(raw)
    if len(raw) not in (CORE_SIZE, PARTY_MON_SIZE):
        raise EvidenceError("PK5 record has %d bytes, expected %#x or %#x" %
                            (len(raw), CORE_SIZE, PARTY_MON_SIZE))
    pid, flags, checksum = struct.unpack_from("<IHH", raw, 0)
    party_decoded = bool(flags & PARTY_DECODED_FLAG)
    box_decoded = bool(flags & BOX_DECODED_FLAG)
    checksum_failed = bool(flags & CHECKSUM_FAILED_FLAG)
    if box_decoded:
        words = list(struct.unpack("<64H", raw[8:CORE_SIZE]))
    else:
        words = _gen5._decrypt_words(raw[8:CORE_SIZE], checksum)
    checksum_valid = sum(words) & 0xFFFF == checksum
    if not checksum_valid:
        raise EvidenceError("PK5 checksum mismatch")
    plain = struct.pack("<64H", *words)
    order = _gen5.BLOCK_ORDERS[((pid & 0x3E000) >> 13) % 24]
    blocks = {letter: plain[32 * i:32 * i + 32]
              for i, letter in enumerate(order)}
    block_a = blocks["A"]
    species = struct.unpack_from("<H", block_a, 0)[0]
    if species > SPECIES_LAST:
        raise EvidenceError("invalid PK5 species %d" % species)
    tid, sid = struct.unpack_from("<HH", block_a, 4)
    egg_bit = bool(blocks["B"][19] & 0x40)
    egg = checksum_failed or egg_bit
    evidence = {
        "exists": species != 0,
        "pid": pid,
        "species_id": species,
        "tid": tid,
        "sid": sid,
        "raw": raw,
        "party_decoded": party_decoded,
        "box_decoded": box_decoded,
        "checksum_failed": checksum_failed,
        "checksum_valid": checksum_valid,
        "egg_bit": egg_bit,
        "egg": egg,
        "bad_egg": checksum_failed,
        "species_param": 650 if checksum_failed else species,
        "species_or_egg": 650 if species and egg else species,
    }
    if not evidence["exists"]:
        if checksum_failed:
            raise EvidenceError("contradictory empty PK5 checksum-failed flag")
        if any(words):
            raise EvidenceError("empty PK5 core has nonzero plaintext")
    if len(raw) == PARTY_MON_SIZE:
        if party_decoded:
            stats = list(struct.unpack("<42H", raw[CORE_SIZE:PARTY_MON_SIZE]))
        else:
            stats = _gen5._decrypt_words(raw[CORE_SIZE:PARTY_MON_SIZE], pid)
        level, hp, max_hp = stats[2:5]
        if level > 100 or hp > max_hp:
            raise EvidenceError("invalid PK5 party stats level/hp/max-hp %d/%d/%d" %
                                (level, hp, max_hp))
        if not evidence["exists"] and any(stats):
            raise EvidenceError("empty PK5 party record has nonzero stats")
        evidence["party_stats"] = {
            "status_raw": stats[0] | (stats[1] << 16),
            "level": level,
            "hp": hp,
            "max_hp": max_hp,
            "atk": stats[5],
            "def": stats[6],
            "spe": stats[7],
            "spa": stats[8],
            "spd": stats[9],
        }
    mon_data_exists(evidence)
    return evidence


def _core_at(raw, location):
    try:
        return decode_core(raw)
    except EvidenceError as exc:
        raise EvidenceError("%s: %s" % (location, exc)) from exc


def _read_party(blocks):
    raw = blocks.read(PARTY_BLOCK, PARTY_SIZE)
    capacity, count = struct.unpack_from("<ii", raw, 0)
    if capacity != PARTY_CAPACITY or not 0 <= count <= PARTY_CAPACITY:
        raise EvidenceError("invalid party capacity/count %d/%d" %
                            (capacity, count))
    slots = []
    for index in range(PARTY_CAPACITY):
        start = 8 + index * PARTY_MON_SIZE
        mon = _core_at(raw[start:start + PARTY_MON_SIZE], "party slot %d" % index)
        occupied = mon_data_exists(mon)
        if index < count and not occupied:
            raise EvidenceError("party slot %d has exists=0 below count %d" %
                                (index, count))
        if index >= count and occupied:
            raise EvidenceError("party slot %d has exists=1 beyond count %d" %
                                (index, count))
        slots.append(mon)
    return {"capacity": capacity, "count": count, "slots": slots}


def _read_boxes(blocks):
    header = blocks.read(BOX_HEADER_BLOCK, BOX_HEADER_SIZE)
    current = struct.unpack_from("<I", header, 0)[0]
    usable = header[BOX_USABLE_OFFSET]
    if usable not in (8, 16, 24) or current >= usable:
        raise EvidenceError("invalid box current/usable %d/%d" %
                            (current, usable))
    boxes = []
    for box in range(BOX_COUNT):
        raw = blocks.read(box + 1, BOX_PAGE_SIZE)
        slots = []
        for slot in range(BOX_CAPACITY):
            start = slot * CORE_SIZE
            slots.append(_core_at(raw[start:start + CORE_SIZE],
                                  "box %d slot %d" % (box, slot)))
        boxes.append(slots)
    return {
        "current": current,
        "usable": usable,
        "header": header,
        "slots": boxes,
    }


def read_storage(ram):
    """Read validated party and all 24 boxes through one save-table chain."""
    blocks = SaveBlocks(ram)
    return {"party": _read_party(blocks), "boxes": _read_boxes(blocks)}


def _identity(mon):
    return mon["pid"], mon["species_id"], mon["tid"], mon["sid"]


def _party_change(before, after):
    old = before["party"]
    new = after["party"]
    old_ids = [_identity(mon) for mon in old["slots"] if mon_data_exists(mon)]
    new_ids = [_identity(mon) for mon in new["slots"] if mon_data_exists(mon)]
    if old["count"] == PARTY_CAPACITY:
        return ("unchanged", None) if new_ids == old_ids else ("ambiguous", None)
    if new["count"] == old["count"] + 1 and new_ids[:old["count"]] == old_ids:
        return "added", new["slots"][old["count"]]
    if new["count"] == old["count"] and new_ids == old_ids:
        return "unchanged", None
    return "ambiguous", None


def _box_change(before, after):
    old = before["boxes"]
    new = after["boxes"]
    additions = []
    conflict = False
    for box in range(BOX_COUNT):
        for slot in range(BOX_CAPACITY):
            old_mon = old["slots"][box][slot]
            new_mon = new["slots"][box][slot]
            old_exists = mon_data_exists(old_mon)
            new_exists = mon_data_exists(new_mon)
            if not old_exists and new_exists:
                additions.append((box, slot, new_mon))
            elif old_exists and not new_exists:
                conflict = True
            elif (old_exists and new_exists and
                  (_identity(old_mon) != _identity(new_mon) or
                   old_mon["raw"] != new_mon["raw"])):
                conflict = True
    if conflict or len(additions) > 1:
        return "ambiguous", None
    if old["current"] != new["current"]:
        return "ambiguous", None

    unlocked = old["usable"] != new["usable"]
    if unlocked:
        if (len(additions) != 1 or old["usable"] not in (8, 16) or
                new["usable"] != old["usable"] + 8 or
                not old["usable"] <= additions[0][0] < new["usable"]):
            return "ambiguous", None
    old_header = bytearray(old["header"])
    new_header = bytearray(new["header"])
    old_header[BOX_USABLE_OFFSET] = new_header[BOX_USABLE_OFFSET] = 0
    if old_header != new_header:
        return "ambiguous", None
    if additions:
        return "added", additions[0]
    return "unchanged", None


def _candidate_kind(mon):
    fields = ("checksum_valid", "bad_egg", "egg")
    if any(type(mon.get(field)) is not bool for field in fields):
        raise EvidenceError("missing typed egg/checksum evidence")
    if not mon["checksum_valid"]:
        return "checksum_invalid"
    if mon["bad_egg"]:
        return "bad_egg"
    if mon["egg"]:
        return "egg"
    return "pokemon"


def _location(destination, slot, mon, box=None):
    out = {
        "destination": destination,
        "slot": slot,
        "exists": mon_data_exists(mon),
        "species_id": mon["species_id"],
        "pid": mon["pid"],
        "tid": mon["tid"],
        "sid": mon["sid"],
        "checksum_valid": mon["checksum_valid"],
        "egg": mon["egg"],
        "bad_egg": mon["bad_egg"],
        "species_param": mon["species_param"],
        "species_or_egg": mon["species_or_egg"],
    }
    if box is not None:
        out["box"] = box
    return out


def decode_battle_outcome(raw):
    """Decode exactly four RAM bytes from BattleSetupParam.outcome at +0x8c."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != 4:
        raise EvidenceError("final battle outcome must be four RAM bytes")
    outcome = struct.unpack("<I", raw)[0]
    if outcome not in OUTCOME_NAMES:
        raise EvidenceError("invalid final battle outcome %d; expected integer 0..6" %
                            outcome)
    return outcome


def classify_capture(before_ram, after_ram, outcome_raw=None):
    """Classify one attempt using only validated RAM snapshots and outcome.

    ``outcome_raw`` is None or four bytes from final BattleSetupParam.outcome.
    No message, screenshot, OCR, bare integer, or unverified value is accepted.
    """
    outcome = None if outcome_raw is None else decode_battle_outcome(outcome_raw)
    before = read_storage(before_ram)
    after = read_storage(after_ram)
    party_change, party_mon = _party_change(before, after)
    box_change, box_addition = _box_change(before, after)

    location = None
    if "ambiguous" in (party_change, box_change):
        storage = "ambiguous"
    elif before["party"]["count"] == PARTY_CAPACITY:
        if party_change == "unchanged" and box_change == "added":
            storage = "box"
            box, slot, mon = box_addition
            location = _location("box", slot, mon, box)
        elif party_change == "unchanged" and box_change == "unchanged":
            storage = "unknown"
        else:
            storage = "ambiguous"
    else:
        if party_change == "added" and box_change == "unchanged":
            storage = "party"
            location = _location("party", before["party"]["count"], party_mon)
        elif party_change == "unchanged" and box_change == "unchanged":
            storage = "unknown"
        else:
            storage = "ambiguous"

    candidate = (party_mon if storage == "party" else
                 box_addition[2] if storage == "box" else None)
    candidate_kind = _candidate_kind(candidate) if candidate is not None else None
    if storage == "ambiguous":
        result = "ambiguous"
        blocker = "conflicting typed party/box changes; capture result is ambiguous"
    elif candidate_kind in ("egg", "bad_egg", "checksum_invalid"):
        result = "ambiguous"
        blocker = "%s insertion is not accepted as normal capture evidence" % (
            candidate_kind.replace("_", " "))
    elif outcome == 5:
        result = "captured"
        blocker = (None if location is not None else
                   "CAPTURE outcome is typed, but captured-mon storage is not yet verified")
    elif outcome is not None:
        if location is not None:
            result = "ambiguous"
            blocker = "%s outcome conflicts with verified %s insertion" % (
                OUTCOME_NAMES[outcome], storage)
        else:
            result = "not_captured"
            storage = "none"
            blocker = None
    elif location is not None:
        result = "captured"
        blocker = None
    else:
        result = "unknown"
        if before["party"]["count"] == PARTY_CAPACITY:
            blocker = ("full party with no verified box insertion or final battle "
                       "outcome; capture destination is ambiguous")
        else:
            blocker = ("no verified party insertion or final battle outcome; "
                       "capture result is unknown")

    return {
        "result": result,
        "storage": storage,
        "outcome": outcome,
        "outcome_name": OUTCOME_NAMES.get(outcome),
        "party_change": party_change,
        "box_change": box_change,
        "candidate_kind": candidate_kind,
        "location": location,
        "blocker": blocker,
    }


def classify_capture_with_outcome(before_ram, after_ram, outcome_ram,
                                  effect_global=_battlekind.BATTLE_EFFECT_GLOBAL):
    """Freshly validate battle outcome RAM, then classify storage with its bytes.

    ``outcome_ram`` implements ``bytes(address, size)`` and must be a fresh,
    atomic snapshot for the same attempt as the storage pair. The caller owns
    pause/snapshot atomicity and temporal ordering; this function cannot infer
    them or detect changes hidden by a caching RAM view. EvidenceError blocks
    pending, non-wild, unsupported, contradictory, or malformed battle evidence
    before storage classification is called.
    """
    try:
        battle = _battlekind.classify_battle_kind(outcome_ram, effect_global)
    except Exception as exc:
        raise EvidenceError("battle outcome classification failed: %s" % exc) from exc
    if not isinstance(battle, dict):
        raise EvidenceError("battle outcome classifier returned non-dict evidence")

    kind = battle.get("result")
    if kind != battle.get("kind"):
        raise EvidenceError("contradictory battle classifier result/kind %r/%r" %
                            (kind, battle.get("kind")))
    competitor = battle.get("competitor")
    if (battle.get("supported") is not True or kind != "wild" or
            type(competitor) is not int or competitor != 0):
        detail = battle.get("blocker") or "classifier did not support a local wild battle"
        raise EvidenceError("capture outcome requires a supported WILD battle; got %r: %s" %
                            (kind, detail))

    setup_address = battle.get("setup_address")
    main_address = battle.get("main_address")
    if type(setup_address) is not int or type(main_address) is not int:
        raise EvidenceError("missing battle setup/main addresses for outcome binding")
    expected_outcome_address = setup_address + _battlekind.SETUP_OUTCOME_OFFSET
    expected_main_address = main_address + _battlekind.MAIN_OUTCOME_OFFSET
    if (type(battle.get("outcome_address")) is not int or
            battle.get("outcome_address") != expected_outcome_address):
        raise EvidenceError("missing or contradictory outcome_address; expected %#x" %
                            expected_outcome_address)
    if (type(battle.get("main_outcome_address")) is not int or
            battle.get("main_outcome_address") != expected_main_address):
        raise EvidenceError("missing or contradictory main_outcome_address; expected %#x" %
                            expected_main_address)

    status = battle.get("outcome_status")
    if status != "final":
        detail = (battle.get("outcome_blocker") or battle.get("blocker") or
                  "outcome is not final")
        raise EvidenceError("capture outcome requires outcome_status 'final', got %r: %s" %
                            (status, detail))

    raw = battle.get("outcome_raw")
    if type(raw) is not bytes:
        raise EvidenceError("final outcome_raw must be immutable four RAM bytes")
    outcome = decode_battle_outcome(raw)
    outcome_fields = (battle.get("outcome"), battle.get("final_outcome"))
    expected_name = OUTCOME_NAMES[outcome]
    if (any(type(value) is not int or value != outcome for value in outcome_fields) or
            battle.get("outcome_name") != expected_name or
            battle.get("final_outcome_name") != expected_name):
        raise EvidenceError("contradictory final outcome fields for raw outcome %d" % outcome)

    evidence = battle.get("evidence")
    if not isinstance(evidence, dict):
        raise EvidenceError("final outcome lacks typed post-JudgeResult handler evidence")
    handler = evidence.get("outcome_finality_handler")
    if (type(handler) is not int or
            handler not in _battlekind.POST_JUDGE_RESULT_HANDLERS or
            evidence.get("server_handler") != handler):
        raise EvidenceError("final outcome lacks consistent post-JudgeResult handler evidence")
    return classify_capture(before_ram, after_ram, raw)


def capture_command_state():
    """Report disabled battle input; this function emits no input."""
    return {"available": False, "blocker": CAPTURE_COMMAND_BLOCKER}
