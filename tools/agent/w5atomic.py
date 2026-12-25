"""Offline atomic-snapshot validation; no transport or live capture exists here.

``SnapshotRam`` copies one captured byte span and exposes only strict reads.
``validate_capture``/``validate_sample`` validate explicit pause evidence and
compute active battle identity with ``g5battlekind`` on that identical object.
``AtomicSampler.read`` additionally binds capture/input sequences and permits
one generation increment for one final, hash-bound teardown record. Inactive
samples must include the battle root in their captured span and prove it zero;
a missing, nonzero, or contradictory root blocks rather than implying no battle.

Capture mappings contain ``ram``, optional ``ram_base``, ``screen``,
``position``, ``party``, ``battle_status``, claimed ``battle_id``, observed old
``generation``, optional claimed ``paused``/``torn``, optional ``teardown``,
optional ``arrival_facing`` and ``evidence``. Evidence requires exactly::

    driver="Driver.Idle", running=False, leaseActive=False,
    human_input=[], external_input=[], reset=False, loadState=False,
    input_seq=<nonnegative int>,
    before={capture_seq, frame, revision, ram_sha256, frame_sha256},
    after ={capture_seq, frame, revision, ram_sha256, frame_sha256}

Before/after sequence, frame, revision and hashes must match. Both RAM hashes
must equal the copied SnapshotRam digest. Frame bytes are not supplied here, so
frame hashes are explicit capture attestations, not independently recomputed.
Missing evidence blocks; paused is never assumed. Valid outputs derive
``paused=True`` and ``torn=False`` only after every check passes.
``validate_capture`` and ``validate_sample`` are stateless content checks, not
replay detectors; cross-sample freshness requires ``AtomicSampler.read``.
An optional top-level ``envelope`` version 1 carries exactly ``run_id``,
``reset_seq``, ``loadState_seq``, ``status_frame_count``, ``offline`` and
``pauseWhileThinking`` outside strict evidence. ``AtomicSampler(require_envelope=True)``
requires it on ``read``; run/reset/load values must stay exact and
status_frame_count must not regress. Phase 2 requires the envelope from the
first sample. Legacy-to-enveloped and enveloped-to-legacy transitions are both
blocked rather than resetting the continuity baseline. Failed reads commit no
envelope or sampler state.

A teardown candidate requires exactly ``attested=True``, before/after RAM and
frame SHA-256 fields, four-byte ``outcome_raw``, normalized final ``handler``,
old ``battle_id``/``generation`` and current ``input_seq``. The sampler binds
these to a preceding final active sample and the current inactive sample.
Reset, loadState, human or external input blocks instead of counting teardown.

Optional ``arrival_facing`` preserves the w5iteration checkpoint fields and adds
crossing ``stage`` (``arrival``/``final_return``), raw source/target exitDir,
expected facing, checkpoint generation/capture_seq, and before/after RAM/frame
hashes. The separate ``checkpoint`` claim is ``raw_initial`` or ``post_script``.
It is validated against the same SnapshotRam, pause endpoints, position and
w5iteration's six-record RAW_FACING_ORACLE. Fresh-field schema and comparison
are delegated to ``w5facing.validate_capture_freshness``; digest helpers remain
available to journaling callers without adding fields to the sample shape.
``raw_initial`` derives only the proven raw destination facing. ``post_script``
requires the exact authorized script_id/timing/crossing/facing record. Missing or
contradictory checkpoint evidence blocks; arrival.dir is never consulted.
Normalized samples always keep ``position_static=None`` and
``static_move_code_authorized=False``.
"""
from collections.abc import Mapping
from copy import deepcopy
import hashlib
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import g5battlekind
import w5facing

