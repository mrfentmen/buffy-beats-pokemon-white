"""Disabled-by-default composition and evidence validation for w5iteration.

No production adapter is constructed or imported here. The required callables
in ``w5iteration.ADAPTER_NAMES`` must be injected. Optional ``field_step`` and
``resolve_pending`` ports are accepted only when explicitly injected. Every
present port must pass provenance checks and share one session. Live drivers
and active owner modules remain rejected before the runner can read or emit
input; future owner injection needs a separately reviewed provenance path.
Offline test mappings must carry a mapping-bound capability issued by
``offline_mock_adapters``. This is explicit cooperative provenance, not proof
of delegate behavior or repository-wide offline enforcement. Live-owner grants
remain disabled. ``PRODUCTION_INPUT_ENABLED`` is always False and default
composition is blocked.

Full planned records alone dispatch to route ``step_once``; bare records block.
Route records require every ``w5route.STEP_FIELDS`` field and local/crossing kind.
Field contexts require exact kind, decoded position, and valid direction, and
always call ``field_step(context)``. ``resolve_pending`` is read-only and creates
no input receipt. Only a matching, newer, read-only ARRIVAL_VERIFIED result clears that
specific pending arrival. Terminal runner results require complete schema and
input logs consistent with observed input; only preflight proves zero input.

Route plans and atomic samples are validated but returned as the SAME objects.
No facing, timing, generation, capture sequence, or hash is synthesized. Plan
crossings retain raw source/destination exitDir evidence and the six-record
oracle. ``raw_initial`` proves only ROM-derived initial facing. ``post_script``
requires separate explicit authorization and ``after_field_init`` timing; ROM
data never manufactures that claim. Fresh samples bind position, arrival
checkpoint, generation, capture_seq, input_seq, and the five shared
``w5facing`` before/after RAM/frame fields. Capture sequence strictly increases;
same-zone checkpoint identity remains stable while per-capture fields advance.

A future w5atomic-owned AtomicSession may be shared by w5route execution and
w5fight. Only pure ``plan_route`` may be independent. This module does not
import those owner modules. Current owner signature/schema differences remain
integration gates, not reasons to weaken validation or enable input.

Only pre-runner failures prove zero input. Runner exceptions and blocked results
retain observed input and adapter evidence; uncertain history never appears as
an empty zero-input log. ``run_once`` calls its runner at most once and never
retries failed input.
"""
from collections.abc import Mapping
import functools
import inspect
import os
import sys
import weakref

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import w5facing  # noqa: E402  (pure shared capture identity/freshness contract)
import w5iteration as wi  # noqa: E402  (offline state machine; no live driver)

ADAPTER_NAMES = tuple(wi.ADAPTER_NAMES)
OPTIONAL_ADAPTER_NAMES = tuple(getattr(
    wi, "OPTIONAL_ADAPTER_NAMES", ("resolve_pending", "field_step")))
FIELD_STEP_CONTEXTS = frozenset(("grass", "nurse_counter"))
FIELD_CONTEXT_FIELDS = frozenset(("kind", "position", "direction"))
# Mirror w5route.STEP_FIELDS without importing an active owner/live driver.
ROUTE_STEP_FIELDS = frozenset((
    "kind", "generation", "plan_digest", "step_index", "direction",
    "start", "end", "crossing", "crossing_evidence", "evidence",
))
MOVEMENT_SUCCESS_STATUSES = frozenset((
    "STEP_VERIFIED", "ARRIVAL_VERIFIED", "COUNTER_BLOCKED", "ENCOUNTER",
))
ACTIVE_ADAPTER_MODULES = frozenset(("w5route", "w5atomic", "w5fight"))
LIVE_DRIVER_MODULES = frozenset((
    "gen5ram", "mcp_client", "ocr", "white", "g5nav", "g5skip",
    "skip_cutscene", "freebuff_send", "w5ram", "w5bot", "w5dpad",
    "w5fast", "w5farm", "w5game", "w5walk", "w5options",
    "w5loop_adapter", "w5battle", "w5shopinput",
    "w5route", "w5atomic", "w5fight",
))
SESSION_IDENTITY_NAMES = ("atomic_read", "step_once", "fight")
INPUT_ADAPTER_NAMES = frozenset((
    "step_once", "field_step", "fight", "interact", "advance", "choose", "wait",
))
COUNT_NAMES = (
    "grass_steps", "battle_turns", "battle_polls", "battle_advances",
    "advances", "route_steps", "encounters", "nurse_interactions",
    "blocked_up_steps", "yes", "nurse_advances", "nurse_polls",
    "wait_calls", "wait_frames",
)
PRODUCTION_DISABLED = "PRODUCTION_ADAPTERS_DISABLED"
LIVE_DRIVER_IMPORT = "LIVE_DRIVER_IMPORT"
OFFLINE_MOCK_CAPABILITY_REQUIRED = "OFFLINE_MOCK_CAPABILITY_REQUIRED"
OFFLINE_MOCK_CAPABILITY_INVALID = "OFFLINE_MOCK_CAPABILITY_INVALID"
LIVE_OWNER_GRANT_DISABLED = "LIVE_OWNER_GRANT_DISABLED"
OFFLINE_MOCK_CAPABILITY_ATTRIBUTE = "offline_mock_capability"
PRODUCTION_INPUT_ENABLED = False
LIVE_OWNER_GRANT_ENABLED = False
_HEX = frozenset("0123456789abcdef")
_KEY_FIELDS = ("source_zone", "connect_index", "target_zone", "target_exit")


