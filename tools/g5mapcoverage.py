#!/usr/bin/env python3
"""Read-only, ROM-evidenced map/connect/encounter coverage catalog.

Scope: the Accumula corridor and the named route/city zones beyond it that
BEAT_PLAN.md stages traverse.  Every row is decoded from the local
``rom/white.nds`` (IRAO) NARC tables -- zone headers ``a/0/1/2``, event members
``a/1/2/5`` and encounter members ``a/1/2/6`` -- using the existing offline
decoders in g5rom, g5graph and g5encounters.  No RAM, controller, OCR, network,
port, ROM write or save edit is used.

Every entry carries a Source: ROM FAT file id (resolved through the FNT),
NARC member and a provenance note.  Header/connect offsets are relative to
their containing member.  Encounter offsets are GMIF-relative member starts
decoded from the NARC BTAF, never member-id times a fixed row size; they are
UNKNOWN when matching container evidence is unavailable.  No Source offset is
an absolute ROM address.  Zone names come from ``tools/gen5data.json`` and are
UNKNOWN when absent.  Data that cannot be decoded stays explicit UNKNOWN /
BLOCKED / UNSUPPORTED; nothing is guessed.

CLI: ``python3 tools/g5mapcoverage.py [zone]`` prints a read-only summary.
"""
import json
import os
import struct
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping, Optional, Tuple, Union

import g5encounters
import g5graph
import g5rom

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "gen5data.json")

SUPPORTED = "SUPPORTED"
UNKNOWN = "UNKNOWN"
BLOCKED = "BLOCKED"
NO_TABLE = "NO_TABLE"
UNSUPPORTED = "UNSUPPORTED"

# Offline-navigable connect classes.  rail/special/disabled/fallback have no
# verified offline trigger or need runtime state (g5graph), so stay BLOCKED-from-use.
NAV_CLASSES = frozenset(("walk", "door", "front"))

# Curated scope, not a full-game discovery sweep.  Documented in BEAT_PLAN.md.
SCOPE: Tuple[int, ...] = (
    6, 16, 28, 62, 96, 107, 113, 120, 136, 152, 157, 191, 194, 198, 214,
    264, 304, 305, 306, 307, 308, 317, 319, 320, 321, 324, 326, 333, 338,
    346, 355, 389, 391, 392, 396, 397, 398, 423,
)


@dataclass(frozen=True)
class Source:
    """NARC path/FAT id/member plus member- or GMIF-relative offset evidence.

    Header/connect offsets are relative to their containing member.  Encounter
    offsets are BTAF member starts relative to GMIF, or literal UNKNOWN when
    validated container evidence is unavailable.  No offset is an absolute ROM
    address.
    """
    file: str
    file_id: Optional[int]
    member: Optional[int]
    offset: Union[int, str]
    note: str


NO_SOURCE = Source("(none)", None, None, -1, "no local ROM evidence for this row")


@dataclass(frozen=True)
class ZoneEntry:
    zone: int
    status: str
    name: Optional[str]
    event_data_id: Optional[int]
    matrix: Optional[int]
    encounter_id: Optional[int]
    source: Source
    blocker: Optional[str] = None


@dataclass(frozen=True)
class ConnectEntry:
    zone: int
    index: int
    status: str
    connect_class: str
    target_zone: Optional[int]
    target_exit: Optional[int]
    source: Source
    blocker: Optional[str] = None


@dataclass(frozen=True)
class EncounterEntry:
    zone: int
    status: str
    encounter_id: Optional[int]
    member_size: Optional[int]
    row_count: Optional[int]
    rates: Optional[Tuple[int, ...]]
    source: Source
    blocker: Optional[str] = None


def _u16(raw, offset):
    return struct.unpack_from("<H", raw, offset)[0]


