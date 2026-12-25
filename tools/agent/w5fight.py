"""Offline Fight planning and fail-closed validation for Pokémon White.

The canonical snapshot mapping has ``screen``, ``classification``, ``party``,
``battle_id``, ``generation``, and ``position`` keys.  ``arrival_facing`` is
optional only when absent from the original mapping; a present value must be
validated, attested evidence, never null.  Non-null arrival evidence also
requires the canonical atomic fields ``ram.sha256`` and
``evidence.before.{capture_seq,frame_sha256}``; no aliases are accepted.
``team`` and ``battle_kind`` remain the snapshot aliases for ``party`` and
``classification``; conflicting dual fields are rejected.  Only wild, single
(rule/multi_mode zero), pending battles are accepted.  Party slots are the
one-based slots emitted by ``gen5ram.decode_mon``; screen/current
``party_index`` values are zero-based indices into that party sequence.

Shared ``w5facing`` helpers define stable identity and capture freshness.
Only the five ``FRESH_FIELDS`` are excluded from facing identity.  With non-null
arrival evidence, every fresh read must strictly increase ``capture_seq`` and
preserve position and the shared canonical ``identity_digest(record)``.  List and
tuple containers compare by canonical content, not Python container type; normalized
``facing_identity(record)`` deep copies remain in evidence.  Full records and
hashes may change.  Stable decision
signatures bind context, position, and stable facing identity.  Full decision
signatures additionally bind current RAM/frame/sequence evidence and the shared
per-capture digest.  Confirmations, errors, and journals retain deep-copied
stable and per-capture evidence.

``FightPlanner.plan`` is pure apart from injectable ROM menu lookup.  Execution
is disabled unless the caller explicitly constructs with ``allow_input=True``
and injects a transport providing ``read()`` and ``touch(x, y)``.  No driver,
MCP, emulator, OCR, legacy input, or public ``act`` path is imported or called.
Every touch is preceded by fresh snapshot validation and followed by a fresh
read.  A process-shared journal is used by default; inject a shared
``DecisionJournal`` when composing planners explicitly.
"""
import copy
import hashlib
import json
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Optional, Tuple, Union

if __package__:
    from . import w5facing
else:
    import w5facing


BattleId = Union[str, Tuple[int, ...]]
SELECTORS = tuple("move:%d" % index for index in range(4))
ACTION_CENTER = (127, 84)
NATIVE_WIDTH = 256
NATIVE_HEIGHT = 192
CONFIRMATION_KINDS = frozenset(("battle_animation", "battle_message", "battle_reply_wait"))
FACING_DIRECTIONS = frozenset(("up", "down", "left", "right"))
_MISSING = object()


class FightError(RuntimeError):
    """Stable validation/transport error with typed, non-outcome evidence."""

    def __init__(self, code: str, message: str, evidence: Optional[Mapping] = None,
                 input_sent: bool = False):
        super().__init__(message)
        self.code = code
        self.evidence = dict(evidence or {})
        self.input_sent = input_sent


@dataclass(frozen=True)
class FightSnapshot:
    screen: Mapping
    classification: Mapping
    party: Tuple[Mapping, ...]
    battle_id: BattleId
    generation: int
    position: Optional[Mapping] = None
    arrival_facing: Optional[Mapping] = None
    arrival_facing_present: Optional[bool] = None
    capture_seq: Optional[int] = None
    ram_sha256: Optional[str] = None
    frame_sha256: Optional[str] = None


@dataclass(frozen=True)
class FacingEvidence:
    crossing_key: Tuple[int, int, int, int]
    checkpoint: str
    checkpoint_identity: str
    authorized_timing_digest: str
    expected_facing: str
    generation: Optional[int]
    capture_seq: Optional[int]
    digest: str
    capture_digest: str


@dataclass(frozen=True)
class MoveSelector:
    selector: str
    index: int


@dataclass(frozen=True)
class ClassificationEvidence:
    kind: str
    rule: int
    multi_mode: int
    outcome_status: str


@dataclass(frozen=True)
class ReadinessEvidence:
    kind: str
    screen: int
    pending: int


@dataclass(frozen=True)
class MoveEvidence:
    selector: str
    index: int
    move_id: int
    pp: int
    party_index: int
    party_slot: int
    species_id: int
    enabled: Optional[bool]
    entry_validated: bool
    fingerprint: str


@dataclass(frozen=True)
class TouchPlan:
    decision: str
    selector: str
    index: int
    region: Tuple[int, int, int, int]
    point: Tuple[int, int]
    evidence_hash: str
    stable_decision_signature: str
    decision_signature: str

    @property
    def x(self) -> int:
        return self.point[0]

    @property
    def y(self) -> int:
        return self.point[1]


@dataclass(frozen=True)
class FightPlan:
    battle_id: BattleId
    generation: int
    selector: str
    move_index: int
    move_id: int
    party_slot: int
    start_screen: str
    base_hash: str
    context_hash: str
    screen_hash: str
    move_evidence: MoveEvidence
    fight_touch: Optional[TouchPlan]
    move_touch: TouchPlan
    _snapshot: FightSnapshot = field(repr=False)

    @property
    def decision_signature(self) -> str:
        return (self.fight_touch or self.move_touch).decision_signature

    @property
    def stable_decision_signature(self) -> str:
        return (self.fight_touch or self.move_touch).stable_decision_signature

    @property
    def touch_count(self) -> int:
        return int(self.fight_touch is not None) + 1

    @property
    def journal_signatures(self) -> Tuple[str, ...]:
        return tuple(touch.decision_signature for touch in self.touches)

    @property
    def stable_journal_signatures(self) -> Tuple[str, ...]:
        return tuple(touch.stable_decision_signature for touch in self.touches)

    @property
    def touches(self) -> Tuple[TouchPlan, ...]:
        return ((self.fight_touch,) if self.fight_touch is not None else ()) + (self.move_touch,)

    @property
    def position(self) -> Mapping:
        return copy.deepcopy(self._snapshot.position)

    @property
    def arrival_facing(self) -> Optional[Mapping]:
        return copy.deepcopy(self._snapshot.arrival_facing)

    @property
    def arrival_facing_present(self) -> bool:
        return bool(self._snapshot.arrival_facing_present)

    @property
    def facing_identity(self) -> Optional[Mapping]:
        return _identity_copy(self._snapshot.arrival_facing)

    @property
    def facing_evidence(self) -> Optional[FacingEvidence]:
        return _facing_evidence(self._snapshot)

    @property
    def capture_seq(self) -> Optional[int]:
        return self._snapshot.capture_seq if self.arrival_facing_present else None

    @property
    def position_hash(self) -> str:
        return _hash(self._snapshot.position)

    @property
    def arrival_facing_hash(self) -> Optional[str]:
        return (_capture_digest(self._snapshot.arrival_facing)
                if self._snapshot.arrival_facing_present else None)

    @property
    def capture_digest(self) -> Optional[str]:
        return self.arrival_facing_hash

    def _stable_integrity(self) -> Tuple:
        facing = self.facing_evidence
        return (self.battle_id, self.generation, self.selector, self.move_index,
                self.move_id, self.party_slot, self.start_screen, self.base_hash,
                self.context_hash, self.screen_hash, self.move_evidence,
                self.fight_touch.stable_decision_signature if self.fight_touch else None,
                self.move_touch.stable_decision_signature, self._snapshot.position,
                self._snapshot.arrival_facing_present,
                self.position_hash, facing.checkpoint_identity if facing else None,
                facing.authorized_timing_digest if facing else None)

    def _integrity(self) -> Tuple:
        return (self._stable_integrity(), self._snapshot.arrival_facing,
                self.arrival_facing_hash, self._snapshot.capture_seq,
                self._snapshot.ram_sha256, self._snapshot.frame_sha256,
                self.facing_evidence,
                self.fight_touch.decision_signature if self.fight_touch else None,
                self.move_touch.decision_signature)


@dataclass(frozen=True)
class JournalEntry:
    battle_id: BattleId
    generation: int
    decision_signature: str
    stable_decision_signature: str
    decision: str
    selector: str
    point: Tuple[int, int]
    screen_hash: str
    position: Mapping
    arrival_facing: Optional[Mapping]
    arrival_facing_present: bool
    facing_identity: Optional[Mapping]
    facing_evidence: Optional[FacingEvidence]
    position_hash: str
    arrival_facing_hash: Optional[str]

    @property
    def crossing_key(self) -> Optional[Tuple[int, int, int, int]]:
        return self.facing_evidence.crossing_key if self.facing_evidence else None

    @property
    def checkpoint(self) -> Optional[str]:
        return self.facing_evidence.checkpoint if self.facing_evidence else None

    @property
    def checkpoint_identity(self) -> Optional[str]:
        return self.facing_evidence.checkpoint_identity if self.facing_evidence else None

    @property
    def authorized_timing_digest(self) -> Optional[str]:
        return self.facing_evidence.authorized_timing_digest if self.facing_evidence else None

    @property
    def capture_seq(self) -> Optional[int]:
        return self.facing_evidence.capture_seq if self.facing_evidence else None

    @property
    def capture_digest(self) -> Optional[str]:
        return self.facing_evidence.capture_digest if self.facing_evidence else None


