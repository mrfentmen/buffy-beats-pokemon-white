"""Fail-closed, offline Pokémon White (IRAO) item metadata.

Evidence (matched White functions are marked EXACT in
/tmp/aletheia/layout/matched_white/arm9.json):

* file_util.c and unit_02021014.c identify a/0/2/4 as archive 0x18, with
  627 members. Selector 0 reads the u16 at +0x00 times 10; selector 5 reads
  +0x08 bits 7..10; selector 13 reads bits 11..15; selector 15 reads the
  item type at +0x0d. Item type 4 is a ball and battle-pocket bit 0 marks
  battle balls.
* myitem_savedata.c passes selector 5 directly to MYITEM_SAVEDATA_GetPocket.
  Pocket ids 0..4 are items, medicine, tmhm, berries, key_items.
  MYITEM_SAVEDATA_GetMaxStack returns 1 only for FILE_UTIL_IsMachineItem ids
  0x148..0x1a9 and 0x26a..0x26c, and 999 otherwise. It does not infer a
  stack limit from the pocket, price, name, or current bag quantity.
* FILE_UTIL_ReadString reads member 0x36 of message archive 2, therefore
  a/0/0/2 member 54. msgdata.c supplies the descriptor layout and the
  per-entry XOR/rotate cipher used by decode_names().
* a/2/3/2 contains the 627-byte battle_pocket.dat record. It independently
  cross-checks selector 13 for every item.

lookup() returns a metadata row or an explicit blocker. Unsupported rows
never supply a fallback price, pocket, or max_stack. No emulator, live RAM,
or external item-name table is used.
"""

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import g5rom  # noqa: E402

ROM_PATH = g5rom.ROM_PATH
ITEM_LAST = 626
ITEM_COUNT = ITEM_LAST + 1
RECORD_SIZE = 36
ITEM_ARCHIVE = "a/0/2/4"
NAME_ARCHIVE = "a/0/0/2"
NAME_MEMBER = 0x36
BATTLE_ARCHIVE = "a/2/3/2"
BATTLE_RECORD_NAME = b"battle_pocket.dat"

POCKET_NAMES = ("items", "medicine", "tmhm", "berries", "key_items")
MACHINE_RANGES = ((0x148, 0x1A9), (0x26A, 0x26C))
BALL_ITEM_TYPE = 4
BATTLE_BALL_FLAG = 1
NAME_PLACEHOLDERS = frozenset(("", "???", "None"))

_TABLES = {}


def is_machine_item(item_id):
    """Return the exact FILE_UTIL_IsMachineItem range result for an int id."""
    if type(item_id) is not int:
        raise ValueError("machine item id must be an int, got %s" %
                         type(item_id).__name__)
    return any(first <= item_id <= last for first, last in MACHINE_RANGES)


def _id_blocker(item_id):
    if type(item_id) is not int:
        return "item id must be an int in 0..626, got %s %r" % (
            type(item_id).__name__, item_id)
    if not 0 <= item_id <= ITEM_LAST:
        return "item id %d is outside 0..626" % item_id
    return None


def _empty_row(item_id):
    return {
        "supported": False,
        "id": item_id,
        "name": None,
        "name_raw": None,
        "price": None,
        "pocket": None,
        "pocket_id": None,
        "max_stack": None,
        "item_type": None,
        "battle_pockets": None,
        "battle_pocket_record": None,
        "is_ball": None,
        "is_battle_ball": None,
        "machine": None,
        "empty": False,
        "blocker": None,
        "name_blocker": None,
    }


def _blocked_row(item_id, blocker):
    row = _empty_row(item_id)
    row["blocker"] = blocker
    return row


def _set_name(row, name_raw):
    row["name_raw"] = name_raw
    if name_raw is None:
        row["name_blocker"] = "ROM item name entry is unavailable"
    elif name_raw in NAME_PLACEHOLDERS:
        row["name_blocker"] = "ROM item name is placeholder %r" % name_raw
    else:
        row["name"] = name_raw


