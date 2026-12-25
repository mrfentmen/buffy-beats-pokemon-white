#!/usr/bin/env python3
"""Pokémon White (Gen 5) map data read straight from rom/white.nds.

Zone -> matrix -> map chunk -> collision grid, using the same tables the game loads:

  a/0/1/2  zone headers   NARC, 1 file: 427 x 0x30 bytes, index = zone id
                          (u8 map_type, u8 npc_cache, u16 area, u16 matrix, u16 scripts,
                           u16 init_scripts, u16 text, u16 bgm[4], u16 enc, u16 entities,
                           u16 parent, u16 loc_name, ...)
  a/0/0/9  map matrices   NARC, 255: fmt 0 = w x h chunk ids (interiors),
                          fmt 1 = w x h chunk ids + zone id per cell (overworld)
  a/0/0/8  map containers NARC, 649: "WB"/"GC" model + 1-2 permission sections + buildings,
                          "NG" no permission, "RD" 24-byte tiles

Permission section: u16 width, u16 height, then w*h tiles.
  WB/GC tile (8 B): inclination u16, distance u16, terrain u16 @+4, flags u16 @+6
  RD tile (24 B): normals/heights (20 B), attr u32 @+20 (terrain low 16, flags high 16;
    bit 31 is diagonalFlip and is not part of the 31-bit attr)
  For both formats, reconstruct attr from the terrain/flags halves. Matching MAP_ATTR_IsBlocked,
  blocked = (attr == 0xFFFFFFFF) or (terrain == 0xFF) or (flags & 1).
  Unknown formats return no permission evidence.

World coords: overworld zones sit in a matrix cell (cell_x*32, cell_z*32) and the zone's
local tile is world - origin (so local = world % 32 inside the cell).  Interiors use
small tile coords directly (0..31 per chunk cell, cell = (x//32, y//32)).

CLI:
  python3 tools/g5rom.py zone <zone> [--render]        # zone header, matrix cell, collision grid
  python3 tools/g5rom.py chunk <n> [--render]          # a raw map container
  python3 tools/g5rom.py chunks [--used]               # chunk list (--used: zones per chunk)
  python3 tools/g5rom.py path <zone> x1 y1 x2 y2       # BFS over the collision grid
  python3 tools/g5rom.py check <zone> <maps/zone.json> # compare a walked map json with ROM data

`import g5rom` from other tools: load(), zone_map(zone), locate(zone, x, y), blocked(zone, x, y),
path(zone, start, goal).
"""
import argparse
import json
import os
import struct
import sys
from collections import deque

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ROM_PATH = os.path.join(ROOT, "rom", "white.nds")

# ROM file ids (FAT index) in Pokémon White (US, IRAO), from the ROM's FNT:
FILE_MAPS = 250        # a/0/0/8 map containers
FILE_MATRICES = 251    # a/0/0/9 map matrices
FILE_HEADERS = 254     # a/0/1/2 zone headers (NARC with 1 file)

HEADER_SIZE = 0x30


def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def narc(data):
    """Split a NARC container into its files."""
    if data[:4] != b"NARC":
        raise ValueError("not a NARC")
    nsec = _u16(data, 0x0E)
    pos, sec = 0x10, {}
    for _ in range(nsec):
        magic = data[pos:pos + 4]
        size = _u32(data, pos + 4)
        sec[magic] = data[pos + 8:pos + size]
        pos += size
    btaf, gmif = sec[b"BTAF"], sec[b"GMIF"]
    count = _u32(btaf, 0)
    return [gmif[s:e] for s, e in (struct.unpack_from("<II", btaf, 4 + 8 * i) for i in range(count))]


