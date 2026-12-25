"""Shadow-only Pokémon White field-dialogue capture and planning helpers.

Production code never sends input and has no act sender, enable flag, or
environment override. ``capture_once`` calls an injected read_memory transport
exactly once with a hex-string address for the full 4 MiB RAM window. ``advance``
and ``settle`` only iterate caller-supplied captures; A/wait actions are plans,
not executions. Every result remains shadow=True, completed=False, and ok=False.

Full ``w5atomic.validate_capture`` is deliberately not called: the existing
battle-status input comes from proven overlay code. Only w5atomic's targeted
evidence/envelope validators are used. ``gen5ram.screen_state`` and its battle
classifier are also excluded. Frame hashes remain attestations because frame
bytes are not supplied. Root provenance and encounter-window coverage remain
unproven. Event-chain integrity, save YES/NO shape, endpoint immutability, and
typed screen progress are explicit fail-closed checks.
"""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field as dataclass_field, replace
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
for _path in (TOOLS, HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import gen5ram  # noqa: E402
import g5battlekind  # noqa: E402
import w5atomic  # noqa: E402

RAM_BASE = gen5ram.RAM_BASE
RAM_SIZE = gen5ram.RAM_SIZE
BATTLE_ROOT = gen5ram.BATTLE_EFFECT_GLOBAL
BATTLE_EVENT_FUNCS = frozenset((0x0216EBB8, 0x0216E6AC))
EVENT_ALLOWLIST = frozenset((
    gen5ram.EVENT_SCRIPT,
    gen5ram.EVENT_SCRIPT_YES_NO,
    gen5ram.EVENT_SCRIPT_MENU,
    gen5ram.EVENT_REPORT,
    gen5ram.EVENT_FIELD_MENU,
))
TEXT_KINDS = frozenset(("dialogue", "save", "report"))
CHOICE_KINDS = frozenset(("yes_no", "menu", "field_menu"))
SUPPORTED_KINDS = TEXT_KINDS | CHOICE_KINDS
REPORT_YES_NO_STATE = gen5ram.REPORT_STATES.index("YES_NO")
UNPROVEN = ("root_provenance", "encounter_window_coverage")
LIMITATION = (
    "Targeted evidence/envelope validation only; full capture validation and "
    "the existing screen/battle classifiers are excluded because battle-status "
    "storage is proven overlay code. Root provenance and encounter windows "
    "remain unproven."
)
PRESS_A = {"type": "press", "button": "a", "hold": 6, "settle": 30}
WAIT_30 = {"type": "wait", "frames": 30}
_RESPONSE_FIELDS = frozenset(("content", "isError"))
_PAYLOAD_FIELDS = frozenset(("address", "size", "evidence", "envelope", "hex"))
_SIGNATURE_FIELDS = (
    "kind", "awaiting", "state", "script", "wait", "pages", "text",
    "entries", "cursor", "events",
)
_SAFE_RUN_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_."
)