class CompositionBlocked(RuntimeError):
    """A stable composition/evidence failure with no automatic retry."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _block(code, message):
    raise CompositionBlocked(code, message)


class _OfflineMockCapability:
    """Identity-bound attestation issued only by the offline-mock factory."""

    def __init__(self, adapters):
        self.adapters = adapters
        self.live_owner_grant = False


class _OfflineMockAdapterMap(dict):
    """Dict copy retaining test session attributes and its issued capability."""


_ISSUED_OFFLINE_MOCK_CAPABILITIES = weakref.WeakSet()


def offline_mock_adapters(adapters, *, live_owner_grant=False):
    """Attest one injected mapping as offline test mocks, never as a live owner.

    The capability belongs to the exact returned mapping. Copying its items or
    attaching its capability to another mapping invalidates provenance. This
    deliberate test boundary does not inspect or vouch for closure delegates.
    """
    if live_owner_grant is not False or LIVE_OWNER_GRANT_ENABLED:
        _block(LIVE_OWNER_GRANT_DISABLED,
               "live-owner injection requires a separately reviewed grant")
    if not isinstance(adapters, Mapping):
        _block("ADAPTER_MISSING", "adapters must be a mapping")
    wrapped = _OfflineMockAdapterMap(adapters)
    wrapped.__dict__.update(getattr(adapters, "__dict__", {}))
    capability = _OfflineMockCapability(wrapped)
    setattr(wrapped, OFFLINE_MOCK_CAPABILITY_ATTRIBUTE, capability)
    _ISSUED_OFFLINE_MOCK_CAPABILITIES.add(capability)
    return wrapped


def _validate_offline_mock_capability(adapters):
    capability = getattr(adapters, OFFLINE_MOCK_CAPABILITY_ATTRIBUTE, None)
    if capability is None:
        _block(OFFLINE_MOCK_CAPABILITY_REQUIRED,
               "inject adapters through offline_mock_adapters; untrusted mappings are disabled")
    if (type(capability) is not _OfflineMockCapability
            or capability not in _ISSUED_OFFLINE_MOCK_CAPABILITIES
            or capability.adapters is not adapters
            or capability.live_owner_grant is not False
            or LIVE_OWNER_GRANT_ENABLED):
        _block(OFFLINE_MOCK_CAPABILITY_INVALID,
               "offline-mock capability is untrusted, mismatched, or live-enabled")


_MISSING = object()
_EVIDENCE_FIELDS = (
    "input_sent", "input_uncertain", "battle_id", "generation", "decision_signature",
    "decision_signatures", "journal", "arrival_facing", "checkpoint",
    "crossing_evidence", "facing_checkpoint", "facing_identity",
    "capture_seq", "capture_digest",
)


def _field(value, name):
    if isinstance(value, Mapping) and name in value:
        return value[name]
    try:
        return getattr(value, name)
    except (AttributeError, TypeError, ValueError):
        return _MISSING


def _typed_equal(left, right):
    """Recursive equality where bool never equals int (True is not 1)."""
    if type(left) is not type(right):
        return False
    if isinstance(left, Mapping):
        if len(left) != len(right):
            return False
        for key, value in left.items():
            if not any(_typed_equal(key, other_key)
                       and _typed_equal(value, right[other_key])
                       for other_key in right):
                return False
        return True
    if isinstance(left, (list, tuple)):
        return len(left) == len(right) and all(
            _typed_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, (set, frozenset)):
        return len(left) == len(right) and all(
            any(_typed_equal(a, b) for b in right) for a in left)
    return left == right


def _arrival_pending(result):
    return isinstance(result, Mapping) and result.get("status") == "ARRIVAL_PENDING"


def _pending_identity(result):
    identity = tuple(_field(result, name) for name in
                     ("generation", "plan_digest", "step_index"))
    if type(identity[0]) is not int or not isinstance(identity[1], str) \
            or not identity[1] or type(identity[2]) is not int:
        return None
    return identity


def _pending_capture_seq(result):
    evidence = _field(result, "evidence")
    value = _field(evidence, "capture_seq")
    return value if type(value) is int else None


def _extract_evidence(value, depth=0):
    found = {}
    for name in _EVIDENCE_FIELDS:
        field = _field(value, name)
        if field is not _MISSING:
            found[name] = field
    if depth >= 2:
        return found
    for name in ("evidence", "plan", "confirmation", "journal_entry"):
        nested = _field(value, name)
        if nested is _MISSING or nested is value:
            continue
        for key, field in _extract_evidence(nested, depth + 1).items():
            found.setdefault(key, field)
    return found


class _EvidenceState:
    def __init__(self):
        self.started = False
        self.error = None
        self.exception_seen = False
        self.observed_input_log = []
        self.input_receipts = []
        self.last_sample = None
        self.last_plan = None
        self.evidence = {
            "input_sent_by_adapter": {}, "input_sent_unknown": [],
            "failed_adapter_results": [], "uncertain_adapter_results": [],
        }

    def _owner(self, adapter):
        owner = adapter.__self__ if inspect.ismethod(adapter) else None
        if owner is None:
            return
        for name in ("journal", "_journal", "decision_journal", "_decision_journal"):
            try:
                inspect.getattr_static(owner, name)
            except AttributeError:
                continue
            journal = _field(owner, name)
            self.evidence["journal_owner"] = journal
            entries = _field(journal, "entries")
            if entries is not _MISSING:
                self.evidence["journal"] = entries
        for name in ("battle_id", "generation", "arrival_facing"):
            try:
                inspect.getattr_static(owner, name)
            except AttributeError:
                continue
            value = _field(owner, name)
            key = "facing_checkpoint" if name == "arrival_facing" else name
            self.evidence[key] = value

    def before_input(self, name, adapter, args):
        self.observed_input_log.append(name)
        self.input_receipts.append(_MISSING)
        self._update_input_unknown()
        self.evidence["input_name"] = name
        self.evidence["input_args"] = args
        self._owner(adapter)
        return len(self.observed_input_log) - 1

    def _update_input_unknown(self):
        receipts = []
        unknown = []
        for index, name in enumerate(self.observed_input_log):
            receipt = (self.input_receipts[index]
                       if index < len(self.input_receipts) else _MISSING)
            known = type(receipt) is bool
            receipts.append({
                "adapter": name, "receipt_known": known,
                "input_sent": receipt if known else None,
            })
            if not known:
                unknown.append(name)
        self.evidence["input_receipt_log"] = receipts
        self.evidence["input_sent_unknown"] = unknown

    def capture_sample(self, sample):
        self.last_sample = sample
        self.evidence["atomic_sample"] = sample
        if isinstance(sample, Mapping) and "arrival_facing" in sample:
            self.evidence["facing_checkpoint"] = sample["arrival_facing"]

    def capture_plan(self, plan):
        self.last_plan = plan
        self.evidence["route_plan"] = plan

    def _merge(self, name, value, input_index=None, read_only=False):
        extracted = _extract_evidence(value)
        if read_only:
            extracted.pop("input_sent", None)
            extracted.pop("input_uncertain", None)
        if "facing_checkpoint" not in extracted:
            if "arrival_facing" in extracted:
                extracted["facing_checkpoint"] = extracted["arrival_facing"]
            elif "checkpoint" in extracted:
                extracted["facing_checkpoint"] = extracted["checkpoint"]
        for key, field in extracted.items():
            if key in ("arrival_facing", "checkpoint"):
                continue
            if key == "journal" and _field(field, "entries") is not _MISSING:
                self.evidence["journal_owner"] = field
                self.evidence["journal"] = _field(field, "entries")
            else:
                self.evidence[key] = field
            if key == "input_sent" and input_index is not None \
                    and 0 <= input_index < len(self.input_receipts) \
                    and type(field) is bool:
                self.input_receipts[input_index] = field
                self.evidence["input_sent_by_adapter"][name] = field
        self._update_input_unknown()
        return extracted

    def capture_result(self, name, adapter, result, input_index=None, read_only=False):
        if read_only:
            self.evidence.setdefault("read_only_results", []).append((name, result))
            self.evidence[name + "_result"] = result
        else:
            self.evidence["adapter_result"] = result
        self._owner(adapter)
        raw_input_sent = _field(result, "input_sent")
        raw_uncertain = _field(result, "input_uncertain")
        self._merge(name, result, input_index, read_only=read_only)
        pending = name == "step_once" and _arrival_pending(result) \
            and result.get("ok") is None and raw_input_sent is True and raw_uncertain is True
        contradictory_receipt = not read_only and raw_input_sent is False \
            and _field(result, "ok") is True
        if pending:
            self.evidence.setdefault("pending_arrivals", []).append(result)
            self.evidence.setdefault("pending_input_counts", {})[
                id(result)] = len(self.observed_input_log)
        elif wi._failed_result(result):
            self.evidence["failed_adapter_results"].append((name, result))
        if not pending and (raw_uncertain is True or contradictory_receipt
                            or (not read_only and raw_input_sent is not _MISSING
                                and type(raw_input_sent) is not bool)):
            self.evidence["uncertain_adapter_results"].append((name, result))
        return result

    def capture_resolution(self, result):
        identity = _pending_identity(result)
        capture_seq = _pending_capture_seq(result)
        pending = self.evidence.get("pending_arrivals", [])
        matches = [record for record in pending
                   if _pending_identity(record) == identity and identity is not None]
        if len(matches) != 1 or capture_seq is None:
            _block("PENDING_RESOLUTION_FAILED",
                   "pending resolution identity or newer capture evidence is invalid")
        matched = matches[0]
        captured_count = self.evidence.get("pending_input_counts", {}).get(id(matched))
        if captured_count is None or len(self.observed_input_log) != captured_count:
            _block("INPUT_UNCERTAIN",
                   "input was observed after the pending arrival was captured")
        previous_seq = _pending_capture_seq(matched)
        if previous_seq is None or capture_seq <= previous_seq:
            _block("PENDING_RESOLUTION_FAILED",
                   "pending resolution capture_seq is not newer")
        pending.remove(matched)
        self.evidence.setdefault("resolved_arrivals", []).append({
            "pending": matched, "resolution": result,
        })

    def capture_exception(self, name, adapter, exc, input_index=None):
        self.exception_seen = True
        self.evidence["exception"] = exc
        self._owner(adapter)
        self._merge(name, exc, input_index)
        if isinstance(exc, CompositionBlocked):
            self.error = exc

    def capture_error(self, exc, read_only=False):
        self.exception_seen = True
        self.evidence["exception"] = exc
        self._merge("evidence", exc, read_only=read_only)
        if isinstance(exc, CompositionBlocked):
            self.error = exc


class _CompositionMap(dict):
    def __init__(self, values, state):
        super().__init__(values)
        self.state = state


def _module_names(value):
    pending = [value]
    names = set()
    while pending:
        current = pending.pop()
        if isinstance(current, functools.partial):
            pending.append(current.func)
            continue
        module = getattr(current, "__module__", None)
        if isinstance(module, str):
            names.add(module)
        cls = getattr(current, "__class__", None)
        module = getattr(cls, "__module__", None)
        if isinstance(module, str):
            names.add(module)
        if inspect.ismethod(current):
            module = getattr(current.__self__.__class__, "__module__", None)
            if isinstance(module, str):
                names.add(module)
    return names


def _reject_live(value, label):
    for module in sorted(_module_names(value)):
        root = module.split(".", 1)[0]
        if root in LIVE_DRIVER_MODULES:
            _block(LIVE_DRIVER_IMPORT, "%s uses disabled live module %s" % (label, module))


def _sha(value, label):
    if (type(value) is not str or len(value) != 64
            or any(character not in _HEX for character in value)):
        _block("EVIDENCE_HASH_INVALID", "%s must be one lowercase SHA-256" % label)
    return value


def _position(value):
    if not isinstance(value, Mapping):
        return None
    if any(type(value.get(key)) is not int for key in ("zone", "x", "y", "height")):
        return None
    if value["height"] != 0 or value.get("facing") not in wi.DIRECTIONS:
        return None
    return tuple(value[key] for key in ("zone", "x", "y", "height", "facing"))


def _direct_key(value):
    if any(field not in value for field in _KEY_FIELDS):
        _block("ROUTE_EVIDENCE_INVALID", "crossing key is incomplete")
    key = tuple(value[field] for field in _KEY_FIELDS)
    if any(type(part) is not int for part in key) \
            or type(key[1]) is not int or key[1] < 0 \
            or type(key[3]) is not int or key[3] < 0:
        _block("ROUTE_EVIDENCE_INVALID", "crossing key fields are invalid")
    return key


def _crossing_key(value, nested=False):
    direct = _direct_key(value) if any(field in value for field in _KEY_FIELDS) else None
    if "crossing_key" not in value:
        if nested or direct is None:
            _block("ROUTE_EVIDENCE_INVALID", "crossing_key is required")
        return direct
    raw = value["crossing_key"]
    if not isinstance(raw, (list, tuple)) or len(raw) != 4 \
            or any(type(part) is not int for part in raw):
        _block("ROUTE_EVIDENCE_INVALID", "crossing_key must contain four integers")
    key = tuple(raw)
    if key[1] < 0 or key[3] < 0:
        _block("ROUTE_EVIDENCE_INVALID", "crossing connect indices must be nonnegative")
    if direct is not None and direct != key:
        _block("ROUTE_EVIDENCE_INVALID", "duplicate crossing keys contradict each other")
    return key


def _raw_pair(key, source_exit_dir, target_exit_dir):
    if type(source_exit_dir) is not int \
            or source_exit_dir not in wi.SOURCE_APPROACH_BY_EXIT_DIR \
            or type(target_exit_dir) is not int \
            or target_exit_dir not in wi.RAW_INITIAL_BY_EXIT_DIR:
        _block("RAW_EXIT_DIR_UNSUPPORTED", "raw source/destination exitDir must be in 1..4")
    approach = wi.SOURCE_APPROACH_BY_EXIT_DIR[source_exit_dir]
    initial = wi.RAW_INITIAL_BY_EXIT_DIR[target_exit_dir]
    if wi.RAW_FACING_ORACLE.get(key) != (approach, initial):
        _block("FACING_ORACLE_MISMATCH",
               "raw exitDir evidence contradicts the six-record facing oracle")
    return approach, initial


def _claim(container, key, raw_initial, claim_field, facing):
    claim = container.get(claim_field)
    if claim not in ("raw_initial", "post_script"):
        _block("ARRIVAL_FACING_UNPROVEN", "arrival checkpoint must be raw_initial or post_script")
    if "stage" in container and container["stage"] not in ("arrival", "final_return"):
        _block("ARRIVAL_FACING_UNPROVEN", "arrival stage is missing or unsupported")
    timing = container.get("script_timing")
    if claim == "raw_initial":
        if timing is not None:
            _block("ARRIVAL_FACING_UNPROVEN",
                   "raw_initial unexpectedly carries post-script timing")
        if facing != raw_initial:
            _block("ROUTE_FACING_MISMATCH", "facing contradicts raw_initial evidence")
        return raw_initial, None
    if not isinstance(timing, Mapping) \
            or timing.get("authorized") is not True \
            or type(timing.get("script_id")) is not int or timing["script_id"] < 0 \
            or timing.get("timing") != "after_field_init" \
            or timing.get("expected_facing") not in wi.DIRECTIONS:
        _block("ARRIVAL_FACING_UNPROVEN",
               "post_script lacks explicit authorization and after_field_init timing")
    if _crossing_key(timing, nested=True) != key:
        _block("ARRIVAL_FACING_UNPROVEN", "post_script timing crosses a different connect")
    expected = timing["expected_facing"]
    if facing != expected:
        _block("ROUTE_FACING_MISMATCH", "facing contradicts authorized post_script evidence")
    return expected, timing


def validate_crossing(crossing, step):
    """Validate one plan crossing without changing it or its nested evidence."""
    if not isinstance(crossing, Mapping) or crossing.get("verified") is not True \
            or not isinstance(step, Mapping):
        _block("ROUTE_EVIDENCE_INVALID", "crossing/step evidence is invalid")
    key = _crossing_key(crossing)
    approach, initial = _raw_pair(
        key, crossing.get("source_exit_dir"), crossing.get("target_exit_dir"))
    start, end = _position(step.get("start")), _position(step.get("end"))
    if start is None or end is None or key[0] != start[0] or key[2] != end[0]:
        _block("ROUTE_EVIDENCE_INVALID", "crossing key and step positions contradict each other")
    direction = step.get("direction")
    if direction not in wi.DIRECTIONS or crossing.get("facing") != approach \
            or direction != approach \
            or crossing.get("approach_tile") != (start[1], start[2]):
        _block("ROUTE_EVIDENCE_INVALID", "crossing approach/facing contradicts the step")
    tile = crossing.get("step_tile")
    if not isinstance(tile, (list, tuple)) or len(tile) != 2 \
            or any(type(part) is not int for part in tile):
        _block("ROUTE_EVIDENCE_INVALID", "crossing step_tile is not decoded")
    dx, dy = wi.DIRECTIONS[direction]
    if tuple(tile) != (start[1] + dx, start[2] + dy):
        _block("ROUTE_EVIDENCE_INVALID", "crossing step_tile contradicts direction")
    arrival = crossing.get("arrival")
    if not isinstance(arrival, Mapping) or arrival.get("kind") != "grid" \
            or arrival.get("height") != 0 or arrival.get("zone_id") != end[0] \
            or arrival.get("tile") != (end[1], end[2]):
        _block("ROUTE_EVIDENCE_INVALID", "crossing arrival tile/zone is invalid")
    if "dir" in arrival and arrival["dir"] != crossing["target_exit_dir"]:
        _block("ROUTE_EVIDENCE_INVALID", "arrival.dir contradicts raw destination exitDir")
    expected, _timing = _claim(
        arrival, key, initial, "facing_source", arrival.get("facing"))
    if end[4] != expected:
        _block("ROUTE_FACING_MISMATCH", "planned end facing contradicts its checkpoint")
    return crossing


def validate_route_plan(plan):
    """Validate generation/digest/hash-bound steps and return the identical plan."""
    if not isinstance(plan, Mapping) or plan.get("verified") is not True:
        _block("NO_ROUTE", "route is missing or not verified")
    generation = plan.get("generation")
    if type(generation) is not int or generation < 0:
        _block("GENERATION_EVIDENCE_INVALID", "route generation must be a nonnegative integer")
    digest = _sha(plan.get("plan_digest"), "plan_digest")
    steps = plan.get("steps")
    if not isinstance(steps, (list, tuple)) or not steps:
        _block("NO_ROUTE", "route has no decoded steps")
    for index, step in enumerate(steps):
        if not isinstance(step, Mapping) or step.get("generation") != generation \
                or step.get("plan_digest") != digest or step.get("step_index") != index \
                or type(step.get("step_index")) is not int:
            _block("ROUTE_EVIDENCE_INVALID", "step generation/digest/index is inconsistent")
        evidence = step.get("evidence")
        if not isinstance(evidence, Mapping):
            _block("EVIDENCE_HASH_INVALID", "step collision/model evidence is missing")
        collision, models = evidence.get("collision"), evidence.get("models")
        if not isinstance(collision, Mapping) or not isinstance(models, Mapping):
            _block("EVIDENCE_HASH_INVALID", "step collision/model evidence is incomplete")
        _sha(collision.get("blocked_sha256"), "collision.blocked_sha256")
        _sha(models.get("records_sha256"), "models.records_sha256")
        crossing = step.get("crossing")
        if crossing is not None:
            validate_crossing(crossing, step)
        else:
            start, end = _position(step.get("start")), _position(step.get("end"))
            if start is None or end is None:
                _block("ROUTE_EVIDENCE_INVALID", "local step positions are invalid")
            if start[0] != end[0]:
                _block("ARRIVAL_FACING_UNPROVEN", "zone crossing has no crossing evidence")
    return plan


def _capture(sample):
    if not isinstance(sample, Mapping):
        _block("ATOMIC_SAMPLE_INCOMPLETE", "atomic sample must be a mapping")
    position = _position(sample.get("position"))
    if position is None:
        _block("INVALID_POSITION", "fresh position needs integer tile/height and explicit facing")
    generation = sample.get("generation")
    if type(generation) is not int or generation < 0:
        _block("GENERATION_EVIDENCE_INVALID", "sample generation must be a nonnegative integer")
    if sample.get("paused") is not True:
        _block("PAUSED_ATTESTATION_REQUIRED", "sample is not attested paused")
    if sample.get("torn", False) is not False:
        _block("TORN_SAMPLE", "sample is marked torn")
    evidence = sample.get("evidence")
    if not isinstance(evidence, Mapping) or evidence.get("driver") != "Driver.Idle" \
            or evidence.get("running") is not False or evidence.get("leaseActive") is not False:
        _block("PAUSE_EVIDENCE", "Driver.Idle/running/lease evidence is required")
    for name in ("human_input", "external_input"):
        value = evidence.get(name)
        if not isinstance(value, (list, tuple, bytes, bytearray, str)) or len(value) != 0:
            _block("EXTERNAL_INPUT" if name == "external_input" else "HUMAN_INPUT",
                   "%s must be explicitly empty" % name)
    for name in ("reset", "loadState"):
        if evidence.get(name) is not False:
            _block("INVALIDATED_CAPTURE", "%s must be explicitly false" % name)
    input_seq = evidence.get("input_seq")
    if type(input_seq) is not int or input_seq < 0:
        _block("INPUT_SEQUENCE", "input_seq must be a nonnegative integer")
    endpoints = []
    for name in ("before", "after"):
        endpoint = evidence.get(name)
        if not isinstance(endpoint, Mapping):
            _block("MISSING_EVIDENCE", "%s capture evidence is missing" % name)
        for field in ("capture_seq", "frame", "revision"):
            if type(endpoint.get(field)) is not int or endpoint[field] < 0:
                _block("INVALID_CAPTURE", "%s.%s must be a nonnegative integer" % (name, field))
        _sha(endpoint.get("ram_sha256"), name + ".ram_sha256")
        _sha(endpoint.get("frame_sha256"), name + ".frame_sha256")
        endpoints.append(endpoint)
    before, after = endpoints
    for field in ("capture_seq", "frame", "revision"):
        if before[field] != after[field]:
            _block("TORN_CAPTURE", "before/after %s differs" % field)
    if before["ram_sha256"] != after["ram_sha256"]:
        _block("RAM_HASH_MISMATCH", "before/after RAM hashes differ")
    if before["frame_sha256"] != after["frame_sha256"]:
        _block("FRAME_HASH_MISMATCH", "before/after frame hashes differ")
    ram_hash = getattr(sample.get("ram"), "sha256", None)
    _sha(ram_hash, "ram.sha256")
    if ram_hash != before["ram_sha256"]:
        _block("RAM_HASH_MISMATCH", "SnapshotRam digest contradicts capture evidence")
    return {
        "position": position, "generation": generation,
        "capture_seq": before["capture_seq"], "input_seq": input_seq,
        "ram_sha256": ram_hash, "frame_sha256": before["frame_sha256"],
    }


def _fresh_facing(record, current):
    try:
        return w5facing.validate_capture_freshness(
            record, current["ram_sha256"], current["frame_sha256"],
            current["capture_seq"])
    except (TypeError, ValueError) as exc:
        message = str(exc)
        if "capture_seq" in message:
            code = "CAPTURE_SEQUENCE"
        elif "RAM" in message or "ram_sha256" in message:
            code = "RAM_HASH_MISMATCH"
        elif "frame" in message or "frame_sha256" in message:
            code = "FRAME_HASH_MISMATCH"
        else:
            code = "ARRIVAL_FACING_UNPROVEN"
        raise CompositionBlocked(code, message) from exc


def validate_atomic_sample(sample, previous_position=None, previous_capture_seq=None,
                           previous_input_seq=None, require_arrival_facing=False,
                           previous_facing_identity=_MISSING):
    """Validate fresh capture/facing evidence and return the identical sample."""
    current = _capture(sample)
    previous = _position(previous_position) if previous_position is not None else None
    if previous_position is not None and previous is None:
        _block("INVALID_POSITION", "previous position evidence is invalid")
    if previous_capture_seq is not None \
            and current["capture_seq"] <= previous_capture_seq:
        _block("CAPTURE_SEQUENCE", "capture_seq must strictly increase")
    if previous_input_seq is not None and current["input_seq"] < previous_input_seq:
        _block("INPUT_SEQUENCE", "input_seq moved backwards")
    zone_changed = previous is not None and previous[0] != current["position"][0]
    fresh = sample.get("arrival_facing")
    if fresh is None:
        if require_arrival_facing or zone_changed:
            _block("ARRIVAL_FACING_UNPROVEN", "zone arrival lacks fresh facing evidence")
        return sample
    if not isinstance(fresh, Mapping) or fresh.get("attested") is not True:
        _block("ARRIVAL_FACING_UNPROVEN", "arrival_facing lacks fresh attestation")
    fresh = _fresh_facing(fresh, current)
    key = _crossing_key(fresh, nested=True)
    _raw_pair(key, fresh.get("source_exit_dir"), fresh.get("target_exit_dir"))
    if key[2] != current["position"][0] \
            or (zone_changed and key[0] != previous[0]):
        _block("ARRIVAL_FACING_UNPROVEN", "arrival crossing key contradicts fresh zones")
    if not _typed_equal(fresh.get("generation"), current["generation"]):
        _block("GENERATION_EVIDENCE_INVALID", "arrival_facing generation is stale")
    expected = fresh.get("expected_facing")
    if expected not in wi.DIRECTIONS or expected != current["position"][4]:
        _block("ROUTE_FACING_MISMATCH", "expected facing contradicts fresh position")
    _claim(fresh, key, wi.RAW_INITIAL_BY_EXIT_DIR[fresh["target_exit_dir"]],
           "checkpoint", expected)
    identity = w5facing.facing_identity(fresh)
    if not zone_changed and previous_facing_identity is not _MISSING \
            and not _typed_equal(identity, previous_facing_identity):
        _block("FACING_IDENTITY_CHANGED",
               "same-zone arrival facing identity changed between captures")
    return sample


def _atomic_wrapper(adapter, journal):
    sequence = {
        "position": None, "capture_seq": None, "input_seq": None,
        "facing_identity": _MISSING,
    }

    def read():
        try:
            sample = adapter()
            journal.capture_sample(sample)
            validate_atomic_sample(
                sample, previous_position=sequence["position"],
                previous_capture_seq=sequence["capture_seq"],
                previous_input_seq=sequence["input_seq"],
                previous_facing_identity=sequence["facing_identity"])
        except Exception as exc:
            journal.capture_error(exc)
            raise
        sequence["position"] = dict(sample["position"])
        sequence["capture_seq"] = sample["evidence"]["before"]["capture_seq"]
        sequence["input_seq"] = sample["evidence"]["input_seq"]
        arrival = sample.get("arrival_facing")
        sequence["facing_identity"] = (
            w5facing.facing_identity(arrival) if isinstance(arrival, dict) else None)
        return sample

    read.__module__ = __name__
    read.__name__ = "atomic_read"
    read.__wrapped__ = adapter
    return read


def _route_wrapper(adapter, journal):
    def plan(start, goal):
        try:
            payload = adapter(start, goal)
            journal.capture_plan(payload)
            validate_route_plan(payload)
            return payload
        except Exception as exc:
            journal.capture_error(exc)
            raise

    plan.__module__ = __name__
    plan.__name__ = "plan_route"
    plan.__wrapped__ = adapter
    return plan


def _fight_input_sent(result, confirmation):
    explicit = _field(result, "input_sent")
    if explicit is not _MISSING:
        return explicit if type(explicit) is bool else None
    count = _field(confirmation, "touch_count")
    if type(count) is int and count >= 0:
        return count > 0
    touches = _field(confirmation, "touches")
    if isinstance(touches, (list, tuple)):
        return len(touches) > 0
    journal = _field(confirmation, "journal")
    if isinstance(journal, (list, tuple)) and journal:
        return True
    return None


def _map_fight_result(result):
    nested = _field(result, "confirmation") if isinstance(result, Mapping) else _MISSING
    confirmation = nested if nested is not _MISSING else result
    status = _field(confirmation, "status")
    journal = _field(confirmation, "journal")
    input_sent = _fight_input_sent(result, confirmation)
    mapped = dict(result) if isinstance(result, Mapping) else {"confirmation": result}
    for name in ("reason", "battle_id", "generation", "journal", "decision_signatures",
                 "arrival_facing", "facing_identity", "position", "capture_seq",
                 "capture_digest"):
        value = _field(confirmation, name)
        if value is not _MISSING:
            mapped.setdefault(name, value)
    mapped["status"] = None if status is _MISSING else status
    mapped["input_sent"] = input_sent
    journal_entries = _field(journal, "entries")
    if journal_entries is not _MISSING:
        journal = journal_entries
    missing = status is _MISSING or not isinstance(journal, (list, tuple)) or not journal
    confirmed = not missing and type(status) is str and status == "confirmed"
    raw_ok = _field(result, "ok")
    failed = isinstance(result, Mapping) and "ok" in result and raw_ok is not True
    uncertain_marker = _field(result, "input_uncertain")
    uncertain = uncertain_marker is not _MISSING and uncertain_marker is not False
    ok = confirmed and not failed and not uncertain and input_sent is True
    mapped["ok"] = ok
    mapped["input_uncertain"] = not ok
    if not ok:
        if missing:
            code = "CONFIRMATION_MISSING"
        elif not confirmed:
            code = "FIGHT_NOT_CONFIRMED"
        else:
            code = "FIGHT_INPUT_UNCERTAIN"
        mapped["confirmation_error"] = {
            "code": code, "message": "Fight result is not explicitly confirmed with input evidence",
        }
    return mapped


def _arrival_comparison(journal, result):
    status = _field(result, "status")
    evidence = _field(result, "evidence")
    verified = status == "ARRIVAL_VERIFIED"
    successful_checkpoint = _field(result, "ok") is True \
        and isinstance(evidence, Mapping) and "checkpoint" in evidence
    if not verified and not successful_checkpoint:
        return None
    captured = journal.last_sample.get("arrival_facing") \
        if isinstance(journal.last_sample, Mapping) else None
    provider = evidence.get("checkpoint") if isinstance(evidence, Mapping) else None
    comparison = {
        "captured_arrival_facing": captured, "route_provider_facing": provider,
        "identity_equal": False, "capture_digest_equal": False,
    }
    if not isinstance(captured, dict) or not isinstance(provider, dict):
        return comparison
    try:
        comparison["identity_equal"] = (
            w5facing.facing_identity(captured) == w5facing.facing_identity(provider))
        captured_digest = w5facing.capture_digest(captured)
        provider_digest = w5facing.capture_digest(provider)
        comparison["capture_digest_equal"] = captured_digest == provider_digest
        comparison["captured_capture_digest"] = captured_digest
        comparison["provider_capture_digest"] = provider_digest
    except (TypeError, ValueError) as exc:
        comparison["error"] = str(exc)
    return comparison


def _check_arrival_result(journal, name, adapter, result, input_index=None,
                          read_only=False):
    comparison = _arrival_comparison(journal, result)
    if comparison is None:
        return result
    if comparison["identity_equal"] and comparison["capture_digest_equal"]:
        return result
    journal.evidence["arrival_crosscheck"] = comparison
    journal.evidence["captured_arrival_facing"] = comparison["captured_arrival_facing"]
    journal.evidence["route_provider_facing"] = comparison["route_provider_facing"]
    journal.capture_result(name, adapter, result, input_index, read_only=read_only)
    raise CompositionBlocked(
        "INPUT_UNCERTAIN", "captured and route-provider facing records differ")


def _validate_movement_result(result):
    if not isinstance(result, Mapping) or "ok" not in result:
        _block("MOVEMENT_RESULT_INVALID", "movement result needs an explicit ok field")
    status = result.get("status")
    if status is not None and type(status) is not str:
        _block("MOVEMENT_RESULT_INVALID", "movement result status must be a string")
    if status == "ARRIVAL_PENDING":
        if result["ok"] is not None:
            _block("MOVEMENT_RESULT_INVALID",
                   "ARRIVAL_PENDING contradicts its ok value")
        return result
    if type(result["ok"]) is not bool:
        _block("MOVEMENT_RESULT_INVALID", "movement result ok must be boolean")
    if status is not None:
        if result["ok"] and status not in MOVEMENT_SUCCESS_STATUSES:
            _block("MOVEMENT_RESULT_INVALID",
                   "movement success has a contradictory status")
        if not result["ok"] and status in MOVEMENT_SUCCESS_STATUSES:
            _block("MOVEMENT_RESULT_INVALID",
                   "movement failure has a contradictory status")
    return result


def _input_wrapper(adapter, name, journal):
    def call(*args, **kwargs):
        input_index = journal.before_input(name, adapter, (args, kwargs))
        if journal.evidence.get("pending_arrivals"):
            error = CompositionBlocked(
                "INPUT_UNCERTAIN",
                "further input is blocked while an arrival is pending resolution")
            journal.capture_error(error)
            raise error
        try:
            result = adapter(*args, **kwargs)
            if name in ("step_once", "field_step"):
                result = _validate_movement_result(result)
            if name == "fight":
                journal.evidence["fight_owner_result"] = result
                result = _map_fight_result(result)
            elif name == "step_once":
                result = _check_arrival_result(
                    journal, name, adapter, result, input_index)
        except Exception as exc:
            journal.capture_exception(name, adapter, exc, input_index)
            raise
        return journal.capture_result(name, adapter, result, input_index)

    call.__module__ = __name__
    call.__name__ = name
    call.__wrapped__ = adapter
    return call


def _field_kind(value):
    if not isinstance(value, Mapping):
        return None
    kind = value.get("kind")
    return kind if type(kind) is str and kind in FIELD_STEP_CONTEXTS else None


def _field_context(args):
    if len(args) == 1:
        direction, context = None, args[0]
    elif len(args) == 2:
        direction, context = args
    else:
        _block("STEP_CONTEXT_INVALID", "unsupported field_step call shape")
    if not isinstance(context, Mapping) or set(context) != FIELD_CONTEXT_FIELDS:
        _block("STEP_CONTEXT_INVALID",
               "field context needs exactly kind, position, and direction")
    if _field_kind(context) is None:
        _block("STEP_CONTEXT_INVALID",
               "field_step needs an explicit grass or nurse_counter context")
    if _position(context["position"]) is None:
        _block("STEP_CONTEXT_INVALID", "field context position is not decoded")
    context_direction = context["direction"]
    if type(context_direction) is not str or context_direction not in wi.DIRECTIONS:
        _block("STEP_CONTEXT_INVALID", "field context direction is invalid")
    if direction is not None and direction != context_direction:
        _block("STEP_CONTEXT_INVALID", "field directions do not agree")
    return context


def _field_wrapper(adapter, journal):
    input_call = _input_wrapper(adapter, "field_step", journal)

    def call(*args):
        try:
            context = _field_context(args)
        except Exception as exc:
            journal.capture_error(exc)
            raise
        return input_call(context)

    call.__module__ = __name__
    call.__name__ = "field_step"
    call.__wrapped__ = adapter
    return call


def _has_route_step_fields(value):
    return isinstance(value, Mapping) and ROUTE_STEP_FIELDS <= set(value)


def _full_planned_record(value):
    return _has_route_step_fields(value) \
        and value.get("kind") in ("local", "crossing") \
        and type(value.get("direction")) is str \
        and value["direction"] in wi.DIRECTIONS \
        and _position(value.get("start")) is not None \
        and _position(value.get("end")) is not None \
        and type(value.get("generation")) is int and value["generation"] >= 0 \
        and isinstance(value.get("plan_digest"), str) and bool(value["plan_digest"]) \
        and type(value.get("step_index")) is int and value["step_index"] >= 0 \
        and isinstance(value.get("evidence"), Mapping)


def _step_dispatcher(route_call, route_adapter, field_call, resolver_present, journal):
    def call(*args):
        try:
            if len(args) == 1 and isinstance(args[0], Mapping):
                record = args[0]
                if _has_route_step_fields(record):
                    if not _full_planned_record(record):
                        _block("STEP_CONTEXT_INVALID",
                               "full route record failed schema or kind validation")
                    target, call_args = route_call, (record["direction"], record)
                elif _field_kind(record) is not None:
                    context = _field_context(args)
                    if field_call is None:
                        _block("FIELD_STEP_REQUIRED",
                               "field_step is required for grass/nurse_counter input")
                    target, call_args = field_call, (context,)
                else:
                    _block("STEP_CONTEXT_INVALID",
                           "step_once needs a full planned record or explicit field context")
            elif len(args) == 2:
                direction, record = args
                if _has_route_step_fields(record):
                    if not _full_planned_record(record):
                        _block("STEP_CONTEXT_INVALID",
                               "full route record failed schema or kind validation")
                    if direction != record["direction"]:
                        _block("STEP_CONTEXT_INVALID",
                               "direction and full planned record do not match")
                    target, call_args = route_call, args
                elif isinstance(record, Mapping) \
                        and _field_kind(record) is not None:
                    context = _field_context(args)
                    if field_call is None:
                        _block("FIELD_STEP_REQUIRED",
                               "field_step is required for grass/nurse_counter input")
                    target, call_args = field_call, (context,)
                else:
                    _block("STEP_CONTEXT_INVALID",
                           "bare step records are not accepted; supply the full planned record")
            else:
                _block("STEP_CONTEXT_INVALID", "unsupported step_once call shape")
        except Exception as exc:
            journal.capture_error(exc)
            raise
        result = target(*call_args)
        if _arrival_pending(result) and not resolver_present:
            error = CompositionBlocked(
                "RESOLVE_PENDING_REQUIRED",
                "resolve_pending is required for ARRIVAL_PENDING")
            journal.capture_error(error)
            raise error
        return result

    call.__module__ = __name__
    call.__name__ = "step_once"
    call.__wrapped__ = route_adapter
    return call


def _resolve_wrapper(adapter, journal):
    def call(sample):
        try:
            result = adapter(sample)
            if not isinstance(result, Mapping) or type(result.get("ok")) is not bool:
                journal.capture_result(
                    "resolve_pending", adapter, result, read_only=True)
                _block("PENDING_RESOLUTION_FAILED",
                       "pending resolution needs a mapping with boolean ok")
            if not result["ok"] and result.get("status") == "ARRIVAL_VERIFIED":
                journal.capture_result(
                    "resolve_pending", adapter, result, read_only=True)
                _block("PENDING_RESOLUTION_FAILED",
                       "pending resolution has contradictory ok and status")
            result = _check_arrival_result(
                journal, "resolve_pending", adapter, result, read_only=True)
            journal.capture_result(
                "resolve_pending", adapter, result, read_only=True)
            if result["ok"]:
                if result.get("status") != "ARRIVAL_VERIFIED" \
                        or result.get("input_sent") is not False \
                        or result.get("input_uncertain") is not False:
                    _block("PENDING_RESOLUTION_FAILED",
                           "pending resolution was not read-only and verified")
                journal.capture_resolution(result)
            return result
        except Exception as exc:
            journal.capture_error(exc, read_only=True)
            raise

    call.__module__ = __name__
    call.__name__ = "resolve_pending"
    call.__wrapped__ = adapter
    return call


def _validate_session(adapters):
    owners = []
    names = SESSION_IDENTITY_NAMES + tuple(
        name for name in OPTIONAL_ADAPTER_NAMES if name in adapters)
    for name in names:
        value = adapters[name]
        owner = value.__self__ if inspect.ismethod(value) else None
        if owner is None:
            _block("SESSION_IDENTITY_REQUIRED", "%s must be bound to one AtomicSession" % name)
        owners.append(owner)
    if any(owner is not owners[0] for owner in owners[1:]):
        _block("SESSION_IDENTITY_MISMATCH",
               "atomic read, route/field steps, Fight, and pending resolution "
               "must share one AtomicSession")


def validate_options(options):
    """Return a fresh full cap mapping using w5iteration's exact limits."""
    if options is None:
        options = {}
    if not isinstance(options, Mapping):
        _block("INVALID_CONFIG", "options must be a mapping")
    unknown = set(options) - set(wi.CAP_LIMITS)
    if unknown:
        _block("INVALID_CONFIG", "unknown options: %s" % sorted(unknown))
    caps = dict(wi.DEFAULT_CAPS)
    caps.update(options)
    for name, limit in wi.CAP_LIMITS.items():
        value = caps[name]
        minimum = 1 if name == "timeout_seconds" else 0
        if type(value) is not int or not minimum <= value <= limit:
            _block("INVALID_CONFIG", "%s must be in %d..%d" % (name, minimum, limit))
    return caps