class _Rom:
    def __init__(self, path=ROM_PATH):
        self.f = open(path, "rb")
        head = self.f.read(0x400)
        self.game_code = head[0x0C:0x10].decode("ascii", "replace")
        fat_off, fat_sz = struct.unpack_from("<II", head, 0x48)
        self.f.seek(fat_off)
        self.fat = self.f.read(fat_sz)
        fnt_off, fnt_sz = struct.unpack_from("<II", head, 0x40)
        self.f.seek(fnt_off)
        self.fnt = self.f.read(fnt_sz)
        self.paths = self._fnt_paths()

    def _fnt_paths(self):
        """{path: file id} from the NITRO file name table (dirs end with /)."""
        fnt = self.fnt

        def entries(off):
            out = []
            while True:
                ln = fnt[off]
                off += 1
                if ln == 0:
                    return out
                is_dir = bool(ln & 0x80)
                ln &= 0x7F
                name = fnt[off:off + ln].decode("ascii", "replace")
                off += ln
                did = None
                if is_dir:
                    did = struct.unpack_from("<H", fnt, off)[0]
                    off += 2
                out.append((name, is_dir, did))

        paths = {}

        def walk(off, prefix, first_fid):
            fid = first_fid
            for name, is_dir, did in entries(off):
                if is_dir:
                    idx = did & 0xFFF
                    sub_off, sub_first, _parent = struct.unpack_from("<IHH", fnt, idx * 8)
                    walk(sub_off, prefix + name + "/", sub_first)
                else:
                    paths[prefix + name] = fid
                    fid += 1

        root_sub, root_first = struct.unpack_from("<IH", fnt, 0)
        walk(root_sub, "", root_first)
        return paths

    def path(self, path):
        return self.paths[path]

    def file(self, fid):
        start, end = struct.unpack_from("<II", self.fat, fid * 8)
        self.f.seek(start)
        return self.f.read(end - start)