class DialogueError(RuntimeError):
    """Stable fail-closed dialogue/capture error."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class CaptureError(DialogueError):
    """One injected read failed validation; it was never retried."""


@dataclass(frozen=True)
class Capture:
    """RAM plus public metadata and private, factory-only validation baselines.

    Validation fields are non-init. Direct construction always produces an
    unvalidated capture, even when given metadata copied from a valid capture.
    Current metadata is deep-copied on construction; private baselines are
    separate deep copies made only by ``_capture_from_response``.
    """

    ram: bytes
    evidence: Mapping
    envelope: Mapping
    endpoint: Mapping
    fixture: bool = False
    endpoint_valid: bool = dataclass_field(default=False, init=False)
    _validated_run_id: object = dataclass_field(
        default=None, init=False, repr=False, compare=False)
    _validated_evidence: object = dataclass_field(
        default=None, init=False, repr=False, compare=False)
    _validated_envelope: object = dataclass_field(
        default=None, init=False, repr=False, compare=False)
    _validated_endpoint: object = dataclass_field(
        default=None, init=False, repr=False, compare=False)
    _validated_ram_sha256: object = dataclass_field(
        default=None, init=False, repr=False, compare=False)
    _validated_metadata_sha256: object = dataclass_field(
        default=None, init=False, repr=False, compare=False)

    def __post_init__(self):
        if not isinstance(self.ram, (bytes, bytearray, memoryview)):
            raise TypeError("capture RAM must be bytes-like")
        if type(self.fixture) is not bool:
            raise TypeError("fixture must be boolean")
        for name in ("evidence", "envelope", "endpoint"):
            if not isinstance(getattr(self, name), Mapping):
                raise TypeError(name + " must be a mapping")
            object.__setattr__(self, name, deepcopy(getattr(self, name)))
        object.__setattr__(self, "ram", bytes(self.ram))

    @property
    def raw_ram(self):
        return self.ram

    @property
    def is_fixture(self):
        return self.fixture

    @property
    def valid_for_act(self):
        return (
            self.endpoint_valid is True and not self.fixture
            and self._validated_run_id is not None
            and self._validated_evidence is not None
            and self._validated_envelope is not None
            and self._validated_endpoint is not None
            and self._validated_ram_sha256 is not None
            and self._validated_metadata_sha256 is not None
        )

    @property
    def ram_sha256(self):
        return hashlib.sha256(self.ram).hexdigest()


@dataclass(frozen=True)
class Analysis:
    """Offline field classification and fail-closed guard evidence."""

    screen: Mapping
    guard_blockers: tuple
    field: object = None
    events: tuple = ()
    root: object = None
    battle_setup_valid: object = None
    shadow: bool = True
    proven: bool = False
    unproven: tuple = UNPROVEN


@dataclass(frozen=True)
class DialogueResult:
    """A shadow plan or terminal iterator result; never an input receipt."""

    screen: Mapping
    guard_blockers: tuple
    intended_action: object
    stop_reason: object
    input_sent: bool = False
    shadow: bool = True
    completed: bool = False
    observed_overworld: bool = False
    act_arguments: object = None
    proven: bool = False
    unproven: tuple = UNPROVEN
    captures_used: int = 0
    signature: tuple = ()
    event_identity: tuple = ()

    @property
    def future_act_arguments(self):
        return self.act_arguments

    @property
    def ok(self):
        return bool(self.completed and not self.shadow)

    @property
    def error(self):
        if self.ok:
            return None
        return self.stop_reason or "SHADOW_MODE"


def _coerce_capture(value):
    if isinstance(value, Capture):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return Capture(bytes(value), {}, {}, {}, fixture=True)
    raise DialogueError("INVALID_CAPTURE", "expected Capture or full raw RAM bytes")


def _canonical_metadata(value):
    """Type-tagged deterministic JSON value; mapping order and list/tuple stay distinct."""
    if isinstance(value, Mapping):
        items = [(_canonical_metadata(key), _canonical_metadata(item))
                 for key, item in value.items()]
        items.sort(key=lambda item: json.dumps(
            item[0], ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        return ["map", items]
    if isinstance(value, list):
        return ["list", [_canonical_metadata(item) for item in value]]
    if isinstance(value, tuple):
        return ["tuple", [_canonical_metadata(item) for item in value]]
    if isinstance(value, (bytes, bytearray, memoryview)):
        return ["bytes", bytes(value).hex()]
    if value is None:
        return ["null"]
    if type(value) is bool:
        return ["bool", value]
    if type(value) is int:
        return ["int", str(value)]
    if type(value) is float:
        return ["float", repr(value)]
    if type(value) is str:
        return ["str", value]
    raise TypeError("unsupported canonical metadata type: " + type(value).__name__)


def _metadata_digest(ram_sha256, evidence, envelope, endpoint):
    payload = [
        "w5dialogue-metadata-v1", ram_sha256,
        _canonical_metadata(evidence), _canonical_metadata(envelope),
        _canonical_metadata(endpoint),
    ]
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _capture_from_response(response, expected_run_id):
    if not isinstance(response, Mapping) or set(response) != _RESPONSE_FIELDS:
        raise CaptureError("INVALID_RESPONSE", "read_memory response shape is unsupported")
    if response["isError"] is True:
        raise CaptureError("TOOL_ERROR", "read_memory returned isError=true")
    if response["isError"] is not False:
        raise CaptureError("INVALID_RESPONSE", "isError must be explicit false")
    content = response["content"]
    if not isinstance(content, (list, tuple)) or len(content) != 1:
        raise CaptureError("INVALID_RESPONSE", "read_memory requires exactly one text block")
    block = content[0]
    if (not isinstance(block, Mapping) or set(block) != {"type", "text"}
            or block["type"] != "text" or not isinstance(block["text"], str)):
        raise CaptureError("INVALID_RESPONSE", "read_memory content must be one text block")
    try:
        payload = json.loads(block["text"])
    except (TypeError, ValueError) as exc:
        raise CaptureError("INVALID_RESPONSE", "read_memory text is not JSON") from exc
    if not isinstance(payload, Mapping) or set(payload) != _PAYLOAD_FIELDS:
        raise CaptureError("INVALID_RESPONSE", "read_memory payload shape is unsupported")
    # The request address is a hex string; the server response address is numeric.
    if type(payload["address"]) is not int or payload["address"] != RAM_BASE:
        raise CaptureError("INVALID_RAM", "read_memory address is not the full RAM base")
    if type(payload["size"]) is not int or payload["size"] != RAM_SIZE:
        raise CaptureError("INVALID_RAM", "read_memory size is not the full RAM window")
    encoded = payload["hex"]
    if not isinstance(encoded, str) or len(encoded) != RAM_SIZE * 2:
        raise CaptureError("INVALID_RAM", "read_memory hex is not full RAM hex")
    try:
        raw = bytes.fromhex(encoded)
    except ValueError as exc:
        raise CaptureError("INVALID_RAM", "read_memory hex is invalid") from exc
    if len(raw) != RAM_SIZE:
        raise CaptureError("INVALID_RAM", "read_memory returned incomplete RAM")

    snapshot = w5atomic.SnapshotRam(raw, RAM_BASE)
    evidence = w5atomic._validate_evidence(payload["evidence"], snapshot)
    envelope = w5atomic._validate_envelope(payload["envelope"])
    if evidence["before"] != evidence["after"]:
        raise CaptureError("TORN_CAPTURE", "before/after endpoints differ")
    if envelope["run_id"] != expected_run_id:
        raise CaptureError("RUN_ID_MISMATCH", "capture run_id does not match the expected run")
    if envelope["pauseWhileThinking"] is not True:
        raise CaptureError(
            "PAUSE_WHILE_THINKING", "pauseWhileThinking must be explicit true")
    endpoint = deepcopy(evidence["before"])
    digest = hashlib.sha256(raw).hexdigest()
    if endpoint["ram_sha256"] != digest or snapshot.sha256 != digest:
        raise CaptureError("RAM_HASH_MISMATCH", "computed RAM hash does not match endpoint")

    capture = Capture(raw, evidence, envelope, endpoint, fixture=False)
    object.__setattr__(capture, "_validated_evidence", deepcopy(capture.evidence))
    object.__setattr__(capture, "_validated_envelope", deepcopy(capture.envelope))
    object.__setattr__(capture, "_validated_endpoint", deepcopy(capture.endpoint))
    object.__setattr__(capture, "_validated_ram_sha256", digest)
    object.__setattr__(capture, "_validated_metadata_sha256", _metadata_digest(
        digest, capture.evidence, capture.envelope, capture.endpoint))
    object.__setattr__(capture, "_validated_run_id", expected_run_id)
    object.__setattr__(capture, "endpoint_valid", True)
    return capture


def capture_once(read_memory, expected_run_id):
    """Call ``read_memory(hex(RAM_BASE), RAM_SIZE)`` once; never retry.

    The callable may be a function or an object exposing ``read_memory``. It
    must return the MCP-shaped response containing one JSON text block. The
    response payload keeps its numeric address. No act method is inspected.
    """
    if (not isinstance(expected_run_id, str) or not expected_run_id.strip()
            or len(expected_run_id) > 128):
        raise CaptureError("RUN_ID_MISMATCH", "expected_run_id must contain 1..128 characters")
    transport = getattr(read_memory, "read_memory", read_memory)
    if not callable(transport):
        raise CaptureError("INVALID_TRANSPORT", "read_memory transport is not callable")
    try:
        response = transport(hex(RAM_BASE), RAM_SIZE)
    except Exception as exc:
        raise CaptureError("TRANSPORT_ERROR", "read_memory transport failed: %s" % exc) from exc
    try:
        return _capture_from_response(response, expected_run_id)
    except CaptureError:
        raise
    except w5atomic.AtomicBlocked as exc:
        raise CaptureError(exc.code, str(exc)) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise CaptureError("INVALID_RESPONSE", "invalid capture evidence: %s" % exc) from exc


def _validated_endpoint(capture):
    """Revalidate current bytes/metadata against factory-only private baselines."""
    if not isinstance(capture, Capture):
        raise DialogueError("INVALID_CAPTURE", "expected a Capture")
    if capture.fixture:
        raise DialogueError("FIXTURE_ENDPOINT", "fixture endpoints cannot produce act arguments")
    if not capture.endpoint_valid or not capture.valid_for_act:
        raise DialogueError(
            "ENDPOINT_UNVALIDATED", "capture endpoint was not validated by capture_once")
    if len(capture.ram) != RAM_SIZE:
        raise DialogueError("INVALID_RAM", "act endpoints require full RAM")
    try:
        public_digest = _metadata_digest(
            capture.ram_sha256, capture.evidence, capture.envelope, capture.endpoint)
        private_digest = _metadata_digest(
            capture._validated_ram_sha256, capture._validated_evidence,
            capture._validated_envelope, capture._validated_endpoint)
    except (TypeError, ValueError) as exc:
        raise DialogueError("ENDPOINT_MISMATCH", "canonical metadata is invalid: %s" % exc) from exc
    stored_digest = capture._validated_metadata_sha256
    if public_digest != stored_digest or private_digest != stored_digest:
        if capture.ram_sha256 != capture._validated_ram_sha256:
            raise DialogueError("RAM_HASH_MISMATCH", "capture RAM changed after validation")
        if capture.envelope.get("run_id") != capture._validated_run_id:
            raise DialogueError("RUN_ID_MISMATCH", "capture run_id changed after validation")
        raise DialogueError(
            "ENDPOINT_MISMATCH", "public/private canonical metadata digest mismatch")
    if capture.ram_sha256 != capture._validated_ram_sha256:
        raise DialogueError("RAM_HASH_MISMATCH", "capture RAM changed after validation")
    if capture.envelope.get("run_id") != capture._validated_run_id:
        raise DialogueError("RUN_ID_MISMATCH", "capture run_id changed after validation")
    if (capture.evidence != capture._validated_evidence
            or capture.envelope != capture._validated_envelope
            or capture.endpoint != capture._validated_endpoint):
        raise DialogueError(
            "ENDPOINT_MISMATCH", "capture metadata changed after validation")

    try:
        snapshot = w5atomic.SnapshotRam(capture.ram, RAM_BASE)
        evidence = w5atomic._validate_evidence(capture.evidence, snapshot)
        envelope = w5atomic._validate_envelope(capture.envelope)
    except w5atomic.AtomicBlocked as exc:
        raise DialogueError(exc.code, str(exc)) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise DialogueError("INVALID_CAPTURE", "invalid capture endpoint: %s" % exc) from exc
    if evidence != capture._validated_evidence or envelope != capture._validated_envelope:
        raise DialogueError(
            "ENDPOINT_MISMATCH", "normalized metadata differs from the validated baseline")
    if evidence["before"] != evidence["after"] or capture.endpoint != evidence["before"]:
        raise DialogueError("ENDPOINT_MISMATCH", "capture endpoint contradicts validated evidence")
    if envelope["pauseWhileThinking"] is not True:
        raise DialogueError(
            "PAUSE_WHILE_THINKING", "pauseWhileThinking must remain explicit true")
    if (capture.ram_sha256 != capture._validated_ram_sha256
            or capture.endpoint["ram_sha256"] != capture._validated_ram_sha256):
        raise DialogueError("RAM_HASH_MISMATCH", "capture RAM hash changed after validation")
    return deepcopy(evidence), deepcopy(envelope), deepcopy(capture.endpoint)


def _canonical_action(action):
    if isinstance(action, Mapping):
        for expected in (PRESS_A, WAIT_30):
            if set(action) != set(expected):
                continue
            if all(type(action[key]) is type(value) and action[key] == value
                   for key, value in expected.items()):
                return expected
    raise DialogueError("INVALID_ACTION", "action must exactly equal PRESS_A or WAIT_30")


def build_act_arguments(capture, action_id, action, reasoning):
    """Purely build future act arguments; this function never sends them."""
    _evidence, envelope, endpoint = _validated_endpoint(capture)
    if not isinstance(action_id, str) or not action_id.strip() or len(action_id) > 128:
        raise DialogueError("INVALID_ACTION_ID", "action_id must contain 1..128 characters")
    canonical = _canonical_action(action)
    if not isinstance(reasoning, str) or not reasoning.strip():
        raise DialogueError("INVALID_REASONING", "reasoning must be nonempty text")
    return {
        "run_id": envelope["run_id"],
        "action_id": action_id,
        "capture_seq": endpoint["capture_seq"],
        "frame": endpoint["frame"],
        "revision": endpoint["revision"],
        "status_frame_count": envelope["status_frame_count"],
        "frame_sha256": endpoint["frame_sha256"],
        "ram_sha256": endpoint["ram_sha256"],
        "action": deepcopy(canonical),
        "reasoning": reasoning,
    }


def _ram_view(raw):
    if len(raw) != RAM_SIZE:
        raise DialogueError(
            "INVALID_RAM", "offline analysis requires exactly %d RAM bytes" % RAM_SIZE)

    def read(address, size):
        if (type(address) is not int or type(size) is not int or size < 0
                or address < RAM_BASE or address + size > RAM_BASE + RAM_SIZE):
            raise ValueError("RAM read outside captured full-RAM window")
        offset = address - RAM_BASE
        return raw[offset:offset + size]

    return gen5ram.DirectRam(read=read)


def _add_blocker(blockers, code):
    if code not in blockers:
        blockers.append(code)


def _event_chain(ram, field):
    """Wrap gen5ram's walker and prove that its returned chain is complete."""
    if not field:
        return [], True
    try:
        chain = gen5ram.event_chain(ram, field)
    except Exception:
        return [], False
    if not isinstance(chain, (list, tuple)):
        return [], False
    try:
        start = field.get("event", 0)
        if type(start) is not int:
            return chain, False
        if start == 0:
            return chain, not chain
        if not chain or not isinstance(chain[0], Mapping) \
                or chain[0].get("address") != start:
            return chain, False
        seen = set()
        previous_parent = None
        for index, event in enumerate(chain):
            if not isinstance(event, Mapping):
                return chain, False
            address = event.get("address")
            if type(address) is not int or address in seen:
                return chain, False
            if index and address != previous_parent:
                return chain, False
            owner = int.from_bytes(ram.bytes(address + 16, 4), "little")
            if owner != field.get("address"):
                return chain, False
            seen.add(address)
            previous_parent = event.get("parent")
        return chain, previous_parent == 0
    except Exception:
        return chain, False