def decode_record(item_id, raw, name_raw, battle_pocket_record):
    """Decode one record; malformed input raises ValueError, bad metadata blocks.

    name_raw remains available even when it is a placeholder. The related
    battle_pocket_record is mandatory so a missing cross-check cannot silently
    produce shop metadata.
    """
    id_error = _id_blocker(item_id)
    if id_error:
        raise ValueError(id_error)
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ValueError("item %d record is not bytes-like" % item_id)
    raw = bytes(raw)
    if len(raw) != RECORD_SIZE:
        raise ValueError("item %d record has %d bytes, expected %d" %
                         (item_id, len(raw), RECORD_SIZE))

    row = _empty_row(item_id)
    _set_name(row, name_raw)
    flags = struct.unpack_from("<H", raw, 0x08)[0]
    pocket_id = (flags >> 7) & 0xF
    battle_pockets = (flags >> 11) & 0x1F
    item_type = raw[0x0D]
    row.update({
        "item_type": item_type,
        "battle_pockets": battle_pockets,
        "battle_pocket_record": battle_pocket_record,
        "is_ball": item_type == BALL_ITEM_TYPE,
        "is_battle_ball": bool(battle_pockets & BATTLE_BALL_FLAG),
        "machine": is_machine_item(item_id),
        "empty": not any(raw),
    })

    if row["empty"]:
        row["blocker"] = (
            "item %d has an empty 36-byte sentinel record; price, MyItem "
            "pocket and max_stack are undefined" % item_id)
        return row
    if pocket_id >= len(POCKET_NAMES):
        row["blocker"] = (
            "item %d has invalid MyItem pocket id %d (expected 0..4); "
            "price, pocket and max_stack withheld" % (item_id, pocket_id))
        return row
    if type(battle_pocket_record) is not int or not 0 <= battle_pocket_record <= 0xFF:
        row["blocker"] = (
            "item %d has invalid a/2/3/2 battle-pocket record %r; "
            "price, pocket and max_stack withheld" % (item_id, battle_pocket_record))
        return row
    if battle_pocket_record != battle_pockets:
        row["blocker"] = (
            "item %d battle-pocket mismatch: a/0/2/4 selector 13 is %d, "
            "a/2/3/2 is %d; price, pocket and max_stack withheld" %
            (item_id, battle_pockets, battle_pocket_record))
        return row

    row.update({
        "supported": True,
        "price": struct.unpack_from("<H", raw, 0x00)[0] * 10,
        "pocket": POCKET_NAMES[pocket_id],
        "pocket_id": pocket_id,
        "max_stack": 1 if row["machine"] else 999,
    })
    return row


def decode_names(raw):
    """Decode the 627 plain item-name strings in a/0/0/2 member 0x36."""
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        raise ValueError("item name bank is not bytes-like")
    raw = bytes(raw)
    if len(raw) < 16:
        raise ValueError("item name bank has %d bytes, expected at least 16" % len(raw))
    language_count, count = struct.unpack_from("<HH", raw, 0x00)
    if language_count != 1:
        raise ValueError("item name bank has %d languages, expected 1" % language_count)
    if count != ITEM_COUNT:
        raise ValueError("item name bank has %d entries, expected %d" %
                         (count, ITEM_COUNT))
    section_size = struct.unpack_from("<I", raw, 0x04)[0]
    section_offset = struct.unpack_from("<I", raw, 0x0C)[0]
    header_size = 12 + 4 * language_count
    if section_offset < header_size or section_offset > len(raw):
        raise ValueError("item name section offset %d is outside the bank" % section_offset)
    if section_size != len(raw) - section_offset:
        raise ValueError("item name section size %d does not match bank bounds" %
                         section_size)
    table_end = section_offset + 4 + count * 8
    if table_end > len(raw):
        raise ValueError("item name descriptor table exceeds the bank")

    names = []
    for index in range(count):
        descriptor = section_offset + 4 + index * 8
        offset, length, _reserved = struct.unpack_from("<IHH", raw, descriptor)
        start = section_offset + offset
        end = start + length * 2
        if length == 0 or start < table_end or end > len(raw):
            raise ValueError("item name %d has invalid offset/length %d/%d" %
                             (index, offset, length))
        key = ((index + 3) * 0x2983) & 0xFFFF
        units = []
        for position in range(start, end, 2):
            encrypted = struct.unpack_from("<H", raw, position)[0]
            units.append(encrypted ^ key)
            key = ((key << 3) | (key >> 13)) & 0xFFFF
        if units[-1] != 0xFFFF or 0xFFFF in units[:-1]:
            raise ValueError("item name %d lacks exactly one trailing terminator" % index)
        chars = units[:-1]
        if any(unit < 0x20 or unit in (0xF000, 0xFFFE) or
               0xD800 <= unit <= 0xDFFF for unit in chars):
            raise ValueError("item name %d contains an unsupported control code" % index)
        names.append("".join(chr(unit) for unit in chars))
    return tuple(names)


