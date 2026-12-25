"""Offline adversarial tests for the shadow-only w5dialogue helper."""
import ast
import copy
import gzip
import hashlib
import json
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get("POKEMON_WHITE_ROOT", os.path.dirname(HERE)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
import test_00_offline  # noqa: F401,E402  (must precede game drivers)

sys.path.insert(0, os.path.join(TOOLS, "agent"))
import gen5ram as g  # noqa: E402
import w5atomic as atomic  # noqa: E402
import w5dialogue as d  # noqa: E402

GS = 0x02300000
FIELD = 0x02301000
EVENT = 0x02302000
WORK = 0x02303000
SCRIPT_WORK = 0x02304000
SCRIPT_SYS = 0x02305000
VM = 0x02306000
MENU = 0x02307000
MENU_LIST = 0x02308000
ITEMS = 0x02309000
SUBSCREEN = 0x0230A000
CMD = 0x0230B000
COMMON = 0x0230C000
RES = 0x0230D000
PRINT = 0x0230E000
TASK = 0x0230F000
CHAIN_BASE = 0x02310000
PARENT_EVENT = 0x02320000
PARENT_WORK = 0x02321000
PARENT_SCRIPT_WORK = 0x02322000
PARENT_SCRIPT_SYS = 0x02323000
PARENT_VM = 0x02324000
RUN_ID = "run-a"
HEX_RAM_BASE = "0x2000000"
FRAME_HASH = "ab" * 32


def put(raw, address, fmt, *values):
    struct.pack_into("<" + fmt, raw, address - g.RAM_BASE, *values)


def base_ram(main_state=1, event_func=None, seq=0):
    raw = bytearray(g.RAM_SIZE)
    put(raw, g.GAME_SYSTEM_GLOBAL, "I", GS)
    put(raw, GS + g.GS_EVENT, "I", EVENT if event_func is not None else 0)
    put(raw, GS + g.GS_FIELD_MAP, "I", FIELD)
    put(raw, FIELD + g.FM_MAIN_STATE, "i", main_state)
    put(raw, FIELD + g.FM_ZONE_ID, "H", 1)
    put(raw, FIELD + g.FM_LOCATION_ZONE, "H", 1)
    put(raw, g.PARENT_ZONE, "H", 1)
    if event_func is not None:
        put(raw, EVENT, "IIIII", 0, event_func | 1, seq, WORK, GS)
    return raw


def write_script(raw, work, script_work, script_sys, vm, wait, script_id):
    put(raw, work, "II", script_work, script_sys)
    put(raw, script_work, "I", g.SCRIPT_WORK_MAGIC)
    put(raw, script_work + 4, "H", script_id)
    put(raw, script_sys + 2, "B", 1)
    put(raw, script_sys + 4, "I", vm)
    put(raw, vm + 0x0D, "B", 2)
    put(raw, vm + 0x10, "I", wait | 1)


def script_ram(wait=g.WAIT_SP):
    raw = base_ram(event_func=g.EVENT_SCRIPT)
    write_script(raw, WORK, SCRIPT_WORK, SCRIPT_SYS, VM, wait, 7)
    return raw


def parented_ram(child_func, child_seq=0, child_wait=None):
    raw = base_ram()
    put(raw, GS + g.GS_EVENT, "I", EVENT)
    put(raw, EVENT, "IIIII", PARENT_EVENT, child_func | 1, child_seq, WORK, GS)
    put(raw, PARENT_EVENT, "IIIII", 0, g.EVENT_SCRIPT | 1, 0, PARENT_WORK, GS)
    write_script(
        raw, PARENT_WORK, PARENT_SCRIPT_WORK, PARENT_SCRIPT_SYS, PARENT_VM,
        g.WAIT_SP, 99)
    if child_wait is not None:
        write_script(raw, WORK, SCRIPT_WORK, SCRIPT_SYS, VM, child_wait, 7)
    return raw


def report_ram(seq=15, save=False, printer_state=None, menu=False, cursor=0,
               printer_cursor=0, wait_kind=1, flags=0):
    raw = base_ram(event_func=g.EVENT_REPORT, seq=seq)
    put(raw, WORK + 4, "I", GS)
    put(raw, WORK + 8, "I", FIELD)
    if save:
        put(raw, FIELD + g.FM_SUBSCREEN, "I", SUBSCREEN)
        put(raw, SUBSCREEN, "I", 7)
    if printer_state is not None or menu:
        put(raw, WORK + 0x18, "I", RES)
    if printer_state is not None:
        put(raw, RES + 0x10, "I", PRINT)
        put(raw, PRINT, "II", printer_state, wait_kind)
        put(raw, PRINT + 0x14, "I", printer_cursor)
        put(raw, PRINT + 0x22, "B", flags)
    if menu:
        put(raw, RES + 0x40, "I", TASK)
        put(raw, TASK, "B", cursor)
        put(raw, TASK + 0x24, "B", 2)
    return raw


def add_menu(raw):
    put(raw, MENU + 0x0C, "I", ITEMS)
    put(raw, MENU + 0x10, "I", MENU_LIST)
    put(raw, MENU_LIST + 0x10, "H", 2)
    put(raw, MENU_LIST + 0x40, "HH", 0, 0)
    put(raw, ITEMS, "II", 0, 0)
    put(raw, ITEMS + 8, "II", 0, 1)


def menu_ram(kind="yes_no", seq=2):
    func = g.EVENT_SCRIPT_YES_NO if kind == "yes_no" else g.EVENT_SCRIPT_MENU
    raw = base_ram(event_func=func, seq=seq)
    add_menu(raw)
    if kind == "yes_no":
        put(raw, WORK + 8, "I", MENU)
    else:
        put(raw, WORK, "I", CMD)
        put(raw, CMD + 0x20, "I", COMMON)
        put(raw, COMMON + 0x50, "I", MENU)
    return raw


def write_field_menu(raw, state=3):
    put(raw, FIELD + g.FM_SUBSCREEN, "I", SUBSCREEN)
    put(raw, SUBSCREEN, "I", 1)
    put(raw, SUBSCREEN + g.SUBSCREEN_CGEAR, "I", MENU)
    put(raw, MENU + 4, "I", FIELD)
    put(raw, MENU + 0x0C, "i", state)
    put(raw, MENU + 0x1C, "H", 1)
    put(raw, MENU + 0x34, "I", 1)
    put(raw, MENU + 0x3C, "I", 1)


def field_menu_ram():
    raw = base_ram(event_func=g.EVENT_FIELD_MENU)
    write_field_menu(raw)
    return raw


def parented_field_menu_ram(state=3):
    raw = parented_ram(g.EVENT_FIELD_MENU)
    write_field_menu(raw, state=state)
    return raw


def chain_ram(count, main_state=1):
    raw = base_ram(main_state=main_state)
    if not count:
        return raw
    put(raw, GS + g.GS_EVENT, "I", CHAIN_BASE)
    for index in range(count):
        address = CHAIN_BASE + index * 0x100
        parent = CHAIN_BASE + (index + 1) * 0x100 if index + 1 < count else 0
        put(raw, address, "IIIII", parent, g.EVENT_SCRIPT | 1, 0, WORK, GS)
    return raw


def event_record(raw, address):
    parent, func, seq, work, _owner = struct.unpack_from(
        "<IIIII", raw, address - g.RAM_BASE)
    return {
        "address": address, "parent": parent, "func": func & ~1,
        "seq": seq, "work": work,
    }


def fixture(raw):
    return d.Capture(bytes(raw), {}, {}, {}, fixture=True)


def payload_for(raw, run_id=RUN_ID, seq=1, input_seq=0, status_frame_count=None,
                reset_seq=0, load_state_seq=0):
    digest = hashlib.sha256(bytes(raw)).hexdigest()
    endpoint = {
        "capture_seq": seq,
        "frame": 1000 + seq,
        "revision": 20 + seq,
        "ram_sha256": digest,
        "frame_sha256": FRAME_HASH,
    }
    return {
        "address": g.RAM_BASE,
        "size": g.RAM_SIZE,
        "evidence": {
            "driver": "Driver.Idle",
            "running": False,
            "leaseActive": False,
            "human_input": [],
            "external_input": [],
            "reset": False,
            "loadState": False,
            "input_seq": input_seq,
            "before": copy.deepcopy(endpoint),
            "after": copy.deepcopy(endpoint),
        },
        "envelope": {
            "version": 1,
            "run_id": run_id,
            "reset_seq": reset_seq,
            "loadState_seq": load_state_seq,
            "status_frame_count": (1000 + seq if status_frame_count is None
                                   else status_frame_count),
            "offline": True,
            "pauseWhileThinking": True,
        },
        "hex": bytes(raw).hex(),
    }


def response_for(payload):
    return {
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "isError": False,
    }


def changed_payload(raw, change, run_id=RUN_ID):
    payload = payload_for(raw, run_id=run_id)
    change(payload)
    return payload


class FakeTransport:
    def __init__(self, response):
        self.response = response
        self.read_calls = []
        self.act = mock.Mock(side_effect=AssertionError("act must never be called"))
        self.send_input = mock.Mock(side_effect=AssertionError("input must never be sent"))

    def read_memory(self, address, size):
        self.read_calls.append((address, size))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def validated_capture(raw, run_id=RUN_ID, seq=1, **kwargs):
    payload = payload_for(raw, run_id=run_id, seq=seq, **kwargs)
    transport = FakeTransport(response_for(payload))
    return d.capture_once(transport, run_id), transport


def transition_screen(**changes):
    screen = {
        "kind": "dialogue", "awaiting": "a", "state": 1,
        "script_id": 7, "wait": "sp", "pages": ["page"], "text": "page",
        "entries": [], "cursor": None,
        "print_state": {"state": 1, "wait_kind": 1, "cursor": 10, "flags": 0},
    }
    screen.update(changes)
    return screen


def transition_events(seq=2, func=g.EVENT_SCRIPT, address=EVENT):
    return ({"address": address, "func": func, "seq": seq},)


def screen_result(screen, events=(), action=d.PRESS_A, stop="SHADOW_MODE", blockers=()):
    analysis = d.Analysis(
        screen=screen, guard_blockers=tuple(blockers), events=tuple(events))
    return d._result(analysis, stop, action=action)


def marker_fixture(marker):
    raw = bytearray(g.RAM_SIZE)
    raw[-1] = marker
    return fixture(raw)


class DialogTestCase(unittest.TestCase):
    def assertShadow(self, result):
        self.assertIs(result.input_sent, False)
        self.assertIs(result.shadow, True)
        self.assertIs(result.completed, False)
        self.assertIs(result.ok, False)
        self.assertIs(result.proven, False)
        self.assertEqual(result.unproven, d.UNPROVEN)

    def assertErrorCode(self, code, function, error_type=d.DialogueError):
        with self.assertRaises(error_type) as caught:
            function()
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class CaptureTests(DialogTestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = bytes(script_ram())
        cls.valid_response = response_for(payload_for(cls.raw))

    def valid_capture(self):
        transport = FakeTransport(self.valid_response)
        capture = d.capture_once(transport, RUN_ID)
        self.assertEqual(transport.read_calls, [(HEX_RAM_BASE, g.RAM_SIZE)])
        return capture, transport

    def test_request_contract_hex_request_and_numeric_response_address(self):
        capture, transport = self.valid_capture()
        self.assertEqual(transport.read_calls, [("0x2000000", g.RAM_SIZE)])
        address, size = transport.read_calls[0]
        self.assertIsInstance(address, str)
        self.assertEqual(size, g.RAM_SIZE)
        payload = json.loads(transport.response["content"][0]["text"])
        self.assertIs(type(payload["address"]), int)
        self.assertEqual(payload["address"], g.RAM_BASE)
        self.assertEqual(capture.endpoint["ram_sha256"], capture.ram_sha256)

    def test_capture_once_validates_full_endpoint_with_exactly_one_call(self):
        capture, transport = self.valid_capture()
        self.assertEqual(capture.ram, self.raw)
        self.assertEqual(capture.raw_ram, self.raw)
        self.assertEqual(capture.endpoint, capture.evidence["before"])
        self.assertEqual(capture.evidence["before"], capture.evidence["after"])
        self.assertEqual(capture.ram_sha256, capture.endpoint["ram_sha256"])
        self.assertEqual(capture.envelope["run_id"], RUN_ID)
        self.assertIs(capture.endpoint_valid, True)
        self.assertIs(capture.valid_for_act, True)
        self.assertIs(capture.fixture, False)
        self.assertEqual(capture.evidence, capture._validated_evidence)
        self.assertEqual(capture.envelope, capture._validated_envelope)
        self.assertEqual(capture.endpoint, capture._validated_endpoint)
        self.assertEqual(capture.ram_sha256, capture._validated_ram_sha256)
        stored_digest = capture._validated_metadata_sha256
        self.assertIsInstance(stored_digest, str)
        self.assertEqual(d._metadata_digest(
            capture.ram_sha256, capture.evidence, capture.envelope, capture.endpoint),
            stored_digest)
        self.assertEqual(d._metadata_digest(
            capture._validated_ram_sha256, capture._validated_evidence,
            capture._validated_envelope, capture._validated_endpoint), stored_digest)
        self.assertFalse(d.Capture.__dataclass_fields__["_validated_metadata_sha256"].init)
        self.assertIsNot(capture.evidence, capture._validated_evidence)
        self.assertIsNot(capture.evidence["before"], capture._validated_evidence["before"])
        transport.act.assert_not_called()
        transport.send_input.assert_not_called()

    def test_response_endpoint_hash_and_run_rejections_never_retry(self):
        cases = []

        def add(name, code, payload_change=None, response_change=None):
            cases.append((name, code, payload_change, response_change))

        add("isError", "TOOL_ERROR", response_change=lambda r: r.update(isError=True))
        add("content shape", "INVALID_RESPONSE", response_change=lambda r: r.update(content=[]))
        add("address", "INVALID_RAM", lambda p: p.update(address=p["address"] + 1))
        add("size", "INVALID_RAM", lambda p: p.update(size=p["size"] - 1))
        add("short hex", "INVALID_RAM", lambda p: p.update(hex=p["hex"][:-2]))
        add("bad hex", "INVALID_RAM", lambda p: p.update(hex="g" + p["hex"][1:]))
        add("endpoint", "TORN_CAPTURE", lambda p: p["evidence"]["after"].update(frame=1))
        add("frame hash", "FRAME_HASH_MISMATCH",
            lambda p: p["evidence"]["after"].update(frame_sha256="00" * 32))
        add("claimed RAM hash", "RAM_HASH_MISMATCH",
            lambda p: [endpoint.update(ram_sha256="00" * 32)
                       for endpoint in (p["evidence"]["before"], p["evidence"]["after"])])
        add("run", "RUN_ID_MISMATCH", lambda p: p["envelope"].update(run_id="run-b"))
        add("version", "ENVELOPE_VERSION", lambda p: p["envelope"].update(version=2))
        add("offline", "EXTERNAL_INPUT", lambda p: p["envelope"].update(offline=False))
        add("pause", "PAUSE_WHILE_THINKING",
            lambda p: p["envelope"].update(pauseWhileThinking=False))

        for name, code, payload_change, response_change in cases:
            with self.subTest(name=name):
                payload = payload_for(self.raw)
                if payload_change:
                    payload_change(payload)
                response = response_for(payload)
                if response_change:
                    response_change(response)
                transport = FakeTransport(response)
                self.assertErrorCode(
                    code, lambda: d.capture_once(transport, RUN_ID), d.CaptureError)
                self.assertEqual(transport.read_calls, [(HEX_RAM_BASE, g.RAM_SIZE)])
                transport.act.assert_not_called()

        with self.subTest(name="computed RAM hash"):
            payload = payload_for(self.raw)
            changed = bytearray(self.raw)
            changed[-1] ^= 1
            payload["hex"] = bytes(changed).hex()
            transport = FakeTransport(response_for(payload))
            self.assertErrorCode(
                "RAM_HASH_MISMATCH", lambda: d.capture_once(transport, RUN_ID), d.CaptureError)
            self.assertEqual(transport.read_calls, [(HEX_RAM_BASE, g.RAM_SIZE)])

        with self.subTest(name="expected run"):
            transport = FakeTransport(self.valid_response)
            self.assertErrorCode(
                "RUN_ID_MISMATCH", lambda: d.capture_once(transport, "other-run"), d.CaptureError)
            self.assertEqual(transport.read_calls, [(HEX_RAM_BASE, g.RAM_SIZE)])

        with self.subTest(name="transport failure"):
            transport = FakeTransport(RuntimeError("no read"))
            self.assertErrorCode(
                "TRANSPORT_ERROR", lambda: d.capture_once(transport, RUN_ID), d.CaptureError)
            self.assertEqual(transport.read_calls, [(HEX_RAM_BASE, g.RAM_SIZE)])

    def test_pause_input_and_reset_evidence_rejections_never_retry(self):
        cases = (
            ("driver", "PAUSE_EVIDENCE", lambda p: p["evidence"].update(driver="Driver.Run")),
            ("running", "PAUSE_EVIDENCE", lambda p: p["evidence"].update(running=True)),
            ("lease", "PAUSE_EVIDENCE", lambda p: p["evidence"].update(leaseActive=True)),
            ("human", "HUMAN_INPUT", lambda p: p["evidence"].update(human_input=["a"])),
            ("external", "EXTERNAL_INPUT", lambda p: p["evidence"].update(external_input=["x"])),
            ("reset", "INVALIDATED_CAPTURE", lambda p: p["evidence"].update(reset=True)),
            ("loadState", "INVALIDATED_CAPTURE", lambda p: p["evidence"].update(loadState=True)),
        )
        for name, code, change in cases:
            with self.subTest(name=name):
                transport = FakeTransport(response_for(changed_payload(self.raw, change)))
                self.assertErrorCode(
                    code, lambda: d.capture_once(transport, RUN_ID), d.CaptureError)
                self.assertEqual(transport.read_calls, [(HEX_RAM_BASE, g.RAM_SIZE)])

    def test_direct_construction_cannot_forge_validated_endpoint(self):
        capture, _transport = self.valid_capture()
        for keyword in ("endpoint_valid", "_validated_run_id", "_validated_metadata_sha256"):
            with self.subTest(keyword=keyword):
                with self.assertRaises(TypeError):
                    d.Capture(self.raw, {}, {}, {}, **{keyword: True})
        direct = d.Capture(
            capture.ram, capture.evidence, capture.envelope, capture.endpoint)
        self.assertIs(direct.endpoint_valid, False)
        self.assertIs(direct.valid_for_act, False)
        self.assertIsNone(direct._validated_run_id)
        self.assertIsNone(direct._validated_metadata_sha256)
        self.assertErrorCode(
            "ENDPOINT_UNVALIDATED",
            lambda: d.build_act_arguments(direct, "x", d.PRESS_A, "why"),
        )
        self.assertFalse(d.Capture.__dataclass_fields__["endpoint_valid"].init)
        self.assertFalse(d.Capture.__dataclass_fields__["_validated_run_id"].init)

    def test_nested_status_input_and_coordinated_mutations_fail(self):
        mutations = (
            ("nested endpoint", lambda c: c.endpoint.__setitem__("capture_seq", 99)),
            ("nested evidence", lambda c: c.evidence["before"].__setitem__("frame", 99)),
            ("status sequence", lambda c: c.envelope.__setitem__("status_frame_count", 1)),
            ("input sequence", lambda c: c.evidence.__setitem__("input_seq", 99)),
        )
        for name, mutate in mutations:
            with self.subTest(name=name):
                capture, _transport = self.valid_capture()
                mutate(capture)
                self.assertErrorCode(
                    "ENDPOINT_MISMATCH",
                    lambda: d.build_act_arguments(capture, "x", d.PRESS_A, "why"),
                )

        with self.subTest(name="coordinated RAM and endpoint"):
            capture, _transport = self.valid_capture()
            changed = bytearray(capture.ram)
            changed[-1] ^= 1
            digest = hashlib.sha256(changed).hexdigest()
            object.__setattr__(capture, "ram", bytes(changed))
            for endpoint in (capture.evidence["before"], capture.evidence["after"],
                             capture.endpoint):
                endpoint["ram_sha256"] = digest
            self.assertEqual(capture.evidence["before"], capture.evidence["after"])
            self.assertEqual(capture.endpoint, capture.evidence["before"])
            self.assertErrorCode(
                "RAM_HASH_MISMATCH",
                lambda: d.build_act_arguments(capture, "x", d.PRESS_A, "why"),
            )
            self.assertNotEqual(capture._validated_ram_sha256, digest)

    def test_coordinated_public_private_mutations_fail_canonical_digest(self):
        for name in ("envelope", "evidence", "endpoint"):
            with self.subTest(name=name):
                capture, _transport = self.valid_capture()
                if name == "envelope":
                    for mapping in (capture.envelope, capture._validated_envelope):
                        mapping["status_frame_count"] += 1
                elif name == "evidence":
                    for mapping in (capture.evidence, capture._validated_evidence):
                        mapping["input_seq"] += 1
                else:
                    for mapping in (
                            capture.endpoint, capture._validated_endpoint,
                            capture.evidence["before"], capture.evidence["after"],
                            capture._validated_evidence["before"],
                            capture._validated_evidence["after"]):
                        mapping["revision"] += 1
                self.assertEqual(capture.envelope, capture._validated_envelope)
                self.assertEqual(capture.evidence, capture._validated_evidence)
                self.assertEqual(capture.endpoint, capture._validated_endpoint)
                public_digest = d._metadata_digest(
                    capture.ram_sha256, capture.evidence, capture.envelope, capture.endpoint)
                private_digest = d._metadata_digest(
                    capture._validated_ram_sha256, capture._validated_evidence,
                    capture._validated_envelope, capture._validated_endpoint)
                self.assertEqual(public_digest, private_digest)
                self.assertNotEqual(public_digest, capture._validated_metadata_sha256)
                self.assertErrorCode(
                    "ENDPOINT_MISMATCH",
                    lambda: d.build_act_arguments(capture, "x", d.PRESS_A, "why"),
                )

    def test_canonical_digest_is_deterministic_and_immutable(self):
        first = {"b": 1, "a": [2, 3]}
        second = {"a": [2, 3], "b": 1}
        self.assertEqual(
            d._metadata_digest("00" * 32, first, {}, {}),
            d._metadata_digest("00" * 32, second, {}, {}))
        self.assertNotEqual(
            d._metadata_digest("00" * 32, {"x": []}, {}, {}),
            d._metadata_digest("00" * 32, {"x": ()}, {}, {}))
        capture, _transport = self.valid_capture()
        with self.assertRaises(AttributeError):
            setattr(capture, "_validated_metadata_sha256", "00" * 32)

    def test_act_argument_fields_and_endpoint_rejection(self):
        capture, transport = self.valid_capture()
        action = copy.deepcopy(d.PRESS_A)
        before = (capture.ram, copy.deepcopy(capture.evidence), copy.deepcopy(capture.envelope))
        arguments = d.build_act_arguments(capture, "action-1", action, "test reason")
        self.assertEqual(arguments, {
            "run_id": RUN_ID,
            "action_id": "action-1",
            "capture_seq": capture.endpoint["capture_seq"],
            "frame": capture.endpoint["frame"],
            "revision": capture.endpoint["revision"],
            "status_frame_count": capture.envelope["status_frame_count"],
            "frame_sha256": FRAME_HASH,
            "ram_sha256": capture.ram_sha256,
            "action": d.PRESS_A,
            "reasoning": "test reason",
        })
        self.assertEqual(before, (capture.ram, capture.evidence, capture.envelope))
        arguments["action"]["hold"] = 99
        self.assertEqual(action["hold"], 6)
        wait_arguments = d.build_act_arguments(capture, "wait-1", d.WAIT_30, "wait")
        self.assertEqual(wait_arguments["action"], d.WAIT_30)

        fixture_capture = d.Capture(
            capture.ram, capture.evidence, capture.envelope, capture.endpoint, fixture=True)
        self.assertErrorCode(
            "FIXTURE_ENDPOINT",
            lambda: d.build_act_arguments(fixture_capture, "x", action, "why"),
        )
        direct = d.Capture(capture.ram, capture.evidence, capture.envelope, capture.endpoint)
        self.assertErrorCode(
            "ENDPOINT_UNVALIDATED",
            lambda: d.build_act_arguments(direct, "x", action, "why"),
        )

        run_mutation, _transport = self.valid_capture()
        run_mutation.envelope["run_id"] = "run-b"
        self.assertErrorCode(
            "RUN_ID_MISMATCH",
            lambda: d.build_act_arguments(run_mutation, "x", action, "why"),
        )
        ram_mutation, _transport = self.valid_capture()
        changed = bytearray(ram_mutation.ram)
        changed[-1] ^= 1
        object.__setattr__(ram_mutation, "ram", bytes(changed))
        self.assertErrorCode(
            "RAM_HASH_MISMATCH",
            lambda: d.build_act_arguments(ram_mutation, "x", action, "why"),
        )
        transport.act.assert_not_called()
        transport.send_input.assert_not_called()

    def test_invalid_actions_are_rejected_exactly(self):
        capture, _transport = self.valid_capture()
        invalid = (
            None,
            "a",
            {},
            dict(d.PRESS_A, hold=7),
            dict(d.PRESS_A, extra=True),
            dict(d.WAIT_30, frames=31),
            {"type": "press", "button": "a", "hold": 6},
            {"type": "wait", "frames": 30, "button": "a"},
        )
        for action in invalid:
            with self.subTest(action=action):
                self.assertErrorCode(
                    "INVALID_ACTION",
                    lambda: d.build_act_arguments(capture, "x", action, "why"),
                )

    def test_only_validated_nonfixture_plan_carries_future_act_arguments(self):
        capture, transport = self.valid_capture()
        planned = d.advance_dialogue(capture)
        self.assertEqual(planned.intended_action, d.PRESS_A)
        self.assertEqual(planned.stop_reason, "SHADOW_MODE")
        self.assertEqual(planned.act_arguments["run_id"], RUN_ID)
        self.assertEqual(planned.act_arguments["action_id"], "w5dialogue-run-a-1-a")
        self.assertEqual(planned.act_arguments["capture_seq"], 1)
        self.assertEqual(planned.act_arguments["action"], d.PRESS_A)
        self.assertIsNone(d.advance_dialogue(fixture(self.raw)).act_arguments)
        direct = d.Capture(capture.ram, capture.evidence, capture.envelope, capture.endpoint)
        self.assertIsNone(d.advance_dialogue(direct).act_arguments)
        self.assertShadow(planned)
        transport.act.assert_not_called()
        transport.send_input.assert_not_called()

    def test_generated_action_ids_include_run_and_are_deterministic(self):
        first, _transport = validated_capture(script_ram(), run_id="run-a", seq=7)
        second, _transport = validated_capture(script_ram(), run_id="run-b", seq=7)
        first_plan = d.advance_dialogue(first)
        repeat_plan = d.advance_dialogue(first)
        second_plan = d.advance_dialogue(second)
        first_id = first_plan.act_arguments["action_id"]
        second_id = second_plan.act_arguments["action_id"]
        self.assertEqual(first_id, "w5dialogue-run-a-7-a")
        self.assertEqual(second_id, "w5dialogue-run-b-7-a")
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(first_id, repeat_plan.act_arguments["action_id"])

    def test_full_capture_validator_and_forbidden_classifiers_are_not_called(self):
        with mock.patch.object(atomic, "validate_capture", side_effect=AssertionError("full validator")) as full, \
                mock.patch.object(g, "screen_state", side_effect=AssertionError("screen_state")) as screen, \
                mock.patch.object(g, "battle_state", side_effect=AssertionError("battle_state")) as battle:
            capture, _transport = self.valid_capture()
            result = d.advance_dialogue(fixture(script_ram()))
        self.assertEqual(result.intended_action, d.PRESS_A)
        full.assert_not_called()
        screen.assert_not_called()
        battle.assert_not_called()
        self.assertIsNotNone(capture.endpoint)

    def test_production_source_has_no_act_sender_or_forbidden_ram_reads(self):
        path = os.path.join(TOOLS, "agent", "w5dialogue.py")
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=path)
        forbidden = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in (
                    "BATTLE_STATUS", "screen_state", "validate_capture", "battle_state"):
                forbidden.append((node.lineno, node.attr))
            if isinstance(node, ast.Call):
                function = node.func
                if isinstance(function, ast.Name) and function.id == "act":
                    forbidden.append((node.lineno, "act"))
                if isinstance(function, ast.Attribute) and function.attr == "act":
                    forbidden.append((node.lineno, "act"))
        self.assertEqual(forbidden, [])
        self.assertFalse(hasattr(d, "act"))


class PlanningTests(DialogTestCase):
    def test_dialogue_a_plan(self):
        result = d.advance_dialogue(fixture(script_ram(g.WAIT_SP)))
        self.assertEqual(result.screen["kind"], "dialogue")
        self.assertEqual(result.screen["awaiting"], "a")
        self.assertEqual(result.guard_blockers, ())
        self.assertEqual(result.intended_action, d.PRESS_A)
        self.assertEqual(result.stop_reason, "SHADOW_MODE")
        self.assertIsNone(result.act_arguments)
        self.assertShadow(result)

    def test_animation_wait_plan(self):
        for name, raw, kind in (
                ("dialogue", script_ram(g.WAIT_TALK_CLOSE), "dialogue"),
                ("yes_no", menu_ram("yes_no", seq=0), "yes_no")):
            with self.subTest(name=name):
                result = d.plan_next(fixture(raw))
                self.assertEqual(result.screen["kind"], kind)
                self.assertEqual(result.screen["awaiting"], "animation")
                self.assertEqual(result.intended_action, d.WAIT_30)
                self.assertEqual(result.stop_reason, "SHADOW_MODE")
                self.assertShadow(result)

    def test_save_and_report_a_plans(self):
        for name, raw, kind in (
                ("save", report_ram(save=True), "save"),
                ("report", report_ram(save=False), "report")):
            with self.subTest(name=name):
                result = d.advance_dialogue(fixture(raw))
                self.assertEqual(result.screen["kind"], kind)
                self.assertEqual(result.screen["awaiting"], "a")
                self.assertEqual(result.intended_action, d.PRESS_A)
                self.assertShadow(result)

    def test_yes_no_menu_and_field_menu_choices_stop(self):
        for name, raw, kind in (
                ("yes_no", menu_ram("yes_no"), "yes_no"),
                ("menu", menu_ram("menu"), "menu"),
                ("field_menu", field_menu_ram(), "field_menu")):
            with self.subTest(name=name):
                result = d.settle([fixture(raw)], maxn=4)
                self.assertEqual(result.screen["kind"], kind)
                self.assertEqual(result.screen["awaiting"], "choice")
                self.assertEqual(result.stop_reason, "CHOICE_REQUIRED")
                self.assertIsNone(result.intended_action)
                self.assertIsNone(result.act_arguments)
                self.assertEqual(result.captures_used, 1)
                self.assertShadow(result)

    def test_overworld_observed_but_never_shadow_success(self):
        raw = fixture(base_ram(main_state=1))
        for name, result, reason in (
                ("plan", d.plan_next(raw, settle=True), "OVERWORLD"),
                ("settle", d.settle([raw], maxn=4), "OVERWORLD"),
                ("advance", d.advance([raw], maxn=4), "NOT_DIALOGUE")):
            with self.subTest(name=name):
                self.assertEqual(result.screen["kind"], "overworld")
                self.assertEqual(result.stop_reason, reason)
                self.assertIs(result.observed_overworld, True)
                self.assertIsNone(result.intended_action)
                self.assertIsNotNone(result.error)
                self.assertShadow(result)

    def test_unknown_and_loading_screens_block(self):
        for name, raw, kind in (
                ("unknown", bytes(g.RAM_SIZE), "unknown"),
                ("loading", base_ram(main_state=0), "loading")):
            with self.subTest(name=name):
                result = d.plan_next(fixture(raw))
                self.assertEqual(result.screen["kind"], kind)
                self.assertEqual(result.stop_reason, "UNSUPPORTED_SCREEN")
                self.assertIsNone(result.intended_action)
                self.assertIs(result.observed_overworld, False)
                self.assertShadow(result)

    def test_active_root_and_valid_battle_chain_block(self):
        raw = script_ram()
        put(raw, d.BATTLE_ROOT, "I", 0x02380000)
        result = d.plan_next(fixture(raw))
        self.assertEqual(result.stop_reason, "BATTLE_ROOT_ACTIVE")
        self.assertIn("BATTLE_ROOT_ACTIVE", result.guard_blockers)
        self.assertIsNone(result.intended_action)
        self.assertShadow(result)

        with mock.patch.object(d.g5battlekind, "resolve_battle_setup", return_value={"valid": True}):
            chained = d.plan_next(fixture(base_ram()))
        self.assertEqual(chained.stop_reason, "BATTLE_CHAIN_ACTIVE")
        self.assertIn("BATTLE_CHAIN_ACTIVE", chained.guard_blockers)
        self.assertIsNone(chained.intended_action)
        self.assertIs(chained.observed_overworld, False)

    def test_explicit_battle_event_functions_block(self):
        for func in sorted(d.BATTLE_EVENT_FUNCS):
            with self.subTest(func=hex(func)):
                result = d.plan_next(fixture(base_ram(event_func=func)))
                self.assertEqual(result.stop_reason, "BATTLE_EVENT")
                self.assertIn("BATTLE_EVENT", result.guard_blockers)
                self.assertNotIn("EVENT_UNKNOWN", result.guard_blockers)
                self.assertIsNone(result.intended_action)

    def test_unknown_event_function_blocks(self):
        result = d.plan_next(fixture(base_ram(event_func=0x02160800)))
        self.assertEqual(result.stop_reason, "EVENT_UNKNOWN")
        self.assertIn("EVENT_UNKNOWN", result.guard_blockers)
        self.assertIsNone(result.intended_action)
        self.assertIsNone(result.act_arguments)
        self.assertShadow(result)


class DecoderFailureTests(DialogTestCase):
    def assertDecodeBlocked(self, raw, code):
        analysis = d.analyze_ram(raw)
        self.assertEqual(analysis.screen.get("decode_blocker"), code)
        self.assertIn(code, analysis.guard_blockers)
        self.assertNotEqual(analysis.screen.get("script_id"), 99)
        for result in (d.advance_dialogue(fixture(raw)),
                       d.settle([fixture(raw)], maxn=3)):
            self.assertEqual(result.stop_reason, code)
            self.assertIsNone(result.intended_action)
            self.assertIsNone(result.act_arguments)
            self.assertShadow(result)

    def test_child_unknown_wait_blocks_parent_rescue(self):
        for name, wait in (("unknown", 0x021FFFFE),
                           ("menu", g.WAIT_MENU),
                           ("menu cancel", g.WAIT_MENU_CANCEL)):
            with self.subTest(name=name):
                raw = parented_ram(g.EVENT_SCRIPT, child_wait=wait)
                self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")

    def test_child_malformed_script_blocks_parent_rescue(self):
        raw = parented_ram(g.EVENT_SCRIPT)
        self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")

    def test_parent_decoder_is_not_called_after_child_failure(self):
        raw = parented_ram(g.EVENT_SCRIPT)
        real_decoder = g.script_from_event
        calls = []

        def spy(ram, event):
            calls.append(event["address"])
            return real_decoder(ram, event)

        with mock.patch.object(d.gen5ram, "script_from_event", side_effect=spy):
            analysis = d.analyze_ram(raw)
        self.assertEqual(calls, [EVENT])
        self.assertEqual(analysis.screen.get("decode_blocker"), "SCREEN_UNPROVEN")

    def test_report_decode_failure_blocks_parent_rescue(self):
        raw = parented_ram(g.EVENT_REPORT)
        self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")

    def test_seq2_nonnull_invalid_menus_are_choice_unproven(self):
        for name, func in (("yes_no", g.EVENT_SCRIPT_YES_NO),
                           ("menu", g.EVENT_SCRIPT_MENU)):
            with self.subTest(name=name):
                raw = parented_ram(func, child_seq=2)
                if func == g.EVENT_SCRIPT_YES_NO:
                    put(raw, WORK + 8, "I", MENU)
                else:
                    put(raw, WORK, "I", CMD)
                    put(raw, CMD + 0x20, "I", COMMON)
                    put(raw, COMMON + 0x50, "I", MENU)
                self.assertDecodeBlocked(raw, "CHOICE_UNPROVEN")
        with self.subTest(name="decoder returned None"):
            raw = parented_ram(g.EVENT_SCRIPT_YES_NO, child_seq=2)
            put(raw, WORK + 8, "I", MENU)
            with mock.patch.object(d.gen5ram, "script_menu_from_event", return_value=None):
                self.assertDecodeBlocked(raw, "CHOICE_UNPROVEN")

    def test_unexpected_decoder_exception_is_screen_unproven(self):
        raw = script_ram()
        with mock.patch.object(d, "_classify_field", side_effect=RuntimeError("boom")):
            analysis = d.analyze_ram(raw)
            self.assertIn("RAM_DECODE_ERROR", analysis.guard_blockers)
            self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")

    def test_legitimate_opening_animations_remain_waitable(self):
        for name, func in (("yes_no", g.EVENT_SCRIPT_YES_NO),
                           ("menu", g.EVENT_SCRIPT_MENU)):
            for seq, nonnull in ((1, True), (2, False)):
                with self.subTest(name=name, seq=seq, nonnull=nonnull):
                    raw = parented_ram(func, child_seq=seq)
                    if nonnull:
                        if func == g.EVENT_SCRIPT_YES_NO:
                            put(raw, WORK + 8, "I", MENU)
                        else:
                            put(raw, WORK, "I", CMD)
                            put(raw, CMD + 0x20, "I", COMMON)
                            put(raw, COMMON + 0x50, "I", MENU)
                    analysis = d.analyze_ram(raw)
                    self.assertIsNone(analysis.screen.get("decode_blocker"))
                    self.assertNotIn("CHOICE_UNPROVEN", analysis.guard_blockers)
                    self.assertEqual(analysis.screen["kind"], name)
                    self.assertEqual(analysis.screen["awaiting"], "animation")
                    result = d.plan_next(fixture(raw))
                    self.assertEqual(result.intended_action, d.WAIT_30)
                    self.assertShadow(result)

    def test_parented_field_menu_valid_choice_and_opening_skip_parent_script(self):
        for state in (2, 3):
            with self.subTest(state=state):
                raw = parented_field_menu_ram(state=state)
                with mock.patch.object(d.gen5ram, "script_from_event") as parent_decoder:
                    analysis = d.analyze_ram(raw)
                    result = d.plan_next(fixture(raw))
                parent_decoder.assert_not_called()
                self.assertIsNone(analysis.screen.get("decode_blocker"))
                self.assertEqual(analysis.screen["kind"], "field_menu")
                self.assertEqual(analysis.screen["state"], state)
                if state == 3:
                    self.assertEqual(result.stop_reason, "CHOICE_REQUIRED")
                    self.assertIsNone(result.intended_action)
                else:
                    self.assertEqual(result.stop_reason, "SHADOW_MODE")
                    self.assertEqual(result.intended_action, d.WAIT_30)
                self.assertShadow(result)

    def test_missing_parented_field_menu_never_rescues_parent_script(self):
        raw = parented_ram(g.EVENT_FIELD_MENU)
        with mock.patch.object(d.gen5ram, "script_from_event") as parent_decoder:
            self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")
        parent_decoder.assert_not_called()

    def test_malformed_parented_field_menu_shapes_never_reach_parent(self):
        valid = {
            "kind": "field_menu", "state": 3, "awaiting": "choice",
            "entries": [{"id": "button:1", "index": 0, "slot": 0}], "cursor": 0,
        }
        cases = (
            ("kind", {"kind": "dialogue"}),
            ("boolean state", {"state": True}),
            ("state range", {"state": 11}),
            ("empty entries", {"entries": []}),
            ("entry shape", {"entries": [None]}),
            ("cursor range", {"cursor": 7}),
            ("choice cursor", {"cursor": None}),
            ("choice state", {"state": 2}),
            ("opening state", {"awaiting": "animation"}),
        )
        for name, changes in cases:
            with self.subTest(name=name):
                malformed = dict(valid)
                malformed.update(changes)
                raw = parented_field_menu_ram()
                with mock.patch.object(d.gen5ram, "field_menu", return_value=malformed), \
                        mock.patch.object(d.gen5ram, "script_from_event") as parent_decoder:
                    self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")
                parent_decoder.assert_not_called()

    def test_no_event_field_menu_valid_choice_and_opening(self):
        for state in (2, 3):
            with self.subTest(state=state):
                raw = base_ram()
                write_field_menu(raw, state=state)
                analysis = d.analyze_ram(raw)
                self.assertEqual(analysis.screen["kind"], "field_menu")
                self.assertEqual(analysis.screen["state"], state)
                self.assertIsNone(analysis.screen.get("decode_blocker"))
                self.assertEqual(analysis.guard_blockers, ())
                result = d.plan_next(fixture(raw))
                if state == 3:
                    self.assertEqual(result.stop_reason, "CHOICE_REQUIRED")
                    self.assertIsNone(result.intended_action)
                else:
                    self.assertEqual(result.stop_reason, "SHADOW_MODE")
                    self.assertEqual(result.intended_action, d.WAIT_30)
                self.assertShadow(result)

    def test_no_event_raw_selected_out_of_range_choice_is_screen_unproven(self):
        raw = base_ram()
        write_field_menu(raw, state=3)
        put(raw, MENU + 0x1E, "B", 1)
        put(raw, MENU + 0x1F, "B", 3)
        ram = d._ram_view(raw)
        decoded = g.field_menu(ram, g.game_system(ram))
        self.assertEqual(decoded["awaiting"], "choice")
        self.assertIsNone(decoded["cursor"])
        self.assertTrue(decoded["entries"])
        self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")

    def test_no_event_truthy_empty_animation_entries_are_screen_unproven(self):
        raw = base_ram()
        malformed = {
            "kind": "field_menu", "state": 2, "awaiting": "animation",
            "entries": [], "cursor": None,
        }
        self.assertTrue(malformed)
        with mock.patch.object(d.gen5ram, "field_menu", return_value=malformed):
            self.assertDecodeBlocked(raw, "SCREEN_UNPROVEN")


class EventChainTests(DialogTestCase):
    def assertChainBlocked(self, raw):
        analysis = d.analyze_ram(raw)
        self.assertIn("EVENT_CHAIN_UNPROVEN", analysis.guard_blockers)
        result = d.settle([fixture(raw)], maxn=3)
        self.assertEqual(result.stop_reason, "EVENT_CHAIN_UNPROVEN")
        self.assertIsNone(result.intended_action)
        self.assertIs(result.observed_overworld, False)
        self.assertShadow(result)

    def test_owner_mismatch_first_and_later_truncates_fail_closed(self):
        first = base_ram(event_func=g.EVENT_SCRIPT)
        put(first, EVENT + 16, "I", GS + 4)
        with self.subTest(name="first owner"):
            self.assertChainBlocked(first)

        later = chain_ram(2)
        put(later, CHAIN_BASE + 0x100 + 16, "I", GS + 4)
        with self.subTest(name="later owner"):
            self.assertChainBlocked(later)

    def test_broken_parent_and_broken_link_fail_closed(self):
        broken = chain_ram(2)
        put(broken, CHAIN_BASE, "I", 1)
        with self.subTest(name="invalid parent pointer"):
            self.assertChainBlocked(broken)

        raw = chain_ram(3)
        first = event_record(raw, CHAIN_BASE)
        third = event_record(raw, CHAIN_BASE + 0x200)
        with self.subTest(name="next address contradicts parent"):
            with mock.patch.object(d.gen5ram, "event_chain", return_value=[first, third]):
                self.assertChainBlocked(raw)

        second = event_record(raw, CHAIN_BASE + 0x100)
        with self.subTest(name="first address contradicts field event"):
            with mock.patch.object(d.gen5ram, "event_chain", return_value=[second]):
                self.assertChainBlocked(raw)

    def test_cycle_fails_closed(self):
        raw = chain_ram(2)
        put(raw, CHAIN_BASE + 0x100, "I", CHAIN_BASE)
        self.assertChainBlocked(raw)

    def test_invalid_first_pointer_cannot_become_overworld(self):
        raw = base_ram(main_state=1)
        put(raw, GS + g.GS_EVENT, "I", 1)
        self.assertChainBlocked(raw)

    def test_over_eight_events_fail_but_exact_eight_can_be_complete(self):
        self.assertChainBlocked(chain_ram(9))
        analysis = d.analyze_ram(chain_ram(8))
        self.assertNotIn("EVENT_CHAIN_UNPROVEN", analysis.guard_blockers)
        self.assertEqual(len(analysis.events), 8)

    def test_malformed_walker_returns_are_chain_unproven(self):
        raw = base_ram(event_func=g.EVENT_SCRIPT)
        for returned in (None, [None]):
            with self.subTest(returned=returned):
                with mock.patch.object(d.gen5ram, "event_chain", return_value=returned):
                    self.assertChainBlocked(raw)


class ReportChoiceTests(DialogTestCase):
    def test_missing_save_menu_pointer_blocks_all_printer_states(self):
        expected = {0: "printing", 1: "a", 2: "animation"}
        for printer_state, awaiting in expected.items():
            with self.subTest(printer_state=printer_state):
                raw = report_ram(seq=4, save=True, printer_state=printer_state, menu=False)
                analysis = d.analyze_ram(raw)
                self.assertEqual(analysis.screen["kind"], "save")
                self.assertEqual(analysis.screen["state"], 4)
                self.assertEqual(analysis.screen["awaiting"], awaiting)
                self.assertIn("CHOICE_UNPROVEN", analysis.guard_blockers)
                for result in (d.advance_dialogue(fixture(raw)),
                               d.settle([fixture(raw)], maxn=3)):
                    self.assertEqual(result.stop_reason, "CHOICE_UNPROVEN")
                    self.assertIsNone(result.intended_action)
                    self.assertIsNone(result.act_arguments)
                    self.assertShadow(result)

    def test_valid_save_yes_no_requires_choice_and_valid_cursor(self):
        for printer_state in (0, 1, 2):
            for cursor in (0, 1):
                with self.subTest(printer_state=printer_state, cursor=cursor):
                    raw = report_ram(
                        seq=4, save=True, printer_state=printer_state,
                        menu=True, cursor=cursor)
                    analysis = d.analyze_ram(raw)
                    self.assertNotIn("CHOICE_UNPROVEN", analysis.guard_blockers)
                    self.assertEqual(analysis.screen["awaiting"], "choice")
                    self.assertEqual(
                        [entry["id"] for entry in analysis.screen["entries"]],
                        ["option:yes", "option:no"])
                    self.assertEqual(analysis.screen["cursor"], cursor)
                    result = d.plan_next(fixture(raw))
                    self.assertEqual(result.stop_reason, "CHOICE_REQUIRED")
                    self.assertIsNone(result.intended_action)

    def test_invalid_save_cursor_is_choice_unproven(self):
        raw = report_ram(seq=4, save=True, printer_state=1, menu=True, cursor=2)
        analysis = d.analyze_ram(raw)
        self.assertIn("CHOICE_UNPROVEN", analysis.guard_blockers)
        result = d.plan_next(fixture(raw))
        self.assertEqual(result.stop_reason, "CHOICE_UNPROVEN")
        self.assertIsNone(result.intended_action)

    def test_boolean_menu_indices_and_cursor_are_invalid(self):
        screen = {
            "kind": "save", "state": 4, "awaiting": "choice", "cursor": 0,
            "entries": [
                {"id": "option:yes", "index": False},
                {"id": "option:no", "index": 1},
            ],
        }
        self.assertFalse(d._valid_report_yes_no(screen))
        screen["entries"][0]["index"] = 0
        screen["cursor"] = True
        self.assertFalse(d._valid_report_yes_no(screen))


class IteratorTests(DialogTestCase):
    def run_results(self, results, terminal=False):
        results = list(results)
        if terminal:
            results.append(screen_result(
                {"kind": "overworld", "awaiting": None, "entries": [],
                 "pages": [], "text": ""}, action=None, stop="OVERWORLD"))
        captures = [marker_fixture(index + 1) for index in range(len(results))]
        with mock.patch.object(d, "plan_next", side_effect=results):
            return d.settle(captures, maxn=len(results))

    def assertScreenChanged(self, old, new):
        result = self.run_results([old, new])
        self.assertEqual(result.stop_reason, "SCREEN_CHANGED")
        self.assertIsNone(result.intended_action)
        self.assertIsNone(result.act_arguments)
        self.assertShadow(result)

    def test_unchanged_ram_after_planned_a_is_input_not_confirmed(self):
        raw = bytes(script_ram())
        result = d.settle([fixture(raw), fixture(raw)], maxn=4)
        self.assertEqual(result.stop_reason, "INPUT_NOT_CONFIRMED")
        self.assertEqual(result.captures_used, 2)
        self.assertIsNone(result.intended_action)
        self.assertIsNone(result.act_arguments)
        self.assertShadow(result)

    def test_unrelated_byte_change_without_typed_progress_is_not_confirmed(self):
        first = script_ram()
        second = bytearray(first)
        second[-1] ^= 1
        first_signature = d.screen_signature(d.analyze_ram(first).screen)
        second_signature = d.screen_signature(d.analyze_ram(second).screen)
        self.assertEqual(first_signature, second_signature)
        self.assertNotEqual(hashlib.sha256(first).digest(), hashlib.sha256(second).digest())
        result = d.settle([fixture(first), fixture(second)], maxn=4)
        self.assertEqual(result.stop_reason, "INPUT_NOT_CONFIRMED")
        self.assertEqual(result.captures_used, 2)
        self.assertShadow(result)

    def test_script_id_regression_is_screen_changed(self):
        old = screen_result(transition_screen(script_id=7), transition_events())
        new = screen_result(transition_screen(script_id=6), transition_events())
        self.assertScreenChanged(old, new)

    def test_page_and_text_regression_are_screen_changed(self):
        cases = (
            ("short", transition_screen(pages=["one", "two"], text="one\ntwo"),
             transition_screen(pages=["one"], text="one")),
            ("replacement", transition_screen(pages=["one"], text="one"),
             transition_screen(pages=["two"], text="two")),
            ("text", transition_screen(pages=[], text="abc"),
             transition_screen(pages=[], text="ab")),
        )
        for name, old_screen, new_screen in cases:
            with self.subTest(name=name):
                old = screen_result(old_screen, transition_events())
                new = screen_result(new_screen, transition_events())
                self.assertScreenChanged(old, new)

    def test_printer_cursor_and_numeric_state_regression_are_screen_changed(self):
        old_screen = transition_screen()
        new_screen = copy.deepcopy(old_screen)
        new_screen["print_state"]["cursor"] = 9
        old = screen_result(old_screen, transition_events())
        new = screen_result(new_screen, transition_events())
        self.assertEqual(old.signature, new.signature)
        with self.subTest(name="printer cursor"):
            self.assertScreenChanged(old, new)

        with self.subTest(name="numeric state"):
            old = screen_result(transition_screen(state=2), transition_events())
            new = screen_result(transition_screen(state=1), transition_events())
            self.assertScreenChanged(old, new)
        with self.subTest(name="boolean state"):
            old = screen_result(transition_screen(state=1), transition_events())
            new = screen_result(transition_screen(state=True), transition_events())
            self.assertScreenChanged(old, new)

    def test_raw_report_printer_state_regression_states_15_and_16(self):
        for old_seq, new_seq in ((15, 15), (16, 16), (15, 16)):
            with self.subTest(old_seq=old_seq, new_seq=new_seq):
                old_raw = report_ram(seq=old_seq, printer_state=1)
                new_raw = report_ram(seq=new_seq, printer_state=0)
                old_plan = d.plan_next(fixture(old_raw))
                new_plan = d.plan_next(fixture(new_raw))
                self.assertEqual(old_plan.screen["kind"], "report")
                self.assertEqual(new_plan.screen["kind"], "report")
                self.assertEqual(old_plan.screen["awaiting"], "a")
                self.assertEqual(new_plan.screen["awaiting"], "a")
                result = d.settle([fixture(old_raw), fixture(new_raw)], maxn=2)
                self.assertEqual(result.stop_reason, "SCREEN_CHANGED")
                self.assertEqual(result.captures_used, 2)
                self.assertShadow(result)

    def test_printer_flags_and_wait_kind_only_changes_are_screen_changed(self):
        for name, changes in (("flags", {"flags": 1}),
                              ("wait kind", {"wait_kind": 2})):
            with self.subTest(name=name):
                old_raw = report_ram(seq=15, printer_state=1)
                new_raw = report_ram(seq=15, printer_state=1, **changes)
                old_plan = d.plan_next(fixture(old_raw))
                new_plan = d.plan_next(fixture(new_raw))
                self.assertEqual(
                    d._transition_probe(old_plan), d._transition_probe(new_plan))
                result = d.settle([fixture(old_raw), fixture(new_raw)], maxn=2)
                self.assertEqual(result.stop_reason, "SCREEN_CHANGED")
                self.assertShadow(result)

    def test_valid_raw_report_printer_forward_transition(self):
        old_raw = report_ram(seq=15, printer_state=0, printer_cursor=4)
        new_raw = report_ram(seq=16, printer_state=1, printer_cursor=5)
        old_plan = d.plan_next(fixture(old_raw))
        new_plan = d.plan_next(fixture(new_raw))
        self.assertIsNone(d._forward_transition_blocker(old_plan, new_plan))
        result = d.settle(
            [fixture(old_raw), fixture(new_raw), fixture(base_ram())], maxn=3)
        self.assertEqual(result.stop_reason, "OVERWORLD")
        self.assertIs(result.observed_overworld, True)
        self.assertEqual(result.captures_used, 3)
        self.assertShadow(result)

    def test_printer_reset_is_allowed_only_with_page_append(self):
        old_screen = transition_screen(awaiting="printing", pages=["p1"], text="p1")
        old_screen["print_state"].update(state=1, cursor=10)
        new_screen = transition_screen(
            awaiting="a", pages=["p1", "p2"], text="p1\np2")
        new_screen["print_state"].update(state=0, cursor=0)
        old = screen_result(old_screen, transition_events())
        new = screen_result(new_screen, transition_events())
        self.assertIsNone(d._forward_transition_blocker(old, new))

    def test_unexpected_identity_and_event_sequence_changes_are_screen_changed(self):
        cases = []
        cases.append(("wait", transition_screen(wait="sp"),
                      transition_screen(wait="plain"), transition_events(), transition_events()))
        cases.append(("kind", transition_screen(kind="dialogue"),
                      transition_screen(kind="save"), transition_events(), transition_events()))
        cases.append(("boolean script id", transition_screen(script_id=1),
                      transition_screen(script_id=True), transition_events(), transition_events()))
        cases.append(("event func", transition_screen(), transition_screen(),
                      transition_events(func=g.EVENT_SCRIPT),
                      transition_events(func=g.EVENT_REPORT)))
        cases.append(("event seq", transition_screen(), transition_screen(),
                      transition_events(seq=2), transition_events(seq=1)))
        for name, old_screen, new_screen, old_events, new_events in cases:
            with self.subTest(name=name):
                old = screen_result(old_screen, old_events)
                new = screen_result(new_screen, new_events)
                self.assertScreenChanged(old, new)

    def test_event_address_replacement_is_screen_changed(self):
        old_events = transition_events(address=EVENT, func=g.EVENT_SCRIPT, seq=2)
        new_events = transition_events(address=EVENT + 0x100, func=g.EVENT_SCRIPT, seq=2)
        self.assertEqual(old_events[0]["func"], new_events[0]["func"])
        self.assertEqual(old_events[0]["seq"], new_events[0]["seq"])
        self.assertNotEqual(old_events[0]["address"], new_events[0]["address"])
        old = screen_result(transition_screen(), old_events)
        new = screen_result(transition_screen(), new_events)
        self.assertEqual(old.signature, new.signature)
        self.assertScreenChanged(old, new)

    def test_awaiting_entry_and_decoder_regressions_are_screen_changed(self):
        for name, old_awaiting, new_awaiting in (
                ("a to printing", "a", "printing"),
                ("a to animation", "a", "animation"),
                ("printing to animation", "printing", "animation")):
            with self.subTest(name=name):
                old = screen_result(
                    transition_screen(awaiting=old_awaiting), transition_events())
                action = d.PRESS_A if new_awaiting in ("printing", "a") else d.WAIT_30
                new = screen_result(
                    transition_screen(awaiting=new_awaiting), transition_events(), action=action)
                self.assertScreenChanged(old, new)

        with self.subTest(name="text entries"):
            old = screen_result(transition_screen(entries=[]), transition_events())
            new = screen_result(
                transition_screen(entries=[{"id": "unexpected"}]), transition_events())
            self.assertScreenChanged(old, new)

        with self.subTest(name="decoder disappearance"):
            old = screen_result(transition_screen(), transition_events())
            new = screen_result(
                {"kind": "unknown", "awaiting": None, "entries": [],
                 "decode_blocker": "SCREEN_UNPROVEN"},
                action=None, stop="SCREEN_UNPROVEN", blockers=("SCREEN_UNPROVEN",))
            self.assertScreenChanged(old, new)

    def test_valid_forward_transitions_and_terminal_progress(self):
        old_screen = transition_screen(
            awaiting="printing", state=1, pages=["p1"], text="p1")
        old_screen["print_state"].update(state=0, cursor=10)
        new_screen = transition_screen(
            awaiting="a", state=2, pages=["p1", "p2"], text="p1\np2")
        new_screen["print_state"].update(state=1, cursor=0)
        old = screen_result(old_screen, transition_events())
        new = screen_result(new_screen, transition_events())
        result = self.run_results([old, new], terminal=True)
        self.assertEqual(result.stop_reason, "OVERWORLD")
        self.assertIs(result.observed_overworld, True)
        self.assertEqual(result.captures_used, 3)
        self.assertShadow(result)

        direct_cases = []
        old_screen = transition_screen(awaiting="printing")
        new_screen = copy.deepcopy(old_screen)
        new_screen["print_state"]["cursor"] = 11
        direct_cases.append(("printing to printing", old_screen, new_screen))
        old_screen = transition_screen(awaiting="a")
        new_screen = copy.deepcopy(old_screen)
        new_screen["print_state"]["cursor"] = 11
        direct_cases.append(("a to a", old_screen, new_screen))
        for name, awaiting in (("animation to animation", "animation"),
                               ("animation to printing", "printing"),
                               ("animation to a", "a")):
            old_screen = transition_screen(awaiting="animation", state=1)
            new_screen = transition_screen(awaiting=awaiting, state=2)
            direct_cases.append((name, old_screen, new_screen))
        direct_cases.append((
            "text append", transition_screen(pages=[], text="abc"),
            transition_screen(pages=[], text="abcd")))
        for name, old_screen, new_screen in direct_cases:
            with self.subTest(name=name):
                old = screen_result(old_screen, transition_events())
                new = screen_result(new_screen, transition_events())
                self.assertIsNone(d._forward_transition_blocker(old, new))

        choice = screen_result(
            transition_screen(kind="save", awaiting="choice", entries=[
                {"id": "option:yes", "index": 0},
                {"id": "option:no", "index": 1},
            ], cursor=0), action=None, stop="CHOICE_REQUIRED")
        self.assertIsNone(d._forward_transition_blocker(old, choice))
        self.assertShadow(choice)

    def test_wait_then_a_reaches_observed_overworld_without_success(self):
        first = script_ram(g.WAIT_TALK_CLOSE)
        second = script_ram(g.WAIT_SP)
        self.assertNotEqual(
            d.screen_signature(d.analyze_ram(first).screen),
            d.screen_signature(d.analyze_ram(second).screen))
        result = d.settle(
            [fixture(first), fixture(second), fixture(base_ram())], maxn=5)
        self.assertEqual(result.stop_reason, "OVERWORLD")
        self.assertIs(result.observed_overworld, True)
        self.assertEqual(result.captures_used, 3)
        self.assertShadow(result)

    def test_explicit_cap_sequence_end_and_empty_shadow_errors(self):
        raw = fixture(script_ram())
        capped = d.advance([raw], maxn=1)
        self.assertEqual(capped.stop_reason, "CAP_LIMIT")
        self.assertEqual(capped.captures_used, 1)
        self.assertIsNone(capped.intended_action)

        ended = d.advance([raw], maxn=2)
        self.assertEqual(ended.stop_reason, "CAPTURE_SEQUENCE_ENDED")
        self.assertEqual(ended.captures_used, 1)

        empty = d.advance([], maxn=2)
        self.assertEqual(empty.stop_reason, "SHADOW_MODE")
        self.assertEqual(empty.captures_used, 0)

        zero = d.advance([raw], maxn=0)
        self.assertEqual(zero.stop_reason, "CAP_LIMIT")
        self.assertEqual(zero.captures_used, 0)
        for result in (capped, ended, empty, zero):
            self.assertIs(result.observed_overworld, False)
            self.assertShadow(result)

    def test_terminal_choice_does_not_consume_another_capture(self):
        def captures():
            yield fixture(menu_ram("yes_no"))
            raise AssertionError("iterator consumed past CHOICE_REQUIRED")

        result = d.settle(captures(), maxn=5)
        self.assertEqual(result.stop_reason, "CHOICE_REQUIRED")
        self.assertEqual(result.captures_used, 1)

    def test_validated_continuity_reaches_observed_overworld(self):
        first, _transport = validated_capture(
            script_ram(), seq=10, input_seq=4, status_frame_count=1010)
        second, _transport = validated_capture(
            base_ram(), seq=11, input_seq=4, status_frame_count=1011)
        result = d.settle([first, second], maxn=3)
        self.assertEqual(result.stop_reason, "OVERWORLD")
        self.assertIs(result.observed_overworld, True)
        self.assertEqual(result.captures_used, 2)
        self.assertShadow(result)

    def test_validated_continuity_regressions_block_before_terminal(self):
        cases = (
            ("run", "run-b", 11, 4, 1011, 0, 0, "RUN_ID_MISMATCH"),
            ("reset", RUN_ID, 11, 4, 1011, 1, 0, "RESET_SEQUENCE"),
            ("load", RUN_ID, 11, 4, 1011, 0, 1, "LOAD_STATE_SEQUENCE"),
            ("status", RUN_ID, 11, 4, 1009, 0, 0, "STATUS_SEQUENCE"),
            ("capture", RUN_ID, 10, 4, 1011, 0, 0, "CAPTURE_SEQUENCE"),
            ("input", RUN_ID, 11, 3, 1011, 0, 0, "INPUT_SEQUENCE"),
        )
        for name, run_id, seq, input_seq, status, reset, load, code in cases:
            with self.subTest(name=name):
                first, _transport = validated_capture(
                    script_ram(), seq=10, input_seq=4, status_frame_count=1010)
                second, _transport = validated_capture(
                    base_ram(), run_id=run_id, seq=seq, input_seq=input_seq,
                    status_frame_count=status, reset_seq=reset, load_state_seq=load)
                result = d.settle([first, second], maxn=3)
                self.assertEqual(result.stop_reason, code)
                self.assertIs(result.observed_overworld, False)
                self.assertIsNone(result.intended_action)
                self.assertShadow(result)

    def test_mixed_provenance_is_sequence_unproven_in_both_orders(self):
        valid, _transport = validated_capture(script_ram(), seq=1)
        raw = fixture(base_ram())
        for name, captures in (
                ("validated then raw", [valid, raw]),
                ("raw then validated", [fixture(script_ram()), valid])):
            with self.subTest(name=name):
                result = d.settle(captures, maxn=3)
                self.assertEqual(result.stop_reason, "SEQUENCE_UNPROVEN")
                self.assertIs(result.observed_overworld, False)
                self.assertShadow(result)

        with self.subTest(name="unvalidated nonfixture pair"):
            first = d.Capture(script_ram(), {}, {}, {})
            second = d.Capture(base_ram(), {}, {}, {})
            result = d.settle([first, second], maxn=3)
            self.assertEqual(result.stop_reason, "SEQUENCE_UNPROVEN")
            self.assertShadow(result)

    def test_validated_terminal_capture_is_revalidated(self):
        capture, _transport = validated_capture(base_ram(), seq=1)
        capture.envelope["status_frame_count"] += 1
        result = d.settle([capture], maxn=2)
        self.assertEqual(result.stop_reason, "ENDPOINT_MISMATCH")
        self.assertIs(result.observed_overworld, False)
        self.assertIsNone(result.intended_action)
        self.assertShadow(result)

    def test_no_act_or_input_is_ever_called(self):
        capture, transport = validated_capture(script_ram())
        with mock.patch.object(d, "act", create=True) as act:
            d.build_act_arguments(capture, "action-1", d.PRESS_A, "why")
            d.advance_dialogue(fixture(script_ram()))
            d.plan_next(fixture(script_ram(g.WAIT_TALK_CLOSE)))
            d.advance([fixture(script_ram())], maxn=1)
            d.settle([fixture(script_ram()), fixture(script_ram())], maxn=3)
            act.assert_not_called()
        transport.act.assert_not_called()
        transport.send_input.assert_not_called()
        self.assertEqual(transport.read_calls, [(HEX_RAM_BASE, g.RAM_SIZE)])


FIXTURES = {
    "dialogue": "white-dialogue.bin.gz",
    "field-menu": "white-field-menu.bin.gz",
    "save-screen": "white-save-screen.bin.gz",
    "field-before": "white-field-before.bin.gz",
    "field-init": "white-field-init.bin.gz",
}
RAW_DIGESTS = {
    "dialogue": "6caa8cfa18cc5b37f93593dc7af4d6eea3f66302ff6aa270a4d008f0ee1944f1",
    "field-menu": "1690b3cb60dc89a0aa774e86c9798dfddc6ddb77481e028bdacdb3a2ff4d0021",
    "save-screen": "1d6541338e07e6a9ffdde2c95f3801cf6109d78cbf7de253eedd341bf506decd",
    "field-before": "89c25b8e54ae965762a3ffb652a24263ab5c38a55c127da5e49799493c65eda0",
    "field-init": "18a838f7a947265289263446601e8245f8a6c7d2a8dff30b6ef0a850ee28e0ad",
}


def manifest_digests():
    path = os.path.join(ROOT, "evidence", "white-dialogue-fixtures.sha256")
    with open(path, encoding="utf-8") as handle:
        rows = {}
        for line in handle:
            if line.strip():
                digest, name = line.split(None, 1)
                rows[name.strip()] = digest
        return rows


class RealFixtureTests(DialogTestCase):
    @classmethod
    def raw_fixture(cls, name):
        filename = FIXTURES[name]
        relative = "evidence/" + filename
        manifest = manifest_digests()
        expected_compressed = manifest.get(relative)
        if expected_compressed is None:
            raise AssertionError("missing packaged manifest entry: " + relative)
        path = os.path.join(ROOT, "evidence", filename)
        with open(path, "rb") as handle:
            compressed = handle.read()
        if hashlib.sha256(compressed).hexdigest() != expected_compressed:
            raise AssertionError("gzip digest mismatch: " + relative)
        raw = gzip.decompress(compressed)
        if len(raw) != g.RAM_SIZE:
            raise AssertionError("raw RAM size mismatch: " + relative)
        if hashlib.sha256(raw).hexdigest() != RAW_DIGESTS[name]:
            raise AssertionError("raw digest mismatch: " + relative)
        return raw

    def require_fixture(self, name):
        return self.raw_fixture(name)

    def test_packaged_fixture_hashes_and_manifest(self):
        manifest = manifest_digests()
        for name, filename in FIXTURES.items():
            with self.subTest(name=name):
                self.assertIn("evidence/" + filename, manifest)
                raw = self.require_fixture(name)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), RAW_DIGESTS[name])

    def test_raw_digest_is_verified_on_every_fixture_load(self):
        with mock.patch.object(gzip, "decompress", return_value=bytes(g.RAM_SIZE)):
            with self.assertRaisesRegex(AssertionError, "raw digest mismatch"):
                self.raw_fixture("dialogue")

    def test_dialogue_fixture_decodes_printing_and_plans_a(self):
        result = d.advance_dialogue(fixture(self.require_fixture("dialogue")))
        self.assertEqual(result.screen["kind"], "dialogue")
        self.assertEqual(result.screen["awaiting"], "printing")
        self.assertEqual(result.screen["script_id"], 1)
        self.assertEqual(result.screen["pages"], [
            "Watching the information changing on the\nelectric bulletin board...",
            "It makes me happy. I find it so soothing!",
        ])
        self.assertEqual(result.guard_blockers, ())
        self.assertEqual(result.intended_action, d.PRESS_A)
        self.assertIsNone(result.act_arguments)
        self.assertShadow(result)

    def test_field_menu_fixture_stops_for_choice(self):
        result = d.settle([fixture(self.require_fixture("field-menu"))], maxn=3)
        self.assertEqual(result.screen["kind"], "field_menu")
        self.assertEqual(result.screen["awaiting"], "choice")
        self.assertEqual(len(result.screen["entries"]), 7)
        self.assertEqual(result.stop_reason, "CHOICE_REQUIRED")
        self.assertIsNone(result.intended_action)

    def test_save_fixture_unknown_parent_event_blocks_early_return(self):
        analysis = d.analyze_ram(self.require_fixture("save-screen"))
        self.assertEqual(analysis.screen["kind"], "save")
        self.assertEqual(analysis.screen["awaiting"], "printing")
        self.assertIn("EVENT_UNKNOWN", analysis.guard_blockers)
        self.assertNotIn("EVENT_CHAIN_UNPROVEN", analysis.guard_blockers)
        self.assertTrue(any(event["func"] == 0x02160800 for event in analysis.events))
        result = d.advance_dialogue(fixture(self.require_fixture("save-screen")))
        self.assertEqual(result.stop_reason, "EVENT_UNKNOWN")
        self.assertIsNone(result.intended_action)
        self.assertShadow(result)

    def test_field_before_fixture_is_observed_overworld_not_success(self):
        raw = fixture(self.require_fixture("field-before"))
        analysis = d.analyze_ram(raw)
        self.assertEqual(analysis.screen["kind"], "overworld")
        self.assertEqual(analysis.guard_blockers, ())
        for result, reason in ((d.settle([raw], maxn=2), "OVERWORLD"),
                               (d.advance([raw], maxn=2), "NOT_DIALOGUE")):
            self.assertEqual(result.stop_reason, reason)
            self.assertIs(result.observed_overworld, True)
            self.assertShadow(result)

    def test_field_init_fixture_unknown_events_block(self):
        analysis = d.analyze_ram(self.require_fixture("field-init"))
        self.assertEqual(analysis.screen["kind"], "event")
        self.assertIn("EVENT_UNKNOWN", analysis.guard_blockers)
        self.assertNotIn("EVENT_CHAIN_UNPROVEN", analysis.guard_blockers)
        self.assertEqual(
            {event["func"] for event in analysis.events}, {0x020145A0, 0x02183E04})
        result = d.plan_next(fixture(self.require_fixture("field-init")))
        self.assertEqual(result.stop_reason, "EVENT_UNKNOWN")
        self.assertIsNone(result.intended_action)
        self.assertShadow(result)


if __name__ == "__main__":
    unittest.main()