def validate_adapters(adapters):
    """Validate exact ports/session/provenance and journal every adapter result."""
    if not isinstance(adapters, Mapping):
        _block("ADAPTER_MISSING", "adapters must be a mapping")
    missing = [name for name in ADAPTER_NAMES if not callable(adapters.get(name))]
    if missing:
        _block("ADAPTER_MISSING", "missing adapters: %s" % ", ".join(missing))
    optional = tuple(name for name in OPTIONAL_ADAPTER_NAMES if name in adapters)
    invalid_optional = [name for name in optional if not callable(adapters[name])]
    if invalid_optional:
        _block("ADAPTER_MISSING",
               "optional adapters must be callable: %s" % ", ".join(invalid_optional))
    allowed = set(ADAPTER_NAMES) | set(OPTIONAL_ADAPTER_NAMES)
    extra = set(adapters) - allowed
    if extra:
        _block("ADAPTER_UNSUPPORTED", "unsupported adapters: %s" % sorted(extra))
    for name in ADAPTER_NAMES + optional:
        _reject_live(adapters[name], name)
    _validate_offline_mock_capability(adapters)
    _validate_session(adapters)
    state = _EvidenceState()
    names = ADAPTER_NAMES + optional
    exact = _CompositionMap({name: adapters[name] for name in names}, state)
    exact["atomic_read"] = _atomic_wrapper(exact["atomic_read"], state)
    exact["plan_route"] = _route_wrapper(exact["plan_route"], state)
    for name in INPUT_ADAPTER_NAMES:
        if name not in ("step_once", "field_step"):
            exact[name] = _input_wrapper(exact[name], name, state)
    route_call = _input_wrapper(exact["step_once"], "step_once", state)
    field_call = _field_wrapper(exact["field_step"], state) \
        if "field_step" in exact else None
    if field_call is not None:
        exact["field_step"] = field_call
    if "resolve_pending" in exact:
        exact["resolve_pending"] = _resolve_wrapper(exact["resolve_pending"], state)
    exact["step_once"] = _step_dispatcher(
        route_call, adapters["step_once"], field_call,
        "resolve_pending" in exact, state)
    return exact