RAM_BASE = g5battlekind.RAM_BASE
RAM_SIZE = g5battlekind.RAM_SIZE
INACTIVE_BATTLE_STATUS = 0
ACTIVE_BATTLE_STATUSES = frozenset((0x2100, 0x2101))
_SAMPLE_FIELDS = frozenset((
    "ram", "screen", "position", "party", "battle_status", "battle_id",
    "generation", "paused", "teardown", "torn", "evidence",
))
_CAPTURE_FIELDS = _SAMPLE_FIELDS | frozenset((
    "ram_base", "arrival_facing", "position_static", "static_move_code_authorized",
    "envelope",
))
_ARRIVAL_FACING_FIELDS = frozenset((
    "attested", "crossing_key", "source_exit_dir", "target_exit_dir",
    "stage", "checkpoint", "expected_facing", "script_timing", "generation",
)) | frozenset(w5facing.FRESH_FIELDS)
_SCRIPT_TIMING_FIELDS = frozenset((
    "authorized", "script_id", "timing", "crossing_key", "expected_facing",
))
_ARRIVAL_STAGES = frozenset(("arrival", "final_return"))
_EVIDENCE_FIELDS = frozenset((
    "driver", "running", "leaseActive", "human_input", "external_input",
    "reset", "loadState", "input_seq", "before", "after",
))
_ENDPOINT_FIELDS = frozenset((
    "capture_seq", "frame", "revision", "ram_sha256", "frame_sha256",
))
_ENVELOPE_FIELDS = frozenset((
    "version", "run_id", "reset_seq", "loadState_seq", "status_frame_count",
    "offline", "pauseWhileThinking",
))
_TEARDOWN_FIELDS = frozenset((
    "attested", "before_ram_sha256", "after_ram_sha256",
    "before_frame_sha256", "after_frame_sha256", "outcome_raw", "handler",
    "battle_id", "generation", "input_seq",
))
_HEX = frozenset("0123456789abcdef")


class SnapshotError(ValueError):
    """Invalid captured span or read range."""