def _event_descriptions(chain):
    return [
        {"func": "0x%08X" % event["func"], "seq": event["seq"]}
        for event in chain
    ]


def _decode_failure(code, event):
    return {
        "kind": "unknown", "awaiting": None, "entries": [],
        "decode_blocker": code,
        "events": [{"func": "0x%08X" % event["func"], "seq": event["seq"]}],
    }


def _menu_pointer(ram, event, yes_no):
    """Mirror gen5ram menu-pointer extraction and prove null versus malformed."""
    try:
        if yes_no:
            raw = gen5ram._block(ram, event["work"], 0x0C)
            if raw is None:
                return 0, False
            return int.from_bytes(raw[8:12], "little"), True
        raw = gen5ram._block(ram, event["work"], 8)
        if raw is None:
            return 0, False
        command = int.from_bytes(raw[0:4], "little")
        if command == 0:
            return 0, True
        command_raw = gen5ram._block(ram, command, 0x24)
        if command_raw is None:
            return 0, False
        common = int.from_bytes(command_raw[0x20:0x24], "little")
        if common == 0:
            return 0, True
        common_raw = gen5ram._block(ram, common, 0x110)
        if common_raw is None:
            return 0, False
        return int.from_bytes(common_raw[0x50:0x54], "little"), True
    except Exception:
        return 0, False