def compose(adapters=None, options=None):
    """Validate and return ``(exact_adapters, full_caps)`` without calling them."""
    caps = validate_options(options)
    if adapters is None:
        _block(PRODUCTION_DISABLED, "production adapters are disabled; inject offline mocks explicitly")
    return validate_adapters(adapters), caps


def blocked_result(code, message, caps=None, *, input_log=None, input_uncertain=True,
                   evidence=None, observed_input_log=None, counts=_MISSING, history=_MISSING):
    """Return a terminal result; uncertainty is never encoded as zero input."""
    if counts is _MISSING:
        counts = None if input_uncertain else {name: 0 for name in COUNT_NAMES}
    if history is _MISSING:
        history = None if input_uncertain else [wi.PREFLIGHT, wi.BLOCKED]
    observed = list(observed_input_log or ())
    return {
        "ok": False, "state": wi.BLOCKED, "history": history,
        "counts": counts, "caps": dict(caps or {}), "input_log": input_log,
        "observed_input_log": observed,
        "input_uncertain": input_uncertain,
        "zero_input_proven": not input_uncertain and input_log == [] and not observed,
        "blocker": code, "error": {"code": code, "message": str(message)},
        "evidence": dict(evidence or {}),
    }


def _preflight_blocked(code, message, caps):
    return blocked_result(code, message, caps, input_log=[], input_uncertain=False)