class ItemTable:
    """All 627 IDs, including unsupported and sentinel records."""

    def __init__(self, records, names, battle_pockets):
        records = tuple(records)
        names = tuple(names)
        battle_pockets = tuple(battle_pockets)
        counts = (len(records), len(names), len(battle_pockets))
        if counts != (ITEM_COUNT, ITEM_COUNT, ITEM_COUNT):
            raise ValueError("item table counts %r, expected (%d, %d, %d)" %
                             (counts, ITEM_COUNT, ITEM_COUNT, ITEM_COUNT))
        self._rows = tuple(
            decode_record(item_id, records[item_id], names[item_id], battle_pockets[item_id])
            for item_id in range(ITEM_COUNT))
        self.supported_ids = tuple(row["id"] for row in self._rows if row["supported"])
        self.unsupported_ids = tuple(row["id"] for row in self._rows if not row["supported"])
        self.supported_count = len(self.supported_ids)
        self.name_count = sum(row["name"] is not None for row in self._rows)
        self.ball_ids = tuple(
            row["id"] for row in self._rows if row["supported"] and row["is_ball"])
        self.battle_ball_ids = tuple(
            row["id"] for row in self._rows
            if row["supported"] and row["is_ball"] and row["is_battle_ball"])
        self.ball_count = len(self.ball_ids)
        self.battle_ball_count = len(self.battle_ball_ids)
        self.battle_pocket_counts = {}
        for row in self._rows:
            value = row["battle_pocket_record"]
            self.battle_pocket_counts[value] = self.battle_pocket_counts.get(value, 0) + 1

    def __len__(self):
        return len(self._rows)

    def lookup(self, item_id):
        """Return a copy of one row, or a precise out-of-range/type blocker."""
        id_error = _id_blocker(item_id)
        if id_error:
            return _blocked_row(item_id, id_error)
        return dict(self._rows[item_id])

    def all(self):
        """Return copies of all rows in item-id order, without dropping empties."""
        return tuple(dict(row) for row in self._rows)


def _rom_file(rom, path):
    try:
        file_id = rom.path(path)
    except KeyError as exc:
        raise ValueError("ROM is missing required archive %s" % path) from exc
    return rom.file(file_id)


def _read_table(rom_path):
    rom = g5rom._Rom(rom_path)
    try:
        if rom.game_code != "IRAO":
            raise ValueError("item metadata requires Pokémon White IRAO, got %r" %
                             rom.game_code)
        item_data = _rom_file(rom, ITEM_ARCHIVE)
        name_data = _rom_file(rom, NAME_ARCHIVE)
        battle_data = _rom_file(rom, BATTLE_ARCHIVE)
    finally:
        rom.f.close()
    if BATTLE_RECORD_NAME not in battle_data:
        raise ValueError("%s lacks the battle_pocket.dat BTNF name" % BATTLE_ARCHIVE)
    records = g5rom.narc(item_data)
    name_banks = g5rom.narc(name_data)
    battle_records = g5rom.narc(battle_data)
    if len(name_banks) <= NAME_MEMBER:
        raise ValueError("%s has no member %#x" % (NAME_ARCHIVE, NAME_MEMBER))
    if len(battle_records) != 1:
        raise ValueError("%s has %d members, expected 1" %
                         (BATTLE_ARCHIVE, len(battle_records)))
    return ItemTable(records, decode_names(name_banks[NAME_MEMBER]), battle_records[0])


def load(rom_path=ROM_PATH):
    """Load and cache one offline ROM table; no live service is contacted."""
    key = os.path.abspath(os.fspath(rom_path))
    if key not in _TABLES:
        _TABLES[key] = _read_table(key)
    return _TABLES[key]


def lookup(item_id, rom_path=ROM_PATH):
    """Small shop/capture API: metadata row or explicit blocker, never a guess."""
    return load(rom_path).lookup(item_id)