class AtomicBlocked(RuntimeError):
    """Stable invalid/torn capture or transition blocker."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _block(code, message):
    raise AtomicBlocked(code, message)


class SnapshotRam:
    """Immutable copied bytes; one digest, no writer and no external RAM source."""

    __slots__ = ("_captured", "_base", "_sha256")

    def __init__(self, captured, base=RAM_BASE):
        if not isinstance(captured, (bytes, bytearray, memoryview)):
            raise SnapshotError("captured RAM must be bytes-like")
        raw = bytes(captured)
        size = len(raw)
        if (type(base) is not int or base < RAM_BASE or size <= 0
                or size > RAM_SIZE or base + size > RAM_BASE + RAM_SIZE):
            raise SnapshotError("captured RAM span is outside the strict RAM window")
        object.__setattr__(self, "_captured", raw)
        object.__setattr__(self, "_base", base)
        object.__setattr__(self, "_sha256", hashlib.sha256(raw).hexdigest())

    def __setattr__(self, _name, _value):
        raise AttributeError("SnapshotRam is immutable")

    @property
    def base(self):
        return self._base

    @property
    def size(self):
        return len(self._captured)

    @property
    def sha256(self):
        return self._sha256

    def bytes(self, address, size):
        """Return exactly ``size`` immutable bytes or raise ``SnapshotError``."""
        if type(address) is not int or type(size) is not int or size <= 0:
            raise SnapshotError("RAM read address/size must be integers and size positive")
        offset = address - self._base
        if offset < 0 or offset + size > len(self._captured):
            raise SnapshotError("RAM read outside captured span: %#x/%#x" % (address, size))
        return self._captured[offset:offset + size]


def _plain_data(value):
    """Convert mappings once, preserving RAM identity and list/tuple types."""
    if isinstance(value, SnapshotRam):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, Mapping):
        converted = dict(value)
        return {deepcopy(key): _plain_data(item) for key, item in converted.items()}
    if isinstance(value, list):
        return [_plain_data(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_plain_data(item) for item in value)
    return deepcopy(value)


def _integer(value, label, minimum=0):
    if type(value) is not int or value < minimum:
        _block("INVALID_CAPTURE", "%s must be an integer >= %d" % (label, minimum))
    return value


def _hash(value, label):
    if (type(value) is not str or len(value) != 64
            or any(character not in _HEX for character in value)):
        _block("INVALID_HASH", "%s must be one lowercase SHA-256" % label)
    return value


def _chain_id(value, allow_none=True):
    if value is None and allow_none:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        _block("INVALID_BATTLE_ID", "battle_id must be (effect, main, setup) or None")
    result = tuple(value)
    for address in result:
        if (type(address) is not int or not RAM_BASE <= address < RAM_BASE + RAM_SIZE):
            _block("INVALID_BATTLE_ID", "battle_id contains an invalid RAM address")
    return result


def _crossing_key(value, label="crossing_key"):
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        _block("ARRIVAL_FACING_UNPROVEN", "%s must contain four integers" % label)
    key = tuple(value)
    if any(type(part) is not int or part < 0 for part in key):
        _block("ARRIVAL_FACING_UNPROVEN", "%s contains an invalid integer" % label)
    return key


def _validate_arrival_facing(value, *, ram, evidence, generation, position):
    if value is None:
        return None
    if not isinstance(value, Mapping):
        _block("ARRIVAL_FACING_UNPROVEN", "arrival_facing must be a mapping")
    record = _plain_data(value)
    if set(record) != _ARRIVAL_FACING_FIELDS or record.get("attested") is not True:
        _block("ARRIVAL_FACING_UNPROVEN", "arrival_facing fields/attestation are invalid")
    if not isinstance(position, Mapping):
        _block("INVALID_CAPTURE", "position must be a mapping")
    position = _plain_data(position)
    if type(record["stage"]) is not str or record["stage"] not in _ARRIVAL_STAGES:
        _block("ARRIVAL_FACING_UNPROVEN", "stage must be arrival or final_return")
    key = _crossing_key(record["crossing_key"])

    # Reuse the reviewed oracle lazily; no facing research or import-time cycle.
    import w5iteration as facing
    source_dir = record["source_exit_dir"]
    target_dir = record["target_exit_dir"]
    if (type(source_dir) is not int
            or source_dir not in facing.SOURCE_APPROACH_BY_EXIT_DIR
            or type(target_dir) is not int
            or target_dir not in facing.RAW_INITIAL_BY_EXIT_DIR):
        _block("RAW_EXIT_DIR_UNSUPPORTED", "raw source/destination exitDir must be in 1..4")
    approach = facing.SOURCE_APPROACH_BY_EXIT_DIR[source_dir]
    raw_initial = facing.RAW_INITIAL_BY_EXIT_DIR[target_dir]
    if facing.RAW_FACING_ORACLE.get(key) != (approach, raw_initial):
        _block("FACING_ORACLE_MISMATCH", "raw exitDir pair contradicts the six-record oracle")

    checkpoint = record["checkpoint"]
    timing = record["script_timing"]
    if checkpoint == "raw_initial":
        if timing is not None:
            _block("ARRIVAL_FACING_UNPROVEN", "raw_initial carries post-script timing")
        expected = raw_initial
    elif checkpoint == "post_script":
        if not isinstance(timing, Mapping):
            _block("ARRIVAL_FACING_UNPROVEN", "post_script script_timing is missing")
        timing = _plain_data(timing)
        if set(timing) != _SCRIPT_TIMING_FIELDS:
            _block("ARRIVAL_FACING_UNPROVEN", "post_script script_timing fields are invalid")
        if (timing.get("authorized") is not True
                or type(timing.get("script_id")) is not int
                or timing["script_id"] < 0
                or timing.get("timing") != "after_field_init"
                or _crossing_key(timing.get("crossing_key"),
                                 "script_timing.crossing_key") != key
                or timing.get("expected_facing") not in facing.DIRECTIONS):
            _block("ARRIVAL_FACING_UNPROVEN", "post-script authorization/timing is invalid")
        expected = timing["expected_facing"]
        record["script_timing"] = timing
    else:
        _block("ARRIVAL_FACING_UNPROVEN", "checkpoint must be raw_initial or post_script")

    if record["expected_facing"] not in facing.DIRECTIONS \
            or record["expected_facing"] != expected:
        _block("ARRIVAL_FACING_MISMATCH", "expected_facing contradicts its checkpoint")
    if position.get("zone") != key[2]:
        _block("ARRIVAL_FACING_MISMATCH", "sample position is outside the checkpoint target zone")
    if position.get("facing") != expected:
        _block("ROUTE_FACING_MISMATCH", "fresh position facing contradicts the checkpoint")

    _integer(record["generation"], "arrival_facing.generation")
    if record["generation"] != generation:
        _block("ARRIVAL_FACING_GENERATION", "checkpoint generation is stale")
    _integer(record["capture_seq"], "arrival_facing.capture_seq")
    for field in w5facing.FRESH_FIELDS[1:]:
        _hash(record[field], "arrival_facing." + field)
    try:
        record = w5facing.validate_capture_freshness(
            record, ram.sha256, evidence["before"]["frame_sha256"],
            evidence["before"]["capture_seq"])
    except (TypeError, ValueError) as exc:
        code = ("ARRIVAL_FACING_SEQUENCE" if "capture_seq" in str(exc)
                else "ARRIVAL_FACING_HASH_MISMATCH")
        _block(code, "checkpoint freshness does not match the current paused sample: %s" % exc)
    record["crossing_key"] = key
    return record


def _empty_input(value, label):
    if (not isinstance(value, (list, tuple, bytes, bytearray, str))
            or len(value) != 0):
        _block(label, "%s must be explicitly empty" % label)


def _validate_evidence(evidence, ram):
    if not isinstance(evidence, Mapping):
        _block("MISSING_EVIDENCE", "capture evidence must be a mapping")
    evidence = _plain_data(evidence)
    if set(evidence) != _EVIDENCE_FIELDS:
        _block("MISSING_EVIDENCE", "capture evidence fields are missing or unsupported")
    if evidence["driver"] != "Driver.Idle" or evidence["running"] is not False \
            or evidence["leaseActive"] is not False:
        _block("PAUSE_EVIDENCE", "Driver.Idle, running=false and leaseActive=false are required")
    _empty_input(evidence["human_input"], "HUMAN_INPUT")
    _empty_input(evidence["external_input"], "EXTERNAL_INPUT")
    for name in ("reset", "loadState"):
        if type(evidence[name]) is not bool:
            _block("INVALID_CAPTURE", "%s must be explicit boolean evidence" % name)
        if evidence[name]:
            _block("INVALIDATED_CAPTURE", "%s invalidates atomic capture/teardown" % name)
    _integer(evidence["input_seq"], "input_seq")

    endpoints = {}
    for name in ("before", "after"):
        endpoint = evidence[name]
        if not isinstance(endpoint, Mapping):
            _block("MISSING_EVIDENCE", "%s capture evidence must be a mapping" % name)
        endpoint = _plain_data(endpoint)
        if set(endpoint) != _ENDPOINT_FIELDS:
            _block("MISSING_EVIDENCE", "%s capture evidence is incomplete" % name)
        for field in ("capture_seq", "frame", "revision"):
            _integer(endpoint[field], "%s.%s" % (name, field))
        for field in ("ram_sha256", "frame_sha256"):
            _hash(endpoint[field], "%s.%s" % (name, field))
        endpoints[name] = endpoint
    before, after = endpoints["before"], endpoints["after"]
    for field in ("capture_seq", "frame", "revision"):
        if before[field] != after[field]:
            _block("TORN_CAPTURE", "before/after %s differs" % field)
    if before["ram_sha256"] != after["ram_sha256"] \
            or before["ram_sha256"] != ram.sha256:
        _block("RAM_HASH_MISMATCH", "before/after RAM hashes do not match SnapshotRam")
    if before["frame_sha256"] != after["frame_sha256"]:
        _block("FRAME_HASH_MISMATCH", "before/after frame hashes differ")
    evidence["before"], evidence["after"] = before, after
    return evidence


def _validate_envelope(value):
    """Validate optional run/continuity metadata without changing strict evidence."""
    if not isinstance(value, Mapping):
        _block("MISSING_ENVELOPE", "envelope must be a mapping when supplied")
    record = _plain_data(value)
    if set(record) != _ENVELOPE_FIELDS:
        _block("INVALID_ENVELOPE", "envelope fields are missing or unsupported")
    if type(record["version"]) is not int or record["version"] != 1:
        _block("ENVELOPE_VERSION", "only envelope version 1 is supported")
    if (type(record["run_id"]) is not str or not record["run_id"]
            or len(record["run_id"]) > 128):
        _block("RUN_ID_MISMATCH", "envelope run_id must contain 1..128 characters")
    for field in ("reset_seq", "loadState_seq", "status_frame_count"):
        _integer(record[field], "envelope." + field)
    for field in ("offline", "pauseWhileThinking"):
        if type(record[field]) is not bool:
            _block("INVALID_ENVELOPE", field + " must be explicit boolean metadata")
    if record["offline"] is not True:
        _block("EXTERNAL_INPUT", "online captures are not accepted")
    return record


def _validate_teardown(record):
    if not isinstance(record, Mapping):
        _block("INVALID_TEARDOWN", "teardown record must be a mapping")
    record = _plain_data(record)
    if set(record) != _TEARDOWN_FIELDS or record.get("attested") is not True:
        _block("INVALID_TEARDOWN", "teardown record fields/attestation are invalid")
    for field in ("before_ram_sha256", "after_ram_sha256",
                  "before_frame_sha256", "after_frame_sha256"):
        _hash(record[field], field)
    raw = record["outcome_raw"]
    if not isinstance(raw, (bytes, bytearray, memoryview)):
        _block("INVALID_TEARDOWN", "outcome_raw must be four captured bytes")
    raw = bytes(raw)
    try:
        g5battlekind.decode_battle_outcome(raw)
    except Exception as exc:
        _block("INVALID_TEARDOWN", "invalid final raw outcome: %s" % exc)
    if type(record["handler"]) is not int \
            or record["handler"] not in g5battlekind.POST_JUDGE_RESULT_HANDLERS:
        _block("INVALID_TEARDOWN", "handler is not a proven post-JudgeResult handler")
    record["outcome_raw"] = raw
    record["battle_id"] = _chain_id(record["battle_id"], allow_none=False)
    _integer(record["generation"], "teardown.generation")
    _integer(record["input_seq"], "teardown.input_seq")
    return record


def _inspect_capture(capture):
    if not isinstance(capture, Mapping):
        _block("INVALID_CAPTURE", "capture must be a mapping")
    capture = _plain_data(capture)
    unknown = set(capture) - _CAPTURE_FIELDS
    if unknown:
        _block("INVALID_CAPTURE", "unsupported capture fields: %s"%
               sorted(unknown, key=repr))
    required = ("ram", "screen", "position", "party", "battle_status",
                "battle_id", "generation", "evidence")
    if any(field not in capture for field in required):
        _block("INVALID_CAPTURE", "capture is missing required fields")

    raw_ram = capture["ram"]
    if isinstance(raw_ram, SnapshotRam):
        if type(raw_ram) is not SnapshotRam:
            _block("INVALID_RAM", "SnapshotRam subclasses are not accepted")
        ram = raw_ram
        if "ram_base" in capture and capture["ram_base"] != ram.base:
            _block("INVALID_RAM", "ram_base contradicts SnapshotRam")
    else:
        try:
            ram = SnapshotRam(raw_ram, capture.get("ram_base", RAM_BASE))
        except (SnapshotError, TypeError, ValueError) as exc:
            _block("INVALID_RAM", str(exc))
    evidence = _validate_evidence(capture["evidence"], ram)
    envelope = _validate_envelope(capture["envelope"]) if "envelope" in capture else None

    if not isinstance(capture["screen"], Mapping) \
            or not isinstance(capture["position"], Mapping) \
            or not isinstance(capture["party"], (list, tuple)):
        _block("INVALID_CAPTURE", "screen/position/party types are invalid")
    status = capture["battle_status"]
    if type(status) is not int or (status != INACTIVE_BATTLE_STATUS
                                   and status not in ACTIVE_BATTLE_STATUSES):
        _block("BATTLE_STATUS", "battle_status must be 0, 0x2100 or 0x2101")
    generation = _integer(capture["generation"], "generation")
    claimed_id = _chain_id(capture["battle_id"])
    teardown = capture.get("teardown")
    if teardown is not None:
        teardown = _validate_teardown(teardown)

    classification = None
    battle_id = None
    if status in ACTIVE_BATTLE_STATUSES:
        try:
            resolved = g5battlekind.resolve_battle_setup(ram)
        except Exception as exc:
            _block("BATTLE_CHAIN", "battle resolver failed: %s" % exc)
        if not isinstance(resolved, Mapping) or resolved.get("valid") is not True:
            blocker = resolved.get("blocker") if isinstance(resolved, Mapping) else resolved
            _block("BATTLE_CHAIN", "invalid battle chain: %s" % blocker)
        battle_id = (resolved.get("effect"), resolved.get("main"), resolved.get("setup"))
        battle_id = _chain_id(battle_id, allow_none=False)
        if claimed_id != battle_id:
            _block("BATTLE_ID_MISMATCH", "claimed and resolved battle chains differ")
        try:
            classification = g5battlekind.classify_battle_kind(ram)
        except Exception as exc:
            _block("CLASSIFIER_EVIDENCE", "battle classifier failed: %s" % exc)
        if not isinstance(classification, Mapping):
            _block("CLASSIFIER_EVIDENCE", "battle classifier returned no mapping")
        identity = (classification.get("effect_address"),
                    classification.get("main_address"),
                    classification.get("setup_address"))
        if identity != battle_id:
            _block("CLASSIFIER_IDENTITY_MISMATCH", "classifier chain identity differs")
        expected_outcome = battle_id[2] + g5battlekind.SETUP_OUTCOME_OFFSET
        expected_main = battle_id[1] + g5battlekind.MAIN_OUTCOME_OFFSET
        if classification.get("outcome_address") != expected_outcome \
                or classification.get("main_outcome_address") != expected_main:
            _block("OUTCOME_ADDRESS_MISMATCH", "classifier outcome addresses differ")
    else:
        if claimed_id is not None:
            _block("TORN_SAMPLE", "inactive sample retains an active battle_id")
        try:
            root_raw = ram.bytes(g5battlekind.BATTLE_EFFECT_GLOBAL, 4)
        except Exception as exc:
            _block("BATTLE_CHAIN", "inactive capture cannot read the battle root: %s" % exc)
        root = struct.unpack("<I", root_raw)[0]
        if root != 0:
            try:
                resolved = g5battlekind.resolve_battle_setup(ram)
            except Exception as exc:
                _block("BATTLE_CHAIN", "inactive battle root is contradictory: %s" % exc)
            if isinstance(resolved, Mapping) and resolved.get("valid") is True:
                _block("TORN_SAMPLE", "inactive sample still resolves an active battle chain")
            _block("BATTLE_CHAIN", "inactive sample has a nonzero but invalid battle root")

    if "paused" in capture and capture["paused"] is not True:
        _block("PAUSE_EVIDENCE", "claimed paused value contradicts derived evidence")
    if "torn" in capture and capture["torn"] is not False:
        _block("TORN_SAMPLE", "claimed torn value contradicts derived evidence")
    if "position_static" in capture and capture["position_static"] is not None:
        _block("STATIC_MOVE_UNAUTHORIZED", "position_static must remain None")
    if "static_move_code_authorized" in capture \
            and capture["static_move_code_authorized"] is not False:
        _block("STATIC_MOVE_UNAUTHORIZED", "static move code remains unauthorized")
    has_arrival = "arrival_facing" in capture
    arrival_facing = (_validate_arrival_facing(
        capture["arrival_facing"], ram=ram, evidence=evidence,
        generation=generation, position=capture["position"],
    ) if has_arrival else None)
    if arrival_facing is not None and teardown is not None:
        _block("ARRIVAL_FACING_GENERATION", "checkpoint cannot ride a teardown generation change")
    sample = {
        "ram": ram,
        "screen": deepcopy(dict(capture["screen"])),
        "position": deepcopy(dict(capture["position"])),
        "party": deepcopy(capture["party"]),
        "battle_status": status,
        "battle_id": battle_id,
        "generation": generation,
        "paused": True,
        "teardown": teardown,
        "torn": False,
        "evidence": evidence,
        "position_static": None,
        "static_move_code_authorized": False,
    }
    if has_arrival:
        sample["arrival_facing"] = arrival_facing
    if envelope is not None:
        sample["envelope"] = envelope
    return sample, classification


def validate_capture(capture):
    """Normalize one capture without proving cross-sample replay freshness.

    Use ``AtomicSampler.read`` for capture_seq, input_seq, and generation state.
    """
    return _inspect_capture(capture)[0]


def validate_sample(sample):
    """Revalidate content, not cross-sample replay freshness; preserve RAM identity."""
    if not isinstance(sample, Mapping):
        _block("ATOMIC_SAMPLE_INCOMPLETE", "sample must be a mapping")
    sample = _plain_data(sample)
    if any(field not in sample for field in _SAMPLE_FIELDS):
        _block("ATOMIC_SAMPLE_INCOMPLETE", "sample is missing required fields")
    return _inspect_capture(sample)[0]


def _final_evidence(sample, classification):
    if not isinstance(classification, Mapping) \
            or classification.get("outcome_status") != "final":
        return None
    raw = classification.get("outcome_raw")
    evidence = classification.get("evidence")
    handler = evidence.get("outcome_finality_handler") if isinstance(evidence, Mapping) else None
    try:
        outcome = g5battlekind.decode_battle_outcome(raw)
    except Exception as exc:
        _block("INVALID_FINAL_EVIDENCE", "invalid final raw outcome: %s" % exc)
    if (classification.get("outcome") != outcome
            or classification.get("final_outcome") != outcome
            or classification.get("blocker") is not None
            or classification.get("outcome_blocker") is not None
            or handler not in g5battlekind.POST_JUDGE_RESULT_HANDLERS
            or evidence.get("server_handler") != handler):
        _block("INVALID_FINAL_EVIDENCE", "final outcome/handler fields are contradictory")
    return {
        "battle_id": sample["battle_id"], "generation": sample["generation"],
        "ram_sha256": sample["ram"].sha256,
        "frame_sha256": sample["evidence"]["before"]["frame_sha256"],
        "input_seq": sample["evidence"]["input_seq"],
        "outcome_raw": bytes(raw), "outcome": outcome, "handler": handler,
    }


def _same_final(before, after):
    return (after is not None
            and all(before[field] == after[field] for field in
                    ("battle_id", "generation", "outcome_raw", "handler")))


def _check_teardown(record, sample, final, battle_id, generation):
    if final is None:
        _block("FINAL_EVIDENCE_REQUIRED", "teardown lacks a preceding final active sample")
    if final["battle_id"] != battle_id or final["generation"] != generation:
        _block("TEARDOWN_MISMATCH", "final evidence and old battle generation differ")
    expected = {
        "before_ram_sha256": final["ram_sha256"],
        "after_ram_sha256": sample["ram"].sha256,
        "before_frame_sha256": final["frame_sha256"],
        "after_frame_sha256": sample["evidence"]["before"]["frame_sha256"],
        "outcome_raw": final["outcome_raw"],
        "handler": final["handler"],
        "battle_id": battle_id,
        "generation": generation,
        "input_seq": sample["evidence"]["input_seq"],
    }
    for field, value in expected.items():
        if record[field] != value:
            _block("TEARDOWN_MISMATCH", "teardown field does not match capture evidence: " + field)


class AtomicSampler:
    """Stateful offline validator; ``read`` requires an explicit captured mapping."""

    __slots__ = ("_generation", "_battle_id", "_capture_seq", "_input_seq",
                 "_teardown_complete", "_final", "_envelope", "_require_envelope",
                 "_legacy_seen")

    def __init__(self, *, require_envelope=False):
        self._generation = None
        self._battle_id = None
        self._capture_seq = None
        self._input_seq = None
        self._teardown_complete = False
        self._final = None
        self._envelope = None
        self._require_envelope = require_envelope
        self._legacy_seen = False

    @property
    def generation(self):
        return self._generation

    @property
    def battle_id(self):
        return self._battle_id

    @property
    def capture_seq(self):
        return self._capture_seq

    @property
    def input_seq(self):
        return self._input_seq

    @property
    def teardown_complete(self):
        return self._teardown_complete

    @property
    def envelope(self):
        return deepcopy(self._envelope)

    def read(self, capture):
        """Validate and commit one sample; failed reads commit no state."""
        sample, classification = _inspect_capture(capture)
        evidence = sample["evidence"]
        envelope = sample.get("envelope")
        if envelope is None:
            if self._require_envelope or self._envelope is not None:
                _block("MISSING_ENVELOPE", "run/reset/load continuity envelope is required")
        elif self._legacy_seen:
            _block("ENVELOPE_TRANSITION", "legacy-to-enveloped transition cannot reset the continuity baseline")
        elif self._envelope is not None:
            for field, code in (("run_id", "RUN_ID_MISMATCH"),
                                ("reset_seq", "RESET_SEQUENCE"),
                                ("loadState_seq", "LOAD_STATE_SEQUENCE")):
                if envelope[field] != self._envelope[field]:
                    _block(code, "envelope %s changed between samples" % field)
            if envelope["status_frame_count"] < self._envelope["status_frame_count"]:
                _block("STATUS_SEQUENCE", "status_frame_count moved backwards")

        capture_seq = evidence["before"]["capture_seq"]
        input_seq = evidence["input_seq"]
        if self._capture_seq is not None and capture_seq <= self._capture_seq:
            _block("CAPTURE_SEQUENCE", "capture_seq must strictly increase")
        if self._input_seq is not None and input_seq < self._input_seq:
            _block("INPUT_SEQUENCE", "input_seq moved backwards")

        generation = sample["generation"]
        teardown = sample["teardown"]
        if self._generation is not None and generation != self._generation:
            _block("GENERATION_CHANGED", "observed generation changed without teardown")
        if self._generation is None and teardown is not None:
            _block("FINAL_EVIDENCE_REQUIRED", "initial sample cannot attest teardown")

        active = sample["battle_status"] in ACTIVE_BATTLE_STATUSES
        new_generation = generation
        new_battle_id = self._battle_id
        new_teardown = None
        new_complete = self._teardown_complete
        new_final = None
        if active:
            if teardown is not None:
                _block("UNEXPECTED_TEARDOWN", "active sample cannot carry teardown")
            if self._teardown_complete:
                _block("ENCOUNTER_AFTER_TEARDOWN", "another battle followed the one teardown")
            if self._battle_id is not None and sample["battle_id"] != self._battle_id:
                _block("CHANGED_CHAIN", "active battle chain changed without teardown")
            new_battle_id = sample["battle_id"]
            new_final = _final_evidence(sample, classification)
            if self._final is not None and not _same_final(self._final, new_final):
                _block("FINAL_EVIDENCE_REGRESSION", "final outcome/handler changed before teardown")
        elif self._battle_id is None:
            if teardown is not None:
                _block("UNEXPECTED_TEARDOWN", "field sample has no old battle to tear down")
        elif self._teardown_complete:
            if teardown is not None:
                _block("DOUBLE_TEARDOWN", "a second teardown cannot increment generation")
        else:
            if teardown is None:
                _block("MISSING_TEARDOWN", "battle exit lacks its teardown record")
            _check_teardown(teardown, sample, self._final,
                            self._battle_id, self._generation)
            if teardown.get("attested") is not True:
                _block("INVALID_TEARDOWN", "normalized teardown attestation is invalid")
            new_generation = generation + 1
            new_teardown = deepcopy(teardown)
            new_complete = True

        sample["generation"] = new_generation
        sample["teardown"] = new_teardown
        self._generation = new_generation
        self._battle_id = new_battle_id
        self._capture_seq = capture_seq
        self._input_seq = input_seq
        self._teardown_complete = new_complete
        self._final = new_final
        self._envelope = deepcopy(envelope) if envelope is not None else None
        self._legacy_seen = self._legacy_seen or envelope is None
        return sample