def _opening_menu(menu):
    return (menu.get("awaiting") == "animation" and not menu.get("entries")
            and menu.get("cursor") is None)


def _decoded_menu_choice(menu, yes_no):
    entries = menu.get("entries")
    if menu.get("awaiting") != "choice" or not isinstance(entries, (list, tuple)) \
            or not entries or any(not isinstance(entry, Mapping) for entry in entries):
        return False
    if any(type(entry.get("index")) is not int or entry["index"] != index
           for index, entry in enumerate(entries)):
        return False
    if yes_no and [entry.get("id") for entry in entries] != ["option:yes", "option:no"]:
        return False
    cursor = menu.get("cursor")
    return type(cursor) is int and 0 <= cursor < len(entries)


def _decode_script_menu(ram, event, yes_no):
    seq = event["seq"]
    pointer, pointer_proven = _menu_pointer(ram, event, yes_no) if seq == 2 else (0, True)
    try:
        menu = gen5ram.script_menu_from_event(ram, event, yes_no)
    except Exception:
        return _decode_failure("CHOICE_UNPROVEN", event)
    if not isinstance(menu, Mapping):
        return _decode_failure("CHOICE_UNPROVEN", event)
    if seq != 2:
        return menu if _opening_menu(menu) else _decode_failure("CHOICE_UNPROVEN", event)
    if not pointer_proven:
        return _decode_failure("CHOICE_UNPROVEN", event)
    if pointer == 0:
        return menu if _opening_menu(menu) else _decode_failure("CHOICE_UNPROVEN", event)
    if not _decoded_menu_choice(menu, yes_no):
        return _decode_failure("CHOICE_UNPROVEN", event)
    return menu