class GameData:
    """Parsed map tables: zone headers, matrices, map containers with permissions."""

    def __init__(self, rom_path=ROM_PATH):
        rom = _Rom(rom_path)
        try:
            self.headers = narc(rom.file(FILE_HEADERS))[0]
            self.matrices = narc(rom.file(FILE_MATRICES))
            self.chunks = narc(rom.file(FILE_MAPS))
            self.zone_events = narc(rom.file(rom.path("a/1/2/5")))
            self.n_zones = len(self.headers) // HEADER_SIZE
            self._perm_cache = {}
        finally:
            rom.f.close()

    # --- tables ------------------------------------------------------------
    def header(self, zone):
        b = self.headers[zone * HEADER_SIZE:(zone + 1) * HEADER_SIZE]
        return {
            "zone": zone,
            "map_type": b[0],
            "npc_cache": b[1],
            "area": _u16(b, 2),
            "matrix": _u16(b, 4),
            "scripts": _u16(b, 6),
            "init_scripts": _u16(b, 8),
            "text": _u16(b, 10),
            "enc": _u16(b, 0x14) & 0x1FFF,
            "entities": _u16(b, 0x16),
            "parent": _u16(b, 0x18),
            "loc_name": _u16(b, 0x1A) & 0x3FF,
            "cam_boundary": struct.unpack_from("<h", b, 0x20)[0],
        }

    def matrix(self, mi):
        m = self.matrices[mi]
        fmt, _, w, h = struct.unpack_from("<HHHH", m, 0)
        n = w * h
        cells = struct.unpack_from("<%dI" % n, m, 8)
        zones = None
        if fmt == 1 and len(m) >= 8 + 8 * n:
            zones = struct.unpack_from("<%dI" % n, m, 8 + 4 * n)
        return {"id": mi, "fmt": fmt, "w": w, "h": h, "cells": cells, "zones": zones}

    def permissions(self, chunk):
        """[{'w', 'h', 'blocked', 'terrain'}]; no evidence for unknown formats."""
        if chunk in self._perm_cache:
            return self._perm_cache[chunk]
        b = self.chunks[chunk]
        sig, nsec = b[:2], _u16(b, 2)
        out = []
        if nsec >= 3 and sig in (b"WB", b"GC", b"RD"):
            tsize, terrain_off, flags_off = (24, 20, 22) if sig == b"RD" else (8, 4, 6)
            for k in range(nsec - 2):
                off = _u32(b, 8 + 4 * k)
                w, h = _u16(b, off), _u16(b, off + 2)
                base = off + 4
                blocked = bytearray(w * h)
                terrain = [0] * (w * h)
                for i in range(w * h):
                    tile = base + i * tsize
                    terrain[i] = _u16(b, tile + terrain_off)
                    flags = _u16(b, tile + flags_off)
                    attr = terrain[i] | (flags << 16)
                    if attr == 0xFFFFFFFF or terrain[i] == 0xFF or flags & 1:
                        blocked[i] = 1
                out.append({"w": w, "h": h, "blocked": blocked, "terrain": terrain})
        self._perm_cache[chunk] = out
        return out

    # --- zone -> map -------------------------------------------------------
    def zone_map(self, zone):
        """Resolve a zone to its matrix, chunk(s) and (overworld) world origin."""
        hdr = self.header(zone)
        mt = self.matrix(hdr["matrix"])
        info = {"zone": zone, "header": hdr, "matrix": mt, "origin": None, "chunk": None}
        if mt["zones"] is not None:
            try:
                cell = list(mt["zones"]).index(zone)
            except ValueError:
                cell = None
            if cell is not None:
                cx, cy = cell % mt["w"], cell // mt["w"]
                info.update(origin=(cx * 32, cy * 32), cell=(cx, cy), chunk=mt["cells"][cell])
                return info
        # format 0 (interiors): grid of chunks addressed by local tile cell
        info.update(origin=(0, 0), cell=(0, 0), chunk=mt["cells"][0] if mt["cells"] else None)
        return info

    def locate(self, zone, x, y):
        """Map world (x, y) in `zone` to (chunk, local_x, local_y)."""
        zm = self.zone_map(zone)
        mt = zm["matrix"]
        if zm["origin"] is not None and mt["zones"] is not None:
            cx, cy = zm["cell"]
            return zm["chunk"], x - cx * 32, y - cy * 32
        cx, cy = x // 32, y // 32
        if 0 <= cx < mt["w"] and 0 <= cy < mt["h"]:
            chunk = mt["cells"][cy * mt["w"] + cx]
        else:
            chunk = None
        return chunk, x % 32, y % 32

    def events(self, zone):
        """Zone entities (a/1/2/5): warps (door tiles), NPCs, interactables, triggers.

        Container: u32 init offset, u8 interactables, u8 npcs, u8 warps, u8 triggers,
        then interactables (20 B), NPCs (36 B), warps (20 B), triggers.
        Warp: u16 target zone, u16 target warp, u8 dir, u8 transition, u16 coord type,
        u16 x, u16 z, u16 y, u16 width, u16 height, u16 coord system (coords = tile*16+8).
        """
        ev = self.zone_events[zone]
        ic, nc, wc, tc = ev[4], ev[5], ev[6], ev[7]
        woff = 8 + ic * 20 + nc * 36
        warps = []
        for i in range(wc):
            tz, tw, direction, transition, _ct, x, z, y, w, h, _cs = struct.unpack_from(
                "<HHBBHHHHHHH", ev, woff + i * 20)
            warps.append({
                "target_zone": tz, "target_warp": tw, "dir": direction,
                "transition": transition, "x": (x - 8) // 16, "y": (y - 8) // 16,
                "w": w, "h": h,
            })
        return {"warps": warps, "npcs": nc, "interactables": ic, "triggers": tc}

    def interactables(self, zone):
        """Signs/hidden items (20 B): script, type, dir, posType, x/z/y."""
        ev = self.zone_events[zone]
        out = []
        for i in range(ev[4]):
            script, kind, direction, pos_type, x, z, y = struct.unpack_from(
                "<HHHHiii", ev, 8 + i * 20)
            out.append({
                "id": "bg:%d" % i, "script_id": script, "type": kind,
                "dir": direction, "pos_type": pos_type,
                "x": x, "y": z, "height": y,
            })
        return out

    def blocked(self, zone, x, y):
        """True when the ROM permission grid says the tile blocks walking."""
        chunk, lx, ly = self.locate(zone, x, y)
        if chunk is None or chunk >= len(self.chunks):
            return True
        perms = self.permissions(chunk)
        if not perms:
            return False
        p = perms[0]
        if not (0 <= lx < p["w"] and 0 <= ly < p["h"]):
            return True
        return bool(p["blocked"][ly * p["w"] + lx])


_GAME = None


def load(rom_path=ROM_PATH):
    """Load (and cache) the ROM map tables."""
    global _GAME
    if _GAME is None:
        _GAME = GameData(rom_path)
    return _GAME


def zone_map(zone):
    return load().zone_map(zone)


def locate(zone, x, y):
    return load().locate(zone, x, y)