@dataclass(frozen=True)
class ActionEvidence:
    kind: int
    move_id: int
    target_pos: int


@dataclass(frozen=True)
class ScreenEvidence:
    kind: Optional[str]
    screen: Optional[int]
    awaiting: Optional[str]
    hash: str
    action: Optional[ActionEvidence]


@dataclass(frozen=True)
class Confirmation:
    status: str
    reason: str
    battle_id: BattleId
    generation: int
    base_hash: str
    before_hash: str
    after_hash: str
    screen: ScreenEvidence
    move_evidence: MoveEvidence
    touches: Tuple[TouchPlan, ...]
    journal: Tuple[JournalEntry, ...]
    position: Mapping
    arrival_facing: Optional[Mapping]
    arrival_facing_present: bool
    facing_identity: Optional[Mapping]
    facing_evidence: Optional[FacingEvidence]
    position_hash: str
    arrival_facing_hash: Optional[str]

    @property
    def crossing_key(self) -> Optional[Tuple[int, int, int, int]]:
        return self.facing_evidence.crossing_key if self.facing_evidence else None

    @property
    def checkpoint(self) -> Optional[str]:
        return self.facing_evidence.checkpoint if self.facing_evidence else None

    @property
    def checkpoint_identity(self) -> Optional[str]:
        return self.facing_evidence.checkpoint_identity if self.facing_evidence else None

    @property
    def authorized_timing_digest(self) -> Optional[str]:
        return self.facing_evidence.authorized_timing_digest if self.facing_evidence else None

    @property
    def capture_seq(self) -> Optional[int]:
        return self.facing_evidence.capture_seq if self.facing_evidence else None

    @property
    def capture_digest(self) -> Optional[str]:
        return self.facing_evidence.capture_digest if self.facing_evidence else None

    @property
    def touch_count(self) -> int:
        return len(self.touches)

    @property
    def decision_signatures(self) -> Tuple[str, ...]:
        return tuple(entry.decision_signature for entry in self.journal)


class DecisionJournal:
    """Atomic duplicate suppression with exact and logical decision keys."""

    def __init__(self):
        self._entries = {}
        self._logical = {}
        self._lock = threading.RLock()

    @staticmethod
    def _key(battle_id: BattleId, generation: int, signature: str) -> Tuple:
        return battle_id, generation, signature

    @staticmethod
    def _logical_key(battle_id: BattleId, generation: int, touch: TouchPlan) -> Tuple:
        return battle_id, generation, touch.decision, touch.selector, touch.index

    @staticmethod
    def _same_stable_evidence(previous: JournalEntry, fields: Mapping,
                              touch: TouchPlan) -> bool:
        facing = fields["facing_evidence"]
        previous_facing = previous.facing_evidence
        return all((
            previous.stable_decision_signature == touch.stable_decision_signature,
            previous.position == fields["position"],
            previous.arrival_facing_present == fields["arrival_facing_present"],
            previous.position_hash == fields["position_hash"],
            (previous_facing.checkpoint_identity if previous_facing else None)
                == (facing.checkpoint_identity if facing else None),
            (previous_facing.authorized_timing_digest if previous_facing else None)
                == (facing.authorized_timing_digest if facing else None),
        ))

    @staticmethod
    def _raise_duplicate(code: str, previous: JournalEntry, signature: str,
                         fields: Mapping, input_sent: bool) -> None:
        raise FightError(code, "decision or its evidence was already journaled", {
            "journal_entry": copy.deepcopy(previous),
            "attempted_decision_signature": signature,
            "attempted_position": copy.deepcopy(fields["position"]),
            "attempted_arrival_facing": copy.deepcopy(fields["arrival_facing"]),
            "attempted_facing_identity": copy.deepcopy(fields["facing_identity"]),
            "attempted_facing_evidence": fields["facing_evidence"],
            "attempted_position_hash": fields["position_hash"],
            "attempted_arrival_facing_hash": fields["arrival_facing_hash"],
        }, input_sent=input_sent)

    def check(self, battle_id: BattleId, generation: int, signature: str,
              touch: Optional[TouchPlan] = None,
              snapshot: Optional[FightSnapshot] = None) -> None:
        key = self._key(battle_id, generation, signature)
        if touch is None:
            with self._lock:
                if key in self._entries:
                    raise FightError("DUPLICATE_DECISION", "decision was already journaled", {
                        "battle_id": battle_id, "generation": generation,
                        "decision_signature": signature,
                        "journal_entry": copy.deepcopy(self._entries[key]),
                    }, input_sent=True)
            return
        if snapshot is None:
            raise FightError("JOURNAL_EVIDENCE_MISSING", "journal check requires a validated snapshot")
        fields = _journal_fields(snapshot)
        logical = self._logical_key(battle_id, generation, touch)
        with self._lock:
            previous = self._logical.get(logical) or self._entries.get(key)
            if previous is not None:
                duplicate = self._same_stable_evidence(previous, fields, touch)
                code = "DUPLICATE_DECISION" if duplicate else "DECISION_EVIDENCE_CHANGED"
                self._raise_duplicate(code, previous, signature, fields, input_sent=True)

    def record(self, battle_id: BattleId, generation: int, touch: TouchPlan,
               screen_hash: str, snapshot: Optional[FightSnapshot] = None) -> JournalEntry:
        if snapshot is None:
            raise FightError("JOURNAL_EVIDENCE_MISSING", "journal record requires a validated snapshot")
        fields = _journal_fields(snapshot, screen_hash)
        key = self._key(battle_id, generation, touch.decision_signature)
        logical = self._logical_key(battle_id, generation, touch)
        with self._lock:
            previous = self._logical.get(logical) or self._entries.get(key)
            if previous is not None:
                duplicate = (previous.screen_hash == screen_hash
                             and self._same_stable_evidence(previous, fields, touch))
                code = "DUPLICATE_DECISION" if duplicate else "DECISION_EVIDENCE_CHANGED"
                self._raise_duplicate(code, previous, touch.decision_signature, fields, input_sent=True)
            entry = JournalEntry(
                battle_id, generation, touch.decision_signature,
                touch.stable_decision_signature, touch.decision,
                touch.selector, touch.point, screen_hash, **fields
            )
            self._entries[key] = copy.deepcopy(entry)
            self._logical[logical] = copy.deepcopy(entry)
            return copy.deepcopy(entry)

    @property
    def entries(self) -> Tuple[JournalEntry, ...]:
        with self._lock:
            return copy.deepcopy(tuple(self._entries.values()))


_PROCESS_JOURNAL = DecisionJournal()


def _fail(code: str, message: str, **evidence: Any) -> None:
    raise FightError(code, message, evidence)


def _required(mapping: Mapping, name: str, code: str) -> Any:
    if name not in mapping:
        _fail(code, "missing required field %s" % name, field=name)
    return mapping[name]


def _integer(value: Any, code: str, label: str, minimum: Optional[int] = None) -> int:
    if type(value) is not int or (minimum is not None and value < minimum):
        _fail(code, "invalid integer %s" % label, field=label, value=value)
    return value


def validate_selector(selector: Any) -> MoveSelector:
    """Accept exactly the four canonical strings move:0 through move:3."""
    if type(selector) is not str or selector not in SELECTORS:
        _fail("INVALID_SELECTOR", "selector must be exactly move:0, move:1, move:2, or move:3",
              selector=selector)
    return MoveSelector(selector, int(selector.rsplit(":", 1)[1]))


def validate_classification(classification: Any) -> ClassificationEvidence:
    """Require wild, single, pending evidence; never infer it from species/text."""
    if not isinstance(classification, Mapping):
        _fail("CLASSIFICATION_INVALID", "classification must be a mapping")
    kind = _required(classification, "class", "CLASSIFICATION_INVALID")
    rule = _required(classification, "rule", "CLASSIFICATION_INVALID")
    multi_mode = _required(classification, "multi_mode", "CLASSIFICATION_INVALID")
    status = _required(classification, "outcome_status", "CLASSIFICATION_INVALID")
    if type(kind) is not str or kind != "wild":
        _fail("NON_WILD_BATTLE_UNSUPPORTED", "only a verified wild classification is accepted",
              classification=kind)
    if type(rule) is not int or rule != 0 or type(multi_mode) is not int or multi_mode != 0:
        _fail("NON_SINGLE_BATTLE_UNSUPPORTED", "only rule=0/multi_mode=0 is accepted",
              rule=rule, multi_mode=multi_mode)
    if type(status) is not str or status != "pending":
        _fail("BATTLE_NOT_PENDING", "classification outcome_status must be pending",
              outcome_status=status)
    for alias in ("kind", "result"):
        if alias in classification and classification[alias] != "wild":
            _fail("CLASSIFICATION_CONFLICT", "classification aliases disagree", alias=alias)
    if "supported" in classification and classification["supported"] is not True:
        _fail("CLASSIFICATION_UNSUPPORTED", "classification is not supported")
    for name in ("outcome", "final_outcome"):
        if name in classification and classification[name] is not None:
            _fail("BATTLE_NOT_PENDING", "pending classification contains a final outcome", field=name)
    if "pending" in classification and classification["pending"] is not True:
        _fail("BATTLE_NOT_PENDING", "classification pending flag is not true")
    return ClassificationEvidence(kind, rule, multi_mode, status)