def _valid_field_menu(menu):
    if not isinstance(menu, Mapping) or menu.get("kind") != "field_menu":
        return False
    state = menu.get("state")
    if type(state) is not int or not 0 <= state <= 10:
        return False
    entries = menu.get("entries")
    if not isinstance(entries, (list, tuple)) or not entries \
            or any(not isinstance(entry, Mapping) for entry in entries):
        return False
    cursor = menu.get("cursor")
    if cursor is not None and (type(cursor) is not int or not 0 <= cursor <= 6):
        return False
    awaiting = menu.get("awaiting")
    if awaiting == "choice":
        return state == 3 and type(cursor) is int and 0 <= cursor <= 6
    if awaiting == "animation":
        return state != 3
    return False


def _decode_field_menu(ram, field, event):
    try:
        menu = gen5ram.field_menu(ram, field)
    except Exception:
        menu = None
    return menu if _valid_field_menu(menu) else _decode_failure("SCREEN_UNPROVEN", event)


def _classify_field(ram, field, chain):
    """Classify one current child; decoder failure never falls through to a parent."""
    if not field:
        return {"kind": "unknown", "awaiting": None, "entries": []}
    for event in chain:
        func = event["func"]
        if func == gen5ram.EVENT_FIELD_MENU:
            return _decode_field_menu(ram, field, event)
        if func == gen5ram.EVENT_REPORT:
            try:
                report = gen5ram.report_from_event(ram, event, field)
            except Exception:
                report = None
            return report if report else _decode_failure("SCREEN_UNPROVEN", event)
        if func in (gen5ram.EVENT_SCRIPT_YES_NO, gen5ram.EVENT_SCRIPT_MENU):
            yes_no = func == gen5ram.EVENT_SCRIPT_YES_NO
            menu = _decode_script_menu(ram, event, yes_no)
            if menu.get("decode_blocker"):
                return menu
            script_id = gen5ram._chain_script_id(ram, chain)
            if script_id is not None:
                menu["script_id"] = script_id
            return menu
        if func == gen5ram.EVENT_SCRIPT:
            try:
                script = gen5ram.script_from_event(ram, event)
            except Exception:
                script = None
            if not script:
                return _decode_failure("SCREEN_UNPROVEN", event)
            try:
                dialogue = gen5ram.dialogue_from_script(ram, script, field)
            except Exception:
                dialogue = None
            return dialogue if dialogue else _decode_failure("SCREEN_UNPROVEN", event)
    menu = gen5ram.field_menu(ram, field)
    if menu:
        if _valid_field_menu(menu):
            return menu
        return _decode_failure(
            "SCREEN_UNPROVEN", {"func": gen5ram.EVENT_FIELD_MENU, "seq": 0})
    if chain:
        return {
            "kind": "event", "awaiting": "animation", "entries": [],
            "events": _event_descriptions(chain),
        }
    if field.get("main_state") == 1:
        return {"kind": "overworld", "awaiting": None, "entries": []}
    return {"kind": "loading", "awaiting": "animation", "entries": []}


def _valid_report_yes_no(screen):
    if (screen.get("kind") not in ("save", "report")
            or screen.get("state") != REPORT_YES_NO_STATE
            or screen.get("awaiting") != "choice"):
        return False
    entries = screen.get("entries")
    if not isinstance(entries, (list, tuple)) or len(entries) != 2:
        return False
    if any(not isinstance(entry, Mapping) for entry in entries):
        return False
    if [entry.get("id") for entry in entries] != ["option:yes", "option:no"]:
        return False
    if any(type(entry.get("index")) is not int or entry["index"] != index
           for index, entry in enumerate(entries)):
        return False
    cursor = screen.get("cursor")
    return type(cursor) is int and 0 <= cursor < 2


def _report_choice_unproven(chain, screen):
    present = any(
        event["func"] == gen5ram.EVENT_REPORT
        and event["seq"] == REPORT_YES_NO_STATE
        for event in chain
    )
    return present and not _valid_report_yes_no(screen)


