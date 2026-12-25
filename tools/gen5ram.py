#!/usr/bin/env python3
"""Pokémon White (Gen 5) RAM reader over the harness's screen MCP server.

ai-plays-online ships typed RAM readers only for Gen 4 (HeartGold/SoulSilver,
Platinum/Diamond/Pearl). For Pokémon White (`IRAO`, Gen 5) the patched screen
MCP server exposes `read_memory` (main RAM, ARM9 bus 0x02000000..0x023FFFFF);
this module decodes the fields the agent needs from it:

  - trainer: name, money, badges bitfield
  - location: zone id + parent zone (names from Ironmon's Black/White table),
    raw map position X/Y (1 per step; small tile coords indoors, larger world
    coords outdoors — compare deltas, use the zone id for the place)
  - party: PK5 decryption -> species, nickname, level, HP, status, moves/PP,
    stats, nature, ability, held item

Addresses are Pokémon White (US) = Black (US) + 0x20, from NDS-Ironmon-Tracker
`MemoryAddresses.lua`; the ones used here were checked against the live game
(party, Tepig Lv 6 HP 23/23, moves 33/39; money 4000 = US Action Replay
"Maximum Money" 0x0223CDAC + 0x20; zone 390 / parent 389 Nuvema Town).

Usage:
  python3 tools/gen5ram.py state [--pretty]
  python3 tools/gen5ram.py dump /tmp/ram.bin   # 4 MiB main RAM snapshot

Live test 2026-12-19: each step moves X/Y by 1 (left X-1, right X+1, down
Y+1, up Y-1); the house door switched zone 390 -> 389 (Nuvema Town) and back.
"""
import argparse
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