def validate_readiness(screen: Any, expected: Optional[str] = None) -> ReadinessEvidence:
    """Require exact types and values for every input-readiness field."""
    kinds = {
        "action": ("battle_action", 1), "battle_action": ("battle_action", 1),
        "move": ("battle_move", 2), "battle_move": ("battle_move", 2),
    }
    if not isinstance(screen, Mapping):
        _fail("SCREEN_INVALID", "screen must be a mapping")
    if "kind" not in screen or type(screen["kind"]) is not str:
        _fail("READINESS_INVALID", "kind must be a present string", field="kind",
              value=screen.get("kind", _MISSING))
    if "screen" not in screen or type(screen["screen"]) is not int:
        _fail("READINESS_INVALID", "screen must be a present integer", field="screen",
              value=screen.get("screen", _MISSING))
    if expected is None:
        expected = {"battle_action": "action", "battle_move": "move"}.get(screen["kind"])
        if expected is None:
            _fail("SCREEN_MISMATCH", "unexpected battle screen", actual=screen["kind"],
                  screen=screen["screen"])
    if expected not in kinds:
        _fail("INVALID_EXPECTED_SCREEN", "expected must be action or move", expected=expected)
    kind, number = kinds[expected]
    if screen["kind"] != kind or screen["screen"] != number:
        _fail("SCREEN_MISMATCH", "unexpected battle screen", expected=kind,
              actual=screen["kind"], screen=screen["screen"])
    if screen.get("awaiting") != "choice":
        _fail("READINESS_INVALID", "awaiting must be exactly 'choice'", field="awaiting",
              value=screen.get("awaiting"))
    for name, wanted in (("busy", False), ("input_locked", False),
                         ("input_enabled", True), ("choice_made", False)):
        if name not in screen or screen[name] is not wanted:
            _fail("READINESS_INVALID", "readiness field %s has the wrong type or value" % name,
                  field=name, value=screen.get(name, _MISSING))
    if "pending" not in screen or type(screen["pending"]) is not int or screen["pending"] != -1:
        _fail("READINESS_INVALID", "pending must be an integer exactly equal to -1",
              field="pending", value=screen.get("pending", _MISSING))
    return ReadinessEvidence(kind, number, -1)