def _runner_blocked(code, message, caps, state, exc=None):
    evidence = dict(state.evidence) if state is not None else {}
    if exc is not None:
        evidence["exception"] = exc
    return blocked_result(
        code, message, caps, evidence=evidence,
        observed_input_log=state.observed_input_log if state is not None else None)


def _state_uncertain(state):
    if state is None:
        return False
    evidence = state.evidence
    return bool(
        state.exception_seen or "exception" in evidence
        or evidence.get("pending_arrivals")
        or evidence.get("failed_adapter_results")
        or evidence.get("uncertain_adapter_results")
        or evidence.get("input_sent_unknown")
    )


def _string_list(value):
    return isinstance(value, list) and all(type(item) is str for item in value)


def _terminal_schema_error(result, state, caps):
    if not isinstance(result, Mapping) or type(result.get("ok")) is not bool:
        return "RESULT_INVALID", "runner result needs boolean ok"
    required = ("ok", "state", "history", "counts", "caps", "input_log")
    if any(name not in result for name in required):
        return "RESULT_INVALID", "runner result is incomplete"
    ok = result["ok"]
    state_name = result["state"]
    if state_name not in wi.STATES + (wi.BLOCKED,):
        return "RESULT_INVALID", "runner result state is invalid"
    if not isinstance(result["caps"], Mapping) \
            or dict(result["caps"]) != dict(caps):
        return "RESULT_INVALID", "runner result caps differ from validated caps"
    marker = result.get("input_uncertain", _MISSING)
    if marker is not _MISSING and type(marker) is not bool:
        return "RESULT_INVALID", "input_uncertain must be boolean"
    uncertain = marker is True
    counts = result["counts"]
    if counts is None:
        if not uncertain:
            return "RESULT_INVALID", "certain result needs counts"
    elif not isinstance(counts, Mapping) or set(counts) != set(COUNT_NAMES) \
            or any(type(value) is not int or value < 0 for value in counts.values()):
        return "RESULT_INVALID", "runner result counts are invalid"
    input_log = result["input_log"]
    if input_log is None:
        if not uncertain:
            return "RESULT_INVALID", "certain result needs input_log"
    elif not _string_list(input_log):
        return "RESULT_INVALID", "input_log must be a list of strings"
    history = result["history"]
    if history is None:
        if not uncertain:
            return "RESULT_INVALID", "certain result needs history"
    elif not _string_list(history) or not history \
            or any(item not in wi.STATES + (wi.BLOCKED,) for item in history) \
            or history[0] != wi.PREFLIGHT or history[-1] != state_name:
        return "RESULT_INVALID", "runner history is malformed or nonterminal"
    if "observed_input_log" in result \
            and not _string_list(result["observed_input_log"]):
        return "RESULT_INVALID", "observed_input_log must be a list of strings"
    if "zero_input_proven" in result \
            and type(result["zero_input_proven"]) is not bool:
        return "RESULT_INVALID", "zero_input_proven must be boolean"
    if "evidence" in result and not isinstance(result["evidence"], Mapping):
        return "RESULT_INVALID", "evidence must be a mapping"
    if ok:
        if state_name != wi.DONE or uncertain or history is None \
                or wi.BLOCKED in history or "blocker" in result or "error" in result:
            return "RESULT_INVALID", "successful result has contradictory state or history"
    else:
        blocker = result.get("blocker")
        error = result.get("error")
        if state_name != wi.BLOCKED or type(blocker) is not str or not blocker \
                or not isinstance(error, Mapping) or error.get("code") != blocker \
                or type(error.get("message")) is not str \
                or (history is not None and wi.DONE in history):
            return "RESULT_INVALID", "blocked result has contradictory state or evidence"
    return None