def _narc_member_spans(data):
    """Validated GMIF-relative (start, end) member spans, or None.

    This mirrors g5rom.narc's section/BTAF layout but retains the offsets that
    splitting discards.  Ambiguous, non-contiguous, truncated, or trailing data
    is not provenance and fails closed.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)) or len(data) < 0x10 \
            or data[:4] != b"NARC":
        return None
    raw = bytes(data)
    try:
        section_count = _u16(raw, 0x0E)
        position = 0x10
        sections = {}
        for _ in range(section_count):
            if position + 8 > len(raw):
                return None
            magic = raw[position:position + 4]
            size = struct.unpack_from("<I", raw, position + 4)[0]
            if size < 8 or position + size > len(raw) or magic in sections:
                return None
            sections[magic] = raw[position + 8:position + size]
            position += size
        if position != len(raw) or b"BTAF" not in sections or b"GMIF" not in sections:
            return None
        btaf, gmif = sections[b"BTAF"], sections[b"GMIF"]
        if len(btaf) < 4:
            return None
        count = struct.unpack_from("<I", btaf, 0)[0]
        if len(btaf) != 4 + 8 * count:
            return None
        spans = []
        expected_start = 0
        for index in range(count):
            start, end = struct.unpack_from("<II", btaf, 4 + 8 * index)
            if start != expected_start or end < start or end > len(gmif):
                return None
            spans.append((start, end))
            expected_start = end
        if expected_start != len(gmif):
            return None
        return tuple(spans)
    except (IndexError, TypeError, ValueError, struct.error):
        return None


def _matching_member_spans(spans, members):
    """Return spans only when they describe this exact member sequence."""
    if spans is None:
        return None
    try:
        if len(spans) != len(members):
            return None
        expected_start = 0
        normalized = []
        for member, span in zip(members, spans):
            if not isinstance(member, (bytes, bytearray, memoryview)) \
                    or not isinstance(span, (list, tuple)) or len(span) != 2:
                return None
            start, end = span
            if type(start) is not int or type(end) is not int \
                    or start != expected_start or end < start \
                    or end - start != len(member):
                return None
            normalized.append((start, end))
            expected_start = end
        return tuple(normalized)
    except (TypeError, ValueError):
        return None


def _unknown_zone(zone, blocker):
    return ZoneEntry(zone, UNKNOWN, None, None, None, None, NO_SOURCE, blocker)


def _unknown_connect(zone, index, blocker):
    return ConnectEntry(zone, index, UNKNOWN, "unknown", None, None,
                        NO_SOURCE, blocker)


def _unknown_encounter(zone, blocker):
    return EncounterEntry(zone, UNKNOWN, None, None, None, None,
                          NO_SOURCE, blocker)


@dataclass(frozen=True)
class Catalog:
    """Immutable lookup surface.  Unknown keys never synthesize ROM data."""
    status: str
    scope: Tuple[int, ...]
    game_code: Optional[str]
    zone_count: int
    zones: Mapping[int, ZoneEntry]
    connects: Mapping[int, Tuple[ConnectEntry, ...]]
    encounters: Mapping[int, EncounterEntry]
    blocker: Optional[str] = None

    def lookup_zone(self, zone):
        if type(zone) is not int:
            return _unknown_zone(zone, "zone id must be an int")
        entry = self.zones.get(zone)
        if entry is None:
            return _unknown_zone(zone, "zone %r is outside catalog scope or ROM header table" % zone)
        return entry

    def lookup_connect(self, zone, index):
        if type(zone) is not int or type(index) is not int:
            return _unknown_connect(zone, index, "zone and connect index must be ints")
        entries = self.connects.get(zone) or ()
        if len(entries) == 1 and entries[0].index == -1:
            return entries[0]
        for entry in entries:
            if entry.index == index:
                return entry
        return _unknown_connect(zone, index,
                                "zone %d connect %d is not in the decoded catalog" % (zone, index))

    def lookup_encounter(self, zone):
        if type(zone) is not int:
            return _unknown_encounter(zone, "zone id must be an int")
        entry = self.encounters.get(zone)
        if entry is None:
            return _unknown_encounter(zone, "zone %r is outside catalog scope or ROM header table" % zone)
        return entry

    def summary(self):
        """Exact counts of what is actually covered; no full-game discovery."""
        all_conns = [c for entries in self.connects.values() for c in entries]
        conns = [c for c in all_conns if c.index >= 0]
        return {
            "status": self.status,
            "game_code": self.game_code,
            "scope_zones": len(self.scope),
            "zone_headers": sum(z.status == SUPPORTED for z in self.zones.values()),
            "named_zones": sum(z.name is not None for z in self.zones.values()),
            "connect_records": len(conns),
            "navigable_edges": sum(c.status == SUPPORTED for c in conns),
            "unsupported_connects": sum(c.status == UNSUPPORTED for c in conns),
            "blocked_connect_sections": sum(c.index == -1 for c in all_conns),
            "encounter_tables": sum(e.status == SUPPORTED for e in self.encounters.values()),
            "no_encounter_tables": sum(e.status == NO_TABLE for e in self.encounters.values()),
            "unsupported_encounters": sum(e.status == UNSUPPORTED for e in self.encounters.values()),
        }


def decode_connect_record(raw, zone, index, source):
    """Decode one ConnectData row, fail closed.  Never raises."""
    if not isinstance(raw, (bytes, bytearray, memoryview)) or len(raw) != g5graph.CONNECT_SIZE:
        return ConnectEntry(zone, index, BLOCKED, "invalid", None, None, source,
                            "ConnectData row is not 0x%X bytes" % g5graph.CONNECT_SIZE)
    try:
        connect = g5graph.decode_connect(raw)
    except (ValueError, TypeError, struct.error) as exc:
        return ConnectEntry(zone, index, BLOCKED, "invalid", None, None, source,
                            "invalid ConnectData: %s" % exc)
    kind = connect["class"]
    if kind in NAV_CLASSES:
        return ConnectEntry(zone, index, SUPPORTED, kind, connect["zone_id"],
                            connect["exit_id"], source)
    return ConnectEntry(zone, index, UNSUPPORTED, kind, connect["zone_id"],
                        connect["exit_id"], source,
                        "connect class %s has no verified offline trigger" % kind)


def decode_zone_connects(headers, members, zone, file_id=None, path="a/1/2/5"):
    """Decode a zone's connect section; truncated members become one BLOCKED row."""
    if not isinstance(headers, (bytes, bytearray)) or not headers or \
            len(headers) % g5graph.ZONE_HEADER_SIZE:
        return (ConnectEntry(zone, -1, BLOCKED, "invalid", None, None, NO_SOURCE,
                             "invalid zone header table"),)
    if type(zone) is not int or not 0 <= zone < len(headers) // g5graph.ZONE_HEADER_SIZE:
        return (_unknown_connect(zone, -1, "zone id outside header table"),)
    try:
        event_id, member = g5graph.zone_event_member(headers, members, zone)
    except (ValueError, TypeError, IndexError) as exc:
        return (ConnectEntry(zone, -1, BLOCKED, "invalid", None, None, NO_SOURCE,
                             "event member unavailable: %s" % exc),)
    if len(member) < 8:
        source = Source(path, file_id, event_id, 0, "truncated event member %d" % event_id)
        return (ConnectEntry(zone, -1, BLOCKED, "invalid", None, None, source,
                             "truncated zone event header"),)
    bg, npc, count = member[4], member[5], member[6]
    base = 8 + bg * g5graph.BG_EVENT_SIZE + npc * g5graph.NPC_SIZE
    end = base + count * g5graph.CONNECT_SIZE
    if end > len(member):
        source = Source(path, file_id, event_id, base, "truncated connect section")
        return (ConnectEntry(zone, -1, BLOCKED, "invalid", None, None, source,
                             "connect section 0x%X..0x%X exceeds member 0x%X" %
                             (base, end, len(member))),)
    out = []
    for index in range(count):
        offset = base + index * g5graph.CONNECT_SIZE
        source = Source(path, file_id, event_id, offset,
                        "connect %d of event member %d" % (index, event_id))
        out.append(decode_connect_record(member[offset:offset + g5graph.CONNECT_SIZE],
                                         zone, index, source))
    return tuple(out)


