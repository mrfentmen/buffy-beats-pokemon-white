"""Disabled-by-default, single-input route adapter.

Planning uses w5nav/g5graph and real offline collision data. Every crossing needs
an attested raw_initial or authorized post_script checkpoint bound to independent
source/destination exitDir records and the six-record oracle. arrival.dir is never
converted into facing. Local end facing is an explicit planned postcondition.
Final return compares location independently of initial facing, then requires
appropriate arrival evidence. Missing evidence fails closed. Provider and
captured arrival records must have identical stable identity and capture digest.

step_once sends at most one injected press and performs fresh position/kind
reads. Transport evidence and exception causes are retained on failure. It never
calls w5ram.go_to/_go_local/_go_connect/hold/step, replans,
retries, waits, or writes learned collision. ARRIVAL_PENDING blocks further
input until the outer owner calls resolve_pending with a newer valid sample.
Planning registers independent digest records without reading captures, emitting
input, or mutating sibling progress. One active digest binds execution until
that plan completes; uncertain input invalidates every sibling.
"""

from collections import deque
from collections.abc import Mapping
import copy
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)

import g5graph  # noqa: E402
import g5rom  # noqa: E402
import w5facing  # noqa: E402
import w5nav  # noqa: E402
import w5ram  # noqa: E402
import w5iteration as _contract  # noqa: E402

DIRS = w5nav.DIRS
SOURCE_APPROACH_BY_EXIT_DIR = _contract.SOURCE_APPROACH_BY_EXIT_DIR
RAW_INITIAL_BY_EXIT_DIR = _contract.RAW_INITIAL_BY_EXIT_DIR
RAW_FACING_ORACLE = _contract.RAW_FACING_ORACLE
DIR_BY_DELTA = {delta: direction for direction, delta in DIRS.items()}
TRANSITION_KINDS = frozenset(("event", "loading"))
MAX_ZONE_EDGES = 16
MAX_BFS_STATES = 20000
PLAN_FACING_FIELDS = frozenset((
    "attested", "crossing_key", "source_exit_dir", "target_exit_dir",
    "stage", "checkpoint", "expected_facing", "script_timing",
))
SCRIPT_TIMING_FIELDS = frozenset((
    "authorized", "script_id", "timing", "crossing_key", "expected_facing",
))
ARRIVAL_FACING_FIELDS = PLAN_FACING_FIELDS | frozenset(("generation",)) | frozenset(
    w5facing.FRESH_FIELDS)
STEP_FIELDS = frozenset((
    "kind", "generation", "plan_digest", "step_index", "direction",
    "start", "end", "crossing", "crossing_evidence", "evidence",
))
_ENDPOINT_FIELDS = frozenset((
    "capture_seq", "frame", "revision", "ram_sha256", "frame_sha256",
))
_EVIDENCE_FIELDS = frozenset((
    "driver", "running", "leaseActive", "human_input", "external_input",
    "reset", "loadState", "input_seq", "before", "after",
))
_HEX = frozenset("0123456789abcdef")