def _terminal_reconcile_error(result, state):
    observed = list(state.observed_input_log) if state is not None else []
    if "observed_input_log" in result \
            and result["observed_input_log"] != observed:
        return "INPUT_UNCERTAIN", "runner observed_input_log contradicts composition evidence"
    if result.get("zero_input_proven") is True:
        return "INPUT_UNCERTAIN", "only preflight validation can prove zero input"
    if not _state_uncertain(state):
        if result["ok"] and not observed:
            return "INPUT_UNCERTAIN", "successful runner has no observed input evidence"
        if result["input_log"] is not None and result["input_log"] != observed:
            return "INPUT_UNCERTAIN", "runner input_log contradicts observed input"
    return None


def _enrich_runner_result(result, state, caps):
    output = dict(result)
    if output["ok"] is True and not _state_uncertain(state):
        observed = list(state.observed_input_log)
        evidence = dict(state.evidence)
        if "evidence" in output:
            evidence["runner_evidence"] = output["evidence"]
        output["observed_input_log"] = observed
        output["input_uncertain"] = False
        output["zero_input_proven"] = False
        output["evidence"] = evidence
        return output
    evidence = {}
    if "evidence" in output:
        evidence["runner_evidence"] = output["evidence"]
    if state is not None:
        evidence.update(state.evidence)
    if output["ok"] is True:
        evidence["runner_result"] = result
        return blocked_result(
            "INPUT_UNCERTAIN",
            "runner reported success after an exception, failed/uncertain adapter result, "
            "or missing input receipt",
            caps, evidence=evidence,
            observed_input_log=state.observed_input_log if state is not None else None)
    output["evidence"] = evidence
    output["input_uncertain"] = True
    output["zero_input_proven"] = False
    output["observed_input_log"] = list(state.observed_input_log) if state is not None else []
    output.setdefault("input_log", None)
    if output["input_log"] is not None \
            and output["input_log"] != output["observed_input_log"]:
        output["input_log"] = None
    if state is not None and state.error is not None \
            and output.get("blocker") != state.error.code:
        evidence["runner_error"] = output.get("error")
        output["blocker"] = state.error.code
        output["error"] = {"code": state.error.code, "message": str(state.error)}
    return output


