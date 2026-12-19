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
import mcp_client as mc  # noqa: E402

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
FACING = 0x0225221C          # u8 facing direction (Ironmon facingDirection)
REPEL_STEPS = 0x0223D6FD     # u8 repel steps left (Ironmon repelSteps)

ZONE_ID = 0x022592D2         # u16 zone header copy (own id)
PARENT_ZONE = 0x022592D4     # u16 parent zone
MAP_POS = 0x0224F92C         # u16 zone; X u16 at +6, Z u16 at +10, Y u16 at +14

MESSAGE_TEXT = 0x0225B044     # UTF-16LE dialogue buffer; 0xFFFE page break, 0xFFFF end
MESSAGE_SIZE = 0x400

BADGE_NAMES = ["Trio", "Basic", "Beetle", "Bolt", "Quake", "Jet", "Icicle", "Legend"]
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
        max_pp = info.get("pp")
        move_list.append({
            "id": move_id,
            "name": info.get("name", f"move {move_id}"),
            "pp": pp[i],
            "max_pp": int(max_pp) if max_pp and str(max_pp).isdigit() else None,
        })

    return {
        "slot": slot,
        "species_id": species,
        "species": SPECIES.get(str(species), f"#{species}"),
        "nickname": nickname,
        "level": level,
        "hp": cur_hp,
        "max_hp": max_hp,
        "status": STATUS.get(status_id, str(status_id)),
        "nature": NATURES[nature] if 0 <= nature < len(NATURES) else nature,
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
    for i in range(slots):
        v = ram.u32(addr + 4 * i)
        item_id, count = v & 0xFFFF, v >> 16
        if not item_id or item_id > 800 or not 0 < count <= 999:
            continue
        out.append({"id": item_id, "name": ITEMS.get(str(item_id), f"item {item_id}"), "count": count})
    return out


def bag(ram=None):
    """ITEMS + KEY ITEMS pockets (u32 = item id | count << 16)."""
    ram = ram or Ram()
    return {"items": _pocket(ram, BAG_ITEMS, 300), "key_items": _pocket(ram, BAG_KEY, 60)}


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
    sub.add_parser("bag", help="print the bag (items + key items)")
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
