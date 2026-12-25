"""Small, fail-closed offline story graph for Pokémon White's first Hall of Fame.

The route names and ordering come from docs/BEAT_PLAN.md and docs/GAME_INFO.md.
They are route assertions, not live-play evidence.  ``apply`` advances that
symbolic model only when every required symbolic gate is present.  Numeric
EventWork flags, badge bits, trainer IDs, and capture flags are not invented:
the local decoders do not provide their semantic name mappings.

``decode_rom_evidence`` separately reads the local ROM and gen5data.json.  Zone
IDs are accepted only when the local location-table entry has a corresponding
ROM zone header; item/species IDs are labelled TABLE_DECODED because their names
come from the local table, not from a save reader.  ``verify_hall_of_fame`` is
intentionally stricter than ``apply`` and returns BLOCKED while any required
identity or assertion is not ROM_DECODED.  No emulator, RAM, input, or network
is used here.
"""
import hashlib
import json
import os
import struct
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

import g5rom

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA_PATH = os.path.join(HERE, "gen5data.json")
ROM_PATH = g5rom.ROM_PATH
ROM_SHA256 = "b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6"
EVENT_DATA_ID_OFFSET = 0x16

DOCUMENTED = "DOCUMENTED"
TABLE_DECODED = "TABLE_DECODED"
ROM_DECODED = "ROM_DECODED"
UNKNOWN = "UNKNOWN"
BLOCKED = "BLOCKED"
ASSERTABLE = frozenset((DOCUMENTED, TABLE_DECODED, ROM_DECODED))

BEAT_PLAN = "docs/BEAT_PLAN.md"
GAME_INFO = "docs/GAME_INFO.md"
EVENTS_DECODER = "tools/g5events.py"
DATA_SOURCE = "tools/gen5data.json"
ROM_SOURCE = "rom/white.nds"

ALLOWED = "ALLOWED"
MISSING = "MISSING"
UNSUPPORTED = "UNSUPPORTED"
VERIFIED = "VERIFIED"


class GateKind(Enum):
    FLAG = "flag"
    ITEM = "item"
    BADGE = "badge"
    DEFEAT = "defeat"
    CAPTURE = "capture"
    CAPACITY = "capacity"


@dataclass(frozen=True)
class Evidence:
    """A value plus its provenance; UNKNOWN/BLOCKED never carry a value."""

    status: str
    value: object = None
    sources: Tuple[str, ...] = ()
    note: str = ""

    def __post_init__(self):
        object.__setattr__(self, "sources", tuple(self.sources))
        if self.status not in (DOCUMENTED, TABLE_DECODED, ROM_DECODED, UNKNOWN, BLOCKED):
            raise ValueError("invalid evidence status")
        if self.status in (UNKNOWN, BLOCKED):
            if self.value is not None or not self.note:
                raise ValueError("UNKNOWN/BLOCKED evidence needs a reason and no value")
        elif self.value is None or not self.sources:
            raise ValueError("assertable evidence needs a value and source")

    @property
    def assertable(self):
        return self.status in ASSERTABLE


@dataclass(frozen=True)
class Gate:
    key: str
    kind: GateKind
    label: str
    name: Evidence
    identifier: Evidence
    id_kind: str
    required: bool = True


@dataclass(frozen=True)
class Stage:
    key: str
    label: str
    after: Tuple[str, ...]
    gates: Tuple[str, ...]
    grants: Tuple[str, ...]
    zone_name: str
    zone: Evidence