with open(os.path.join(HERE, "gen5data.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

SPECIES = DATA["species"]
MOVES = DATA["moves"]
LOCATIONS = DATA["locations"]
ITEMS = DATA.get("items", {})

RAM_BASE = 0x02000000
RAM_SIZE = 0x400000
PAGE = 0x10000

# --- Pokémon White (US) main-RAM addresses (Black + 0x20) --------------------
PARTY_COUNT = 0x022349D0     # u32
PARTY_MONS = 0x022349D4      # 6 x 220-byte PK5
PK5_SIZE = 220
PARTY_CAP = 6

PLAYER_NAME = 0x02234FD0     # 16 x UTF-16LE, 0xFFFF terminated
MONEY = 0x0223CDCC           # u32
BADGES = 0x0223CDD0          # u8 bitfield, bits 0..7 = Trio..Legend

# Bag: u32 slots = low16 item id | high16 count (live 2026-12-19: Poké Ball x5 at
# BAG_ITEMS after the Route 1 demo; Town Map 442 + Xtransceiver 621 at BAG_KEY)
BAG_ITEMS = 0x02233FCC       # ITEMS pocket
BAG_KEY = 0x022344A4         # KEY ITEMS pocket
BAG_TMHM = 0x022345F0
BAG_MEDICINE = 0x022347A4
BAG_BERRIES = 0x02234864
FACING = 0x0225221C          # u8 facing direction (Ironmon facingDirection)
REPEL_STEPS = 0x0223D6FD     # u8 repel steps left (Ironmon repelSteps)

ZONE_ID = 0x022592D2         # u16 zone header copy (own id)
PARENT_ZONE = 0x022592D4     # u16 parent zone
MAP_POS = 0x0224F92C         # u16 zone; X u16 at +6, Z u16 at +10, Y u16 at +14

MESSAGE_TEXT = 0x0225B044     # Legacy fixed buffer; use strbuf_pages() for active dialogue
MESSAGE_SIZE = 0x400

# Verified White (IRAO) pointer chains and event functions. Function pointers in
# RAM have the Thumb bit set; all constants here are normalized function addresses.
GAME_SYSTEM_GLOBAL = 0x02146268
SAVE_CONTROL = 0x02146188          # _pSaveControl, verified from the White ARM9 literal pool
GS_EVENT = 0x18
GS_FIELD_MAP = 0x20
FM_SUBSCREEN = 0x24
FM_MSG_BG = 0x28
FM_MMDL_SYS = 0x38
FM_PLAYER = 0x8C
FM_MAIN_STATE = 0xC0
FM_ZONE_ID = 0xD0
FM_LOCATION_ZONE = 0xD8
SUBSCREEN_CGEAR = 0x20
PLAYER_CORE = 0x04
CORE_MMDL = 0x1C
MMDL_SIZE = 0x100
MMDL_MAX = 64
STRBUF_MAGIC = 0xB6F8D2EC
SCRIPT_WORK_MAGIC = 0x3643F

EVENT_SCRIPT = 0x021588FC
EVENT_FIELD_MENU = 0x0215FD2C
EVENT_REPORT = 0x02161710
EVENT_SCRIPT_YES_NO = 0x021B00A4
EVENT_SCRIPT_MENU = 0x021B017C

WAIT_INFO_SYS = 0x021B04E0
WAIT_TALK_CLOSE = 0x021B0A80
WAIT_BALLOON = 0x021B0D0C
WAIT_PLAIN = 0x021B1010
WAIT_BG = 0x021B1260
WAIT_SP = 0x021B1444
WAIT_KEY_CURSOR = 0x021B1570
WAIT_KEY_DECIDE = 0x02159980
WAIT_KEY_ANY = 0x021599A4
WAIT_MENU = 0x0215A974
WAIT_MENU_CANCEL = 0x0215A9B0
WAIT_NAMES = {
    WAIT_INFO_SYS: "info_sys", WAIT_TALK_CLOSE: "talk_close",
    WAIT_BALLOON: "balloon", WAIT_PLAIN: "plain", WAIT_BG: "bg",
    WAIT_SP: "sp", WAIT_KEY_CURSOR: "key_cursor",
    WAIT_KEY_DECIDE: "key_decide", WAIT_KEY_ANY: "key_any",
    WAIT_MENU: "menu", WAIT_MENU_CANCEL: "menu_cancel",
}

BATTLE_STATUS = 0x021D07B8
BATTLE_EFFECT_GLOBAL = 0x0220AF40
BATTLE_SERVER_SELECT_COMMANDS = 0x021BACCC  # White (US), Thumb bit normalized
BATTLE_SERVER_WAIT_END = 0x021BB340  # White (US), Thumb bit normalized
BTL_CLIENT_STEP_GIVE_EXP = 0x021D2A40
BTLV_SCU_STEP_BALL_WINDOW_OPEN = 0x021EE408
BTLV_SCU_STEP_BALL_WINDOW_REFRESH = 0x021EE4D4
BTLV_SCU_STEP_BALL_WINDOW_CLOSE = 0x021EE564
BATTLE_SERVER_NAMES = {
    BATTLE_SERVER_SELECT_COMMANDS: "select_commands",
    BATTLE_SERVER_WAIT_END: "wait_end",
}
BATTLE_SCREENS = {
    0: "close", 1: "action", 2: "move", 3: "target",
    4: "choice", 5: "rotate", 6: "counter",
}
DIRECTIONS = {0: "up", 1: "down", 2: "left", 3: "right"}
FIELD_MENU_BUTTONS = {
    0: "Back", 1: "Pokédex", 2: "Bag", 3: "Pokémon",
    4: "Trainer", 5: "Save", 6: "Options",
}

# White IRAO ov068 choices and ARM9 0x0209DFC8 wait table, extracted from the ROM.
# Choice tuples are (row, value, label, (x, y, width, height)); initial scrollY = 0x18.
OPTION_TEXT_WAITS = (3, 1, -2, -4, 6)
OPTION_SCROLL_Y = 0x18
OPTION_CHOICES = {
    0: (0, 0, "SLOW", (112, 0, 48, 24)),
    1: (0, 1, "MID", (160, 0, 48, 24)),
    2: (0, 2, "FAST", (208, 0, 48, 24)),
    3: (1, 0, "ON", (112, 24, 72, 24)),
    4: (1, 1, "OFF", (184, 24, 72, 24)),
    5: (2, 0, "SHIFT", (112, 48, 72, 24)),
    6: (2, 1, "SET", (184, 48, 72, 24)),
}
OPTION_CONFIRM_RECT = (112, 168, 184, 192)
REPORT_STATES = [
    "LOCK_PLAYER", "CREATE", "PRINT_ASK", "WAIT_ASK", "YES_NO",
    "PRINT_SAVING", "WAIT_SAVING", "WAIT_REQUEST", "START_SAVE", "SAVE",
    "SAVED", "WAIT_SAVED_MSG", "WAIT_SAVED_SE", "FAILED", "WAIT_MESSAGE",
    "WAIT_KEY", "WAIT_KEY_TIMEOUT", "CANCEL", "DONE_CANCELED",
    "FINISH_SAVED", "DONE_SAVED",
]

BADGE_NAMES = ["Trio", "Basic", "Beetle", "Bolt", "Quake", "Jet", "Icicle", "Legend"]
# Legacy labels are unverified; proven state checks use status_raw.
STATUS = {0: "OK", 1: "PAR", 2: "SLP", 3: "FRZ", 4: "BRN", 5: "PSN"}
NATURES = [
    "Hardy", "Lonely", "Brave", "Adamant", "Naughty", "Bold", "Docile", "Relaxed", "Impish", "Lax",
    "Timid", "Hasty", "Serious", "Jolly", "Naive", "Modest", "Mild", "Quiet", "Bashful", "Rash",
    "Calm", "Gentle", "Sassy", "Careful", "Quirky",
]
BLOCK_ORDERS = (
    "ABCD", "ABDC", "ACBD", "ACDB", "ADBC", "ADCB", "BACD", "BADC",
    "BCAD", "BCDA", "BDAC", "BDCA", "CABD", "CADB", "CBAD", "CBDA",
    "CDAB", "CDBA", "DABC", "DACB", "DBAC", "DBCA", "DCAB", "DCBA",
)


def mcp_read_memory(address, size):
    """read_memory through the harness MCP server; returns bytes."""
    import mcp_client as mc

    res = mc._with_session(
        lambda: mc._rpc(
            "tools/call",
            {"name": "read_memory", "arguments": {"address": hex(address), "size": size}},
            session=mc._load_session(),
        )
    )
    texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
    if res.get("isError"):
        raise RuntimeError("read_memory failed: " + " ".join(texts)[:500])
    for text in texts:
        try:
            return bytes.fromhex(json.loads(text)["hex"])
        except (ValueError, KeyError, TypeError):
            continue
    raise RuntimeError("read_memory: unexpected reply: " + " ".join(texts)[:300])


class Ram:
    """Cached byte view of main RAM (64 KiB pages, read through MCP)."""

    def __init__(self, read=None):
        self._read = read or mcp_read_memory
        self._pages = {}

    def bytes(self, address, size):
        out = bytearray()
        pos, end = address, address + size
        while pos < end:
            page_start = pos & ~(PAGE - 1)
            page = self._pages.get(page_start)
            if page is None:
                page = self._read(page_start, PAGE)
                self._pages[page_start] = page
            off = pos - page_start
            n = min(end - pos, len(page) - off)
            if n <= 0:
                raise RuntimeError("short RAM read at " + hex(pos))
            out += page[off:off + n]
            pos += n
        return bytes(out)

    def u8(self, a):
        return self.bytes(a, 1)[0]

    def u16(self, a):
        return struct.unpack("<H", self.bytes(a, 2))[0]

    def u32(self, a):
        return struct.unpack("<I", self.bytes(a, 4))[0]

    def s16(self, a):
        return struct.unpack("<h", self.bytes(a, 2))[0]

    def s32(self, a):
        return struct.unpack("<i", self.bytes(a, 4))[0]


class DirectRam(Ram):
    """Uncached exact-size reads for low-latency position polling."""

    def bytes(self, address, size):
        return self._read(address, size)


def valid_ptr(address, size=4):
    return RAM_BASE <= address and address + size <= RAM_BASE + RAM_SIZE


def _block(ram, address, size):
    return ram.bytes(address, size) if valid_ptr(address, size) else None


def _function(address):
    return address & ~1


def _decrypt_words(raw, seed):
    """XOR u16 words with the Gen 4/5 LCRNG (advance, then XOR with seed>>16)."""
    words = struct.unpack("<%dH" % (len(raw) // 2), raw)
    out = []
    for word in words:
        seed = (seed * 0x41C64E6D + 0x6073) & 0xFFFFFFFF
        out.append(word ^ (seed >> 16))
    return out


def decode_mon(raw, slot):
    """Decrypt one 220-byte PK5 party slot; None when empty or invalid."""
    pid = struct.unpack_from("<I", raw, 0)[0]
    checksum = struct.unpack_from("<H", raw, 6)[0]
    if checksum == 0:
        return None
    words = _decrypt_words(raw[8:136], checksum)
    if sum(words) & 0xFFFF != checksum:
        return None
    plain = struct.pack("<64H", *words)
    order = BLOCK_ORDERS[((pid & 0x3E000) >> 13) % 24]
    blocks = {letter: plain[32 * i:32 * i + 32] for i, letter in enumerate(order)}
    A, B, C = blocks["A"], blocks["B"], blocks["C"]

    species = struct.unpack_from("<H", A, 0)[0]
    item = struct.unpack_from("<H", A, 2)[0]
    tid, sid = struct.unpack_from("<HH", A, 4)
    exp = struct.unpack_from("<H", A, 8)[0] | (struct.unpack_from("<H", A, 10)[0] << 16)
    friendship, ability = A[12], A[13]
    moves = list(struct.unpack_from("<4H", B, 0))
    pp = list(B[8:12])
    pp_ups = list(B[12:16])
    is_egg = (B[19] >> 6) & 1
    form, nature = B[24], B[25]
    nickname = C[:22].decode("utf-16le", "replace").split("\uffff")[0].split("\x00")[0]

    stats = _decrypt_words(raw[0x88:0x88 + 84], pid)
    status_id = stats[0] | (stats[1] << 16)
    level, cur_hp, max_hp = stats[2], stats[3], stats[4]
    atk, defense, speed, sp_atk, sp_def = stats[5:10]

    move_list = []
    for i, move_id in enumerate(moves):
        if not move_id:
            continue
        info = MOVES.get(str(move_id), {})
        base_pp = info.get("pp")
        max_pp = None
        if base_pp and str(base_pp).isdigit():
            base_pp = int(base_pp)
            max_pp = base_pp + min(pp_ups[i], 3) * base_pp * 20 // 100
        move_list.append({
            "id": move_id,
            "name": info.get("name", f"move {move_id}"),
            "slot": i,
            "base_pp": base_pp,
            "pp": pp[i],
            "max_pp": max_pp,
        })

    return {
        "slot": slot,
        "species_id": species,
        "species": SPECIES.get(str(species), f"#{species}"),
        "nickname": nickname,
        "level": level,
        "hp": cur_hp,
        "max_hp": max_hp,
        "status_raw": status_id,
        "status": STATUS.get(status_id, str(status_id)),
        "nature": NATURES[nature] if 0 <= nature < len(NATURES) else nature,
        "pp_ups": pp_ups,
        "moves": move_list,
        "stats": {"atk": atk, "def": defense, "spa": sp_atk, "spd": sp_def, "spe": speed},
        "item_id": item or None,
        "ability_id": ability or None,
        "friendship": friendship,
        "is_egg": bool(is_egg),
        "form": form,
        "pid": f"{pid:08X}",
        "tid": tid,
        "sid": sid,
        "exp": exp,
    }


def message(ram=None):
    """Dialogue text pages currently in the message buffer (empty list if none)."""
    ram = ram or Ram()
    raw = ram.bytes(MESSAGE_TEXT, MESSAGE_SIZE).decode("utf-16le", "replace")
    if "\uffff" in raw:
        raw = raw.split("\uffff")[0]
    raw = "".join(
        ch for ch in raw
        if ch >= " " and ord(ch) < 0xA000 and not (0xE000 <= ord(ch) <= 0xF8FF)
    )
    pages = [p.replace("\ufeff", "").strip() for p in raw.split("\ufffe")]
    return [p for p in pages if p]


def _pocket(ram, addr, slots):
    out = []
    values = struct.unpack("<%dI" % slots, ram.bytes(addr, slots * 4))
    for value in values:
        item_id, count = value & 0xFFFF, value >> 16
        if not item_id or item_id > 800 or not 0 < count <= 999:
            continue
        out.append({"id": item_id, "name": ITEMS.get(str(item_id), f"item {item_id}"), "count": count})
    return out


def bag(ram=None):
    """All five save-block pockets (u32 = item id | count << 16)."""
    ram = ram or Ram()
    return {
        "items": _pocket(ram, BAG_ITEMS, 310),
        "key_items": _pocket(ram, BAG_KEY, 83),
        "tmhm": _pocket(ram, BAG_TMHM, 109),
        "medicine": _pocket(ram, BAG_MEDICINE, 48),
        "berries": _pocket(ram, BAG_BERRIES, 64),
    }


def option_touch(index):
    """Native bottom-screen center of an ov068 choice in its initial layout."""
    _row, _value, _label, (x, y, w, h) = OPTION_CHOICES[index]
    return x + w // 2, OPTION_SCROLL_Y + y + h // 2


def option_confirm_touch():
    left, top, right, bottom = OPTION_CONFIRM_RECT
    return (left + right) // 2, (top + bottom) // 2


def options(ram=None):
    """Live Config from save block 0x1B, or None when its pointer chain is invalid."""
    ram = ram or Ram()

    def word(address):
        return ram.u32(address) if valid_ptr(address) else 0

    save_control = word(SAVE_CONTROL)
    main_save = word(save_control + 0x10)
    table = word(main_save + 0x2C)
    svwk = word(main_save + 0x34)
    layout = word(table + 0x14)
    if not all((save_control, main_save, table, svwk, layout)):
        return None
    entry = layout + 0x1B * 12
    if word(entry) != 0x1B or word(entry + 4) != 0x68:
        return None
    address = svwk + word(entry + 8)
    raw = _block(ram, address, 4)
    if raw is None:
        return None
    bits, reserved = struct.unpack("<HH", raw)
    return {
        "text_speed": bits & 0xF,
        "sound_mode": (bits >> 4) & 3,
        "battle_style": (bits >> 6) & 1,
        "battle_scene": (bits >> 7) & 1,
        "text_language": (bits >> 8) & 1,
        "button_mode": (bits >> 9) & 1,
        "battle_flag": (bits >> 10) & 1,
        "window_frame": (bits >> 11) & 0x1F,
        "reserved": reserved,
    }


# --- Typed field/script readers (pointer-based; no stale dialogue address) ---


def game_system(ram=None):
    """Decode GameSystem and its current FieldMap, or None outside the field."""
    ram = ram or Ram()
    gs = ram.u32(GAME_SYSTEM_GLOBAL)
    raw = _block(ram, gs, 0x24)
    if raw is None:
        return None
    event = struct.unpack_from("<I", raw, GS_EVENT)[0]
    field_map = struct.unpack_from("<I", raw, GS_FIELD_MAP)[0]
    out = {
        "address": gs, "event": event, "field_map": field_map,
        "parent_zone": ram.u16(PARENT_ZONE), "zone": None,
        "main_state": None, "player": 0, "mmdl_sys": 0,
        "subscreen": 0, "msg_bg": 0,
    }
    raw = _block(ram, field_map, 0xE0)
    if raw is None:
        return out
    zone = struct.unpack_from("<H", raw, FM_LOCATION_ZONE)[0]
    if not zone or zone == 0xFFFF:
        zone = struct.unpack_from("<H", raw, FM_ZONE_ID)[0]
    out.update({
        "zone": zone,
        "main_state": struct.unpack_from("<i", raw, FM_MAIN_STATE)[0],
        "subscreen": struct.unpack_from("<I", raw, FM_SUBSCREEN)[0],
        "msg_bg": struct.unpack_from("<I", raw, FM_MSG_BG)[0],
        "mmdl_sys": struct.unpack_from("<I", raw, FM_MMDL_SYS)[0],
        "player": struct.unpack_from("<I", raw, FM_PLAYER)[0],
    })
    return out


def decode_model(raw, address=0):
    """Decode the verified first 0x50 bytes of an Mmdl field model."""
    if len(raw) < 0x50:
        return None
    grid_x, grid_y, grid_z = struct.unpack_from("<hhh", raw, 0x3C)
    pos_x, pos_y, pos_z = struct.unpack_from("<iii", raw, 0x44)
    return {
        "address": address,
        "status": struct.unpack_from("<I", raw, 0)[0],
        "object_id": struct.unpack_from("<H", raw, 0x08)[0],
        "zone": struct.unpack_from("<H", raw, 0x0A)[0],
        "object_code": struct.unpack_from("<H", raw, 0x0C)[0],
        "event_type": struct.unpack_from("<H", raw, 0x10)[0],
        "event_flag": struct.unpack_from("<H", raw, 0x12)[0],
        "event_id": struct.unpack_from("<H", raw, 0x14)[0],
        "dir_disp": struct.unpack_from("<H", raw, 0x18)[0],
        "facing": DIRECTIONS.get(struct.unpack_from("<H", raw, 0x18)[0], "unknown"),
        "x": grid_x, "height": grid_y, "y": grid_z,
        "pos_fx": [pos_x, pos_y, pos_z],
    }


def player_model(ram, field):
    player = field.get("player", 0)
    raw = _block(ram, player, 0x08)
    if raw is None:
        return None
    core = struct.unpack_from("<I", raw, PLAYER_CORE)[0]
    raw = _block(ram, core, 0x20)
    if raw is None:
        return None
    mmdl = struct.unpack_from("<I", raw, CORE_MMDL)[0]
    raw = _block(ram, mmdl, 0x50)
    return decode_model(raw, mmdl) if raw is not None else None


def field_models(ram, field):
    """Active, visible models in the current zone, including the player."""
    sys = field.get("mmdl_sys", 0)
    raw = _block(ram, sys, 0x1C)
    if raw is None:
        return []
    maximum = struct.unpack_from("<H", raw, 0x04)[0]
    buf = struct.unpack_from("<I", raw, 0x18)[0]
    count = min(maximum, MMDL_MAX)
    if not count:
        return []
    raw = _block(ram, buf, count * MMDL_SIZE)
    if raw is None:
        return []
    out = []
    for i in range(count):
        address = buf + i * MMDL_SIZE
        mon = decode_model(raw[i * MMDL_SIZE:(i + 1) * MMDL_SIZE], address)
        if not mon or not mon["status"] & 1 or mon["status"] & 4:
            continue
        if mon["object_id"] == 255 or mon["zone"] == field.get("zone"):
            out.append(mon)
    return out


def position(ram=None):
    """Current tile from the live player Mmdl, not the legacy fixed location."""
    ram = ram or DirectRam()
    field = game_system(ram)
    if not field:
        return None
    mon = player_model(ram, field)
    if not mon:
        return None
    zone = field.get("zone") or mon["zone"]
    return {
        "zone": zone, "zone_name": LOCATIONS.get(str(zone)),
        "parent_zone": field.get("parent_zone"),
        "x": mon["x"], "y": mon["y"], "height": mon["height"],
        "facing": mon["facing"], "dir_disp": mon["dir_disp"],
        "pos_fx": mon["pos_fx"],
    }


def decode_strbuf(raw):
    """Decode one Strbuf into text pages; control tags never become OCR input."""
    if len(raw) < 8:
        return []
    capacity, length, magic = struct.unpack_from("<HHI", raw, 0)
    if magic != STRBUF_MAGIC or length > capacity or length > 0x1000:
        return []
    if len(raw) < 8 + length * 2:
        return []
    units = struct.unpack_from("<%dH" % length, raw, 8)
    pages, chars = [], []

    def finish():
        text = "".join(chars).strip()
        text = "\n".join(line.strip() for line in text.splitlines()).strip()
        if text:
            pages.append(text)

    i = 0
    while i < length:
        code = units[i]
        if code == 0xFFFF:
            break
        if code == 0xF000:
            if i + 2 >= length:
                break
            group = (units[i + 1] >> 8) & 0xFF
            kind = units[i + 1] & 0xFF
            end = i + 3 + units[i + 2]
            if end > length:
                break
            if group == 0xBE and kind in (0, 1, 8):
                finish()
                chars = []
            i = end
            continue
        if code == 0xFFFE:
            chars.append("\n")
        elif code >= 0x20 and code < 0xF000 and not (0xD800 <= code <= 0xDFFF) and not (0xE000 <= code <= 0xF8FF):
            chars.append(chr(code))
        i += 1
    finish()
    return pages


def strbuf_pages(ram, address):
    head = _block(ram, address, 8)
    if head is None:
        return []
    _capacity, length, magic = struct.unpack("<HHI", head)
    if magic != STRBUF_MAGIC or length > 0x1000:
        return []
    raw = _block(ram, address + 8, length * 2)
    return decode_strbuf(head + raw) if raw is not None else []


def print_state(ram, address):
    raw = _block(ram, address, 0x24)
    if raw is None:
        return None
    state, wait_kind = struct.unpack_from("<II", raw, 0)
    if state > 2:
        return None
    return {
        "state": state, "wait_kind": wait_kind,
        "cursor": struct.unpack_from("<I", raw, 0x14)[0],
        "flags": raw[0x22],
    }


def event_chain(ram, field):
    """Current GameEvent and its parents, with validated owner pointers."""
    out = []
    address = field.get("event", 0)
    seen = set()
    while valid_ptr(address, 0x14) and address not in seen and len(out) < 8:
        seen.add(address)
        raw = ram.bytes(address, 0x14)
        parent, func, seq, work, owner = struct.unpack("<IIIII", raw)
        if owner != field["address"]:
            break
        out.append({
            "address": address, "parent": parent, "func": _function(func),
            "seq": seq, "work": work,
        })
        address = parent
    return out


def script_from_event(ram, event):
    if event["func"] != EVENT_SCRIPT or not valid_ptr(event["work"], 8):
        return None
    work = ram.bytes(event["work"], 8)
    script_work, script_sys = struct.unpack("<II", work)
    sw = _block(ram, script_work, 0x14C)
    ss = _block(ram, script_sys, 0x18)
    if sw is None or ss is None or struct.unpack_from("<I", sw, 0)[0] != SCRIPT_WORK_MAGIC:
        return None
    vm_count = ss[2]
    if not 1 <= vm_count <= 3:
        return None
    vm = struct.unpack_from("<I", ss, 4)[0]
    vr = _block(ram, vm, 0x30)
    if vr is None:
        return None
    cmd = struct.unpack_from("<I", vr, 0x20)[0]
    cr = _block(ram, cmd, 0x24)
    common = struct.unpack_from("<I", cr, 0x20)[0] if cr is not None else 0
    common_raw = _block(ram, common, 0x110)
    return {
        "event": event["address"], "script_work": script_work,
        "script_sys": script_sys, "script_id": struct.unpack_from("<H", sw, 4)[0],
        "target_object": struct.unpack_from("<I", sw, 8)[0],
        "msg_buffer": struct.unpack_from("<I", sw, 0x30)[0],
        "vm": vm, "vm_state": vr[0x0D],
        "wait": _function(struct.unpack_from("<I", vr, 0x10)[0]),
        "wait_name": WAIT_NAMES.get(_function(struct.unpack_from("<I", vr, 0x10)[0]), "unknown"),
        "pc": struct.unpack_from("<I", vr, 0x14)[0],
        "cmd_work": cmd, "common": common,
        "msg_window": struct.unpack_from("<I", common_raw, 0xFC)[0] if common_raw else 0,
        "menu": struct.unpack_from("<I", common_raw, 0x50)[0] if common_raw else 0,
        "window_state": common_raw[0x104] if common_raw else 0,
        "window_kind": common_raw[0x105] if common_raw else 0,
    }


def dialogue_from_script(ram, script, field):
    """Typed dialogue state for all verified field script window waits."""
    wait = script["wait"]
    if wait not in WAIT_NAMES or wait in (WAIT_MENU, WAIT_MENU_CANCEL):
        return None
    out = {
        "kind": "dialogue", "awaiting": "animation",
        "wait": script["wait_name"], "script_id": script["script_id"],
        "pages": [], "text": "", "print_state": None,
    }
    window = script["msg_window"]
    str_address = script["msg_buffer"]
    printer = 0
    window_state = None

    if wait == WAIT_BALLOON:
        raw = _block(ram, window, 0x34)
        if raw is not None:
            index = raw[1]
            talk_sys = struct.unpack_from("<I", raw, 8)[0]
            if index < 3 and valid_ptr(talk_sys, 0x18):
                talk = talk_sys + 0x18 + index * 0x64
                tr = _block(ram, talk, 0x64)
                if tr is not None:
                    window_state = struct.unpack_from("<H", tr, 0)[0]
                    printer = struct.unpack_from("<I", tr, 8)[0]
                    str_address = struct.unpack_from("<I", tr, 0x14)[0] or str_address
    elif wait in (WAIT_INFO_SYS, WAIT_PLAIN):
        size, stream_off, str_off = (0x20, 0x04, 0x10) if wait == WAIT_INFO_SYS else (0x2C, 0x1C, 0x08)
        raw = _block(ram, window, size)
        if raw is not None:
            stream = struct.unpack_from("<I", raw, stream_off)[0]
            sr = _block(ram, stream, 0x0C)
            if sr is not None:
                printer = struct.unpack_from("<I", sr, 4)[0]
            if wait == WAIT_INFO_SYS:
                str_address = struct.unpack_from("<I", raw, str_off)[0] or str_address
    elif wait == WAIT_BG:
        raw = _block(ram, window, 0x34)
        if raw is not None:
            seq = struct.unpack_from("<I", raw, 0x18)[0]
            out["awaiting"] = "a" if seq in (2, 3, 5) else "animation"
            out["window_seq"] = seq
            str_address = struct.unpack_from("<I", raw, 0x10)[0] or str_address
    elif wait == WAIT_SP:
        out["awaiting"] = "a"
    elif wait in (WAIT_KEY_CURSOR, WAIT_KEY_DECIDE, WAIT_KEY_ANY):
        out["awaiting"] = "a"
    elif wait == WAIT_TALK_CLOSE:
        out["awaiting"] = "animation"

    if printer:
        ps = print_state(ram, printer)
        out["print_state"] = ps
        if ps:
            out["awaiting"] = {0: "printing", 1: "a", 2: "animation"}[ps["state"]]
            if ps["state"] == 1 and field.get("msg_bg") and ram.u8(field["msg_bg"] + 0x160):
                out["awaiting"] = "animation"
    if window_state is not None:
        out["window_state"] = window_state
    pages = strbuf_pages(ram, str_address) if str_address else []
    out["pages"] = pages
    out["text"] = "\n".join(pages)
    return out


def _script_menu(ram, address, yes_no=False):
    raw = _block(ram, address, 0x14)
    if raw is None:
        return None
    items = struct.unpack_from("<I", raw, 0x0C)[0]
    menu_list = struct.unpack_from("<I", raw, 0x10)[0]
    lr = _block(ram, menu_list, 0x50)
    if lr is None:
        return None
    count = struct.unpack_from("<H", lr, 0x10)[0]
    if not 1 <= count <= 32:
        return None
    scroll, row = struct.unpack_from("<HH", lr, 0x40)
    cursor = scroll + row
    if cursor >= count:
        return None
    entries = []
    for i in range(count):
        er = _block(ram, items + i * 8, 8)
        if er is None:
            return None
        text, value = struct.unpack("<II", er)
        pages = strbuf_pages(ram, text)
        label = " ".join(pages).replace("\n", " ") or ("Yes" if yes_no and i == 0 else "No" if yes_no else str(value))
        entry_id = ("option:yes" if i == 0 else "option:no") if yes_no else "menu:%d" % value
        entries.append({"id": entry_id, "label": label, "value": value, "index": i})
    return {
        "awaiting": "choice", "entries": entries, "cursor": cursor,
        "cancelable": not bool(lr[0x4A]),
    }


def script_menu_from_event(ram, event, yes_no=False):
    kind = "yes_no" if yes_no else "menu"
    out = {"kind": kind, "awaiting": "animation", "entries": [], "cursor": None}
    if yes_no:
        raw = _block(ram, event["work"], 0x0C)
        menu = struct.unpack_from("<I", raw, 8)[0] if raw is not None else 0
    else:
        raw = _block(ram, event["work"], 8)
        cmd = struct.unpack_from("<I", raw, 0)[0] if raw is not None else 0
        cr = _block(ram, cmd, 0x24)
        common = struct.unpack_from("<I", cr, 0x20)[0] if cr is not None else 0
        common_raw = _block(ram, common, 0x110)
        menu = struct.unpack_from("<I", common_raw, 0x50)[0] if common_raw else 0
    if event["seq"] != 2 or not menu:
        return out
    decoded = _script_menu(ram, menu, yes_no)
    return dict(out, **decoded) if decoded else out


def field_menu(ram, field):
    """X menu through FieldMap -> FieldSubscreen -> FieldMenu."""
    subscreen = field.get("subscreen", 0)
    sr = _block(ram, subscreen, 0x24)
    if sr is None or struct.unpack_from("<I", sr, 0)[0] != 1:
        return None
    menu = struct.unpack_from("<I", sr, SUBSCREEN_CGEAR)[0]
    raw = _block(ram, menu, 0x138)
    if raw is None or struct.unpack_from("<I", raw, 4)[0] != field["field_map"]:
        return None
    state = struct.unpack_from("<i", raw, 0x0C)[0]
    zone = struct.unpack_from("<H", raw, 0x1C)[0]
    if not 0 <= state <= 10 or zone != field.get("zone"):
        return None
    col, row, layout = raw[0x1E], raw[0x1F], raw[0x21]
    entries = []
    for slot in range(7):
        off = 0x34 + slot * 0x1C
        in_use, button = struct.unpack_from("<I4xI", raw, off)
        if in_use not in (0, 1) or (in_use and button > 7):
            return None
        if not in_use:
            continue
        entries.append({
            "id": "back" if button == 0 else "button:%d" % button,
            "label": FIELD_MENU_BUTTONS.get(button, str(button)),
            "button_id": button, "slot": slot,
            "col": slot % 2, "row": slot // 2,
        })
    if not entries:
        return None
    selected = row * 2 + col
    chosen = struct.unpack_from("<I", raw, 0x30)[0]
    return {
        "kind": "field_menu", "awaiting": "choice" if state == 3 else "animation",
        "state": state, "layout": layout, "cursor": selected if selected < 7 else None,
        "key_cursor_active": struct.unpack_from("<I", raw, 0x2C)[0],
        "chosen_button": chosen if state in (5, 6, 8) and chosen <= 6 else None,
        "entries": entries,
    }


def report_from_event(ram, event, field):
    raw = _block(ram, event["work"], 0x1C)
    if raw is None or event["seq"] >= len(REPORT_STATES):
        return None
    if struct.unpack_from("<I", raw, 4)[0] != field["address"] or struct.unpack_from("<I", raw, 8)[0] != field["field_map"]:
        return None
    seq = event["seq"]
    sr = _block(ram, field.get("subscreen", 0), 0x24)
    mode = struct.unpack_from("<I", sr, 0)[0] if sr is not None else -1
    out = {
        "kind": "save" if mode == 7 else "report", "awaiting": "animation",
        "state": seq, "state_name": REPORT_STATES[seq],
        "pages": [], "text": "", "entries": [], "cursor": None,
        "print_state": None,
    }
    res = struct.unpack_from("<I", raw, 0x18)[0]
    rr = _block(ram, res, 0x50)
    if rr is not None:
        printer = struct.unpack_from("<I", rr, 0x10)[0]
        out["print_state"] = print_state(ram, printer) if printer else None
        pages = strbuf_pages(ram, struct.unpack_from("<I", rr, 0x18)[0])
        out["pages"] = pages
        out["text"] = "\n".join(pages)
        if seq == 4:
            task_menu = struct.unpack_from("<I", rr, 0x40)[0]
            tr = _block(ram, task_menu, 0x38)
            if tr is not None and tr[0x24] == 2 and tr[0] < 2:
                labels = []
                for off in (0x24, 0x30):
                    pages = strbuf_pages(ram, struct.unpack_from("<I", rr, off)[0])
                    labels.append(" ".join(pages).replace("\n", " "))
                out.update({
                    "awaiting": "choice", "cursor": tr[0],
                    "entries": [
                        {"id": "option:yes", "label": labels[0] or "Yes", "value": 0, "index": 0},
                        {"id": "option:no", "label": labels[1] or "No", "value": 1, "index": 1},
                    ],
                    "deciding": bool(struct.unpack_from("<I", tr, 0x0C)[0]),
                })
    if out["awaiting"] == "animation" and out["print_state"]:
        out["awaiting"] = {0: "printing", 1: "a", 2: "animation"}[out["print_state"]["state"]]
    if seq in (15, 16):
        out["awaiting"] = "a"
    return out


def _battle_chain(ram):
    """Validated White battle objects; heap addresses are never hardcoded."""
    effect = ram.u32(BATTLE_EFFECT_GLOBAL)
    effect_raw = _block(ram, effect, 0x1F0)
    if effect_raw is None:
        return None
    main = struct.unpack_from("<I", effect_raw, 0x1E4)[0]
    main_raw = _block(ram, main, 0x474)
    if main_raw is None:
        return None
    core = struct.unpack_from("<I", main_raw, 0x04)[0]
    core_raw = _block(ram, core, 0x188)
    if core_raw is None:
        return None
    aux = struct.unpack_from("<I", core_raw, 0x180)[0]
    aux_raw = _block(ram, aux, 0xB4)
    if aux_raw is None:
        return None
    inp = struct.unpack_from("<I", aux_raw, 0xB0)[0]
    input_raw = _block(ram, inp, 0x2E0)
    if input_raw is None:
        return None
    if (struct.unpack_from("<I", aux_raw, 0x9C)[0] != core or
            struct.unpack_from("<I", aux_raw, 0xA0)[0] != main or
            struct.unpack_from("<i", input_raw, 0x58)[0] not in BATTLE_SCREENS):
        return None
    return {
        "effect": effect, "effect_raw": effect_raw, "main": main, "main_raw": main_raw,
        "core": core, "core_raw": core_raw, "aux": aux, "aux_raw": aux_raw,
        "input": inp, "input_raw": input_raw,
    }


def _battle_pokemon(ram, address, client, slot):
    raw = _block(ram, address, 0x1F8)
    if raw is None:
        return None
    mon = struct.unpack_from("<I", raw, 0)[0]
    species = struct.unpack_from("<H", raw, 0x0C)[0]
    max_hp, hp = struct.unpack_from("<HH", raw, 0x0E)
    level, party_index = raw[0x18], raw[0x19]
    move_count = raw[0x140]
    if (not valid_ptr(mon, 220) or not 0 < species <= 649 or level > 100 or
            max_hp > 4095 or hp > max_hp or move_count > 4):
        return None
    moves = []
    for i in range(4):
        off = 0x104 + i * 14
        move_id = struct.unpack_from("<H", raw, off)[0]
        info = MOVES.get(str(move_id), {})
        moves.append({
            "id": move_id, "name": info.get("name", "move %d" % move_id),
            "pp": raw[off + 2], "max_pp": raw[off + 3],
        })
    return {
        "address": address, "client": client, "slot": slot,
        "species_id": species, "species": SPECIES.get(str(species), "#%d" % species),
        "level": level, "hp": hp, "max_hp": max_hp, "party_index": party_index,
        "moves": moves, "move_count": move_count,
        "active": False, "choosing": False, "view_pos": None,
    }


def _battle_client_state(ram, main_raw, core):
    """The local client's command sequence, validated by its view pointer."""
    for client in range(4):
        address = struct.unpack_from("<I", main_raw, 0x10 + client * 4)[0]
        raw = _block(ram, address, 0x1B8)
        if raw is None or struct.unpack_from("<I", raw, 0x54)[0] != core:
            continue
        return {
            "client": client, "kind": raw[0x1A7],
            "step": _function(struct.unpack_from("<I", raw, 0xC8)[0]),
            "step_state": struct.unpack_from("<i", raw, 0xCC)[0],
            "sub": _function(struct.unpack_from("<I", raw, 0xD0)[0]),
            "sub_state": struct.unpack_from("<I", raw, 0xD4)[0],
            "sequence": _function(struct.unpack_from("<I", raw, 0x17C)[0]),
            "sequence_code": struct.unpack_from("<I", raw, 0x178)[0],
            "sequence_state": struct.unpack_from("<i", raw, 0x180)[0],
            "slot_index": raw[0x11D], "slots_done": raw[0x11F],
            "step_phase": raw[0x1A8], "flags": raw[0x1B2],
        }
    return None


def _ball_window_state(scu_raw):
    pre = _function(struct.unpack_from("<I", scu_raw, 0xE0)[0])
    main = _function(struct.unpack_from("<I", scu_raw, 0xE4)[0])
    return {
        "pre": pre, "main": main,
        "state": struct.unpack_from("<i", scu_raw, 0xEC)[0],
        # UpdateBallWindow* returns true and accepts A/B once both callbacks clear.
        "ready": pre == 0 and main == 0,
    }


def battle_state(ram=None, status=None):
    """Typed battle menus, combatants and message state from live RAM only."""
    ram = ram or Ram()
    status = ram.u16(BATTLE_STATUS) if status is None else status
    if status not in (0x2100, 0x2101):
        return None
    chain = _battle_chain(ram)
    if chain is None:
        return {"kind": "battle_unknown", "awaiting": "animation", "entries": [],
                "battle_status": status, "error": "invalid battle pointer chain"}
    main_raw, core_raw = chain["main_raw"], chain["core_raw"]
    aux_raw, input_raw = chain["aux_raw"], chain["input_raw"]
    screen = struct.unpack_from("<i", input_raw, 0x58)[0]
    flags, flags2 = struct.unpack_from("<II", input_raw, 0x68)
    pending = struct.unpack_from("<i", input_raw, 0x70)[0]
    busy = bool(flags & 1)
    input_locked = bool(flags & 0x80000000)
    input_enabled = bool(flags2 & 1)
    stable = not busy and not input_locked and input_enabled and pending == -1
    cursor_visible_ptr = struct.unpack_from("<I", input_raw, 0x274)[0]
    cursor_visible = ram.u8(cursor_visible_ptr) if valid_ptr(cursor_visible_ptr, 1) else None

    own_client = main_raw[0x46C]
    server = struct.unpack_from("<I", main_raw, 0x08)[0]
    server_raw = _block(ram, server, 0xF0)
    server_handler = _function(struct.unpack_from("<I", server_raw, 0)[0]) if server_raw is not None else 0
    server_step = struct.unpack_from("<i", server_raw, 4)[0] if server_raw is not None else None
    quit_state = server_raw[0xED] if server_raw is not None else None
    wait_end = server_handler == BATTLE_SERVER_WAIT_END and quit_state != 2
    flow_result = struct.unpack_from("<i", server_raw, 0x48)[0] if server_raw is not None else None
    reply_wait = (server_handler == BATTLE_SERVER_SELECT_COMMANDS and quit_state != 2
                  and server_step in (1, 3, 4, 7))
    effect_raw = chain["effect_raw"]
    effect_busy = bool(struct.unpack_from("<I", effect_raw, 0x1E8)[0] or
                       struct.unpack_from("<I", effect_raw, 0x1EC)[0] & 0x3FFFF)
    side_raw = _block(ram, chain["main"] + 0xC8, 0xE8)
    pokemon = []
    if side_raw is not None and struct.unpack_from("<I", side_raw, 0)[0] == chain["main"]:
        for client in range(4):
            slot_base = 4 + client * 0x1C
            count = side_raw[slot_base + 0x18]
            if count > 6:
                continue
            for slot in range(count):
                address = struct.unpack_from("<I", side_raw, slot_base + slot * 4)[0]
                mon = _battle_pokemon(ram, address, client, slot)
                if mon:
                    mon["team"] = "player" if (client & 1) == (own_client & 1) else "enemy"
                    mon["id"] = "%s:%d" % (mon["team"], slot)
                    pokemon.append(mon)

    scu = struct.unpack_from("<I", core_raw, 0x17C)[0]
    scu_raw = _block(ram, scu, 0x180)
    active = {}
    if scu_raw is not None:
        for i in range(6):
            off = 0x48 + i * 12
            address = struct.unpack_from("<I", scu_raw, off)[0]
            if scu_raw[off + 11] and valid_ptr(address, 0x1F8):
                active[address] = scu_raw[off + 9]
    choosing = struct.unpack_from("<I", aux_raw, 0x6C)[0]
    by_address = {}
    for mon in pokemon:
        by_address[mon["address"]] = mon
        if mon["address"] in active:
            mon["active"] = True
            mon["view_pos"] = active[mon["address"]]
        mon["choosing"] = mon["address"] == choosing
    current = by_address.get(choosing)

    entries = []
    if screen == 1:
        for i, label in enumerate(("Fight", "Bag", "Pokémon", "Run")):
            entries.append({"id": "battle:" + label.lower(), "index": i, "label": label,
                            "enabled": input_raw[0x25A + i] == 1})
    elif screen == 2:
        for i in range(4):
            move_id = struct.unpack_from("<H", input_raw, 0x26C + i * 2)[0]
            info = MOVES.get(str(move_id), {})
            move = current["moves"][i] if current and current["moves"][i]["id"] == move_id else None
            entries.append({
                "id": "move:%d" % i, "index": i, "move_id": move_id,
                "label": info.get("name", "move %d" % move_id),
                "pp": move["pp"] if move else None, "max_pp": move["max_pp"] if move else None,
                "enabled": bool(move_id) and input_raw[0x25A + i] == 1,
            })
        entries.append({"id": "battle:back", "index": 4, "label": "Back",
                        "enabled": input_raw[0x25E] == 1})
    elif screen == 3:
        count = aux_raw[0x80] or aux_raw[0x81]
        if count <= 6:
            for i in range(count):
                view_pos = aux_raw[0x83 + i]
                target = next((m for m in pokemon if m.get("view_pos") == view_pos), None)
                entries.append({
                    "id": "target:%d" % view_pos, "index": i, "view_pos": view_pos,
                    "label": target["species"] if target else "position %d" % view_pos,
                    "hp": target["hp"] if target else None, "max_hp": target["max_hp"] if target else None,
                    "enabled": True,
                })
    elif screen == 4:
        for i, label in enumerate(("Yes", "No")):
            entries.append({"id": "option:" + label.lower(), "index": i, "label": label,
                            "enabled": input_raw[0x25A + i] == 1})

    action = None
    action_ptr = struct.unpack_from("<I", aux_raw, 0x70)[0]
    if valid_ptr(action_ptr, 4):
        raw_action = ram.u32(action_ptr)
        move_id = (raw_action >> 7) & 0xFFFF
        action = {
            "raw": raw_action, "kind": raw_action & 0xF,
            "target_pos": (raw_action >> 4) & 7, "move_id": move_id,
            "move": MOVES.get(str(move_id), {}).get("name") if move_id else None,
            "slot_flag": bool((raw_action >> 26) & 1),
        }

    msg_step = scu_raw[0x13F] if scu_raw is not None else None
    stream = struct.unpack_from("<I", scu_raw, 0x30)[0] if scu_raw is not None else 0
    stream_state = struct.unpack_from("<I", scu_raw, 0x144)[0] if scu_raw is not None else None
    if valid_ptr(stream, 8):
        stream_state = ram.u32(stream)
    message_active = screen == 0 and (stream != 0 or (msg_step is not None and msg_step < 7))
    client = _battle_client_state(ram, main_raw, chain["core"])
    level_up = None
    ball_window = None
    if client and client["sequence"] == BTL_CLIENT_STEP_GIVE_EXP and 8 <= client["sequence_state"] <= 10:
        ball_window = _ball_window_state(scu_raw) if scu_raw is not None else {"ready": False}
        level_up = {"state": client["sequence_state"], "window": ball_window}
    pages = strbuf_pages(ram, struct.unpack_from("<I", core_raw, 0xAC)[0]) if message_active or screen in (1, 2, 3, 4, 5) else []
    if screen in (1, 2, 3, 4, 5):
        kind = "battle_" + BATTLE_SCREENS[screen]
        awaiting = "choice" if stable else "animation"
    elif screen == 6:
        kind, awaiting = "battle_counter", "choice" if stable else "animation"
    elif screen == 0 and level_up is not None:
        kind = "battle_level_up"
        ready = client["sequence_state"] == 8 or ball_window.get("ready", False)
        awaiting = "a" if ready else "animation"
    elif screen == 0 and wait_end:
        kind = "battle_end"
        awaiting = "a" if server_step == 0 else "animation"
    elif message_active:
        kind = "battle_message"
        if msg_step == 3 or (msg_step == 2 and stream_state == 1):
            awaiting = "a"
        elif stream and stream_state == 0:
            awaiting = "printing"
        else:
            awaiting = "animation"
    elif screen == 0 and reply_wait:
        kind, awaiting = "battle_reply_wait", "animation"
    else:
        kind, awaiting = "battle_animation", "animation"
    return {
        "kind": kind, "awaiting": awaiting, "entries": entries,
        "battle_status": status, "screen": screen, "screen_name": BATTLE_SCREENS[screen],
        "busy": busy, "input_enabled": input_enabled, "input_locked": input_locked,
        "pending": pending, "cursor": (flags >> 5) & 0xF,
        "previous_cursor": (flags >> 9) & 0xF,
        "cursor_visible": None if cursor_visible is None else bool(cursor_visible),
        "slot_index": (flags >> 19) & 3, "choice_made": bool(flags2 & 2),
        "battle_pos": struct.unpack_from("<i", input_raw, 0x278)[0],
        "party_index": struct.unpack_from("<i", input_raw, 0x27C)[0],
        "own_client": own_client, "outcome": struct.unpack_from("<I", main_raw, 0x444)[0],
        "effect_busy": effect_busy, "server_handler": server_handler,
        "server_handler_name": BATTLE_SERVER_NAMES.get(server_handler),
        "server_step": server_step, "quit_state": quit_state,
        "flow_result": flow_result, "reply_wait": reply_wait,
        "pokemon": pokemon, "active_pokemon": [m for m in pokemon if m["active"]],
        "current_pokemon": current, "action": action, "client": client, "level_up": level_up,
        "target_chosen": bool(aux_raw[0x89]), "result": struct.unpack_from("<I", aux_raw, 0x98)[0],
        "pages": pages, "text": "\n".join(pages),
        "message": {"active": message_active, "step": msg_step, "stream_state": stream_state,
                    "wait": struct.unpack_from("<H", scu_raw, 0x148)[0] if scu_raw is not None else None},
    }


def _chain_script_id(ram, chain):
    """Return the parent script ID for menu events, when one is decoded."""
    for event in chain:
        if event["func"] != EVENT_SCRIPT:
            continue
        script = script_from_event(ram, event)
        if script:
            return script["script_id"]
    return None


def screen_state(ram=None, field=None):
    """Classify the current screen solely from typed RAM structures."""
    ram = ram or Ram()
    battle_status = ram.u16(BATTLE_STATUS)
    if battle_status in (0x2100, 0x2101):
        return battle_state(ram, battle_status)
    field = field or game_system(ram)
    if not field:
        return {"kind": "unknown", "awaiting": None, "entries": []}
    chain = event_chain(ram, field)
    script = None
    for event in chain:
        if event["func"] == EVENT_REPORT:
            report = report_from_event(ram, event, field)
            if report:
                return report
        elif event["func"] == EVENT_SCRIPT_YES_NO:
            menu = script_menu_from_event(ram, event, True)
            script_id = _chain_script_id(ram, chain)
            if script_id is not None:
                menu["script_id"] = script_id
            return menu
        elif event["func"] == EVENT_SCRIPT_MENU:
            menu = script_menu_from_event(ram, event, False)
            script_id = _chain_script_id(ram, chain)
            if script_id is not None:
                menu["script_id"] = script_id
            return menu
        elif event["func"] == EVENT_SCRIPT:
            script = script_from_event(ram, event)
            if script:
                dialogue = dialogue_from_script(ram, script, field)
                if dialogue:
                    return dialogue
    menu = field_menu(ram, field)
    if menu:
        return menu
    if chain:
        out = {
            "kind": "event", "awaiting": "animation", "entries": [],
            "events": [{"func": "0x%08X" % e["func"], "seq": e["seq"]} for e in chain],
        }
        if script:
            out.update({"script_id": script["script_id"], "wait": script["wait_name"]})
        return out
    if field.get("main_state") == 1:
        return {"kind": "overworld", "awaiting": None, "entries": []}
    return {"kind": "loading", "awaiting": "animation", "entries": []}


def state(ram=None):
    """Decode the live game state (trainer, location, party) from main RAM."""
    ram = ram or Ram()
    count = ram.u32(PARTY_COUNT)
    party = []
    if 0 < count <= PARTY_CAP:
        blob = ram.bytes(PARTY_MONS, count * PK5_SIZE)
        for i in range(count):
            mon = decode_mon(blob[i * PK5_SIZE:(i + 1) * PK5_SIZE], i + 1)
            if mon:
                party.append(mon)

    raw_name = ram.bytes(PLAYER_NAME, 32)
    name = raw_name.decode("utf-16le", "replace").split("\uffff")[0].split("\x00")[0]

    zone, parent = ram.u16(ZONE_ID), ram.u16(PARENT_ZONE)
    zone_name = LOCATIONS.get(str(zone))
    parent_name = LOCATIONS.get(str(parent))
    badge_bits = ram.u8(BADGES)
    badges = [BADGE_NAMES[i] for i in range(8) if badge_bits >> i & 1]

    return {
        "game": "Pokemon White (IRAO)",
        "player": {
            "name": name,
            "money": ram.u32(MONEY),
            "badge_bits": badge_bits,
            "badges": badges,
        },
        "location": {
            "zone": zone,
            "zone_name": zone_name,
            "parent_zone": parent,
            "parent_name": parent_name,
            "pos_zone": ram.u16(MAP_POS),
            "x": ram.u16(MAP_POS + 6),
            "y": ram.u16(MAP_POS + 14),
        },
        "party": party,
        "message": message(ram),
        "bag": bag(ram),
        "options": options(ram),
        "extras": {"facing": ram.u8(FACING), "repel_steps": ram.u8(REPEL_STEPS)},
    }


def dump(path):
    ram = Ram()
    with open(path, "wb") as f:
        for off in range(0, RAM_SIZE, 0x100000):
            f.write(ram._read(RAM_BASE + off, 0x100000))
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("state", help="print the decoded live state as JSON")
    st.add_argument("--pretty", action="store_true")
    sub.add_parser("msg", help="print the dialogue message buffer")
    sub.add_parser("bag", help="print all five bag pockets")
    dp = sub.add_parser("dump", help="write a 4 MiB main-RAM snapshot to a file")
    dp.add_argument("path")
    args = parser.parse_args(argv)

    if args.cmd == "state":
        print(json.dumps(state(), ensure_ascii=False, indent=2 if args.pretty else None))
    elif args.cmd == "msg":
        for line in message():
            print(line)
    elif args.cmd == "bag":
        print(json.dumps(bag(), ensure_ascii=False, indent=2))
    elif args.cmd == "dump":
        print("wrote", RAM_SIZE, "bytes to", dump(args.path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