def run_once(adapters=None, options=None, *, runner=None):
    """Run one injected offline attempt, with no fallback and no automatic retry."""
    caps = {}
    state = None
    try:
        caps = validate_options(options)
        if adapters is None:
            _block(PRODUCTION_DISABLED,
                   "production adapters are disabled; inject offline mocks explicitly")
        exact = validate_adapters(adapters)
        state = exact.state
        selected = wi.run_iteration if runner is None else runner
        if not callable(selected):
            _block("RUNNER_MISSING", "runner must be callable")
        _reject_live(selected, "runner")
    except CompositionBlocked as exc:
        return _preflight_blocked(exc.code, str(exc), caps)
    except Exception as exc:
        return _preflight_blocked("COMPOSITION_ERROR", "%s: %s" % (type(exc).__name__, exc), caps)

    state.started = True
    try:
        result = selected(exact, dict(caps))
    except CompositionBlocked as exc:
        return _runner_blocked(exc.code, str(exc), caps, state, exc)
    except Exception as exc:
        return _runner_blocked("RUNNER_ERROR", "%s: %s" % (type(exc).__name__, exc), caps, state, exc)
    error = _terminal_schema_error(result, state, caps)
    if error is None:
        error = _terminal_reconcile_error(result, state)
    if error is not None:
        state.evidence["runner_result"] = result
        return _runner_blocked(error[0], error[1], caps, state)
    return _enrich_runner_result(result, state, caps)