def analyze_ram(value):
    """Analyze full raw RAM without screen_state or battle-status storage."""
    capture = _coerce_capture(value)
    ram = _ram_view(capture.ram)
    blockers = []
    root = None
    battle_valid = None
    try:
        root = ram.u32(BATTLE_ROOT)
        if root != 0:
            _add_blocker(blockers, "BATTLE_ROOT_ACTIVE")
    except Exception:
        _add_blocker(blockers, "BATTLE_ROOT_UNKNOWN")
    try:
        resolved = g5battlekind.resolve_battle_setup(ram)
        if not isinstance(resolved, Mapping) or type(resolved.get("valid")) is not bool:
            _add_blocker(blockers, "BATTLE_CHAIN_UNPROVEN")
        else:
            battle_valid = resolved["valid"]
            if battle_valid:
                _add_blocker(blockers, "BATTLE_CHAIN_ACTIVE")
    except Exception:
        _add_blocker(blockers, "BATTLE_CHAIN_UNPROVEN")

    field = None
    chain = []
    try:
        field = gen5ram.game_system(ram)
        chain, chain_intact = _event_chain(ram, field)
        if not chain_intact:
            _add_blocker(blockers, "EVENT_CHAIN_UNPROVEN")
            screen = {"kind": "unknown", "awaiting": None, "entries": [], "events": []}
        else:
            for event in chain:
                func = event["func"]
                if func in BATTLE_EVENT_FUNCS:
                    _add_blocker(blockers, "BATTLE_EVENT")
                elif func not in EVENT_ALLOWLIST:
                    _add_blocker(blockers, "EVENT_UNKNOWN")
            screen = _classify_field(ram, field, chain)
            decode_blocker = screen.get("decode_blocker")
            if decode_blocker:
                _add_blocker(blockers, decode_blocker)
            elif _report_choice_unproven(chain, screen):
                _add_blocker(blockers, "CHOICE_UNPROVEN")
    except Exception as exc:
        _add_blocker(blockers, "SCREEN_UNPROVEN")
        _add_blocker(blockers, "RAM_DECODE_ERROR")
        screen = {
            "kind": "unknown", "awaiting": None, "entries": [],
            "decode_blocker": "SCREEN_UNPROVEN", "decode_error": str(exc),
        }
    return Analysis(
        screen=screen,
        guard_blockers=tuple(blockers),
        field=deepcopy(field),
        events=deepcopy(tuple(chain)),
        root=root,
        battle_setup_valid=battle_valid,
        shadow=True,
        proven=False,
        unproven=UNPROVEN,
    )