def decode_zone_encounter(headers, members, zone, file_id=None, path="a/1/2/6",
                          member_spans=None):
    """Resolve a zone's encounter table, fail closed.  Never raises.

    ``member_spans`` must be validated GMIF-relative BTAF spans for ``members``.
    Without matching container evidence the row remains decodable but its
    Source offset is literal UNKNOWN; no fixed-size formula is substituted.
    """
    source = Source(path, file_id, None, -1, "encounter lookup for zone %d" % zone)
    try:
        result = g5encounters.zone_encounter(headers, members, zone)
    except (ValueError, TypeError, struct.error) as exc:
        return EncounterEntry(zone, BLOCKED, None, None, None, None, source,
                              "encounter lookup failed: %s" % exc)
    eid = result.get("encounter_id")
    if isinstance(eid, int) and 0 <= eid < len(members):
        spans = _matching_member_spans(member_spans, members)
        if spans is not None:
            offset = spans[eid][0]
            source = Source(path, file_id, eid, offset,
                            "encounter member %d row 0; GMIF BTAF start 0x%X" %
                            (eid, offset))
        else:
            source = Source(path, file_id, eid, UNKNOWN,
                            "encounter member %d row 0; GMIF offset UNKNOWN "
                            "(matching NARC BTAF evidence unavailable)" % eid)
    status = result["status"]
    value = result.get("value") or {}
    rates = None
    if status == "supported":  # g5encounters' own status spelling
        rates = tuple(value.get("rates", {}).get(label, 0) for label, _s, _c in g5encounters.METHODS)
        status = SUPPORTED
    elif status == "no_table":
        status = NO_TABLE
    else:
        status = UNSUPPORTED
    return EncounterEntry(zone, status, eid, value.get("member_size"),
                          value.get("row_count"), rates, source, result.get("blocker"))