@dataclass(frozen=True)
class StoryState:
    """Immutable offline assertions; ``*_asserted`` is not live proof."""

    completed: frozenset = frozenset()
    facts: Mapping[str, Evidence] = field(default_factory=dict)
    stage_evidence: Mapping[str, Evidence] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "completed", frozenset(self.completed))
        object.__setattr__(self, "facts", MappingProxyType(dict(self.facts)))
        object.__setattr__(self, "stage_evidence", MappingProxyType(dict(self.stage_evidence)))

    def _grant_has_status(self, key, stage, statuses):
        """Require a matching completed-stage grant, not just a fact key."""
        if stage not in self.completed:
            return False
        evidence = self.facts.get(key)
        if not isinstance(evidence, Evidence) or evidence != self.stage_evidence.get(stage):
            return False
        return evidence.assertable and evidence.status in statuses

    @property
    def hall_of_fame(self):
        """ROM_DECODED grant only; whole-route proof uses verify_hall_of_fame."""
        return self._grant_has_status("flag:hall_of_fame", "hall_of_fame", (ROM_DECODED,))

    @property
    def credits(self):
        """ROM_DECODED grant only; whole-route proof uses verify_hall_of_fame."""
        return self._grant_has_status("flag:credits", "credits", (ROM_DECODED,))

    @property
    def hall_of_fame_asserted(self):
        """Assertable symbolic grant only; this is not strict verification."""
        return self._grant_has_status("flag:hall_of_fame", "hall_of_fame", ASSERTABLE)

    @property
    def credits_asserted(self):
        """Assertable symbolic grant only; this is not strict verification."""
        return self._grant_has_status("flag:credits", "credits", ASSERTABLE)


@dataclass(frozen=True)
class Decision:
    status: str
    stage: str
    reasons: Tuple[str, ...] = ()

    @property
    def allowed(self):
        return self.status == ALLOWED


@dataclass(frozen=True)
class Verification:
    verified: bool
    missing: Tuple[str, ...] = ()
    gaps: Tuple[str, ...] = ()

    @property
    def status(self):
        return VERIFIED if self.verified else BLOCKED


class StoryBlocked(RuntimeError):
    def __init__(self, decision):
        self.decision = decision
        super().__init__("%s %s: %s" % (decision.status, decision.stage,
                                       "; ".join(decision.reasons)))


@dataclass(frozen=True)
class ZoneRecord:
    zone_id: int
    name: str
    event_data_id: int
    parent: int
    loc_name: int
    map_type: int
    matrix: int
    sources: Tuple[str, ...]