def _normalize_signature(value):
    if isinstance(value, Mapping):
        return tuple(sorted(
            (repr(key), _normalize_signature(item)) for key, item in value.items()
        ))
    if isinstance(value, (list, tuple)):
        return tuple(_normalize_signature(item) for item in value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return ("bytes", hashlib.sha256(bytes(value)).hexdigest())
    if value is None:
        return ("null",)
    if type(value) is bool:
        return ("bool", value)
    if type(value) is int:
        return ("int", value)
    if type(value) is float:
        return ("float", repr(value))
    if type(value) is str:
        return ("str", value)
    return (type(value).__name__, repr(value))


def screen_signature(screen):
    """Return an immutable, normalized typed-screen progress signature."""
    if not isinstance(screen, Mapping):
        return (("invalid", _normalize_signature(screen)),)
    values = {name: screen.get(name) for name in _SIGNATURE_FIELDS}
    values["script"] = screen.get("script") if "script" in screen else screen.get("script_id")
    for name, default in (("pages", ()), ("text", ""), ("entries", ()), ("events", ())):
        if values[name] is None:
            values[name] = default
    return tuple((name, _normalize_signature(values[name])) for name in _SIGNATURE_FIELDS)


def _unknown_analysis(*blockers):
    return Analysis(
        screen={"kind": "unknown", "awaiting": None, "entries": []},
        guard_blockers=tuple(blockers), shadow=True, proven=False, unproven=UNPROVEN,
    )


def _analysis_event_identity(events):
    identity = []
    for event in events:
        if not isinstance(event, Mapping):
            continue
        address = event.get("address")
        func = event.get("func")
        seq = event.get("seq")
        if type(address) is int and type(func) is int and type(seq) is int:
            identity.append((address, func, seq))
    return tuple(identity)


def _result(analysis, stop_reason, *, action=None, act_arguments=None,
            blockers=None, captures_used=1):
    blockers = tuple(analysis.guard_blockers if blockers is None else blockers)
    screen = analysis.screen
    return DialogueResult(
        screen=screen,
        guard_blockers=blockers,
        intended_action=deepcopy(action) if action is not None else None,
        stop_reason=stop_reason,
        input_sent=False,
        shadow=True,
        completed=False,
        observed_overworld=screen.get("kind") == "overworld" and not blockers,
        act_arguments=deepcopy(act_arguments) if act_arguments is not None else None,
        proven=False,
        unproven=analysis.unproven,
        captures_used=captures_used,
        signature=screen_signature(screen),
        event_identity=_analysis_event_identity(analysis.events),
    )


def _run_identity(run_id):
    if len(run_id) <= 48 and all(character in _SAFE_RUN_CHARS for character in run_id):
        return run_id
    return hashlib.sha256(run_id.encode("utf-8")).hexdigest()


def _generated_action_id(capture, suffix):
    return "w5dialogue-%s-%d-%s" % (
        _run_identity(capture._validated_run_id), capture.endpoint["capture_seq"], suffix)


def _planned_result(capture, analysis, action):
    arguments = None
    if capture.valid_for_act:
        suffix = "a" if action["type"] == "press" else "wait"
        action_id = _generated_action_id(capture, suffix)
        reasoning = "Shadow plan for %s/%s; this helper sends no input." % (
            analysis.screen.get("kind"), analysis.screen.get("awaiting"))
        try:
            arguments = build_act_arguments(capture, action_id, action, reasoning)
        except DialogueError as exc:
            return _result(
                analysis, exc.code, blockers=analysis.guard_blockers + (exc.code,),
            )
    return _result(analysis, "SHADOW_MODE", action=action, act_arguments=arguments)


def plan_next(value, settle=False):
    """Return one typed shadow plan for a Capture or raw full-RAM fixture."""
    try:
        capture = _coerce_capture(value)
        # Validation is required before every terminal decision, not only actions.
        if capture.endpoint_valid:
            _validated_endpoint(capture)
        analysis = analyze_ram(capture)
    except DialogueError as exc:
        analysis = _unknown_analysis(exc.code)
        return _result(analysis, exc.code)
    if analysis.guard_blockers:
        return _result(analysis, analysis.guard_blockers[0])
    screen = analysis.screen
    kind = screen.get("kind")
    awaiting = screen.get("awaiting")
    if kind == "overworld":
        return _result(analysis, "OVERWORLD" if settle else "NOT_DIALOGUE")
    if kind not in SUPPORTED_KINDS:
        return _result(analysis, "UNSUPPORTED_SCREEN")
    if awaiting == "choice":
        return _result(analysis, "CHOICE_REQUIRED")
    if kind in TEXT_KINDS and awaiting in ("printing", "a"):
        return _planned_result(capture, analysis, PRESS_A)
    if awaiting == "animation":
        return _planned_result(capture, analysis, WAIT_30)
    return _result(analysis, "UNSUPPORTED_SCREEN")


def advance_dialogue(value):
    """Plan one field-dialogue step; never press A or wait on the emulator."""
    return plan_next(value, settle=False)


def _printer_progress(screen):
    printer = screen.get("print_state")
    if not isinstance(printer, Mapping):
        return _normalize_signature(printer)
    return _normalize_signature((printer.get("state"), printer.get("cursor")))


def _transition_probe(result):
    return result.signature, result.event_identity, _printer_progress(result.screen)


def _terminal_transition(result):
    return (result.screen.get("kind") == "overworld"
            or result.stop_reason == "CHOICE_REQUIRED")


def _script_identity(screen):
    return _normalize_signature((screen.get("script"), screen.get("script_id")))


def _page_tuple(screen):
    pages = screen.get("pages")
    if pages is None:
        return ()
    if not isinstance(pages, (list, tuple)) or any(type(page) is not str for page in pages):
        return None
    return tuple(pages)


def _optional_int_forward(old, new, page_appended=False):
    if old is None and new is None:
        return True
    if type(old) is not int or type(new) is not int:
        return False
    return new >= old or (page_appended and new < old)


def _forward_transition_check(previous, current):
    if _terminal_transition(current):
        return None
    old = previous.screen
    new = current.screen
    kind = new.get("kind")
    if old.get("kind") != kind:
        return "SCREEN_CHANGED"
    if _script_identity(old) != _script_identity(new) \
            or _normalize_signature(old.get("wait")) != _normalize_signature(new.get("wait")):
        return "SCREEN_CHANGED"

    old_events = previous.event_identity
    new_events = current.event_identity
    old_identities = tuple((item[0], item[1]) for item in old_events)
    new_identities = tuple((item[0], item[1]) for item in new_events)
    if old_identities != new_identities:
        return "SCREEN_CHANGED"
    for old_event, new_event in zip(old_events, new_events):
        if not _optional_int_forward(old_event[2], new_event[2]):
            return "SCREEN_CHANGED"

    old_pages = _page_tuple(old)
    new_pages = _page_tuple(new)
    if old_pages is None or new_pages is None:
        return "SCREEN_CHANGED"
    page_appended = False
    if old_pages != new_pages:
        if len(new_pages) <= len(old_pages) or new_pages[:len(old_pages)] != old_pages:
            return "SCREEN_CHANGED"
        page_appended = True
    if not old_pages and not new_pages:
        old_text = old.get("text") or ""
        new_text = new.get("text") or ""
        if type(old_text) is not str or type(new_text) is not str:
            return "SCREEN_CHANGED"
        if old_text != new_text and not (
                len(new_text) > len(old_text) and new_text.startswith(old_text)):
            return "SCREEN_CHANGED"

    if not _optional_int_forward(old.get("state"), new.get("state")):
        return "SCREEN_CHANGED"
    old_printer = old.get("print_state")
    new_printer = new.get("print_state")
    if (old_printer is None) != (new_printer is None):
        return "SCREEN_CHANGED"
    if old_printer is not None and (
            not isinstance(old_printer, Mapping) or not isinstance(new_printer, Mapping)):
        return "SCREEN_CHANGED"
    if old_printer is not None:
        old_printer_state = old_printer.get("state")
        new_printer_state = new_printer.get("state")
        if not _optional_int_forward(old_printer_state, new_printer_state, page_appended):
            return "SCREEN_CHANGED"
        old_stability = _normalize_signature(
            (old_printer.get("wait_kind"), old_printer.get("flags")))
        new_stability = _normalize_signature(
            (new_printer.get("wait_kind"), new_printer.get("flags")))
        if old_stability != new_stability:
            return "SCREEN_CHANGED"
    old_cursor = old_printer.get("cursor") if old_printer is not None else None
    new_cursor = new_printer.get("cursor") if new_printer is not None else None
    if not _optional_int_forward(old_cursor, new_cursor, page_appended):
        return "SCREEN_CHANGED"

    allowed = {
        "printing": frozenset(("printing", "a")),
        "a": frozenset(("a",)),
        "animation": frozenset(("animation", "printing", "a")),
    }
    if new.get("awaiting") not in allowed.get(old.get("awaiting"), ()):
        return "SCREEN_CHANGED"
    if kind in TEXT_KINDS:
        old_entries = old.get("entries")
        new_entries = new.get("entries")
        if _normalize_signature(() if old_entries is None else old_entries) != \
                _normalize_signature(() if new_entries is None else new_entries):
            return "SCREEN_CHANGED"
    return None


def _forward_transition_blocker(previous, current):
    """Return None for forward/terminal progress, or a stable rejection code."""
    try:
        code = _forward_transition_check(previous, current)
        if code is not None:
            return code
        if _transition_probe(previous) == _transition_probe(current):
            return "INPUT_NOT_CONFIRMED"
        return None
    except Exception:
        return "SCREEN_CHANGED"


def _sequence_blocker(previous, current):
    old_valid = previous.valid_for_act
    new_valid = current.valid_for_act
    if old_valid != new_valid:
        return "SEQUENCE_UNPROVEN"
    if not old_valid:
        if previous.fixture and current.fixture:
            return None
        return "SEQUENCE_UNPROVEN"
    for capture in (previous, current):
        try:
            _validated_endpoint(capture)
        except DialogueError as exc:
            return exc.code
    try:
        old_envelope = previous.envelope
        new_envelope = current.envelope
        if new_envelope["run_id"] != old_envelope["run_id"]:
            return "RUN_ID_MISMATCH"
        for field_name, code in (("reset_seq", "RESET_SEQUENCE"),
                                 ("loadState_seq", "LOAD_STATE_SEQUENCE")):
            if new_envelope[field_name] != old_envelope[field_name]:
                return code
        if new_envelope["status_frame_count"] < old_envelope["status_frame_count"]:
            return "STATUS_SEQUENCE"
        if current.endpoint["capture_seq"] <= previous.endpoint["capture_seq"]:
            return "CAPTURE_SEQUENCE"
        if current.evidence["input_seq"] < previous.evidence["input_seq"]:
            return "INPUT_SEQUENCE"
    except (KeyError, TypeError, ValueError):
        return "INVALID_CAPTURE"
    return None


def _ended_result(last, code, captures_used):
    if last is None:
        return _result(_unknown_analysis(), code, captures_used=captures_used)
    return replace(
        last, intended_action=None, stop_reason=code, act_arguments=None,
        input_sent=False, shadow=True, completed=False, observed_overworld=False,
        proven=False, captures_used=captures_used,
    )


def _sequence_error(last, code, captures_used):
    result = _ended_result(last, code, captures_used)
    return replace(result, guard_blockers=result.guard_blockers + (code,))


def _iterate(captures, maxn, settle):
    if type(maxn) is not int or maxn < 0:
        raise ValueError("maxn must be a nonnegative integer")
    iterator = iter(captures)
    previous = None
    last = None
    pending_a = None
    count = 0
    while count < maxn:
        try:
            supplied = next(iterator)
        except StopIteration:
            code = "CAPTURE_SEQUENCE_ENDED" if count else "SHADOW_MODE"
            return _ended_result(last, code, count)
        count += 1
        try:
            capture = _coerce_capture(supplied)
        except DialogueError as exc:
            return _ended_result(last, exc.code, count)
        sequence_blocker = (_sequence_blocker(previous, capture)
                            if previous is not None else None)
        if sequence_blocker is not None:
            return _sequence_error(last, sequence_blocker, count)
        result = plan_next(capture, settle=settle)
        digest = capture.ram_sha256
        if pending_a is not None and digest == pending_a[0]:
            return replace(
                result, intended_action=None, stop_reason="INPUT_NOT_CONFIRMED",
                act_arguments=None, completed=False, captures_used=count,
            )
        if result.guard_blockers:
            decoder_disappeared = (result.screen.get("decode_blocker")
                                   or result.stop_reason == "UNSUPPORTED_SCREEN")
            if pending_a is not None and decoder_disappeared:
                return replace(
                    result, intended_action=None, stop_reason="SCREEN_CHANGED",
                    act_arguments=None, completed=False, captures_used=count,
                )
            return replace(result, captures_used=count)
        if pending_a is not None:
            _old_digest, old_result = pending_a
            code = _forward_transition_blocker(old_result, result)
            if code is not None:
                return replace(
                    result, intended_action=None, stop_reason=code,
                    act_arguments=None, completed=False, captures_used=count,
                )
            pending_a = None
        if result.intended_action is None:
            return replace(result, captures_used=count)
        action = result.intended_action
        if action.get("type") == "press" and action.get("button") == "a":
            pending_a = (digest, deepcopy(result))
        previous = capture
        last = result
    return _ended_result(last, "CAP_LIMIT", count)


def advance(captures, maxn=60):
    """Iterate supplied captures only; overworld is NOT_DIALOGUE for advance."""
    return _iterate(captures, maxn, settle=False)


def settle(captures, maxn=30):
    """Iterate supplied captures only; observed overworld is not shadow success."""
    return _iterate(captures, maxn, settle=True)


__all__ = [
    "Analysis", "Capture", "CaptureError", "DialogueError", "DialogueResult",
    "LIMITATION", "UNPROVEN", "EVENT_ALLOWLIST", "BATTLE_EVENT_FUNCS",
    "PRESS_A", "WAIT_30", "analyze_ram", "advance", "advance_dialogue",
    "build_act_arguments", "capture_once", "plan_next", "screen_signature", "settle",
]