def _blocked_catalog(blocker, path):
    return Catalog(BLOCKED, SCOPE, None, 0, MappingProxyType({}),
                   MappingProxyType({}), MappingProxyType({}),
                   "%s: %s" % (path, blocker))


def build_catalog(path=g5rom.ROM_PATH, scope=SCOPE):
    """Build the catalog from local ROM bytes only; fail closed on any error."""
    try:
        rom = g5rom._Rom(path)
    except (OSError, ValueError, struct.error) as exc:
        return _blocked_catalog("cannot open ROM: %s" % exc, path)
    try:
        if rom.game_code != "IRAO":
            return _blocked_catalog("game code %r is not IRAO (Pokémon White)" % rom.game_code, path)
        header_id = g5rom.FILE_HEADERS
        event_id = rom.path("a/1/2/5")
        enc_id = rom.path("a/1/2/6")
        headers = g5rom.narc(rom.file(header_id))[0]
        events = g5rom.narc(rom.file(event_id))
        encounter_raw = rom.file(enc_id)
        encounters = g5rom.narc(encounter_raw)
        encounter_spans = _narc_member_spans(encounter_raw)
    except (OSError, ValueError, KeyError, struct.error, IndexError) as exc:
        return _blocked_catalog("cannot decode ROM NARC tables: %s" % exc, path)
    finally:
        rom.f.close()

    try:
        with open(DATA_PATH, encoding="utf-8") as handle:
            names = json.load(handle).get("locations", {})
    except (OSError, ValueError):
        names = {}

    zone_count = len(headers) // g5rom.HEADER_SIZE
    zones = {}
    connects = {}
    encounter_map = {}
    for zone in scope:
        if type(zone) is not int or not 0 <= zone < zone_count:
            zones[zone] = _unknown_zone(zone, "zone id outside ROM header table")
            continue
        offset = zone * g5rom.HEADER_SIZE
        source = Source("a/0/1/2 NARC member 0", header_id, 0, offset,
                        "zone header row (name: tools/gen5data.json locations)")
        row = headers[offset:offset + g5rom.HEADER_SIZE]
        if len(row) != g5rom.HEADER_SIZE:
            zones[zone] = ZoneEntry(zone, BLOCKED, None, None, None, None, source,
                                    "truncated zone header")
            continue
        event_data_id = _u16(row, g5graph.EVENT_DATA_ID_OFFSET)
        encounter_id = _u16(row, g5encounters.ENCOUNT_ID_OFFSET)
        matrix = _u16(row, 4)
        zones[zone] = ZoneEntry(zone, SUPPORTED, names.get(str(zone)),
                                event_data_id, matrix, encounter_id, source)
        connects[zone] = decode_zone_connects(headers, events, zone, event_id)
        encounter_map[zone] = decode_zone_encounter(
            headers, encounters, zone, enc_id, member_spans=encounter_spans)
    return Catalog(SUPPORTED, tuple(scope), "IRAO", zone_count,
                   MappingProxyType(zones), MappingProxyType(connects),
                   MappingProxyType(encounter_map))


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("zone", type=int, nargs="?")
    args = parser.parse_args(argv)
    catalog = build_catalog()
    if args.zone is not None:
        for entry in (catalog.lookup_zone(args.zone),
                      catalog.lookup_encounter(args.zone)):
            print(entry)
        for connect in catalog.connects.get(args.zone, ()):
            print(connect)
        return 0
    for key, value in catalog.summary().items():
        print("%s: %s" % (key, value))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