def zone_cells(zone):
    """[(cell_x, cell_y, chunk)] for every matrix cell owned by `zone` (interiors: one cell)."""
    g = load()
    hdr = g.header(zone)
    mt = g.matrix(hdr["matrix"])
    if mt.get("zones") is not None:
        cells = []
        for i, z in enumerate(mt["zones"]):
            if z == zone:
                cells.append((i % mt["w"], i // mt["w"], mt["cells"][i]))
        if cells:
            return cells
    zm = g.zone_map(zone)
    if zm["chunk"] is None:
        return []
    cx, cy = zm["cell"] or (0, 0)
    return [(cx, cy, zm["chunk"])]


def _blocked_points(zone):
    """Set of world (x, y) blocked tiles across all matrix cells of the zone."""
    g = load()
    pts = set()
    for cx, cy, ch in zone_cells(zone):
        perms = g.permissions(ch)
        if not perms:
            continue
        p = perms[0]
        w, h, blk = p["w"], p["h"], p["blocked"]
        for i in range(w * h):
            if blk[i]:
                pts.add((cx * 32 + i % w, cy * 32 + i // w))
    return pts


def npc_positions(zone):
    """[(x, y)] of map NPCs from the zone event file (NPC entries are 36 B; x/y at +28/+30)."""
    g = load()
    ev = g.zone_events[zone]
    ic, nc = ev[4], ev[5]
    base = 8 + ic * 20
    out = []
    for i in range(nc):
        x, y = struct.unpack_from("<HH", ev, base + i * 36 + 28)
        out.append((x, y))
    return out


def interactables(zone):
    """Sign/hidden-item records for one zone."""
    return load().interactables(zone)


def blocked(zone, x, y):
    """True when the ROM permission grid says the tile blocks walking."""
    for cx, cy, _ch in zone_cells(zone):
        if cx * 32 <= x < cx * 32 + 32 and cy * 32 <= y < cy * 32 + 32:
            return (x, y) in _blocked_points(zone)
    return True


def grid(zone):
    """(w, h, blocked, origin, chunk) for the zone's primary chunk."""
    zm = zone_map(zone)
    perms = load().permissions(zm["chunk"]) if zm["chunk"] is not None else []
    if not perms:
        return None
    p = perms[0]
    return p["w"], p["h"], p["blocked"], zm["origin"], zm["chunk"]


def path(zone, start, goal):
    """BFS over the collision grid from world tile start to goal; list of (x, y) or None."""
    cells = zone_cells(zone)
    if not cells:
        return None
    blocked = _blocked_points(zone)

    def inside(x, y):
        return any(cx * 32 <= x < cx * 32 + 32 and cy * 32 <= y < cy * 32 + 32 for cx, cy, _c in cells)

    if not inside(*start) or not inside(*goal) or start in blocked or goal in blocked:
        return None
    prev = {start: None}
    q = deque([start])
    while q:
        cur = q.popleft()
        if cur == goal:
            out = []
            while cur:
                out.append(cur)
                cur = prev[cur]
            return out[::-1]
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            nb = (cur[0] + dx, cur[1] + dy)
            if nb not in prev and inside(*nb) and nb not in blocked:
                prev[nb] = cur
                q.append(nb)
    return None


# --- CLI -------------------------------------------------------------------
def _render(w, h, blk, marks=None):
    marks = marks or {}
    out = []
    for y in range(h):
        row = []
        for x in range(w):
            if (x, y) in marks:
                row.append(marks[(x, y)])
            else:
                row.append("#" if blk[y * w + x] else ".")
        out.append("%3d %s" % (y, "".join(row)))
    return "\n".join(out)


def _zone_name(zone):
    try:
        with open(os.path.join(HERE, "gen5data.json"), encoding="utf-8") as f:
            return json.load(f)["locations"].get(str(zone))
    except Exception:
        return None


def _cmd_zone(args):
    zm = zone_map(args.zone)
    hdr = zm["header"]
    mt = zm["matrix"]
    name = _zone_name(args.zone)
    print(f"zone {args.zone}{' (' + name + ')' if name else ''}: map_type={hdr['map_type']} area={hdr['area']} "
          f"matrix={hdr['matrix']} parent={hdr['parent']} chunk={zm['chunk']}")
    print(f"matrix {mt['id']}: fmt={mt['fmt']} {mt['w']}x{mt['h']} cell={zm['cell']} origin={zm['origin']}")
    if zm["chunk"] is None:
        print("no chunk")
        return 0
    b = load().chunks[zm["chunk"]]
    perms = load().permissions(zm["chunk"])
    print(f"chunk {zm['chunk']}: {b[:2].decode('ascii', 'replace')} {len(b)} bytes, permissions: "
          f"{[(p['w'], p['h']) for p in perms] or 'none'}")
    for i, p in enumerate(perms):
        w, h, blk = p["w"], p["h"], p["blocked"]
        ox, oy = zm["origin"] or (0, 0)
        print(f"permission[{i}] {w}x{h}  origin=({ox},{oy})  local->world = (x+{ox}, y+{oy})")
        if args.render:
            print(_render(w, h, blk))
            print("     " + "".join(str(x % 10) for x in range(w)))
    return 0


def _cmd_warps(args):
    g = load()
    ev = g.events(args.zone)
    print(f"zone {args.zone}{' (' + (_zone_name(args.zone) or '?') + ')' if _zone_name(args.zone) else ''}: "
          f"{len(ev['warps'])} warps, {ev['npcs']} npcs, {ev['interactables']} interactables, "
          f"{ev['triggers']} triggers")
    for i, w in enumerate(ev["warps"]):
        print(f"  {i}: -> zone {w['target_zone']} ({_zone_name(w['target_zone']) or '?'}) "
              f"warp {w['target_warp']} at ({w['x']},{w['y']}) dir {w['dir']} {w['w']}x{w['h']}")
    return 0


def _cmd_chunk(args):
    b = load().chunks[args.chunk]
    perms = load().permissions(args.chunk)
    print(f"chunk {args.chunk}: sig={b[:2]!r} {len(b)} bytes permissions={[(p['w'], p['h']) for p in perms]}")
    for i, p in enumerate(perms):
        print(f"permission[{i}] {p['w']}x{p['h']}")
        if args.render:
            print(_render(p["w"], p["h"], p["blocked"]))
    return 0


def _cmd_chunks(args):
    g = load()
    if args.used:
        users = {}
        for z in range(g.n_zones):
            try:
                zm = g.zone_map(z)
                if zm["chunk"] is not None:
                    users.setdefault(zm["chunk"], []).append(z)
            except Exception:
                pass
        for ci, zs in sorted(users.items()):
            b = g.chunks[ci]
            print(f"{ci:3d} {b[:2].decode('ascii', 'replace')} zones {zs}")
    else:
        for ci, b in enumerate(g.chunks):
            w = g.permissions(ci)
            print(f"{ci:3d} {b[:2].decode('ascii', 'replace')} {len(b):6d} {[(p['w'], p['h']) for p in w]}")
    return 0


def _cmd_path(args):
    p = path(args.zone, (args.x1, args.y1), (args.x2, args.y2))
    if p is None:
        print("no path")
        return 1
    print(f"{len(p) - 1} steps: {p[0]} -> {p[-1]}")
    print(" ".join(f"{x},{y}" for x, y in p))
    return 0


def _cmd_check(args):
    """Compare a walked map json (tools/maps/<zone>.json) against ROM collision."""
    with open(args.json, encoding="utf-8") as f:
        m = json.load(f)
    g = load()
    zone = m.get("zone", args.zone)
    bad = []
    for x, y in m.get("walk", []):
        if g.blocked(zone, x, y):
            bad.append(("walk-but-blocked", x, y))
    for x, y in m.get("blocked", []):
        if not g.blocked(zone, x, y):
            bad.append(("blocked-but-free", x, y))
    print(f"{len(m.get('walk', []))} walk, {len(m.get('blocked', []))} blocked checked; {len(bad)} disagree")
    for kind, x, y in bad[:40]:
        print(" ", kind, x, y)
    return 1 if bad else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    z = sub.add_parser("zone")
    z.add_argument("zone", type=int)
    z.add_argument("--render", action="store_true")
    z.add_argument("--no-marks", action="store_true")
    c = sub.add_parser("chunk")
    c.add_argument("chunk", type=int)
    c.add_argument("--render", action="store_true")
    cs = sub.add_parser("chunks")
    cs.add_argument("--used", action="store_true")
    wp = sub.add_parser("warps")
    wp.add_argument("zone", type=int)
    pa = sub.add_parser("path")
    pa.add_argument("zone", type=int)
    pa.add_argument("x1", type=int)
    pa.add_argument("y1", type=int)
    pa.add_argument("x2", type=int)
    pa.add_argument("y2", type=int)
    ck = sub.add_parser("check")
    ck.add_argument("zone", type=int)
    ck.add_argument("json")
    a = p.parse_args(argv)
    if a.cmd == "zone":
        return _cmd_zone(a)
    if a.cmd == "chunk":
        return _cmd_chunk(a)
    if a.cmd == "chunks":
        return _cmd_chunks(a)
    if a.cmd == "warps":
        return _cmd_warps(a)
    if a.cmd == "path":
        return _cmd_path(a)
    if a.cmd == "check":
        return _cmd_check(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