class _PlanError(Exception):
    def __init__(self, code, message, blockers=None, evidence=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.blockers = list(blockers or ())
        self.evidence = dict(evidence or ())


def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _same_record(left, right):
    """Compare record trees without bool/int or list/tuple coercions."""
    if isinstance(left, Mapping) or isinstance(right, Mapping):
        if not isinstance(left, Mapping) or not isinstance(right, Mapping) \
                or len(left) != len(right):
            return False
        unmatched = list(right.items())
        for left_key, left_value in left.items():
            for index, (right_key, right_value) in enumerate(unmatched):
                if not _same_record(left_key, right_key):
                    continue
                if not _same_record(left_value, right_value):
                    return False
                unmatched.pop(index)
                break
            else:
                return False
        return not unmatched
    if type(left) is not type(right):
        return False
    if isinstance(left, (list, tuple)):
        return len(left) == len(right) and all(
            _same_record(a, b) for a, b in zip(left, right))
    return left == right


def _position(value):
    if not isinstance(value, Mapping):
        return None
    if any(type(value.get(key)) is not int for key in ("zone", "x", "y", "height")):
        return None
    facing = value.get("facing")
    if facing not in DIRS:
        return None
    return {key: value[key] for key in ("zone", "x", "y", "height", "facing")}


def _tile(value):
    return value["x"], value["y"]


def _location(value):
    return value["zone"], value["x"], value["y"], value["height"]


def _tile_argument(value):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None
    if any(type(part) is not int for part in value):
        return None
    return tuple(value)


def _deepcopy(value):
    try:
        return copy.deepcopy(value)
    except Exception:
        return repr(value)


def _sample_metadata(sample):
    """Copy diagnostic capture fields without copying immutable RAM objects."""
    if not isinstance(sample, Mapping):
        return {"sample_type": type(sample).__name__}
    metadata = {}
    for key in ("position", "screen", "generation", "paused", "torn",
                "battle_status", "battle_id", "teardown", "evidence", "arrival_facing"):
        if key in sample:
            metadata[key] = _deepcopy(sample[key])
    try:
        metadata["ram_sha256"] = getattr(sample.get("ram"), "sha256", None)
    except Exception as exc:
        metadata["ram_sha256"] = "unavailable: %s" % exc
    return metadata


def _exception_cause(exc):
    cause = {
        "type": type(exc).__name__,
        "message": str(exc),
    }
    if isinstance(exc, _PlanError):
        cause["code"] = exc.code
    if exc.__cause__ is not None:
        cause["cause"] = {
            "type": type(exc.__cause__).__name__,
            "message": str(exc.__cause__),
        }
    return cause


class RouteAdapter:
    """Register offline plans and execute one fresh, explicitly evidenced step.

    ``plan_route`` reads no current position or capture and leaves sibling plans
    valid. Once a multi-zone outbound origin is bound, a different non-final
    multi-zone start is rejected with ``ROUTE_ORIGIN_REUSE`` and latches the
    adapter; use a new adapter for the next iteration. ``plan_facing(evidence)``
    is an optional pure offline provider for non-default facing templates;
    raw_initial needs no provider and post_script always needs explicit
    authorized timing. Templates contain no capture data.

    ``capture()`` returns one normalized atomic sample. ``step_once`` accepts
    only full exact planned records, never bare positions or action-kind aliases,
    and uses the sample for both pre/post checks. ``resolve_pending(sample)``
    validates the stored full pending record and a newer sample without input.
    ``arrival_facing(evidence, current)`` is the fresh checkpoint provider; its
    dict output must exactly match the shared w5atomic/w5facing schema. Input,
    capture, and fresh facing providers default to unavailable.
    """

    def __init__(self, press=None, capture=None, models=None,
                 plan_facing=None, arrival_facing=None, graph_loader=None,
                 collision_loader=None, connect_loader=None):
        self._press = press
        self._capture_fn = capture
        self._models_fn = models
        self._plan_facing = plan_facing
        self._arrival_facing = arrival_facing
        self._graph_loader = graph_loader
        self._collision_loader = collision_loader
        self._connect_loader = connect_loader
        self._generation = 0
        self._plans = {}
        self._active_digest = None
        self._pending = None
        self._last_capture_seq = None
        self._origin = None
        self._origin_reuse = False

    # --- offline evidence -------------------------------------------------

    def _graph(self):
        if self._graph_loader is not None:
            return self._graph_loader()
        game = g5rom.load()
        graph, _skipped = w5nav.build_graph(game.headers, game.zone_events, game.n_zones)
        return graph

    def _connect(self, zone, index, cache):
        key = (zone, index)
        if key in cache:
            return cache[key]
        if type(index) is not int or index < 0:
            raise _PlanError("ROUTE_EVIDENCE_INVALID", "connect index is invalid")
        if self._connect_loader is not None:
            record = self._connect_loader(zone, index)
        else:
            game = g5rom.load()
            records = g5graph.zone_connects(game.headers, game.zone_events, zone)
            if index >= len(records):
                raise _PlanError("ROUTE_EVIDENCE_INVALID", "connect record is missing")
            record = records[index]
        if not isinstance(record, Mapping):
            raise _PlanError("ROUTE_EVIDENCE_INVALID", "connect record is not a mapping")
        cache[key] = record
        return record

    def _raw_pair(self, edge, cache):
        key = (edge["source_zone"], edge["connect_index"],
               edge["target_zone"], edge["target_exit"])
        source = self._connect(key[0], key[1], cache)
        target = self._connect(key[2], key[3], cache)
        source_dir = source.get("exit_dir")
        target_dir = target.get("exit_dir")
        if (type(source_dir) is not int or source_dir not in SOURCE_APPROACH_BY_EXIT_DIR
                or type(target_dir) is not int or target_dir not in RAW_INITIAL_BY_EXIT_DIR):
            raise _PlanError("RAW_EXIT_DIR_UNSUPPORTED", "raw exitDir must be in 1..4")
        if (source.get("zone_id") != key[2] or source.get("exit_id") != key[3]
                or target.get("zone_id") != key[0] or target.get("exit_id") != key[1]
                or edge.get("exit_dir") != source_dir):
            raise _PlanError("ROUTE_EVIDENCE_INVALID", "reciprocal raw connect identity mismatch")
        approach = SOURCE_APPROACH_BY_EXIT_DIR[source_dir]
        raw_initial = RAW_INITIAL_BY_EXIT_DIR[target_dir]
        if RAW_FACING_ORACLE.get(key) != (approach, raw_initial):
            raise _PlanError("FACING_ORACLE_MISMATCH",
                             "raw source/destination fields contradict the six-record oracle")
        return {"key": key, "source_exit_dir": source_dir, "target_exit_dir": target_dir,
                "approach_facing": approach, "raw_initial_facing": raw_initial}

    def _claim(self, record, raw, stage):
        key = raw["key"]
        crossing_key = record.get("crossing_key")
        if (record.get("attested") is not True
                or not isinstance(crossing_key, (list, tuple))
                or tuple(crossing_key) != key
                or record.get("source_exit_dir") != raw["source_exit_dir"]
                or record.get("target_exit_dir") != raw["target_exit_dir"]
                or record.get("stage") != stage
                or record.get("expected_facing") not in DIRS):
            raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                             "checkpoint does not match crossing/raw/stage evidence")
        approach = SOURCE_APPROACH_BY_EXIT_DIR.get(raw["source_exit_dir"])
        initial = RAW_INITIAL_BY_EXIT_DIR.get(raw["target_exit_dir"])
        if (approach is None or initial is None
                or RAW_FACING_ORACLE.get(key) != (approach, initial)
                or (approach, initial) != (raw["approach_facing"],
                                           raw["raw_initial_facing"])):
            raise _PlanError("FACING_ORACLE_MISMATCH",
                             "raw exitDir fields contradict the six-record oracle")
        claim = record.get("checkpoint")
        expected = record["expected_facing"]
        timing = record.get("script_timing")
        if claim == "raw_initial":
            if expected != initial or timing is not None:
                raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                                 "raw-initial checkpoint contradicts the destination oracle")
        elif claim == "post_script":
            timing_key = timing.get("crossing_key") if isinstance(timing, Mapping) else None
            if (not isinstance(timing, Mapping)
                    or set(timing) != SCRIPT_TIMING_FIELDS
                    or timing.get("authorized") is not True
                    or type(timing.get("script_id")) is not int
                    or timing["script_id"] < 0
                    or timing.get("timing") != "after_field_init"
                    or not isinstance(timing_key, (list, tuple)) or tuple(timing_key) != key
                    or timing.get("expected_facing") not in DIRS
                    or timing["expected_facing"] != expected):
                raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                                 "post-script checkpoint lacks authorized crossing-bound timing")
        else:
            raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                             "checkpoint must be raw_initial or authorized post_script")
        return claim, expected, copy.deepcopy(timing)

    def _plan_template(self, evidence, raw, stage):
        template = {
            "attested": True, "crossing_key": raw["key"],
            "source_exit_dir": raw["source_exit_dir"],
            "target_exit_dir": raw["target_exit_dir"], "stage": stage,
            "checkpoint": "raw_initial",
            "expected_facing": raw["raw_initial_facing"], "script_timing": None,
        }
        if self._plan_facing is not None:
            try:
                supplied = self._plan_facing(copy.deepcopy(evidence))
            except Exception as exc:
                raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                                 "offline facing provider failed") from exc
            if supplied is not None:
                if type(supplied) is not dict or set(supplied) != PLAN_FACING_FIELDS:
                    raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                                     "offline facing template schema is invalid")
                template = copy.deepcopy(supplied)
        claim, expected, timing = self._claim(template, raw, stage)
        template["crossing_key"] = tuple(template["crossing_key"])
        template["script_timing"] = timing
        return template, claim, expected, timing

    @staticmethod
    def _sha(value):
        return (type(value) is str and len(value) == 64
                and all(character in _HEX for character in value))

    def _capture(self, sample):
        if not isinstance(sample, Mapping) or sample.get("paused") is not True \
                or sample.get("torn", False) is not False:
            raise _PlanError("ATOMIC_SAMPLE_INCOMPLETE", "fresh paused sample is required")
        generation = sample.get("generation")
        if type(generation) is not int or generation < 0:
            raise _PlanError("GENERATION_EVIDENCE_INVALID", "sample generation is invalid")
        if sample.get("battle_status") != 0 or sample.get("battle_id") is not None \
                or sample.get("teardown") is not None:
            raise _PlanError("INTERRUPTED", "route steps require an inactive field sample")
        position = _position(sample.get("position"))
        screen = sample.get("screen")
        kind = screen.get("kind") if isinstance(screen, Mapping) else None
        if position is None or not isinstance(kind, str) or not kind \
                or not isinstance(sample.get("party"), (list, tuple)):
            raise _PlanError("INVALID_POSITION", "sample position/screen/party is invalid")
        ram_hash = getattr(sample.get("ram"), "sha256", None)
        if not self._sha(ram_hash):
            raise _PlanError("RAM_HASH_MISMATCH", "SnapshotRam.sha256 is missing or invalid")
        evidence = sample.get("evidence")
        if not isinstance(evidence, Mapping) or set(evidence) != _EVIDENCE_FIELDS:
            raise _PlanError("MISSING_EVIDENCE", "capture evidence schema is invalid")
        if evidence.get("driver") != "Driver.Idle" or evidence.get("running") is not False \
                or evidence.get("leaseActive") is not False:
            raise _PlanError("PAUSE_EVIDENCE", "atomic pause evidence is required")
        for name in ("human_input", "external_input"):
            value = evidence.get(name)
            if not isinstance(value, (list, tuple, bytes, bytearray, str)) or len(value) != 0:
                raise _PlanError("EXTERNAL_INPUT" if name == "external_input" else "HUMAN_INPUT",
                                 "%s must be empty" % name)
        if evidence.get("reset") is not False or evidence.get("loadState") is not False:
            raise _PlanError("INVALIDATED_CAPTURE", "reset/loadState invalidates capture")
        if type(evidence.get("input_seq")) is not int or evidence["input_seq"] < 0:
            raise _PlanError("INPUT_SEQUENCE", "input_seq is invalid")
        endpoints = []
        for name in ("before", "after"):
            endpoint = evidence.get(name)
            if not isinstance(endpoint, Mapping) or set(endpoint) != _ENDPOINT_FIELDS:
                raise _PlanError("MISSING_EVIDENCE", "%s capture schema is invalid" % name)
            for field in ("capture_seq", "frame", "revision"):
                if type(endpoint.get(field)) is not int or endpoint[field] < 0:
                    raise _PlanError("INVALID_CAPTURE", "%s.%s is invalid" % (name, field))
            for field in ("ram_sha256", "frame_sha256"):
                if not self._sha(endpoint.get(field)):
                    raise _PlanError("EVIDENCE_HASH_INVALID", "%s.%s is invalid" % (name, field))
            endpoints.append(endpoint)
        before, after = endpoints
        for field in ("capture_seq", "frame", "revision"):
            if before[field] != after[field]:
                raise _PlanError("TORN_CAPTURE", "before/after %s differs" % field)
        if before["ram_sha256"] != after["ram_sha256"] \
                or before["ram_sha256"] != ram_hash:
            raise _PlanError("RAM_HASH_MISMATCH", "capture RAM hashes contradict SnapshotRam")
        if before["frame_sha256"] != after["frame_sha256"]:
            raise _PlanError("FRAME_HASH_MISMATCH", "before/after frame hashes differ")
        capture_seq = before["capture_seq"]
        if self._last_capture_seq is not None and capture_seq <= self._last_capture_seq:
            raise _PlanError("CAPTURE_SEQUENCE", "capture_seq must strictly increase")
        self._last_capture_seq = capture_seq
        arrival = sample.get("arrival_facing")
        return {
            "position": position, "kind": kind, "generation": generation,
            "capture_seq": capture_seq, "input_seq": evidence["input_seq"],
            "ram_sha256": ram_hash, "frame_sha256": before["frame_sha256"],
            "arrival_facing": copy.deepcopy(arrival),
        }

    def _read_capture(self, samples=None):
        if self._capture_fn is None:
            raise _PlanError("LIVE_EVIDENCE", "capture reader is unavailable")
        try:
            sample = self._capture_fn()
        except _PlanError:
            raise
        except Exception as exc:
            raise _PlanError("CAPTURE_EVIDENCE", "capture reader failed: %s" % exc) from exc
        if samples is not None:
            samples.append(_sample_metadata(sample))
        return self._capture(sample)

    @staticmethod
    def _provider_evidence(crossing):
        evidence = copy.deepcopy(dict(crossing))
        arrival = crossing.get("arrival") or {}
        evidence["arrival"] = {
            key: copy.deepcopy(arrival.get(key))
            for key in ("kind", "zone_id", "tile", "height")
        }
        return evidence

    def _fresh_checkpoint(self, step, pre, post):
        if self._arrival_facing is None:
            raise _PlanError("ARRIVAL_FACING_UNPROVEN", "fresh facing provider is unavailable")
        crossing = step["crossing"]
        arrival = crossing["arrival"]
        template = arrival.get("checkpoint")
        if type(template) is not dict or set(template) != PLAN_FACING_FIELDS:
            raise _PlanError("ARRIVAL_FACING_UNPROVEN", "planned facing template is invalid")
        key = (crossing["source_zone"], crossing["connect_index"],
               crossing["target_zone"], crossing["target_exit"])
        raw = {
            "key": key, "source_exit_dir": crossing["source_exit_dir"],
            "target_exit_dir": crossing["target_exit_dir"],
            "approach_facing": SOURCE_APPROACH_BY_EXIT_DIR.get(crossing["source_exit_dir"]),
            "raw_initial_facing": RAW_INITIAL_BY_EXIT_DIR.get(crossing["target_exit_dir"]),
        }
        stage = crossing.get("stage")
        self._claim(template, raw, stage)
        current = {name: _deepcopy(value) for name, value in post.items()}
        captured = _deepcopy(current.get("arrival_facing"))
        record = None
        try:
            record = self._arrival_facing(self._provider_evidence(crossing), current)
        except Exception as exc:
            raise _PlanError("ARRIVAL_FACING_UNPROVEN", "fresh facing provider failed",
                             evidence={"provider_record": None,
                                       "captured_record": _deepcopy(captured)}) from exc

        def record_evidence():
            evidence = {
                "provider_record": _deepcopy(record),
                "captured_record": _deepcopy(captured),
            }
            for label, value in (("provider", record), ("captured", captured)):
                identity = None
                capture = None
                if type(value) is dict:
                    try:
                        identity = w5facing.identity_digest(value)
                        capture = w5facing.capture_digest(value)
                    except Exception:
                        identity = capture = None
                evidence[label + "_identity_digest"] = identity
                evidence[label + "_capture_digest"] = capture
            evidence["identity_digest"] = evidence["provider_identity_digest"]
            evidence["capture_digest"] = evidence["provider_capture_digest"]
            return evidence

        def validate(value, compare_plan):
            evidence = record_evidence()
            if type(value) is not dict or set(value) != ARRIVAL_FACING_FIELDS:
                raise _PlanError("ARRIVAL_FACING_UNPROVEN", "fresh facing schema is invalid",
                                 evidence=evidence)
            try:
                fresh = w5facing.validate_capture_freshness(
                    value, post["ram_sha256"], post["frame_sha256"], post["capture_seq"])
            except (TypeError, ValueError) as exc:
                message = str(exc)
                if message.startswith("missing"):
                    code = "ARRIVAL_FACING_UNPROVEN"
                elif "capture_seq" in message:
                    code = "CAPTURE_SEQUENCE"
                elif "RAM" in message or "ram_sha256" in message:
                    code = "RAM_HASH_MISMATCH"
                elif "frame" in message or "frame_sha256" in message:
                    code = "FRAME_HASH_MISMATCH"
                else:
                    code = "ARRIVAL_FACING_UNPROVEN"
                raise _PlanError(code, message, evidence=evidence) from exc
            try:
                claim, expected, _timing = self._claim(fresh, raw, stage)
            except _PlanError as exc:
                raise _PlanError(exc.code, exc.message, evidence=evidence) from exc
            if fresh.get("generation") != pre["generation"] \
                    or post["generation"] != pre["generation"]:
                raise _PlanError("ARRIVAL_FACING_GENERATION", "fresh facing generation is stale",
                                 evidence=evidence)
            if compare_plan:
                actual_identity = w5facing.facing_identity(fresh)
                expected_identity = w5facing.facing_identity(
                    dict(_deepcopy(template), generation=pre["generation"]))
                if (actual_identity != expected_identity
                        or w5facing.identity_digest(fresh)
                        != w5facing.identity_digest(expected_identity)):
                    raise _PlanError("FACING_IDENTITY_CHANGED",
                                     "fresh crossing/timing/facing identity changed",
                                     evidence=evidence)
            if post["position"]["zone"] != key[2]:
                raise _PlanError("WRONG_ZONE",
                                 "fresh arrival is outside the checkpoint target zone",
                                 evidence=evidence)
            if post["position"]["facing"] != expected:
                raise _PlanError("ROUTE_FACING_MISMATCH",
                                 "fresh position facing contradicts the checkpoint",
                                 evidence=evidence)
            return fresh

        provider = validate(record, compare_plan=True)
        captured_fresh = validate(captured, compare_plan=False)
        provider_identity = w5facing.facing_identity(provider)
        captured_identity = w5facing.facing_identity(captured_fresh)
        provider_capture = w5facing.capture_digest(provider)
        captured_capture = w5facing.capture_digest(captured_fresh)
        if provider_identity != captured_identity or provider_capture != captured_capture:
            raise _PlanError(
                "CAPTURE_RECORD_MISMATCH",
                "provider and captured arrival records have different identity or capture digest",
                evidence=record_evidence())
        evidence = record_evidence()
        evidence.update({
            "identity_digest": w5facing.identity_digest(provider),
            "capture_digest": provider_capture,
            "provider_record": _deepcopy(provider),
            "captured_record": _deepcopy(captured_fresh),
        })
        return provider, evidence

    def _validate_crossing_stage(self, planned, crossing, record=None):
        stage = crossing.get("stage")
        arrival = crossing.get("arrival")
        checkpoint = arrival.get("checkpoint") if isinstance(arrival, Mapping) else None
        if stage not in ("arrival", "final_return") or not isinstance(checkpoint, Mapping) \
                or checkpoint.get("stage") != stage:
            raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                             "crossing and checkpoint stage must be present and identical")
        if not isinstance(record, Mapping) or "final_return" not in record:
            return
        final_return = record["final_return"]
        if type(final_return) is not bool:
            raise _PlanError("ROUTE_EVIDENCE_INVALID", "final_return metadata is invalid")
        expected = "arrival"
        if final_return:
            crossings = [step for step in record.get("steps", ())
                         if isinstance(step, Mapping) and step.get("kind") == "crossing"]
            if crossings and planned is crossings[-1]:
                expected = "final_return"
        if stage != expected:
            raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                             "crossing stage contradicts final-return plan metadata")

    def _validate_step(self, step):
        if step["kind"] == "local":
            start, end = step["start"], step["end"]
            delta = end["x"] - start["x"], end["y"] - start["y"]
            if (start["zone"] != end["zone"] or step["crossing"] is not None
                    or delta != DIRS[step["direction"]] or end["facing"] != step["direction"]):
                raise _PlanError("ROUTE_EVIDENCE_INVALID", "local walk evidence is inconsistent")
            return None
        try:
            return _contract._crossing(step["crossing"], step)
        except _contract.IterationBlocked as exc:
            raise _PlanError(exc.code, str(exc)) from exc

    def _collision(self, zone, cache):
        if zone in cache:
            return cache[zone]
        loader = self._collision_loader
        if loader is None:
            game = g5rom.load()
            cells = g5rom.zone_cells(zone)
            matrix, blocked = w5ram._collision_info(game, zone, cells)
            raw = (cells, blocked, ()), matrix
        else:
            raw = loader(zone)
        try:
            map_info, matrix = raw
            cells, blocked, _warps = map_info
            matrix = dict(matrix)
            blocked = set(blocked)
        except (TypeError, ValueError) as exc:
            raise _PlanError("COLLISION_EVIDENCE", "invalid collision loader result") from exc
        if not cells or matrix.get("collision_complete") is not True:
            raise _PlanError("COLLISION_EVIDENCE", "collision is incomplete for zone %s" % zone)
        evidence = {
            "zone": zone,
            "cells": [list(cell) for cell in cells],
            "matrix": {key: matrix.get(key) for key in ("fmt", "w", "h", "collision_complete")},
            "blocked_sha256": _digest(sorted(blocked)),
        }
        result = (map_info, matrix, blocked, evidence)
        cache[zone] = result
        return result

    def _models(self, zone, cache):
        if zone in cache:
            return cache[zone]
        if self._models_fn is None:
            raise _PlanError("MODELS_EVIDENCE", "models(zone) evidence is unavailable")
        raw = self._models_fn(zone)
        if raw is None or isinstance(raw, (Mapping, str, bytes)):
            raise _PlanError("MODELS_EVIDENCE", "models(zone) did not return records")
        records = []
        try:
            iterator = iter(raw)
        except TypeError as exc:
            raise _PlanError("MODELS_EVIDENCE", "models(zone) did not return records") from exc
        for model in iterator:
            if not isinstance(model, Mapping) or any(
                    type(model.get(key)) is not int for key in ("object_id", "x", "y", "height")):
                raise _PlanError("MODELS_EVIDENCE", "invalid model record in zone %s" % zone)
            if "zone" in model and model["zone"] != zone:
                raise _PlanError("MODELS_EVIDENCE", "model zone does not match its loader")
            records.append({key: model[key] for key in ("object_id", "x", "y", "height")})
        records.sort(key=lambda model: (model["object_id"], model["x"], model["y"], model["height"]))
        blocked = {(model["x"], model["y"]) for model in records if model["object_id"] != 255}
        evidence = {
            "zone": zone,
            "records_sha256": _digest(records),
            "dynamic_blocked": sorted(blocked),
        }
        result = blocked, evidence
        cache[zone] = result
        return result

    def _local_path(self, collision, start, goal, dynamic_blocked, required_final=None):
        map_info, matrix, rom_blocked, _evidence = collision
        cells = map_info[0]
        fmt = matrix.get("fmt")
        if fmt not in (0, 1) or (fmt == 0 and (
                matrix.get("w", 0) * matrix.get("h", 0) != 1 or len(cells) != 1)):
            return None

        def inside(tile):
            x, y = tile
            return any(cx * 32 <= x < cx * 32 + 32 and
                       cy * 32 <= y < cy * 32 + 32 for cx, cy, _chunk in cells)

        if not inside(start) or not inside(goal):
            return None
        if start == goal:
            return [start] if required_final is None else None
        if goal in rom_blocked or goal in dynamic_blocked:
            return None
        start_state = (start, None)
        previous = {start_state: None}
        queue = deque([start_state])
        while queue:
            if len(previous) >= MAX_BFS_STATES:
                return None
            state = queue.popleft()
            tile, last_direction = state
            if tile == goal and (required_final is None or last_direction == required_final):
                states = []
                while state is not None:
                    states.append(state)
                    state = previous[state]
                return [item[0] for item in reversed(states)]
            x, y = tile
            for direction, (dx, dy) in DIRS.items():
                neighbor = (x + dx, y + dy)
                if (not inside(neighbor) or neighbor in rom_blocked
                        or neighbor in dynamic_blocked):
                    continue
                next_state = (neighbor, direction)
                if next_state in previous:
                    continue
                previous[next_state] = state
                queue.append(next_state)
        return None

    def _step(self, steps, direction, start, end, kind, crossing, evidence):
        step = {
            "direction": direction,
            "start": dict(start),
            "end": dict(end),
            "kind": kind,
            "crossing": crossing,
            "crossing_evidence": None,
            "generation": self._generation,
            "plan_digest": None,
            "step_index": len(steps),
            "evidence": evidence,
        }
        steps.append(step)

    def _append_local(self, steps, zone, path, current, evidence):
        for index in range(1, len(path)):
            previous, tile = path[index - 1], path[index]
            delta = tile[0] - previous[0], tile[1] - previous[1]
            direction = DIR_BY_DELTA.get(delta)
            if direction is None:
                raise _PlanError("ROUTE_EVIDENCE", "local path contains a non-cardinal step")
            end = {"zone": zone, "x": tile[0], "y": tile[1],
                   "height": 0, "facing": direction}
            self._step(steps, direction, current, end, "local", None, evidence)
            current = end
        return current

    def _candidate(self, edge, candidate, current, collision, dynamic_blocked, raw, stage):
        approach = _tile_argument(candidate.get("approach_tile"))
        step_tile = _tile_argument(candidate.get("step_tile"))
        crossing = candidate.get("crossing") or {}
        source_tile = _tile_argument(crossing.get("source_tile"))
        raw_arrival = crossing.get("arrival") or {}
        arrival_tile = _tile_argument(raw_arrival.get("tile"))
        if (approach is None or step_tile is None or source_tile is None
                or arrival_tile is None or raw_arrival.get("kind") != "grid"
                or raw_arrival.get("height") != 0):
            raise _PlanError("CROSSING_EVIDENCE", "invalid decoded crossing evidence")
        if candidate["facing"] != raw["approach_facing"]:
            raise _PlanError("ROUTE_EVIDENCE_INVALID",
                             "approach facing contradicts the raw source oracle")
        if "dir" in raw_arrival and raw_arrival["dir"] != raw["target_exit_dir"]:
            raise _PlanError("ROUTE_EVIDENCE_INVALID",
                             "arrival.dir contradicts the independent destination record")
        evidence = {
            "verified": True,
            "source_zone": edge["source_zone"],
            "connect_index": edge["connect_index"],
            "event_data_id": edge["event_data_id"],
            "target_zone": edge["target_zone"],
            "target_exit": edge["target_exit"],
            "source_exit_dir": raw["source_exit_dir"],
            "target_exit_dir": raw["target_exit_dir"],
            "class": candidate["class"],
            "source_tile": source_tile,
            "exit_info": crossing.get("exit_info"),
            "approach_tile": approach,
            "step_tile": step_tile,
            "facing": raw["approach_facing"],
            "approach_facing": raw["approach_facing"],
            "raw_initial_facing": raw["raw_initial_facing"],
            "stage": stage,
            "arrival": {
                "kind": "grid", "zone_id": edge["target_zone"],
                "tile": arrival_tile, "height": 0,
            },
        }
        template, claim, facing, script_timing = self._plan_template(evidence, raw, stage)
        evidence["arrival"].update({
            "facing": facing,
            "facing_source": claim,
            "script_timing": script_timing,
            "checkpoint": template,
        })
        end = {"zone": edge["target_zone"], "x": arrival_tile[0], "y": arrival_tile[1],
               "height": 0, "facing": facing}
        required_final = candidate["facing"] if candidate["class"] in ("door", "front") else None
        if _tile(current) == approach:
            if required_final is not None and current["facing"] != required_final:
                return None
            path = [_tile(current)]
        else:
            path = self._local_path(collision, _tile(current), approach,
                                    dynamic_blocked, required_final)
        if path is None:
            return None
        sort_key = (
            abs(current["x"] - approach[0]) + abs(current["y"] - approach[1]),
            approach, source_tile, crossing.get("exit_info"), arrival_tile,
        )
        return {"sort_key": sort_key, "path": path, "candidate": candidate,
                "evidence": evidence, "end": end}

    # --- public planning --------------------------------------------------

    def _is_final_return(self, goal, zones):
        origin = self._origin
        return bool(origin and _location(goal) == _location(origin["start"])
                    and tuple(zones) == tuple(reversed(origin["zones"])))

    @staticmethod
    def _origin_reuse_error():
        return _PlanError(
            "ROUTE_ORIGIN_REUSE",
            "RouteAdapter is bound to one iteration origin; use a new adapter")

    def _check_origin_reuse(self, start, zones, final_return):
        if self._origin_reuse:
            raise self._origin_reuse_error()
        origin = self._origin
        if origin is None or final_return or len(zones) <= 1:
            return
        if _location(start) != _location(origin["start"]):
            self._origin_reuse = True
            self._invalidate_after_input()
            raise self._origin_reuse_error()

    def plan_route(self, start, goal):
        if self._origin_reuse:
            error = self._origin_reuse_error()
            return self._plan_error(error.code, error.message)
        self._generation += 1
        try:
            start = _position(start)
            goal = _position(goal)
            if start is None or goal is None:
                raise _PlanError("POSITION_EVIDENCE", "start and goal need integer tile and facing evidence")
            if start["height"] != 0 or goal["height"] != 0:
                raise _PlanError("UNSUPPORTED_HEIGHT", "only zero-height routes are supported")
            route = w5nav.zone_path(self._graph(), start["zone"], goal["zone"])
            if route is None:
                raise _PlanError("NO_ROUTE", "no verified bidirectional zone path")
            if len(route) > MAX_ZONE_EDGES:
                raise _PlanError("ROUTE_TOO_LONG", "zone route exceeds 16 edges")
            zones = (start["zone"],) + tuple(edge["target_zone"] for edge in route)
            final_return = self._is_final_return(goal, zones)
            self._check_origin_reuse(start, zones, final_return)

            current = start
            steps = []
            zone_evidence = []
            collision_cache, model_cache, connect_cache = {}, {}, {}
            for edge in route:
                if current["zone"] != edge["source_zone"]:
                    raise _PlanError("ROUTE_INTERRUPTED", "zone path is not continuous")
                collision = self._collision(edge["source_zone"], collision_cache)
                dynamic_blocked, model_evidence = self._models(edge["source_zone"], model_cache)
                map_info, matrix, _blocked, collision_evidence = collision
                plans, blockers = w5nav.plan_approaches(edge, map_info, matrix)
                if not plans or blockers:
                    raise _PlanError("UNSUPPORTED_EDGE", "connect has no fully verified approach", blockers)
                raw = self._raw_pair(edge, connect_cache)
                stage = "final_return" if final_return and edge is route[-1] else "arrival"
                candidates = []
                for candidate in plans:
                    prepared = self._candidate(edge, candidate, current, collision,
                                               dynamic_blocked, raw, stage)
                    if prepared is not None:
                        candidates.append(prepared)
                if not candidates:
                    raise _PlanError("NO_PATH", "no executable approach with explicit facing evidence")
                candidates.sort(key=lambda item: item["sort_key"])
                selected = candidates[0]
                candidate = selected["candidate"]
                evidence = {"collision": collision_evidence, "models": model_evidence}
                current = self._append_local(steps, edge["source_zone"], selected["path"],
                                             current, evidence)
                if (_tile(current) != tuple(candidate["approach_tile"])
                        or (candidate["class"] in ("door", "front")
                            and current["facing"] != candidate["facing"])):
                    raise _PlanError("FACING_EVIDENCE", "approach facing chain is not continuous")
                self._step(steps, candidate["facing"], current, selected["end"],
                           "crossing", selected["evidence"], evidence)
                steps[-1]["crossing_evidence"] = self._validate_step(steps[-1])
                current = selected["end"]
                zone_evidence.append({
                    "source_zone": edge["source_zone"],
                    "connect_index": edge["connect_index"],
                    "event_data_id": edge["event_data_id"],
                    "target_zone": edge["target_zone"],
                    "target_exit": edge["target_exit"],
                    "source_exit_dir": raw["source_exit_dir"],
                    "target_exit_dir": raw["target_exit_dir"],
                    "class": edge["class"],
                    "selected_approach": tuple(candidate["approach_tile"]),
                    "candidate_count": len(plans),
                })

            if current["zone"] != goal["zone"]:
                raise _PlanError("ROUTE_INTERRUPTED", "route did not reach the goal zone")
            if _tile(current) != _tile(goal):
                collision = self._collision(goal["zone"], collision_cache)
                dynamic_blocked, model_evidence = self._models(goal["zone"], model_cache)
                evidence = {"collision": collision[3], "models": model_evidence}
                required_final = None if final_return else goal["facing"]
                path = self._local_path(collision, _tile(current), _tile(goal),
                                        dynamic_blocked, required_final)
                if path is None:
                    raise _PlanError("NO_PATH", "no local path reaches the goal tile")
                current = self._append_local(steps, goal["zone"], path, current, evidence)
            if final_return:
                final_crossing = next((step for step in reversed(steps)
                                       if step["kind"] == "crossing"), None)
                if (_location(current) != _location(goal) or final_crossing is None
                        or final_crossing.get("crossing_evidence") is None
                        or final_crossing["crossing"].get("stage") != "final_return"):
                    raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                                     "final return needs location and final-crossing evidence")
            elif current != goal:
                raise _PlanError("FACING_EVIDENCE", "final position/facing does not match the goal")

            stage_record = {"final_return": final_return, "steps": steps}
            for step in steps:
                if step["kind"] == "crossing":
                    self._validate_crossing_stage(step, step["crossing"], stage_record)
            payload = {
                "start": start, "goal": goal, "zone_path": zones,
                "final_return": final_return,
                "zone_evidence": zone_evidence,
                "steps": [{key: value for key, value in step.items() if key != "plan_digest"}
                          for step in steps],
            }
            plan = {
                "ok": True,
                "verified": True,
                "generation": self._generation,
                "plan_digest": None,
                "start": start,
                "goal": goal,
                "zone_path": list(zones),
                "zone_evidence": zone_evidence,
                "steps": steps,
                "final_return": final_return,
                "evidence": {
                    "collision": {zone: value[3] for zone, value in collision_cache.items()},
                    "models": {zone: value[1] for zone, value in model_cache.items()},
                },
                "blockers": [],
            }
            try:
                _contract._plan(plan, start, goal, zones, final_return=final_return)
            except _contract.IterationBlocked as exc:
                raise _PlanError(exc.code, str(exc)) from exc
            plan_digest = _digest(payload)
            plan["plan_digest"] = plan_digest
            for step in steps:
                step["plan_digest"] = plan_digest
            if self._origin is None and not final_return and len(zones) > 1:
                self._origin = {"start": copy.deepcopy(start), "zones": tuple(zones)}
            stored = copy.deepcopy(plan)
            self._plans[plan_digest] = {
                "generation": self._generation, "plan_digest": plan_digest,
                "next_index": 0, "valid": True, "steps": stored["steps"],
                "final_return": final_return,
            }
            return plan
        except _PlanError as exc:
            return self._plan_error(exc.code, exc.message, exc.blockers)
        except Exception as exc:
            return self._plan_error("EVIDENCE_ERROR", str(exc))

    def _plan_error(self, code, message, blockers=None):
        return {
            "ok": False, "verified": False,
            "generation": self._generation, "plan_digest": None,
            "zone_path": [], "zone_evidence": [], "steps": [],
            "error": {"code": code, "message": message},
            "blockers": list(blockers or ()),
        }

    # --- single-input execution ------------------------------------------

    @staticmethod
    def _transport_evidence(planned, pre, samples):
        identity = {
            "generation": planned.get("generation"),
            "plan_digest": planned.get("plan_digest"),
            "step_index": planned.get("step_index"),
            "direction": planned.get("direction"),
        }
        journal = dict(identity)
        journal["capture_seq"] = pre.get("capture_seq") if pre is not None else None
        return {
            "plan_identity": _deepcopy(identity),
            "journal_identity": _deepcopy(journal),
            "pre_capture": _deepcopy(pre),
            "post_capture": None,
            "pre_sample": _deepcopy(samples[-1] if samples else None),
            "post_sample": None,
            "crossing_evidence": _deepcopy(planned.get("crossing_evidence")),
            "pre_kind": pre.get("kind") if pre is not None else None,
            "post_kind": None,
            "transition_observed": False,
            "pre_capture_seq": pre.get("capture_seq") if pre is not None else None,
            "pre_input_seq": pre.get("input_seq") if pre is not None else None,
            "capture_seq": None,
            "input_seq": None,
            "ram_sha256": None,
            "frame_sha256": None,
            "identity_digest": None,
            "capture_digest": None,
            "provider_record": None,
            "captured_record": None,
            "input_uncertain": False,
            "cause": None,
        }

    def _result(self, ok, status, direction, start, input_sent, before=None,
                after=None, kind=None, message=None, **evidence):
        input_uncertain = evidence.pop("input_uncertain", False)
        evidence["input_uncertain"] = input_uncertain
        error = None if ok is not False else {"code": status, "message": message or status}
        return {
            "ok": ok,
            "status": status,
            "generation": (start.get("generation", self._generation)
                           if isinstance(start, Mapping) else self._generation),
            "plan_digest": start.get("plan_digest") if isinstance(start, Mapping) else None,
            "step_index": start.get("step_index") if isinstance(start, Mapping) else None,
            "direction": direction,
            "expected": copy.deepcopy(start.get("end")) if isinstance(start, Mapping) else None,
            "input_sent": input_sent,
            "input_uncertain": input_uncertain,
            "before": _deepcopy(before),
            "after": _deepcopy(after),
            "kind": kind,
            "evidence": _deepcopy(evidence),
            "error": error,
        }

    def _invalidate_after_input(self):
        # Input outcome is uncertain: no sibling plan may switch under it.
        for record in self._plans.values():
            record["valid"] = False
        self._active_digest = None
        self._pending = None

    def _planned_record(self, start, direction):
        if (not isinstance(start, Mapping) or any(field not in start for field in STEP_FIELDS)
                or start.get("kind") not in ("local", "crossing")
                or direction not in DIRS or start.get("direction") != direction):
            raise _PlanError("STALE_STEP", "a full exact planned step record is required")
        if (type(start.get("generation")) is not int
                or not isinstance(start.get("plan_digest"), str)
                or not start.get("plan_digest")
                or type(start.get("step_index")) is not int):
            raise _PlanError("STALE_STEP", "generation evidence has invalid types")
        record = self._plans.get(start["plan_digest"])
        if (record is None or not record["valid"]
                or start["generation"] != record["generation"]):
            raise _PlanError("STALE_GENERATION", "planned generation is stale")
        if self._active_digest is not None \
                and start["plan_digest"] != self._active_digest:
            raise _PlanError("OTHER_PLAN", "step belongs to a sibling of the active plan")
        index = start["step_index"]
        if index != record["next_index"] or index >= len(record["steps"]):
            raise _PlanError("STALE_STEP", "steps must execute in planned order")
        planned = record["steps"][index]
        if not _same_record(start, planned) or planned["direction"] != direction:
            raise _PlanError("STALE_STEP",
                             "step record differs from the active planned record")
        return record, planned

    def _step_parts(self, planned, record=None):
        planned_start = _position(planned.get("start"))
        planned_end = _position(planned.get("end"))
        kind_value = planned.get("kind")
        if (planned_start is None or planned_end is None
                or planned_start["height"] != 0 or planned_end["height"] != 0
                or kind_value not in ("local", "crossing")
                or not isinstance(planned.get("evidence"), Mapping)):
            raise _PlanError("BAD_STEP", "planned start/end evidence is incomplete")
        crossing = planned.get("crossing")
        if kind_value == "crossing" and not isinstance(crossing, Mapping):
            raise _PlanError("CROSSING_EVIDENCE", "crossing evidence is missing")
        if kind_value == "crossing" and planned.get("crossing_evidence") is None:
            raise _PlanError("ARRIVAL_FACING_UNPROVEN",
                             "crossing checkpoint evidence is missing")
        if kind_value == "crossing":
            self._validate_crossing_stage(planned, crossing, record)
        validated = self._validate_step(planned)
        if not _same_record(validated, planned.get("crossing_evidence")):
            raise _PlanError("ROUTE_EVIDENCE_INVALID",
                             "crossing checkpoint changed after planning")
        return planned_start, planned_end, kind_value, crossing

    @staticmethod
    def _check_position(actual, expected):
        if actual["zone"] != expected["zone"]:
            raise _PlanError("WRONG_ZONE", "fresh zone differs from the planned position")
        if _location(actual) != _location(expected):
            raise _PlanError("WRONG_TILE", "fresh tile/height differs from the planned position")
        if actual["facing"] != expected["facing"]:
            raise _PlanError("ROUTE_FACING_MISMATCH",
                             "fresh facing differs from the planned position")

    def step_once(self, direction, start):
        input_sent = False
        before = after = None
        kind = None
        pre = post = None
        planned = None
        evidence = {}
        pre_samples = []
        post_samples = []
        try:
            if self._origin_reuse:
                raise self._origin_reuse_error()
            record, planned = self._planned_record(start, direction)
            start = planned
            if self._pending is not None:
                pending_evidence = _deepcopy(self._pending.get("evidence") or {})
                if not pending_evidence:
                    pending_evidence = self._transport_evidence(planned, None, [])
                pending_evidence["input_uncertain"] = True
                return self._result(None, "ARRIVAL_PENDING", direction, start, False,
                                    message="arrival needs explicit resolve_pending evidence",
                                    **pending_evidence)
            if self._press is None:
                return self._result(False, "INPUT_DISABLED", direction, start, False,
                                    message="no input function was injected")

            planned_start, planned_end, kind_value, crossing = self._step_parts(planned, record)
            pre = self._read_capture(pre_samples)
            before, kind = pre["position"], pre["kind"]
            if kind != "overworld":
                raise _PlanError("INTERRUPTED", "pre-step kind is not overworld")
            self._check_position(before, planned_start)
            if (kind_value == "crossing"
                    and crossing.get("class") in ("door", "front")
                    and before["facing"] != direction):
                raise _PlanError("ROUTE_FACING_MISMATCH",
                                 "door/front crossing facing is not decoded direction")
            evidence = self._transport_evidence(planned, pre, pre_samples)
            if self._active_digest is not None \
                    and planned["plan_digest"] != self._active_digest:
                raise _PlanError("OTHER_PLAN", "step belongs to a sibling of the active plan")
            self._active_digest = planned["plan_digest"]

            evidence["input_uncertain"] = True
            input_sent = True
            self._press(direction, hold=6, settle=25)
            post = self._read_capture(post_samples)
            after, kind = post["position"], post["kind"]
            transition_observed = kind in TRANSITION_KINDS
            evidence.update({
                "post_capture": _deepcopy(post),
                "post_sample": _deepcopy(post_samples[-1] if post_samples else None),
                "post_kind": kind,
                "transition_observed": transition_observed,
                "capture_seq": post["capture_seq"],
                "input_seq": post["input_seq"],
                "ram_sha256": post["ram_sha256"],
                "frame_sha256": post["frame_sha256"],
            })
            evidence["journal_identity"]["capture_seq"] = post["capture_seq"]
            if post["generation"] != pre["generation"]:
                raise _PlanError("ARRIVAL_FACING_GENERATION",
                                 "post-step atomic generation differs from pre-step")
            if kind_value == "crossing" and transition_observed:
                self._pending = {
                    "plan_digest": planned["plan_digest"],
                    "plan_generation": planned["generation"],
                    "step_index": planned["step_index"],
                    "step_record": _deepcopy(planned),
                    "generation": pre["generation"],
                    "capture_seq": post["capture_seq"],
                    "input_seq": post["input_seq"],
                    "evidence": _deepcopy(evidence),
                }
                return self._result(None, "ARRIVAL_PENDING", direction, start, True,
                                    before=before, after=after, kind=kind, **evidence)
            if kind != "overworld":
                raise _PlanError("INTERRUPTED", "post-step kind is not overworld")
            if _location(after) == _location(before):
                raise _PlanError("BLOCKED_STEP", "movement left the tile unchanged")
            self._check_position(after, planned_end)
            if kind_value == "crossing":
                if after["zone"] != crossing["target_zone"]:
                    raise _PlanError("WRONG_ZONE", "crossing did not reach its target zone")
                if after["zone"] == before["zone"]:
                    raise _PlanError("ARRIVAL_UNVERIFIED",
                                     "same-zone arrival lacks transition proof")
                fresh, digests = self._fresh_checkpoint(planned, pre, post)
                evidence.update(digests)
                evidence["checkpoint"] = fresh
                evidence["actual_arrival"] = dict(after)
                evidence["predicted_arrival"] = copy.deepcopy(crossing["arrival"])
            record["next_index"] += 1
            if record["next_index"] >= len(record["steps"]):
                self._active_digest = None
            evidence["input_uncertain"] = False
            status = "ARRIVAL_VERIFIED" if kind_value == "crossing" else "STEP_VERIFIED"
            return self._result(True, status, direction, start, True,
                                before=before, after=after, kind=kind, **evidence)
        except _PlanError as exc:
            if input_sent:
                self._invalidate_after_input()
            if not evidence and planned is not None:
                evidence = self._transport_evidence(planned, pre, pre_samples)
            if pre_samples and evidence.get("pre_sample") is None:
                evidence["pre_sample"] = _deepcopy(pre_samples[-1])
            if pre is not None and evidence.get("pre_capture") is None:
                evidence["pre_capture"] = _deepcopy(pre)
            if post_samples and evidence.get("post_sample") is None:
                evidence["post_sample"] = _deepcopy(post_samples[-1])
            if post is not None and evidence.get("post_capture") is None:
                evidence["post_capture"] = _deepcopy(post)
            evidence.update(_deepcopy(exc.evidence))
            evidence["input_uncertain"] = input_sent
            evidence["cause"] = _exception_cause(exc)
            return self._result(False, exc.code, direction, start, input_sent,
                                before=before, after=after, kind=kind, message=exc.message,
                                **evidence)
        except Exception as exc:
            if input_sent:
                self._invalidate_after_input()
            if not evidence and planned is not None:
                evidence = self._transport_evidence(planned, pre, pre_samples)
            if pre_samples and evidence.get("pre_sample") is None:
                evidence["pre_sample"] = _deepcopy(pre_samples[-1])
            if pre is not None and evidence.get("pre_capture") is None:
                evidence["pre_capture"] = _deepcopy(pre)
            if post_samples and evidence.get("post_sample") is None:
                evidence["post_sample"] = _deepcopy(post_samples[-1])
            if post is not None and evidence.get("post_capture") is None:
                evidence["post_capture"] = _deepcopy(post)
            evidence["input_uncertain"] = input_sent
            evidence["cause"] = _exception_cause(exc)
            return self._result(False, "EVIDENCE_ERROR", direction, start, input_sent,
                                before=before, after=after, kind=kind, message=str(exc),
                                **evidence)

    def resolve_pending(self, sample):
        """Confirm one pending crossing from a newer sample; never emits input."""
        if self._origin_reuse:
            error = self._origin_reuse_error()
            return self._result(False, error.code, None, {}, False, message=error.message)
        pending = self._pending
        if pending is None:
            return self._result(False, "NO_PENDING_ARRIVAL", None, {}, False,
                                message="no arrival is pending")
        if isinstance(pending, Mapping):
            start = {
                "generation": pending.get("plan_generation", self._generation),
                "plan_digest": pending.get("plan_digest"),
                "step_index": pending.get("step_index"),
            }
            evidence = _deepcopy(pending.get("evidence") or {})
        else:
            start = {"generation": self._generation, "plan_digest": None, "step_index": None}
            evidence = {}
        after = None
        kind = None
        planned = None
        evidence["post_sample"] = _sample_metadata(sample)
        evidence["post_capture"] = None
        evidence["input_uncertain"] = True
        try:
            required = ("plan_digest", "plan_generation", "step_index", "step_record",
                        "generation", "capture_seq", "input_seq", "evidence")
            if not isinstance(pending, Mapping) or any(field not in pending for field in required):
                raise _PlanError("STALE_STEP", "pending full step record is incomplete")
            if (not isinstance(pending["plan_digest"], str) or not pending["plan_digest"]
                    or type(pending["plan_generation"]) is not int
                    or pending["plan_generation"] < 0
                    or type(pending["step_index"]) is not int
                    or pending["step_index"] < 0
                    or not isinstance(pending["step_record"], Mapping)
                    or type(pending["generation"]) is not int
                    or pending["generation"] < 0
                    or type(pending["capture_seq"]) is not int
                    or pending["capture_seq"] < 0
                    or type(pending["input_seq"]) is not int
                    or pending["input_seq"] < 0
                    or not isinstance(pending["evidence"], Mapping)):
                raise _PlanError("STALE_STEP", "pending plan/capture identity is invalid")
            record = self._plans.get(pending["plan_digest"])
            if (record is None or not record["valid"]
                    or pending["plan_generation"] != record["generation"]):
                raise _PlanError("STALE_GENERATION", "pending plan is stale")
            index = pending["step_index"]
            if index != record["next_index"] or index >= len(record["steps"]):
                raise _PlanError("STALE_STEP", "pending step is not the active next step")
            planned = record["steps"][index]
            start = planned
            if self._active_digest != pending["plan_digest"]:
                raise _PlanError("OTHER_PLAN", "pending step belongs to a sibling plan")
            if (not _same_record(pending["step_record"], planned)
                    or planned.get("kind") != "crossing"
                    or planned.get("plan_digest") != pending["plan_digest"]
                    or planned.get("generation") != pending["plan_generation"]
                    or planned.get("step_index") != index):
                raise _PlanError("STALE_STEP",
                                 "pending record differs from the exact planned crossing")
            _planned_start, planned_end, kind_value, crossing = self._step_parts(planned, record)
            identity = {
                "generation": planned.get("generation"),
                "plan_digest": planned.get("plan_digest"),
                "step_index": planned.get("step_index"),
                "direction": planned.get("direction"),
            }
            evidence.setdefault("plan_identity", _deepcopy(identity))
            evidence.setdefault("journal_identity", _deepcopy(identity))
            evidence.setdefault("crossing_evidence", _deepcopy(planned.get("crossing_evidence")))

            post = self._capture(sample)
            after, kind = post["position"], post["kind"]
            evidence.update({
                "post_capture": _deepcopy(post),
                "post_kind": kind,
                "capture_seq": post["capture_seq"],
                "input_seq": post["input_seq"],
                "ram_sha256": post["ram_sha256"],
                "frame_sha256": post["frame_sha256"],
            })
            evidence["journal_identity"]["capture_seq"] = post["capture_seq"]
            if post["generation"] != pending["generation"]:
                raise _PlanError("ARRIVAL_FACING_GENERATION",
                                 "pending atomic generation changed")
            if post["input_seq"] != pending["input_seq"]:
                raise _PlanError("INPUT_SEQUENCE",
                                 "pending resolution changed input_seq")
            if kind in TRANSITION_KINDS:
                pending["capture_seq"] = post["capture_seq"]
                pending["evidence"] = _deepcopy(evidence)
                evidence["input_uncertain"] = True
                return self._result(None, "ARRIVAL_PENDING", planned["direction"], start,
                                    False, after=after, kind=kind, **evidence)
            if kind != "overworld":
                raise _PlanError("INTERRUPTED", "pending sample is not overworld")
            if post["capture_seq"] <= pending["capture_seq"]:
                raise _PlanError("CAPTURE_SEQUENCE", "pending confirmation is not newer")
            self._check_position(after, planned_end)
            if after["zone"] != crossing["target_zone"]:
                raise _PlanError("WRONG_ZONE", "pending arrival is outside its target zone")
            if after["zone"] == planned["start"]["zone"]:
                raise _PlanError("ARRIVAL_UNVERIFIED", "pending zone did not change")
            fresh, digests = self._fresh_checkpoint(
                planned, {"generation": pending["generation"]}, post)
            evidence.update(digests)
            evidence["checkpoint"] = fresh
            evidence["actual_arrival"] = _deepcopy(after)
            evidence["predicted_arrival"] = _deepcopy(crossing["arrival"])
            record["next_index"] += 1
            if record["next_index"] >= len(record["steps"]):
                self._active_digest = None
            self._pending = None
            evidence["input_uncertain"] = False
            return self._result(True, "ARRIVAL_VERIFIED", planned["direction"], start, False,
                                after=after, kind=kind, **evidence)
        except _PlanError as exc:
            self._invalidate_after_input()
            evidence.update(_deepcopy(exc.evidence))
            evidence["input_uncertain"] = True
            evidence["cause"] = _exception_cause(exc)
            return self._result(False, exc.code, start.get("direction"), start, False,
                                after=after, kind=kind, message=exc.message, **evidence)
        except Exception as exc:
            self._invalidate_after_input()
            evidence["input_uncertain"] = True
            evidence["cause"] = _exception_cause(exc)
            return self._result(False, "EVIDENCE_ERROR", start.get("direction"), start,
                                False, after=after, kind=kind, message=str(exc), **evidence)