@dataclass(frozen=True)
class EvidenceBook:
    zones: Mapping[str, Evidence] = field(default_factory=dict)
    items: Mapping[str, Evidence] = field(default_factory=dict)
    species: Mapping[str, Evidence] = field(default_factory=dict)
    records: Mapping[int, ZoneRecord] = field(default_factory=dict)
    rom_sha256: str = ""
    sources: Tuple[str, ...] = ()

    def __post_init__(self):
        for name in ("zones", "items", "species", "records"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        object.__setattr__(self, "sources", tuple(self.sources))

    @classmethod
    def empty(cls):
        return cls()


def _source_path(path):
    return os.path.relpath(os.path.abspath(path), ROOT)


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unknown(note, sources=(DATA_SOURCE,)):
    return Evidence(UNKNOWN, None, tuple(sources), note)


def _table_entries(raw, data_path, section):
    """Return name -> Evidence, retaining ambiguity instead of choosing an ID."""
    grouped = {}
    for raw_id, name in raw.items():
        try:
            value = int(raw_id)
        except (TypeError, ValueError):
            continue
        if value < 0 or not isinstance(name, str):
            continue
        grouped.setdefault(name, []).append(value)
    out = {}
    for name, values in grouped.items():
        values = tuple(sorted(set(values)))
        sources = tuple("%s#%s/%d" % (_source_path(data_path), section, value)
                        for value in values)
        if len(values) == 1:
            out[name] = Evidence(TABLE_DECODED, values[0], sources,
                                 "local gen5data table; not a live/save decoder")
        else:
            out[name] = Evidence(UNKNOWN, None, sources,
                                 "ambiguous local table name; candidate IDs: %s" %
                                 ", ".join(str(value) for value in values))
    return out


def decode_rom_evidence(rom_path=ROM_PATH, data_path=DATA_PATH):
    """Decode local zone/item/species evidence, failing closed on wrong ROM."""
    actual_hash = _file_sha256(rom_path)
    if actual_hash != ROM_SHA256:
        raise ValueError("unexpected Pokémon White ROM SHA-256: " + actual_hash)
    with open(data_path, encoding="utf-8") as stream:
        data = json.load(stream)
    game = g5rom.GameData(rom_path)
    if not game.n_zones or len(game.headers) % g5rom.HEADER_SIZE:
        raise ValueError("invalid ROM zone header table")

    grouped = {}
    records = {}
    for raw_zone, name in data.get("locations", {}).items():
        try:
            zone_id = int(raw_zone)
        except (TypeError, ValueError):
            continue
        if not isinstance(name, str) or not 0 <= zone_id < game.n_zones:
            continue
        header = game.header(zone_id)
        raw = game.headers[zone_id * g5rom.HEADER_SIZE:(zone_id + 1) * g5rom.HEADER_SIZE]
        event_data_id = struct.unpack_from("<H", raw, EVENT_DATA_ID_OFFSET)[0]
        sources = (
            "%s#locations/%d" % (_source_path(data_path), zone_id),
            "%s#a/0/1/2/zone-%d" % (_source_path(rom_path), zone_id),
        )
        record = ZoneRecord(zone_id, name, event_data_id, header["parent"],
                            header["loc_name"], header["map_type"], header["matrix"], sources)
        records[zone_id] = record
        grouped.setdefault(name, []).append(record)

    zones = {}
    for name, candidates in grouped.items():
        candidates = tuple(sorted(candidates, key=lambda record: record.zone_id))
        sources = tuple(source for record in candidates for source in record.sources)
        if len(candidates) == 1:
            record = candidates[0]
            zones[name] = Evidence(
                ROM_DECODED, record.zone_id, sources,
                "zone ID/header decoded; name from local table; eventDataId=%d parent=%d loc_name=%d" %
                (record.event_data_id, record.parent, record.loc_name))
        else:
            zones[name] = Evidence(
                UNKNOWN, None, sources,
                "ambiguous local location name; candidate zone IDs: %s" %
                ", ".join(str(record.zone_id) for record in candidates))

    return EvidenceBook(
        zones=zones,
        items=_table_entries(data.get("items", {}), data_path, "items"),
        species=_table_entries(data.get("species", {}), data_path, "species"),
        records=records,
        rom_sha256=actual_hash,
        sources=(_source_path(rom_path), _source_path(data_path), str(data.get("source", ""))),
    )


FLAG_LABELS = {
    "flag:bianca_father": "Bianca father scene before the lab",
    "flag:juniper_lab": "Juniper lab and starter scenario",
    "flag:accumula_n": "Accumula N battle",
    "flag:trainers_school": "Striaton Trainers' School battles",
    "flag:dreamyard_monkey": "Dreamyard Pansage gift before the gym",
    "flag:dreamyard_tree": "Dreamyard Cut tree and Plasma event",
    "flag:wellspring_cave": "Wellspring Cave stolen-Pokémon event",
    "flag:nacrene_n": "N battle outside Nacrene gym",
    "flag:dragon_skull_chase": "Pinwheel Dragon Skull chase and recovery",
    "flag:prime_pier_munna": "Prime Pier Munna event and Plasma grunts",
    "flag:nimbasa_daycare": "Nimbasa Day-Care Man Plasma event",
    "flag:nimbasa_ferris_wheel": "N and Elesa Ferris-wheel event",
    "flag:cold_storage": "Driftveil Cold Storage Plasma event",
    "flag:celestial_tower_bell": "Celestial Tower bell",
    "flag:twist_mountain": "Twist Mountain crossing to Icirrus",
    "flag:dragonspiral_reshiram": "Dragonspiral Tower Reshiram event",
    "flag:relic_castle": "Relic Castle Ryoku and Plasma event",
    "flag:tubeline_ghetsis": "Tubeline Bridge Ghetsis scene",
    "flag:route10_cheren": "Route 10 Cheren battle",
    "flag:champion_room": "Champion's room and N's Castle event",
    "flag:elite_four_complete": "All four Elite Four members defeated",
    "flag:n_castle_entered": "N's Castle entered",
    "flag:hall_of_fame": "First Hall of Fame recorded",
    "flag:credits": "Credits completed",
}

BADGE_LABELS = {
    "badge:trio": "Trio Badge (Cress)",
    "badge:basic": "Basic Badge (Lenora)",
    "badge:insect": "Insect Badge (Burgh)",
    "badge:bolt": "Bolt Badge (Elesa)",
    "badge:quake": "Quake Badge (Clay)",
    "badge:jet": "Jet Badge (Skyla)",
    "badge:freeze": "Freeze Badge (Brycen)",
    "badge:legend": "Legend Badge (Iris)",
}

DEFEAT_LABELS = {
    "defeat:shauntal": "Defeat Shauntal",
    "defeat:grimsley": "Defeat Grimsley",
    "defeat:caitlin": "Defeat Caitlin",
    "defeat:marshal": "Defeat Marshal",
    "defeat:n_final": "Defeat N at N's Castle",
    "defeat:ghetsis": "Defeat Ghetsis",
}

BADGE_KEYS = tuple(BADGE_LABELS)
ELITE_KEYS = ("defeat:shauntal", "defeat:grimsley", "defeat:caitlin", "defeat:marshal")

# key, label, predecessors, required symbolic gates, grants, exact local zone name
STAGE_ROWS = (
    ("nuvema", "Nuvema Town", (),
     ("flag:bianca_father", "flag:juniper_lab", "item:pokedex", "item:town_map"),
     (), "Nuvema Town"),
    ("accumula", "Accumula Town", ("nuvema",), ("flag:accumula_n",), (), "Accumula Town"),
    ("striaton", "Striaton City", ("accumula",), ("flag:trainers_school",), (), "Striaton City"),
    ("trio_badge", "Trio Badge — Cress", ("striaton",), ("flag:dreamyard_monkey",),
     ("badge:trio",), "Striaton City's gym"),
    ("basic_badge", "Basic Badge — Lenora", ("trio_badge",),
     ("badge:trio", "item:hm01_cut", "item:c_gear", "flag:dreamyard_tree",
      "flag:wellspring_cave", "flag:nacrene_n"), ("badge:basic",), "Nacrene City"),
    ("insect_badge", "Insect Badge — Burgh", ("basic_badge",),
     ("badge:basic", "flag:dragon_skull_chase", "item:dowsing_machine", "flag:prime_pier_munna"),
     ("badge:insect",), "Castelia City's gym"),
    ("bolt_badge", "Bolt Badge — Elesa", ("insect_badge",),
     ("badge:insect", "flag:nimbasa_daycare", "flag:nimbasa_ferris_wheel"),
     ("badge:bolt",), "Nimbasa City's gym"),
    ("quake_badge", "Quake Badge — Clay", ("bolt_badge",),
     ("badge:bolt", "flag:cold_storage"), ("badge:quake",), "Driftveil City's gym"),
    ("jet_badge", "Jet Badge — Skyla", ("quake_badge",),
     ("badge:quake", "flag:celestial_tower_bell"), ("badge:jet",), "Mistralton City's gym"),
    ("freeze_badge", "Freeze Badge — Brycen", ("jet_badge",),
     ("badge:jet", "flag:twist_mountain"), ("badge:freeze",), "Icirrus City's gym"),
    ("legend_badge", "Legend Badge — Iris", ("freeze_badge",),
     ("badge:freeze", "flag:dragonspiral_reshiram", "flag:relic_castle", "item:dark_stone",
      "flag:tubeline_ghetsis", "flag:route10_cheren"), ("badge:legend",), "Opelucid City's gym"),
    ("victory_road", "Victory Road", ("legend_badge",), BADGE_KEYS, (), "Victory Road"),
    ("elite_four", "Elite Four — any order", ("victory_road",), ELITE_KEYS,
     ("flag:elite_four_complete",), "Pokémon League"),
    ("n_castle", "N's Castle", ("elite_four",),
     ("flag:elite_four_complete", "flag:champion_room", "capacity:zekrom_slot"),
     ("flag:n_castle_entered",), "N's Castle"),
    ("zekrom", "Catch Zekrom", ("n_castle",),
     ("flag:n_castle_entered", "item:dark_stone", "capacity:zekrom_slot"),
     ("capture:zekrom",), "N's Castle"),
    ("n_battle", "Defeat N", ("zekrom",), ("capture:zekrom",),
     ("defeat:n_final",), "N's Castle"),
    ("ghetsis", "Defeat Ghetsis", ("n_battle",), ("defeat:n_final",),
     ("defeat:ghetsis",), "N's Castle"),
    ("hall_of_fame", "First Hall of Fame", ("ghetsis",),
     BADGE_KEYS + ELITE_KEYS + ("capture:zekrom", "defeat:n_final", "defeat:ghetsis",
                                "flag:elite_four_complete", "flag:n_castle_entered"),
     ("flag:hall_of_fame",), "Hall of Fame"),
    ("credits", "Credits", ("hall_of_fame",), ("flag:hall_of_fame",),
     ("flag:credits",), "Credits"),
)


def build_story_graph(book: Optional[EvidenceBook] = None):
    """Build the symbolic route; pass decode_rom_evidence() for local IDs."""
    book = book or EvidenceBook.empty()
    gates = {}

    def documented(value):
        return Evidence(DOCUMENTED, value, (BEAT_PLAN, GAME_INFO))

    def add(key, kind, label, identifier, id_kind, required=True, name=None):
        gates[key] = Gate(key, kind, label, name or documented(label), identifier,
                          id_kind, required)

    for key, label in FLAG_LABELS.items():
        add(key, GateKind.FLAG, label,
            _unknown("no semantic story-flag name mapping in local decoders", (EVENTS_DECODER,)),
            "event_flag")
    for key, label in BADGE_LABELS.items():
        add(key, GateKind.BADGE, label,
            _unknown("no local badge-bit name mapping", (EVENTS_DECODER, DATA_SOURCE)),
            "badge_bit")
    for key, label in DEFEAT_LABELS.items():
        add(key, GateKind.DEFEAT, label,
            _unknown("no local leader-name to trainer/defeat-flag mapping", (EVENTS_DECODER,)),
            "trainer_or_defeat_flag")

    def item(key, label, table_name, required=True):
        identifier = (book.items.get(table_name) if table_name else None)
        if identifier is None:
            identifier = _unknown("no exact local item-table entry for " + label)
        add(key, GateKind.ITEM, label, identifier, "item_id", required)

    item("item:pokedex", "Pokédex", None)
    item("item:town_map", "Town Map", "Town Map")
    item("item:hm01_cut", "HM01 Cut", "HM01")
    item("item:c_gear", "C-Gear", None)
    item("item:dowsing_machine", "Dowsing MCHN", "Dowsing Machine")
    item("item:dark_stone", "Dark Stone", "Dark Stone")
    # These are documented route pickups, not proven required story gates.
    item("item:master_ball", "Master Ball (optional capture aid)", "Master Ball", False)
    item("item:max_potion", "N's Castle Max Potion (optional pickup)", "Max Potion", False)
    item("item:max_revive", "N's Castle Max Revive (optional pickup)", "Max Revive", False)
    item("item:ultra_ball", "N's Castle Ultra Ball (optional pickup)", "Ultra Ball", False)
    item("item:rare_candy", "N's Castle Rare Candy (optional pickup)", "Rare Candy", False)
    item("item:full_restore", "N's Castle Full Restore (optional pickup)", "Full Restore", False)
    add("item:hm03_surf", GateKind.ITEM, "HM03 Surf (requirement unresolved)",
        _unknown("no exact local item-table mapping used for this conflict"),
        "item_id", False,
        Evidence(BLOCKED, None, (BEAT_PLAN, GAME_INFO),
                 "BEAT_PLAN lists Surf in the route; GAME_INFO says only Cut is required"))
    add("capture:zekrom", GateKind.CAPTURE, "Catch Zekrom",
        _unknown("no semantic Zekrom capture-flag mapping; species ID is not a capture flag",
                 (EVENTS_DECODER, DATA_SOURCE)), "capture_flag")
    add("capacity:zekrom_slot", GateKind.CAPACITY, "Free party or PC slot for Zekrom",
        _unknown("no offline party/PC capacity layout decoder", (EVENTS_DECODER,)),
        "save_capacity")

    stages = []
    for key, label, after, required, grants, zone_name in STAGE_ROWS:
        zone = book.zones.get(zone_name)
        if zone is None:
            zone = _unknown("no exact local location-table/ROM zone evidence for " + zone_name)
        stages.append(Stage(key, label, tuple(after), tuple(required), tuple(grants),
                            zone_name, zone))
    return StoryGraph(stages, gates.values(), book)


class StoryGraph:
    """Validated stage edges and immutable, explicitly sourced state transitions."""

    def __init__(self, stages, gates, book: Optional[EvidenceBook] = None):
        stage_list = tuple(stages)
        gate_list = tuple(gates)
        self.stages = MappingProxyType({stage.key: stage for stage in stage_list})
        self.gates = MappingProxyType({gate.key: gate for gate in gate_list})
        self.order = tuple(stage.key for stage in stage_list)
        self.book = book or EvidenceBook.empty()
        if len(self.stages) != len(stage_list) or len(self.gates) != len(gate_list):
            raise ValueError("duplicate stage or gate key")
        granted_by = {}
        for stage in stage_list:
            for key in stage.after:
                if key not in self.stages or key == stage.key:
                    raise ValueError("invalid stage predecessor: " + key)
            for key in stage.gates + stage.grants:
                if key not in self.gates:
                    raise ValueError("unknown stage gate: " + key)
                if not self.gates[key].required:
                    raise ValueError("optional gate cannot be required/granted: " + key)
            for key in stage.grants:
                if key in granted_by:
                    raise ValueError("duplicate stage grant: " + key)
                granted_by[key] = stage.key
        self.granted_by = MappingProxyType(granted_by)
        self._check_acyclic()

    def _check_acyclic(self):
        visiting = set()
        visited = set()

        def visit(key):
            if key in visiting:
                raise ValueError("cycle in story graph")
            if key in visited:
                return
            visiting.add(key)
            for predecessor in self.stages[key].after:
                visit(predecessor)
            visiting.remove(key)
            visited.add(key)

        for key in self.order:
            visit(key)

    def _state_problems(self, state):
        problems = []
        for key, evidence in state.facts.items():
            if key not in self.gates:
                problems.append("unknown fact:" + key)
            elif not evidence.assertable:
                problems.append("unassertable fact:%s=%s" % (key, evidence.status))
            owner = self.granted_by.get(key)
            if owner is not None:
                if owner not in state.completed:
                    problems.append("ungranted fact:" + key)
                elif evidence != state.stage_evidence.get(owner):
                    problems.append("grant evidence mismatch:" + key)
        for key in state.completed:
            if key not in self.stages:
                problems.append("unknown completed stage:" + key)
        for key in state.stage_evidence:
            if key not in state.completed:
                problems.append("stage evidence without completion:" + key)
        for key in state.completed:
            if key not in self.stages:
                continue
            stage = self.stages[key]
            evidence = state.stage_evidence.get(key)
            if evidence is None or not evidence.assertable:
                problems.append("missing stage evidence:" + key)
            for predecessor in stage.after:
                if predecessor not in state.completed:
                    problems.append("invalid history:%s needs %s" % (key, predecessor))
            for gate in stage.gates + stage.grants:
                if gate not in state.facts:
                    problems.append("invalid history:%s missing %s" % (key, gate))
        return tuple(problems)

    def check(self, stage_key, state):
        if stage_key not in self.stages:
            return Decision(UNSUPPORTED, stage_key, ("unknown stage",))
        problems = self._state_problems(state)
        if stage_key in state.completed:
            return Decision(UNSUPPORTED, stage_key, ("stage already completed",))
        stage = self.stages[stage_key]
        missing = ["stage:" + key for key in stage.after if key not in state.completed]
        unknown = []
        blocked = []
        for key in stage.gates:
            gate = self.gates[key]
            if gate.name.status == BLOCKED:
                blocked.append("gate:" + key)
            elif gate.name.status == UNKNOWN:
                unknown.append("gate:" + key)
            fact = state.facts.get(key)
            if fact is None:
                missing.append("gate:" + key)
            elif fact.status == BLOCKED:
                blocked.append("fact:" + key)
            elif fact.status == UNKNOWN:
                unknown.append("fact:" + key)
        reasons = tuple(blocked + unknown + missing + list(problems))
        if blocked or problems:
            status = BLOCKED
        elif unknown:
            status = UNKNOWN
        elif missing:
            status = MISSING
        else:
            status = ALLOWED
        return Decision(status, stage_key, reasons)

    def assert_fact(self, state, key, evidence):
        """Add a sourced non-granted assertion; never accept a bare boolean."""
        if key not in self.gates:
            raise StoryBlocked(Decision(UNSUPPORTED, key, ("unknown gate",)))
        owner = self.granted_by.get(key)
        if owner is not None:
            raise StoryBlocked(Decision(UNSUPPORTED, key,
                                        ("stage-granted fact; complete " + owner,)))
        if not isinstance(evidence, Evidence) or not evidence.assertable:
            raise StoryBlocked(Decision(BLOCKED, key, ("fact evidence is UNKNOWN/BLOCKED",)))
        if not self.gates[key].name.assertable:
            raise StoryBlocked(Decision(BLOCKED, key, ("gate name is UNKNOWN/BLOCKED",)))
        facts = dict(state.facts)
        facts[key] = evidence
        return StoryState(state.completed, facts, state.stage_evidence)

    def apply(self, stage_key, state, evidence):
        """Complete one stage iff its history and every required gate pass."""
        if not isinstance(evidence, Evidence) or not evidence.assertable:
            raise StoryBlocked(Decision(BLOCKED, stage_key, ("stage evidence is UNKNOWN/BLOCKED",)))
        decision = self.check(stage_key, state)
        if not decision.allowed:
            raise StoryBlocked(decision)
        stage = self.stages[stage_key]
        facts = dict(state.facts)
        for key in stage.grants:
            facts[key] = evidence
        completed = set(state.completed)
        completed.add(stage_key)
        stage_evidence = dict(state.stage_evidence)
        stage_evidence[stage_key] = evidence
        return StoryState(frozenset(completed), facts, stage_evidence)

    def required_verification_gaps(self):
        """Identity/zone evidence missing for a ROM-verified first HoF."""
        gaps = []
        for stage_key in self.order:
            if stage_key == "credits":
                break
            stage = self.stages[stage_key]
            if stage.zone.status != ROM_DECODED:
                gaps.append("zone:%s=%s" % (stage_key, stage.zone.status))
            for key in stage.gates + stage.grants:
                identifier = self.gates[key].identifier
                if identifier.status != ROM_DECODED:
                    gaps.append("id:%s=%s" % (key, identifier.status))
        return tuple(sorted(set(gaps)))

    def verify_hall_of_fame(self, state):
        """Return VERIFIED only with complete ROM_DECODED route evidence."""
        missing = []
        gaps = list(self.required_verification_gaps())
        try:
            last = self.order.index("hall_of_fame")
        except ValueError:
            return Verification(False, ("stage:hall_of_fame",), tuple(gaps))
        for stage_key in self.order[:last + 1]:
            stage = self.stages[stage_key]
            if stage_key not in state.completed:
                missing.append("stage:" + stage_key)
                continue
            evidence = state.stage_evidence.get(stage_key)
            if evidence is None or evidence.status != ROM_DECODED:
                gaps.append("stage-evidence:%s=%s" %
                            (stage_key, evidence.status if evidence else "MISSING"))
            for key in stage.gates + stage.grants:
                fact = state.facts.get(key)
                if fact is None:
                    missing.append("gate:" + key)
                elif fact.status != ROM_DECODED:
                    gaps.append("fact:%s=%s" % (key, fact.status))
        problems = self._state_problems(state)
        gaps.extend(problems)
        return Verification(not missing and not gaps, tuple(sorted(set(missing))),
                            tuple(sorted(set(gaps))))


def load_story_graph(rom_path=ROM_PATH, data_path=DATA_PATH):
    """Load the route with local ROM/table evidence; no live state is read."""
    return build_story_graph(decode_rom_evidence(rom_path, data_path))