def region_center(region: Any) -> Tuple[int, int]:
    """Validate one w5menu ``(top, bottom, left, right)`` region and its center."""
    if not isinstance(region, (list, tuple)) or len(region) != 4 \
            or any(type(value) is not int for value in region):
        _fail("REGION_INVALID", "region must contain four integers", region=region)
    top, bottom, left, right = region
    if not (0 <= top <= bottom <= NATIVE_HEIGHT and 0 <= left <= right < NATIVE_WIDTH):
        _fail("REGION_INVALID", "region is outside native 256x192 bounds", region=region)
    point = ((left + right) // 2, (top + bottom) // 2)
    if not (0 <= point[0] < NATIVE_WIDTH and 0 <= point[1] < NATIVE_HEIGHT):
        _fail("COORDINATE_OUT_OF_BOUNDS", "region center is outside native touch bounds",
              region=region, point=point)
    return point


def _json_safe(value: Any) -> Any:
    if value is None or type(value) in (bool, int, str):
        return value
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            _fail("HASH_TYPE", "mapping keys must be strings")
        return {key: _json_safe(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    _fail("HASH_TYPE", "unsupported value in typed evidence hash", type=type(value).__name__)


def _hash(value: Any) -> str:
    try:
        encoded = json.dumps(_json_safe(value), sort_keys=True, separators=(",", ":"),
                             ensure_ascii=True, allow_nan=False)
    except FightError:
        raise
    except (TypeError, ValueError) as exc:
        raise FightError("HASH_TYPE", "typed evidence is not canonical JSON") from exc
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _identity_copy(record: Any) -> Optional[Mapping]:
    if record is None:
        return None
    try:
        return w5facing.facing_identity(copy.deepcopy(dict(record)))
    except (TypeError, ValueError) as exc:
        raise FightError("ARRIVAL_FACING_UNPROVEN", "facing identity is not canonical") from exc


def _capture_digest(record: Any) -> Optional[str]:
    if record is None:
        return None
    try:
        return w5facing.capture_digest(copy.deepcopy(dict(record)))
    except (TypeError, ValueError) as exc:
        raise FightError("HASH_TYPE", "capture evidence is not canonical") from exc


def _fresh_copy(record: Mapping, ram_sha256: Any, frame_sha256: Any,
                capture_seq: Any) -> Mapping:
    try:
        return w5facing.validate_capture_freshness(
            copy.deepcopy(dict(record)), ram_sha256, frame_sha256, capture_seq)
    except (TypeError, ValueError) as exc:
        message = str(exc)
        if message.startswith("missing"):
            code = "ARRIVAL_FACING_UNPROVEN"
        elif "capture_seq" in message:
            code = "ARRIVAL_FACING_SEQUENCE"
        elif "RAM hash" in message or "frame hash" in message:
            code = "ARRIVAL_FACING_HASH_MISMATCH"
        else:
            code = "ARRIVAL_FACING_UNPROVEN"
        raise FightError(code, message, {"freshness_error": message}) from exc


_POSITION_FIELDS = frozenset(("zone", "zone_name", "parent_zone", "x", "y", "height",
                              "facing", "dir_disp", "pos_fx"))
_ARRIVAL_FIELDS = frozenset((
    "attested", "crossing_key", "source_exit_dir", "target_exit_dir", "stage",
    "checkpoint", "expected_facing", "script_timing", "generation", "capture_seq",
    "before_ram_sha256", "after_ram_sha256", "before_frame_sha256", "after_frame_sha256",
))
_ARRIVAL_HASH_FIELDS = w5facing.FRESH_FIELDS[1:]
_TIMING_FIELDS = frozenset(("authorized", "script_id", "timing", "crossing_key", "expected_facing"))
_HEX_DIGITS = frozenset("0123456789abcdef")


def _validated_position(value: Any) -> Mapping:
    if value is None:
        _fail("POSITION_MISSING", "position evidence is required")
    if not isinstance(value, Mapping):
        _fail("POSITION_INVALID", "position must be a mapping")
    unknown = set(value) - _POSITION_FIELDS
    if unknown:
        _fail("POSITION_INVALID", "position contains unsupported/decoy fields",
              fields=sorted(unknown))
    for name in ("zone", "x", "y", "facing"):
        if name not in value:
            _fail("POSITION_MISSING", "position is missing " + name, field=name)
    _integer(value["zone"], "POSITION_INVALID", "position.zone", 0)
    _integer(value["x"], "POSITION_INVALID", "position.x")
    _integer(value["y"], "POSITION_INVALID", "position.y")
    if type(value["facing"]) is not str or value["facing"] not in FACING_DIRECTIONS:
        _fail("POSITION_FACING_INVALID", "position facing is missing or uncertain",
              facing=value["facing"])
    for name in ("height", "parent_zone", "dir_disp"):
        if name in value:
            _integer(value[name], "POSITION_INVALID", "position." + name)
    if "zone_name" in value and value["zone_name"] is not None \
            and type(value["zone_name"]) is not str:
        _fail("POSITION_INVALID", "position.zone_name must be a string or None")
    if "pos_fx" in value:
        pos_fx = value["pos_fx"]
        if not isinstance(pos_fx, (list, tuple)) or len(pos_fx) != 3 \
                or any(type(part) is not int for part in pos_fx):
            _fail("POSITION_INVALID", "position.pos_fx must contain three integers")
    return copy.deepcopy(dict(value))


def _crossing_key(value: Any) -> Tuple[int, int, int, int]:
    if not isinstance(value, (list, tuple)) or len(value) != 4 \
            or any(type(part) is not int or part < 0 for part in value):
        _fail("CROSSING_KEY_INVALID", "crossing_key must contain four non-negative integers",
              crossing_key=value)
    return tuple(value)


def _digest_field(value: Any, label: str) -> str:
    if type(value) is not str or len(value) != 64 \
            or any(character not in _HEX_DIGITS for character in value):
        _fail("ARRIVAL_FACING_HASH_INVALID", label + " must be lowercase SHA-256", field=label)
    return value


def _validated_arrival(value: Any, present: bool, generation: int,
                       position: Mapping, ram_sha256: Any = None,
                       frame_sha256: Any = None,
                       capture_seq: Any = None) -> Tuple[Optional[Mapping], bool]:
    if not present:
        if value is not None:
            _fail("ARRIVAL_FACING_PRESENT_CONFLICT", "arrival_facing exists without presence evidence")
        return None, False
    if value is None:
        _fail("ARRIVAL_FACING_MISSING", "arrival_facing is present but null")
    if not isinstance(value, Mapping):
        _fail("ARRIVAL_FACING_UNPROVEN", "arrival_facing must be a mapping or None")
    unknown = set(value) - _ARRIVAL_FIELDS
    if unknown:
        _fail("ARRIVAL_FACING_UNPROVEN", "arrival_facing contains unsupported/decoy fields",
              fields=sorted(unknown))
    record = copy.deepcopy(dict(value))
    if "crossing_key" not in record:
        _fail("CROSSING_KEY_MISSING", "arrival_facing is missing crossing_key")
    if "checkpoint" not in record:
        _fail("CHECKPOINT_MISSING", "arrival_facing is missing checkpoint identity")
    if record.get("attested") is not True:
        _fail("ARRIVAL_FACING_UNPROVEN", "arrival_facing must be explicitly attested")
    key = _crossing_key(record["crossing_key"])
    checkpoint = record["checkpoint"]
    if checkpoint not in ("raw_initial", "post_script"):
        _fail("CHECKPOINT_INVALID", "checkpoint must be raw_initial or post_script",
              checkpoint=checkpoint)
    expected = record.get("expected_facing")
    if type(expected) is not str or expected not in FACING_DIRECTIONS:
        _fail("ARRIVAL_FACING_MISMATCH", "expected_facing is missing or uncertain",
              expected_facing=expected)
    if position["zone"] != key[2] or position["facing"] != expected:
        _fail("ARRIVAL_FACING_MISMATCH", "position contradicts crossing target or expected facing",
              position_zone=position["zone"], target_zone=key[2],
              position_facing=position["facing"], expected_facing=expected)
    if ("source_exit_dir" in record) != ("target_exit_dir" in record):
        _fail("ARRIVAL_FACING_UNPROVEN", "source/target exitDir evidence must be paired")
    for name in ("source_exit_dir", "target_exit_dir"):
        if name in record and (type(record[name]) is not int or not 1 <= record[name] <= 4):
            _fail("RAW_EXIT_DIR_UNSUPPORTED", name + " must be an integer in 1..4")
    if "stage" in record and (type(record["stage"]) is not str or not record["stage"]):
        _fail("ARRIVAL_FACING_UNPROVEN", "checkpoint stage must be a non-empty string")
    if "generation" in record:
        _integer(record["generation"], "ARRIVAL_FACING_GENERATION", "arrival_facing.generation", 0)
        if record["generation"] != generation:
            _fail("ARRIVAL_FACING_GENERATION", "checkpoint generation is stale",
                  expected=generation, actual=record["generation"])
    if "capture_seq" in record:
        _integer(record["capture_seq"], "ARRIVAL_FACING_SEQUENCE", "arrival_facing.capture_seq", 0)
    hash_fields = [name for name in _ARRIVAL_HASH_FIELDS if name in record]
    if hash_fields and len(hash_fields) != len(_ARRIVAL_HASH_FIELDS):
        _fail("ARRIVAL_FACING_UNPROVEN", "checkpoint RAM/frame hashes must be complete")
    for name in hash_fields:
        _digest_field(record[name], "arrival_facing." + name)
    if hash_fields and (record["before_ram_sha256"] != record["after_ram_sha256"]
                        or record["before_frame_sha256"] != record["after_frame_sha256"]):
        _fail("ARRIVAL_FACING_HASH_MISMATCH", "checkpoint before/after hashes disagree")

    timing = record.get("script_timing")
    if checkpoint == "raw_initial":
        if timing is not None:
            _fail("ARRIVAL_TIMING_INVALID", "raw_initial cannot carry post-script timing")
    else:
        if "script_timing" not in record:
            _fail("ARRIVAL_TIMING_MISSING", "post_script checkpoint lacks authorized timing")
        if not isinstance(timing, Mapping) or set(timing) != _TIMING_FIELDS:
            _fail("ARRIVAL_TIMING_INVALID", "post_script timing fields are incomplete or unsupported")
        timing = copy.deepcopy(dict(timing))
        if timing.get("authorized") is not True:
            _fail("ARRIVAL_TIMING_UNAUTHORIZED", "post_script timing is not authorized")
        _integer(timing.get("script_id"), "ARRIVAL_TIMING_INVALID", "script_timing.script_id", 0)
        if timing.get("timing") != "after_field_init":
            _fail("ARRIVAL_TIMING_INVALID", "post_script timing must be after_field_init")
        if _crossing_key(timing.get("crossing_key")) != key:
            _fail("ARRIVAL_TIMING_MISMATCH", "authorized timing crossing_key differs")
        if timing.get("expected_facing") != expected:
            _fail("ARRIVAL_TIMING_MISMATCH", "authorized timing facing differs")
    record = _fresh_copy(record, ram_sha256, frame_sha256, capture_seq)
    return record, True


def _facing_evidence(snapshot: FightSnapshot) -> Optional[FacingEvidence]:
    record, present = _validated_arrival(
        snapshot.arrival_facing, bool(snapshot.arrival_facing_present),
        snapshot.generation, snapshot.position, snapshot.ram_sha256,
        snapshot.frame_sha256, snapshot.capture_seq)
    if not present or record is None:
        return None
    digest = _capture_digest(record)
    return FacingEvidence(
        crossing_key=_crossing_key(record["crossing_key"]),
        checkpoint=record["checkpoint"],
        checkpoint_identity=w5facing.identity_digest(record),
        authorized_timing_digest=_hash(record.get("script_timing")),
        expected_facing=record["expected_facing"],
        generation=record.get("generation"), capture_seq=record["capture_seq"],
        digest=digest, capture_digest=digest,
    )


def _journal_fields(snapshot: FightSnapshot, screen_hash: Optional[str] = None) -> Mapping:
    normalized = _snapshot(snapshot)
    if screen_hash is not None and screen_hash != _hash(normalized.screen):
        _fail("JOURNAL_HASH_MISMATCH", "journal screen hash does not match its snapshot")
    return {
        "position": copy.deepcopy(normalized.position),
        "arrival_facing": copy.deepcopy(normalized.arrival_facing),
        "arrival_facing_present": bool(normalized.arrival_facing_present),
        "facing_identity": _identity_copy(normalized.arrival_facing),
        "facing_evidence": _facing_evidence(normalized),
        "position_hash": _hash(normalized.position),
        "arrival_facing_hash": (_capture_digest(normalized.arrival_facing)
                                if normalized.arrival_facing_present else None),
    }


def _error_evidence(plan: FightPlan, emitted: Tuple[TouchPlan, ...] = (),
                    entries: Tuple[JournalEntry, ...] = (), **extra: Any) -> Mapping:
    snapshot = plan._snapshot
    attempted_signatures = (tuple(entry.decision_signature for entry in entries) if entries
                            else tuple(touch.decision_signature for touch in emitted))
    stable_signatures = (tuple(entry.stable_decision_signature for entry in entries) if entries
                         else tuple(touch.stable_decision_signature for touch in emitted))
    evidence = {
        "battle_id": plan.battle_id, "generation": plan.generation,
        "position": copy.deepcopy(snapshot.position),
        "arrival_facing": copy.deepcopy(snapshot.arrival_facing),
        "arrival_facing_present": bool(snapshot.arrival_facing_present),
        "facing_identity": _identity_copy(snapshot.arrival_facing),
        "facing_evidence": _facing_evidence(snapshot),
        "capture_seq": snapshot.capture_seq,
        "ram_sha256": snapshot.ram_sha256,
        "frame_sha256": snapshot.frame_sha256,
        "position_hash": _hash(snapshot.position),
        "arrival_facing_hash": (_capture_digest(snapshot.arrival_facing)
                                if snapshot.arrival_facing_present else None),
        "journal": copy.deepcopy(tuple(entries)),
        "touch_count": len(entries) if entries else len(emitted),
        "successful_touch_count": len(emitted),
        "decision_signatures": attempted_signatures,
        "stable_decision_signatures": stable_signatures,
    }
    evidence.update(extra)
    return evidence


def _actual_evidence(snapshot: FightSnapshot) -> Mapping:
    """Return deep-copied fresh evidence without discarding presence information."""
    return {
        "actual_position": copy.deepcopy(snapshot.position),
        "actual_arrival_facing": copy.deepcopy(snapshot.arrival_facing),
        "actual_arrival_facing_present": bool(snapshot.arrival_facing_present),
        "actual_facing_identity": _identity_copy(snapshot.arrival_facing),
        "actual_facing_evidence": _facing_evidence(snapshot),
        "actual_capture_seq": snapshot.capture_seq,
        "actual_ram_sha256": snapshot.ram_sha256,
        "actual_frame_sha256": snapshot.frame_sha256,
        "actual_position_hash": _hash(snapshot.position),
        "actual_arrival_facing_hash": (_capture_digest(snapshot.arrival_facing)
                                       if snapshot.arrival_facing_present else None),
    }


def _battle_id(value: Any) -> BattleId:
    if type(value) is str and value and value.strip() == value:
        return value
    if type(value) is tuple and value and all(type(item) is int and item > 0 for item in value):
        return value
    _fail("BATTLE_ID_INVALID", "battle_id must be a non-empty string or tuple of positive integers",
          battle_id=value)


def _snapshot_value(raw: Mapping, name: str, alias: Optional[str]) -> Any:
    if alias is not None and name in raw and alias in raw and raw[name] != raw[alias]:
        _fail("SNAPSHOT_CONFLICT", "snapshot aliases disagree", field=name, alias=alias)
    if name in raw:
        return raw[name]
    if alias is not None and alias in raw:
        return raw[alias]
    _fail("SNAPSHOT_INVALID", "snapshot is missing %s" % name, field=name)


def _current_capture(raw: Mapping) -> Tuple[str, str, int]:
    """Read only the canonical atomic-sample capture fields."""
    ram_hash = getattr(raw.get("ram"), "sha256", None)
    evidence = raw.get("evidence")
    before = evidence.get("before") if isinstance(evidence, Mapping) else None
    if ram_hash is None or not isinstance(before, Mapping) \
            or "capture_seq" not in before or "frame_sha256" not in before:
        _fail("CAPTURE_EVIDENCE_MISSING",
              "arrival evidence requires ram.sha256 and evidence.before capture metadata")
    capture_seq = before["capture_seq"]
    frame_hash = before["frame_sha256"]
    _integer(capture_seq, "CAPTURE_SEQUENCE", "evidence.before.capture_seq", 0)
    _digest_field(ram_hash, "ram.sha256")
    _digest_field(frame_hash, "evidence.before.frame_sha256")
    return ram_hash, frame_hash, capture_seq


def _snapshot(value: Any) -> FightSnapshot:
    if isinstance(value, FightSnapshot):
        raw = {"screen": value.screen, "classification": value.classification,
               "party": value.party, "battle_id": value.battle_id, "generation": value.generation,
               "position": value.position, "arrival_facing": value.arrival_facing}
        arrival_present = value.arrival_facing_present
        if arrival_present is None:
            arrival_present = value.arrival_facing is not None
        if type(arrival_present) is not bool:
            _fail("ARRIVAL_FACING_PRESENT_INVALID", "arrival_facing presence must be bool or None")
        capture = (value.ram_sha256, value.frame_sha256, value.capture_seq)
        if arrival_present and isinstance(value.arrival_facing, Mapping) \
                and any(field is None for field in capture):
            _fail("CAPTURE_EVIDENCE_MISSING", "validated snapshot lacks current capture metadata")
    elif isinstance(value, Mapping):
        raw = value
        arrival_present = "arrival_facing" in raw
        capture = (_current_capture(raw)
                   if arrival_present and isinstance(raw.get("arrival_facing"), Mapping)
                   else (None, None, None))
    else:
        _fail("SNAPSHOT_INVALID", "snapshot must be a mapping or FightSnapshot")
    screen = _snapshot_value(raw, "screen", None)
    classification = _snapshot_value(raw, "classification", "battle_kind")
    party = _snapshot_value(raw, "party", "team")
    battle_id = _snapshot_value(raw, "battle_id", None)
    generation = _snapshot_value(raw, "generation", None)
    if "position" not in raw:
        _fail("POSITION_MISSING", "snapshot is missing position evidence", field="position")
    if not isinstance(screen, Mapping) or not isinstance(classification, Mapping):
        _fail("SNAPSHOT_INVALID", "screen and classification must be mappings")
    if not isinstance(party, (list, tuple)) or not 1 <= len(party) <= 6 \
            or any(not isinstance(mon, Mapping) for mon in party):
        _fail("PARTY_INVALID", "party must contain one to six typed Pokémon")
    if type(generation) is not int or generation < 0:
        _fail("GENERATION_INVALID", "generation must be a non-negative integer", generation=generation)
    try:
        position = _validated_position(raw["position"])
        arrival, arrival_present = _validated_arrival(
            raw.get("arrival_facing"), arrival_present, generation, position, *capture
        )
        return FightSnapshot(
            screen=copy.deepcopy(dict(screen)), classification=copy.deepcopy(dict(classification)),
            party=tuple(copy.deepcopy(dict(mon)) for mon in party),
            battle_id=_battle_id(battle_id), generation=generation, position=position,
            arrival_facing=arrival, arrival_facing_present=arrival_present,
            ram_sha256=capture[0] if arrival_present else None,
            frame_sha256=capture[1] if arrival_present else None,
            capture_seq=capture[2] if arrival_present else None,
        )
    except FightError:
        raise
    except Exception as exc:
        raise FightError("SNAPSHOT_INVALID", "snapshot could not be copied") from exc


def _mon_projection(mon: Mapping) -> Mapping:
    keys = ("address", "client", "slot", "party_index", "species_id", "level",
            "hp", "max_hp", "moves", "pid", "nickname", "pp_ups")
    return {key: mon[key] for key in keys if key in mon}


def _classification_projection(classification: Mapping) -> Mapping:
    keys = ("class", "kind", "result", "supported", "rule", "multi_mode",
            "outcome_status", "outcome", "final_outcome", "pending")
    return {key: classification[key] for key in keys if key in classification}


def _base_hash(snapshot: FightSnapshot, selector: str) -> str:
    return _hash({
        "battle_id": snapshot.battle_id, "generation": snapshot.generation,
        "selector": selector,
        "classification": _classification_projection(snapshot.classification),
        "party": [_mon_projection(mon) for mon in snapshot.party],
        "position": snapshot.position,
        "arrival_facing_present": bool(snapshot.arrival_facing_present),
        "arrival_facing_identity": _identity_copy(snapshot.arrival_facing),
    })


def _current(screen: Mapping) -> Mapping:
    current = screen.get("current_pokemon")
    if not isinstance(current, Mapping):
        _fail("CURRENT_POKEMON_MISSING", "current_pokemon must be a typed mapping")
    return current


def _context_hash(snapshot: FightSnapshot, selector: str) -> str:
    return _hash({"base_hash": _base_hash(snapshot, selector),
                  "current": _mon_projection(_current(snapshot.screen))})


def _entries(screen: Mapping) -> Tuple[Mapping, ...]:
    entries = screen.get("entries")
    if not isinstance(entries, (list, tuple)) or not entries \
            or any(not isinstance(entry, Mapping) for entry in entries):
        _fail("ENTRIES_INVALID", "screen entries must be a non-empty typed sequence")
    ids = [_required(entry, "id", "ENTRY_INVALID") for entry in entries]
    indices = [_required(entry, "index", "ENTRY_INVALID") for entry in entries]
    if any(type(value) is not str for value in ids):
        _fail("ENTRY_INVALID", "every entry id must be a string")
    if any(type(value) is not int for value in indices):
        _fail("ENTRY_INVALID", "every entry index must be an integer")
    if len(set(ids)) != len(ids):
        _fail("DUPLICATE_ENTRY_ID", "duplicate battle entry id")
    if len(set(indices)) != len(indices):
        _fail("DUPLICATE_ENTRY_INDEX", "duplicate battle entry index")
    return tuple(entries)


def _action_entry(screen: Mapping) -> Mapping:
    entries = _entries(screen)
    matches = [entry for entry in entries if entry.get("id") == "battle:fight"]
    if len(matches) != 1:
        _fail("FIGHT_ENTRY_INVALID", "exactly one battle:fight entry is required")
    entry = matches[0]
    if entry.get("index") != 0 or type(entry.get("index")) is not int:
        _fail("FIGHT_SLOT_MISMATCH", "Fight must use action index zero")
    if entry.get("enabled") is not True:
        _fail("FIGHT_DISABLED", "Fight entry is not exactly enabled=True")
    return entry


def _move_entry(screen: Mapping, selector: MoveSelector) -> Mapping:
    entries = _entries(screen)
    seen_move_ids = set()
    for row in entries:
        if not row["id"].startswith("move:"):
            continue
        move_id = row.get("move_id")
        pp = row.get("pp")
        if type(move_id) is not int or move_id < 0:
            _fail("MOVE_ID_INVALID", "move entry IDs must be non-negative integers", move_id=move_id)
        if type(pp) is not int or pp < 0:
            _fail("PP_INVALID", "move entry PP must be a non-negative integer", pp=pp)
        if move_id and move_id in seen_move_ids:
            _fail("DUPLICATE_MOVE_ID", "duplicate nonzero move_id in move menu", move_id=move_id)
        if move_id:
            seen_move_ids.add(move_id)
    matches = [entry for entry in entries if entry.get("id") == selector.selector]
    if len(matches) != 1:
        _fail("MOVE_ENTRY_INVALID", "exactly one selected move entry is required",
              selector=selector.selector)
    entry = matches[0]
    if type(entry.get("index")) is not int or entry.get("index") != selector.index:
        _fail("MOVE_SLOT_MISMATCH", "move entry index does not match its selector",
              selector=selector.selector, index=entry.get("index"))
    move_id = entry.get("move_id")
    pp = entry.get("pp")
    if type(move_id) is not int or move_id <= 0:
        _fail("MOVE_ID_INVALID", "move_id must be a positive integer", move_id=move_id)
    if type(pp) is not int or pp <= 0:
        _fail("PP_INVALID", "move PP must be a positive integer", pp=pp)
    if entry.get("enabled") is not True:
        _fail("MOVE_DISABLED", "selected move is not exactly enabled=True")
    return entry


def _move_at(moves: Any, index: int, label: str) -> Mapping:
    if not isinstance(moves, (list, tuple)) or not moves \
            or any(not isinstance(move, Mapping) for move in moves):
        _fail("MOVES_INVALID", "%s moves must be a typed sequence" % label)
    seen_move_ids = set()
    for row in moves:
        move_id = row.get("id")
        pp = row.get("pp")
        if type(move_id) is not int or move_id < 0:
            _fail("MOVE_ID_INVALID", "%s move IDs must be non-negative integers" % label,
                  move_id=move_id)
        if type(pp) is not int or pp < 0:
            _fail("PP_INVALID", "%s move PP must be a non-negative integer" % label, pp=pp)
        if move_id and move_id in seen_move_ids:
            _fail("DUPLICATE_MOVE_ID", "%s contains a duplicate nonzero move ID" % label,
                  move_id=move_id)
        if move_id:
            seen_move_ids.add(move_id)
    slotted = any("slot" in move for move in moves)
    if slotted:
        slots = [_required(move, "slot", "MOVE_SLOT_MISMATCH") for move in moves]
        if any(type(slot) is not int or not 0 <= slot < 4 for slot in slots) \
                or len(set(slots)) != len(slots):
            _fail("MOVE_SLOT_MISMATCH", "%s move slots are duplicate or invalid" % label)
        matches = [move for move in moves if move.get("slot") == index]
        if len(matches) != 1:
            _fail("MOVE_SLOT_MISMATCH", "%s has no unique move at slot %d" % (label, index))
        move = matches[0]
    else:
        if len(moves) > 4 or index >= len(moves):
            _fail("MOVE_SLOT_MISMATCH", "%s has an invalid unslotted move layout" % label)
        move = moves[index]
    move_id = move.get("id")
    pp = move.get("pp")
    if type(move_id) is not int or move_id <= 0:
        _fail("MOVE_ID_INVALID", "%s move id must be positive" % label, move_id=move_id)
    if type(pp) is not int or pp <= 0:
        _fail("PP_INVALID", "%s move PP must be positive" % label, pp=pp)
    if "enabled" in move and move["enabled"] is not True:
        _fail("MOVE_DISABLED", "%s move is disabled" % label)
    return move


def _party_move(snapshot: FightSnapshot, screen: Mapping, selector: MoveSelector,
                require_entry: bool) -> MoveEvidence:
    current = _current(screen)
    party_index = _integer(_required(screen, "party_index", "PARTY_IDENTITY_MISSING"),
                           "PARTY_IDENTITY_INVALID", "screen.party_index", 0)
    current_index = _integer(_required(current, "party_index", "PARTY_IDENTITY_MISSING"),
                             "PARTY_IDENTITY_INVALID", "current_pokemon.party_index", 0)
    if current_index != party_index or party_index >= len(snapshot.party):
        _fail("PARTY_SLOT_MISMATCH", "screen/current party indices disagree or are out of range",
              screen=party_index, current=current_index)
    slots = [_integer(_required(mon, "slot", "PARTY_IDENTITY_MISSING"),
                      "PARTY_IDENTITY_INVALID", "party.slot", 1) for mon in snapshot.party]
    if len(set(slots)) != len(slots):
        _fail("DUPLICATE_PARTY_SLOT", "party slots must be unique", slots=slots)
    for position, slot in enumerate(slots):
        if slot != position + 1:
            _fail("PARTY_SLOT_MISMATCH", "party sequence and one-based slots disagree",
                  position=position, slot=slot)
    party_mon = snapshot.party[party_index]
    species = _integer(_required(current, "species_id", "PARTY_IDENTITY_MISSING"),
                       "PARTY_IDENTITY_INVALID", "current.species_id", 1)
    party_species = _integer(_required(party_mon, "species_id", "PARTY_IDENTITY_MISSING"),
                             "PARTY_IDENTITY_INVALID", "party.species_id", 1)
    if species != party_species:
        _fail("PARTY_SPECIES_MISMATCH", "current and party species differ",
              current=species, party=party_species)
    if "level" in current and "level" in party_mon:
        current_level = _integer(current["level"], "PARTY_IDENTITY_INVALID", "current.level", 0)
        party_level = _integer(party_mon["level"], "PARTY_IDENTITY_INVALID", "party.level", 0)
        if current_level != party_level:
            _fail("PARTY_IDENTITY_MISMATCH", "current and party levels differ")
    current_move = _move_at(_required(current, "moves", "MOVES_MISSING"), selector.index, "current")
    party_move = _move_at(_required(party_mon, "moves", "MOVES_MISSING"), selector.index, "party")
    if current_move.get("id") != party_move.get("id"):
        _fail("PARTY_MOVE_MISMATCH", "current and party move IDs differ")
    if current_move.get("pp") != party_move.get("pp"):
        _fail("PARTY_PP_MISMATCH", "current and party move PP differ")

    entry_validated = False
    enabled = None
    if require_entry:
        entry = _move_entry(screen, selector)
        if entry.get("move_id") != current_move.get("id"):
            _fail("MOVE_ID_MISMATCH", "screen entry and current Pokémon move IDs differ")
        if entry.get("pp") != current_move.get("pp"):
            _fail("PP_MISMATCH", "screen entry and current Pokémon PP differ")
        entry_validated = True
        enabled = True
    move_id = current_move["id"]
    pp = current_move["pp"]
    fingerprint = _hash({"selector": selector.selector, "index": selector.index,
                         "move_id": move_id, "pp": pp, "party_index": party_index,
                         "party_slot": party_index + 1, "species_id": species})
    return MoveEvidence(selector.selector, selector.index, move_id, pp, party_index,
                        party_index + 1, species, enabled, entry_validated, fingerprint)


def _default_menus() -> Any:
    if __package__:
        from . import w5menu
        return w5menu
    import w5menu
    return w5menu


class FightPlanner:
    """Pure Fight planner plus explicitly opt-in, journaled mock transport runner."""

    def __init__(self, menus: Any = None, transport: Any = None,
                 journal: Optional[DecisionJournal] = None, allow_input: bool = False):
        if type(allow_input) is not bool:
            raise FightError("INPUT_FLAG_INVALID", "allow_input must be exactly bool")
        self._menus = menus
        self._transport = transport if allow_input else None
        self._journal = journal if journal is not None else _PROCESS_JOURNAL
        self._allow_input = allow_input

    def plan(self, snapshot: Any, selector: Any) -> FightPlan:
        """Validate a snapshot and return a typed Fight/move ROM touch plan."""
        snap = _snapshot(snapshot)
        chosen = validate_selector(selector)
        validate_classification(snap.classification)
        kind = snap.screen.get("kind")
        if kind == "battle_target" or snap.screen.get("screen") == 3:
            _fail("TARGET_UNSUPPORTED", "target planning is outside this Fight-only validator")
        if kind == "battle_level_up" or snap.screen.get("level_up") is not None:
            _fail("LEVEL_UP_UNSUPPORTED", "level-up planning is outside this Fight-only validator")
        if kind not in ("battle_action", "battle_move"):
            _fail("UNSUPPORTED_START_SCREEN", "Fight starts only at action or move menu",
                  kind=kind, screen=snap.screen.get("screen"))
        expected = "action" if kind == "battle_action" else "move"
        validate_readiness(snap.screen, expected)
        fight_touch = None
        action = None
        if kind == "battle_action":
            action = _action_entry(snap.screen)
            evidence = _party_move(snap, snap.screen, chosen, require_entry=False)
        else:
            evidence = _party_move(snap, snap.screen, chosen, require_entry=True)
        # Validate typed fields before hashing so wrong types get their specific error.
        base_hash = _base_hash(snap, chosen.selector)
        context_hash = _context_hash(snap, chosen.selector)
        screen_hash = _hash(snap.screen)
        if action is not None:
            action_hash = _hash({"id": action["id"], "index": action["index"],
                                 "enabled": action["enabled"]})
            fight_touch = self._touch("fight", "battle:fight", 0, "action", action_hash,
                                      context_hash, snap)
        move_touch = self._touch("move", chosen.selector, chosen.index, "move",
                                 evidence.fingerprint, context_hash, snap)
        return FightPlan(snap.battle_id, snap.generation, chosen.selector, chosen.index,
                         evidence.move_id, evidence.party_slot, kind, base_hash,
                         context_hash, screen_hash, evidence, fight_touch, move_touch, snap)

    def execute(self, plan: FightPlan) -> Confirmation:
        """Execute a plan only with explicit opt-in; never retry a touched decision."""
        self._require_transport()
        if not isinstance(plan, FightPlan):
            _fail("PLAN_INVALID", "execute requires a FightPlan")
        try:
            rebuilt = self.plan(plan._snapshot, plan.selector)
        except FightError as exc:
            raise FightError("STALE_PLAN_HASH", "plan no longer validates",
                             _error_evidence(plan, cause=exc.code, cause_evidence=exc.evidence)) from exc
        if rebuilt._integrity() != plan._integrity():
            raise FightError("STALE_PLAN_HASH", "plan hash or ROM touch evidence changed",
                             _error_evidence(plan))
        for touch in plan.touches:
            self._journal.check(plan.battle_id, plan.generation, touch.decision_signature,
                                touch=touch, snapshot=plan._snapshot)

        emitted = []
        entries = []
        fresh = self._read_base(plan, emitted, entries, previous=plan._snapshot)
        try:
            active_plan = self.plan(fresh, plan.selector)
        except FightError as exc:
            raise FightError("STALE_SCREEN_HASH", "fresh preflight snapshot does not match plan",
                             _error_evidence(plan, emitted, entries, cause=exc.code,
                                             cause_evidence=copy.deepcopy(exc.evidence),
                                             **_actual_evidence(fresh)),
                             input_sent=bool(emitted)) from exc
        if active_plan._stable_integrity() != plan._stable_integrity():
            raise FightError("STALE_SCREEN_HASH", "fresh preflight hash differs from the plan",
                             _error_evidence(plan, emitted, entries,
                                             expected=plan.screen_hash, actual=active_plan.screen_hash,
                                             **_actual_evidence(fresh)),
                             input_sent=bool(emitted))

        move_snapshot = fresh
        move_evidence = active_plan.move_evidence
        if plan.fight_touch is not None:
            self._emit(plan, active_plan.fight_touch, active_plan.screen_hash,
                       emitted, entries, fresh)
            transition = self._read_base(plan, emitted, entries, previous=fresh)
            stopped = self._before_move_stop(plan, transition, emitted, entries)
            if stopped is not None:
                return stopped
            try:
                move_plan = self.plan(transition, plan.selector)
            except FightError as exc:
                raise FightError(exc.code, str(exc),
                                 _error_evidence(plan, emitted, entries, cause=exc.code,
                                                 cause_evidence=copy.deepcopy(exc.evidence),
                                                 **_actual_evidence(transition)),
                                 input_sent=bool(emitted)) from exc
            planned_facing = plan.facing_evidence
            transition_facing = move_plan.facing_evidence
            if (move_plan.base_hash != plan.base_hash
                    or move_plan.context_hash != plan.context_hash
                    or move_plan.position != plan.position
                    or move_plan.arrival_facing_present != plan.arrival_facing_present
                    or move_plan.position_hash != plan.position_hash
                    or (transition_facing.checkpoint_identity if transition_facing else None)
                        != (planned_facing.checkpoint_identity if planned_facing else None)
                    or (transition_facing.authorized_timing_digest if transition_facing else None)
                        != (planned_facing.authorized_timing_digest if planned_facing else None)
                    or move_plan.move_evidence.fingerprint != plan.move_evidence.fingerprint
                    or (move_plan.move_touch.stable_decision_signature
                        != plan.move_touch.stable_decision_signature)):
                raise FightError("STALE_MOVE_PLAN", "fresh move menu differs from the planned move",
                                 _error_evidence(plan, emitted, entries,
                                                 **_actual_evidence(transition)),
                                 input_sent=bool(emitted))
            move_snapshot = transition
            move_evidence = move_plan.move_evidence
            self._emit(plan, move_plan.move_touch, move_plan.screen_hash,
                       emitted, entries, move_snapshot)
        else:
            self._emit(plan, active_plan.move_touch, active_plan.screen_hash,
                       emitted, entries, fresh)

        after = self._read_base(plan, emitted, entries, previous=move_snapshot)
        return self._after_move(plan, move_snapshot, move_evidence, after, emitted, entries)

    def _require_transport(self) -> None:
        if not self._allow_input or self._transport is None:
            raise FightError("FIGHT_INPUT_DISABLED", "Fight transport is disabled by default")
        if not callable(getattr(self._transport, "read", None)) \
                or not callable(getattr(self._transport, "touch", None)):
            raise FightError("TRANSPORT_INVALID", "transport must provide read() and touch(x, y)")

    def _menu_regions(self, name: str) -> Tuple[Tuple[Tuple[int, int, int, int], Tuple[int, int]], ...]:
        provider = self._menus if self._menus is not None else _default_menus()
        try:
            if isinstance(provider, Mapping):
                menu = provider[name]
            elif hasattr(provider, "menu"):
                menu = provider.menu(name)
            else:
                menu = provider(name)
        except Exception as exc:
            raise FightError("ROM_MENU_INVALID", "could not load ROM menu %s" % name) from exc
        if getattr(menu, "name", name) != name:
            _fail("ROM_MENU_MISMATCH", "ROM provider returned the wrong menu", menu=name)
        regions = getattr(menu, "regions", None)
        if not isinstance(regions, (list, tuple)) or not regions:
            _fail("ROM_MENU_INVALID", "ROM menu has no regions", menu=name)
        checked = []
        for region in regions:
            point = region_center(region)
            checked.append((tuple(region), point))
        if len({region for region, _point in checked}) != len(checked) \
                or len({point for _region, point in checked}) != len(checked):
            _fail("AMBIGUOUS_ROM_LAYOUT", "duplicate ROM touch regions or centers", menu=name)
        for index, (first, _point) in enumerate(checked):
            for second, _other_point in checked[index + 1:]:
                if (max(first[0], second[0]) < min(first[1], second[1])
                        and max(first[2], second[2]) < min(first[3], second[3])):
                    _fail("AMBIGUOUS_ROM_LAYOUT", "overlapping ROM touch regions", menu=name)
        return tuple(checked)

    def _touch(self, decision: str, selector: str, index: int, menu_name: str,
               evidence_hash: str, context_hash: str,
               snapshot: FightSnapshot) -> TouchPlan:
        regions = self._menu_regions(menu_name)
        if type(index) is not int or not 0 <= index < len(regions):
            _fail("ROM_REGION_MISSING", "selected entry has no ROM region", menu=menu_name, index=index)
        region, point = regions[index]
        if decision == "fight" and (index != 0 or point != ACTION_CENTER):
            _fail("ACTION_REGION_MISMATCH", "Fight action region zero must center at (127, 84)",
                  point=point)
        if decision == "move" and not 0 <= index < 4:
            _fail("ROM_REGION_MISSING", "move region index must be 0..3", index=index)
        facing = _facing_evidence(snapshot)
        stable = {
            "battle_id": snapshot.battle_id, "generation": snapshot.generation,
            "context_hash": context_hash, "decision": decision,
            "selector": selector, "index": index,
            "evidence_hash": evidence_hash, "region": region, "point": point,
            "position_hash": _hash(snapshot.position),
            "arrival_facing_present": bool(snapshot.arrival_facing_present),
            "facing_identity": _identity_copy(snapshot.arrival_facing),
            "crossing_key": facing.crossing_key if facing else None,
            "checkpoint": facing.checkpoint if facing else None,
            "checkpoint_identity": facing.checkpoint_identity if facing else None,
            "authorized_timing_digest": facing.authorized_timing_digest if facing else None,
        }
        stable_signature = _hash(stable)
        payload = dict(stable)
        payload.update({
            "stable_decision_signature": stable_signature,
            "capture_seq": snapshot.capture_seq,
            "ram_sha256": snapshot.ram_sha256,
            "frame_sha256": snapshot.frame_sha256,
            "capture_digest": facing.capture_digest if facing else None,
            "arrival_facing_hash": (_capture_digest(snapshot.arrival_facing)
                                    if snapshot.arrival_facing_present else None),
            "facing_digest": facing.digest if facing else None,
        })
        signature = _hash(payload)
        return TouchPlan(decision, selector, index, region, point, evidence_hash,
                         stable_signature, signature)

    def _read_base(self, plan: FightPlan, emitted: list, entries: list,
                   previous: Optional[FightSnapshot] = None) -> FightSnapshot:
        """Read fresh capture evidence without accepting a stable-identity change."""
        self._require_transport()
        sent = bool(emitted)
        try:
            raw = self._transport.read()
        except Exception as exc:
            raise FightError(
                "TRANSPORT_READ_FAILED", "fresh snapshot read failed",
                _error_evidence(plan, tuple(emitted), tuple(entries), cause=type(exc).__name__),
                input_sent=sent,
            ) from exc
        try:
            snap = _snapshot(raw)
        except FightError as exc:
            raise FightError(
                exc.code, "fresh snapshot evidence is missing or invalid",
                _error_evidence(plan, tuple(emitted), tuple(entries), cause=exc.code,
                                cause_evidence=copy.deepcopy(exc.evidence)),
                input_sent=sent,
            ) from exc
        except Exception as exc:
            raise FightError(
                "SNAPSHOT_INVALID", "fresh snapshot could not be validated",
                _error_evidence(plan, tuple(emitted), tuple(entries), cause=type(exc).__name__),
                input_sent=sent,
            ) from exc

        actual = _actual_evidence(snap)
        evidence = _error_evidence(plan, tuple(emitted), tuple(entries), **actual)
        if snap.battle_id != plan.battle_id or snap.generation != plan.generation:
            raise FightError("STALE_BATTLE_IDENTITY", "battle identity or generation changed", dict(
                evidence, expected=(plan.battle_id, plan.generation),
                actual_identity=(snap.battle_id, snap.generation),
            ), input_sent=sent)
        expected_present = bool(plan._snapshot.arrival_facing_present)
        actual_present = bool(snap.arrival_facing_present)
        if expected_present != actual_present:
            code = ("ARRIVAL_FACING_MISSING" if expected_present and not actual_present
                    else "ARRIVAL_FACING_CHANGED")
            raise FightError(code, "arrival_facing presence changed before further input",
                             evidence, input_sent=sent)
        if expected_present:
            expected_facing = _facing_evidence(plan._snapshot)
            actual_facing = _facing_evidence(snap)
            if (actual_facing.checkpoint_identity != expected_facing.checkpoint_identity
                    or (actual_facing.authorized_timing_digest
                        != expected_facing.authorized_timing_digest)):
                raise FightError("ARRIVAL_FACING_CHANGED",
                                 "stable facing identity changed before further input",
                                 evidence, input_sent=sent)
            previous = previous if previous is not None else plan._snapshot
            if (type(previous.capture_seq) is not int or type(snap.capture_seq) is not int
                    or snap.capture_seq <= previous.capture_seq):
                raise FightError("CAPTURE_SEQUENCE",
                                 "capture_seq must strictly increase on every fresh read",
                                 dict(evidence, previous_capture_seq=previous.capture_seq,
                                      actual_capture_seq=snap.capture_seq), input_sent=sent)
        if snap.position != plan._snapshot.position \
                or _hash(snap.position) != _hash(plan._snapshot.position):
            raise FightError("POSITION_CHANGED", "position evidence changed before further input",
                             dict(evidence, expected_position_hash=plan.position_hash,
                                  actual_position_hash=_hash(snap.position)), input_sent=sent)
        actual_base = _base_hash(snap, plan.selector)
        if actual_base != plan.base_hash:
            raise FightError("STALE_CONTEXT_HASH",
                             "classification, party, position, facing, or selector context changed",
                             dict(evidence, expected=plan.base_hash, actual=actual_base),
                             input_sent=sent)
        return snap

    def _emit(self, plan: FightPlan, touch: TouchPlan, screen_hash: str,
              emitted: list, entries: list, snapshot: FightSnapshot) -> None:
        self._require_transport()
        entry = self._journal.record(plan.battle_id, plan.generation, touch, screen_hash,
                                     snapshot=snapshot)
        try:
            self._transport.touch(touch.x, touch.y)
        except Exception as exc:
            attempted = tuple(entries) + (entry,)
            raise FightError(
                "TRANSPORT_TOUCH_FAILED", "transport touch failed; no retry is permitted",
                _error_evidence(plan, tuple(emitted), attempted,
                                decision_signature=touch.decision_signature,
                                journal_entry=copy.deepcopy(entry),
                                attempted_touch=copy.deepcopy(touch),
                                cause=type(exc).__name__),
                input_sent=True,
            ) from exc
        emitted.append(touch)
        entries.append(entry)

    def _evidence(self, snapshot: FightSnapshot, screen_hash: str) -> ScreenEvidence:
        screen = snapshot.screen
        action = screen.get("action")
        action_evidence = None
        if isinstance(action, Mapping):
            values = [action.get(name) for name in ("kind", "move_id", "target_pos")]
            if all(type(value) is int for value in values):
                action_evidence = ActionEvidence(*values)
        return ScreenEvidence(screen.get("kind") if type(screen.get("kind")) is str else None,
                              screen.get("screen") if type(screen.get("screen")) is int else None,
                              screen.get("awaiting") if type(screen.get("awaiting")) is str else None,
                              screen_hash, action_evidence)

    def _stopped(self, plan: FightPlan, reason: str, before_hash: str,
                 snapshot: FightSnapshot, move_evidence: MoveEvidence,
                 emitted: list, entries: list) -> Confirmation:
        after_hash = _hash(snapshot.screen)
        return Confirmation("stopped", reason, plan.battle_id, plan.generation, plan.base_hash,
                            before_hash, after_hash, self._evidence(snapshot, after_hash),
                            copy.deepcopy(move_evidence), copy.deepcopy(tuple(emitted)),
                            copy.deepcopy(tuple(entries)), **_journal_fields(snapshot))

    def _before_move_stop(self, plan: FightPlan, snapshot: FightSnapshot,
                          emitted: list, entries: list) -> Optional[Confirmation]:
        after_hash = _hash(snapshot.screen)
        before = plan._snapshot.screen
        after = snapshot.screen
        if after_hash == plan.screen_hash or (after.get("kind") == before.get("kind")
                                               and after.get("screen") == before.get("screen")):
            return self._stopped(plan, "unchanged_screen", plan.screen_hash,
                                 snapshot, plan.move_evidence, emitted, entries)
        kind = after.get("kind")
        number = after.get("screen")
        if kind == "battle_target" or number == 3:
            return self._stopped(plan, "target_unsupported", plan.screen_hash,
                                 snapshot, plan.move_evidence, emitted, entries)
        if kind == "battle_level_up" or after.get("level_up") is not None:
            return self._stopped(plan, "level_up_unsupported", plan.screen_hash,
                                 snapshot, plan.move_evidence, emitted, entries)
        if kind != "battle_move" or number != 2:
            return self._stopped(plan, "unexpected_transition", plan.screen_hash,
                                 snapshot, plan.move_evidence, emitted, entries)
        return None

    def _after_move(self, plan: FightPlan, before: FightSnapshot,
                    evidence: MoveEvidence, after: FightSnapshot,
                    emitted: list, entries: list) -> Confirmation:
        before_hash = _hash(before.screen)
        after_hash = _hash(after.screen)
        if after_hash == before_hash or (after.screen.get("kind") == before.screen.get("kind")
                                          and after.screen.get("screen") == before.screen.get("screen")):
            return self._stopped(plan, "unchanged_screen", before_hash,
                                 after, evidence, emitted, entries)
        kind = after.screen.get("kind")
        number = after.screen.get("screen")
        if kind == "battle_target" or number == 3:
            return self._stopped(plan, "target_unsupported", before_hash,
                                 after, evidence, emitted, entries)
        if kind == "battle_level_up" or after.screen.get("level_up") is not None:
            return self._stopped(plan, "level_up_unsupported", before_hash,
                                 after, evidence, emitted, entries)
        if number != 0 or kind not in CONFIRMATION_KINDS:
            return self._stopped(plan, "unexpected_transition", before_hash,
                                 after, evidence, emitted, entries)
        screen_evidence = self._evidence(after, after_hash)
        action = screen_evidence.action
        if action is None or action.kind != 1 or action.move_id != plan.move_id:
            return self._stopped(plan, "action_unconfirmed", before_hash,
                                 after, evidence, emitted, entries)
        return Confirmation("confirmed", "move_accepted", plan.battle_id, plan.generation,
                            plan.base_hash, before_hash, after_hash, screen_evidence,
                            copy.deepcopy(evidence), copy.deepcopy(tuple(emitted)),
                            copy.deepcopy(tuple(entries)), **_journal_fields(after))


__all__ = [
    "ACTION_CENTER", "ActionEvidence", "ClassificationEvidence", "Confirmation",
    "DecisionJournal", "FacingEvidence", "FightError", "FightPlan", "FightPlanner",
    "FightSnapshot", "JournalEntry", "MoveEvidence", "MoveSelector", "ReadinessEvidence",
    "ScreenEvidence",
    "TouchPlan", "region_center", "validate_classification", "validate_readiness",
    "validate_selector",
]
