"""Offline adversarial fail-closed regressions for w5composition.

Every case here uses injected mock adapters only: no live driver, no network,
no ROM/RAM access, no build, no retry. A test passes only when production
rejects the hostile input/result before it can become success or zero-input
proof. If a case starts failing, either production regressed or the contract
moved; both are investigated, never silenced by weakening the assertion.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede every project import)

import copy
import functools
import hashlib
import types
import unittest
from unittest import mock

import w5composition as wc
import w5iteration as wi
import w5route

RAM_HASH = hashlib.sha256(b"adversarial ram").hexdigest()
FRAME_HASH = hashlib.sha256(b"adversarial frame").hexdigest()
CROSSING_KEY = (319, 0, 320, 1)

TERMINAL_FIELDS = {
    "ok", "state", "history", "counts", "caps", "input_log",
    "observed_input_log", "input_uncertain", "zero_input_proven",
}


class MockAdapterMap(dict):
    pass


def mock_adapters(optional=()):
    adapters = MockAdapterMap()
    adapters.session = mock.Mock(name="AtomicSession")
    for name in wc.ADAPTER_NAMES + tuple(optional):
        adapters[name] = types.MethodType(mock.Mock(name=name), adapters.session)
    return wc.offline_mock_adapters(adapters)


def adapter_mock(adapter):
    return adapter.__func__ if isinstance(adapter, types.MethodType) else adapter


def zero_counts():
    return {name: 0 for name in wc.COUNT_NAMES}


def success(input_log=None):
    return {
        "ok": True, "state": wi.DONE, "history": [wi.PREFLIGHT, wi.DONE],
        "counts": zero_counts(), "caps": dict(wi.DEFAULT_CAPS),
        "input_log": list(input_log or ()),
    }


def blocked_fixture(code="TEST_BLOCKED"):
    return {
        "ok": False, "state": wi.BLOCKED,
        "history": [wi.PREFLIGHT, wi.BLOCKED], "counts": zero_counts(),
        "caps": dict(wi.DEFAULT_CAPS), "input_log": [],
        "observed_input_log": [], "input_uncertain": True,
        "zero_input_proven": False, "blocker": code,
        "error": {"code": code, "message": "blocked"}, "evidence": {},
    }


def full_step(direction="right"):
    dx, dy = wi.DIRECTIONS[direction]
    start = {"zone": 319, "x": 10, "y": 10, "height": 0, "facing": direction}
    end = dict(start, x=10 + dx, y=10 + dy)
    return {
        "direction": direction, "start": start, "end": end,
        "kind": "local", "crossing": None, "crossing_evidence": None,
        "generation": 7, "plan_digest": "offline-plan", "step_index": 0,
        "evidence": {},
    }


def field_context(kind="grass", direction="right"):
    return {
        "kind": kind,
        "position": {"zone": 319, "x": 748, "y": 642, "height": 0,
                     "facing": direction},
        "direction": direction,
    }


def movement_ok(status="STEP_VERIFIED"):
    return {
        "ok": True, "status": status,
        "input_sent": True, "input_uncertain": False,
    }


def checkpoint_record(seq=3, facing="right"):
    """Independently authored arrival record (no production helper used)."""
    return {
        "attested": True, "crossing_key": CROSSING_KEY,
        "source_exit_dir": 3, "target_exit_dir": 4,
        "stage": "arrival", "checkpoint": "raw_initial",
        "expected_facing": facing, "generation": 7,
        "capture_seq": seq,
        "before_ram_sha256": RAM_HASH, "after_ram_sha256": RAM_HASH,
        "before_frame_sha256": FRAME_HASH, "after_frame_sha256": FRAME_HASH,
        "script_timing": None,
    }


def atomic_sample(seq=3, facing="right"):
    endpoint = {
        "capture_seq": seq, "frame": 100 + seq, "revision": 7,
        "ram_sha256": RAM_HASH, "frame_sha256": FRAME_HASH,
    }
    return {
        "ram": types.SimpleNamespace(sha256=RAM_HASH),
        "position": {"zone": 320, "x": 20, "y": 20, "height": 0,
                     "facing": facing},
        "generation": 7, "paused": True, "torn": False,
        "evidence": {
            "driver": "Driver.Idle", "running": False, "leaseActive": False,
            "human_input": [], "external_input": [], "reset": False,
            "loadState": False, "input_seq": 0,
            "before": copy.deepcopy(endpoint), "after": copy.deepcopy(endpoint),
        },
        "arrival_facing": checkpoint_record(seq, facing),
    }


class JournalStub:
    """Minimal journal for direct dispatcher probes; records every block."""

    def __init__(self):
        self.errors = []
        self.evidence = {}

    def capture_error(self, exc, read_only=False):
        self.errors.append(exc)


class AdversarialAssertions:
    def assertBlocked(self, result, code, caps=None):
        self.assertIsInstance(result, dict, result)
        self.assertFalse(result.get("ok"), result)
        self.assertEqual(result.get("state"), wi.BLOCKED)
        self.assertEqual(result.get("blocker"), code, result)
        error = result.get("error")
        self.assertIsInstance(error, dict, result)
        self.assertEqual(error.get("code"), code)
        self.assertIsInstance(error.get("message"), str)
        self.assertIsInstance(result.get("evidence"), dict)
        self.assertTrue(TERMINAL_FIELDS <= set(result), result)
        self.assertFalse(result.get("zero_input_proven"), result)
        if caps is not None:
            self.assertEqual(result.get("caps"), caps)
        return result

    def assertTerminalInvariants(self, result):
        """Reconcile every terminal field before trusting any return."""
        self.assertIsInstance(result, dict, result)
        self.assertTrue(TERMINAL_FIELDS <= set(result), result)
        self.assertIs(type(result["ok"]), bool, result)
        self.assertIs(type(result["input_uncertain"]), bool, result)
        self.assertIs(type(result["zero_input_proven"]), bool, result)
        self.assertIsInstance(result["observed_input_log"], list, result)
        self.assertTrue(all(type(item) is str
                            for item in result["observed_input_log"]), result)
        history = result["history"]
        if history is not None:
            self.assertIsInstance(history, list, result)
            self.assertTrue(all(type(item) is str for item in history), result)
            self.assertTrue(history, result)
            self.assertEqual(history[0], wi.PREFLIGHT, result)
            self.assertEqual(history[-1], result["state"], result)
        counts = result["counts"]
        if counts is not None:
            self.assertIsInstance(counts, dict, result)
            self.assertEqual(set(counts), set(wc.COUNT_NAMES), result)
            self.assertTrue(all(type(value) is int and value >= 0
                                for value in counts.values()), result)
        input_log = result["input_log"]
        if input_log is not None:
            self.assertIsInstance(input_log, list, result)
            self.assertTrue(all(type(item) is str for item in input_log), result)
        if result["zero_input_proven"]:
            self.assertFalse(result["input_uncertain"], result)
            self.assertEqual(result["input_log"], [], result)
            self.assertEqual(result["observed_input_log"], [], result)
            self.assertEqual(result["history"], [wi.PREFLIGHT, wi.BLOCKED], result)
            self.assertEqual(result["counts"], zero_counts(), result)
        if result["ok"]:
            self.assertEqual(result["state"], wi.DONE, result)
            self.assertFalse(result["input_uncertain"], result)
            self.assertFalse(result["zero_input_proven"], result)
        return result


class MalformedRunnerResultTests(AdversarialAssertions, unittest.TestCase):
    def test_truncated_and_non_mapping_results_block(self):
        for index, returned in enumerate((
                {"ok": True}, {"ok": False}, {"ok": "yes"}, {"ok": 1},
                {"state": wi.DONE}, None, [], (), "", 3)):
            with self.subTest(index=index, returned=returned):
                result = wc.run_once(
                    mock_adapters(), runner=lambda _exact, _caps: returned)
                self.assertBlocked(result, "RESULT_INVALID", wi.DEFAULT_CAPS)
                self.assertTerminalInvariants(result)

    def test_missing_or_nonterminal_history_blocks(self):
        mutations = (
            lambda result: result.pop("state"),
            lambda result: result.pop("history"),
            lambda result: result.update(history=[]),
            lambda result: result.update(history=[wi.PREFLIGHT]),
            lambda result: result.update(history=[wi.DONE]),
            lambda result: result.update(history=[wi.PREFLIGHT, wi.GRASS]),
            lambda result: result.update(history=[wi.PREFLIGHT, wi.DONE, wi.BLOCKED]),
            lambda result: result.update(state=wi.BLOCKED),
            lambda result: result.update(history=[wi.PREFLIGHT, wi.BLOCKED]),
            lambda result: result.update(history="PREFLIGHT,DONE"),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                returned = success(["wait"])

                def runner(exact, caps, mutate=mutate, returned=returned):
                    exact["wait"](0)
                    mutate(returned)
                    returned["caps"] = dict(caps)
                    return returned

                adapters = mock_adapters()
                adapters["wait"].__func__.return_value = movement_ok()
                result = wc.run_once(adapters, runner=runner)
                self.assertBlocked(result, "RESULT_INVALID", wi.DEFAULT_CAPS)
                self.assertTerminalInvariants(result)
                self.assertEqual(result["observed_input_log"], ["wait"])

    def test_empty_history_after_real_input_is_rejected(self):
        adapters = mock_adapters()
        adapters["wait"].__func__.return_value = movement_ok()

        def runner(exact, caps):
            exact["wait"](0)
            returned = success(["wait"])
            returned["history"] = []
            returned["caps"] = dict(caps)
            return returned

        result = wc.run_once(adapters, runner=runner)
        self.assertBlocked(result, "RESULT_INVALID", wi.DEFAULT_CAPS)
        self.assertFalse(result["zero_input_proven"])
        self.assertEqual(result["observed_input_log"], ["wait"])

    def test_false_zero_input_proof_and_contradictory_fields_block(self):
        cases = []

        def add(name, mutate, code, expected_log=None):
            cases.append((name, mutate, code, expected_log))

        add("false_zero", lambda result: result.update(zero_input_proven=True),
            "INPUT_UNCERTAIN")
        add("observed_erased", lambda result: result.update(observed_input_log=[]),
            "INPUT_UNCERTAIN")
        add("extra_input", lambda result: result.update(input_log=["wait", "wait"]),
            "INPUT_UNCERTAIN")
        add("uncertain_success", lambda result: result.update(input_uncertain=True),
            "RESULT_INVALID")
        add("partial_counts", lambda result: result.update(counts={"battle_turns": 0}),
            "RESULT_INVALID")
        add("none_counts", lambda result: result.update(counts=None), "RESULT_INVALID")
        add("wrong_caps", lambda result: result.update(caps={}), "RESULT_INVALID")
        add("bad_uncertain_type", lambda result: result.update(input_uncertain="no"),
            "RESULT_INVALID")
        add("bad_zero_type", lambda result: result.update(zero_input_proven="no"),
            "RESULT_INVALID")
        add("bad_observed", lambda result: result.update(observed_input_log="wait"),
            "RESULT_INVALID")

        for name, mutate, code, expected_log in cases:
            with self.subTest(case=name):
                adapters = mock_adapters()
                adapters["wait"].__func__.return_value = movement_ok()

                def runner(exact, caps, mutate=mutate):
                    exact["wait"](0)
                    returned = success(["wait"])
                    returned["caps"] = dict(caps)
                    mutate(returned)
                    return returned

                result = wc.run_once(adapters, runner=runner)
                self.assertBlocked(result, code, wi.DEFAULT_CAPS)
                self.assertFalse(result["zero_input_proven"])
                self.assertTerminalInvariants(result)
                if expected_log is not None:
                    self.assertEqual(result["input_log"], expected_log)

        blocked = blocked_fixture()
        blocked["zero_input_proven"] = True
        result = wc.run_once(
            mock_adapters(), runner=lambda _exact, _caps: blocked)
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertTerminalInvariants(result)

        blocked = blocked_fixture()
        blocked["observed_input_log"] = ["wait"]
        result = wc.run_once(
            mock_adapters(), runner=lambda _exact, _caps: blocked)
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertTerminalInvariants(result)

    def test_blocked_result_contradictions_block(self):
        mutations = (
            lambda result: result.update(state=wi.DONE),
            lambda result: result.update(blocker=""),
            lambda result: result.update(blocker=None),
            lambda result: result.update(error={"code": "OTHER", "message": "bad"}),
            lambda result: result.update(error={"code": result["blocker"]}),
            lambda result: result.update(history=[wi.PREFLIGHT, wi.DONE]),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                returned = blocked_fixture()
                mutate(returned)
                result = wc.run_once(
                    mock_adapters(), runner=lambda _exact, _caps, r=returned: r)
                self.assertBlocked(result, "RESULT_INVALID", wi.DEFAULT_CAPS)
                self.assertTerminalInvariants(result)


class TerminalReconciliationTests(AdversarialAssertions, unittest.TestCase):
    def test_every_terminal_return_is_reconciled(self):
        scenarios = []

        def scenario(name, adapters, runner, options=None):
            scenarios.append((name, adapters, runner, options))

        scenario("preflight_disabled", None, None)
        scenario("preflight_bad_options", mock_adapters(), None, {"bogus": 1})
        scenario("missing_adapter", MockAdapterMap(), None)

        def raising(exact, caps):
            raise RuntimeError("swallowed transport failure")

        scenario("runner_exception", mock_adapters(), raising)

        def caller_blocked(exact, caps):
            raise wc.CompositionBlocked("OWNER_BLOCKED", "owner failed closed")

        scenario("runner_blocked", mock_adapters(), caller_blocked)
        scenario("malformed", mock_adapters(), lambda exact, caps: {"ok": True})

        def false_zero(exact, caps):
            returned = success(["wait"])
            returned["zero_input_proven"] = True
            returned["caps"] = dict(caps)
            return returned

        adapters = mock_adapters()
        adapters["wait"].__func__.return_value = movement_ok()
        scenario("false_zero", adapters, false_zero)

        adapters = mock_adapters()
        adapters["wait"].__func__.return_value = movement_ok()

        def valid(exact, caps):
            exact["wait"](0)
            returned = success(["wait"])
            returned["caps"] = dict(caps)
            return returned

        scenario("valid_success", adapters, valid)

        adapters = mock_adapters(("field_step",))

        def bad_context(exact, caps):
            exact["step_once"]({"kind": "grass"})

        scenario("bad_context", adapters, bad_context)

        adapters = mock_adapters()

        def bad_movement(exact, caps):
            exact["step_once"]("right", full_step())

        scenario("bad_movement", adapters, bad_movement)

        adapters = mock_adapters(("resolve_pending",))

        def bad_resolution(exact, caps):
            exact["resolve_pending"]({})

        scenario("bad_resolution", adapters, bad_resolution)

        for name, adapters, runner, options in scenarios:
            with self.subTest(scenario=name):
                result = wc.run_once(adapters, options=options, runner=runner)
                self.assertTerminalInvariants(result)
                if result["input_uncertain"]:
                    self.assertFalse(result["zero_input_proven"])
                if result["ok"]:
                    self.assertFalse(result["zero_input_proven"])


class StepRecordDispatchTests(AdversarialAssertions, unittest.TestCase):
    def test_route_step_fields_match_w5route_before_anything_else(self):
        self.assertEqual(wc.ROUTE_STEP_FIELDS, w5route.STEP_FIELDS)

    def test_missing_any_route_step_field_blocks_before_dispatch(self):
        for field in sorted(w5route.STEP_FIELDS):
            for two_arg in (False, True):
                with self.subTest(field=field, two_arg=two_arg):
                    record = full_step()
                    del record[field]
                    adapters = mock_adapters(("field_step",))

                    def runner(exact, _caps, record=record, two_arg=two_arg):
                        if two_arg:
                            exact["step_once"](record.get("direction", "right"), record)
                        else:
                            exact["step_once"](record)

                    result = wc.run_once(adapters, runner=runner)
                    self.assertBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                    adapter_mock(adapters["step_once"]).assert_not_called()
                    adapter_mock(adapters["field_step"]).assert_not_called()
                    self.assertEqual(result["observed_input_log"], [])
                    self.assertFalse(result["zero_input_proven"])

    def test_relabeled_full_records_never_reach_field_dispatch(self):
        for kind in ("grass", "nurse_counter", "local ", "crossing ", None, 7, ""):
            for two_arg in (False, True):
                with self.subTest(kind=kind, two_arg=two_arg):
                    record = dict(full_step(), kind=kind)
                    adapters = mock_adapters(("field_step",))

                    def runner(exact, _caps, record=record, two_arg=two_arg):
                        if two_arg:
                            exact["step_once"](record["direction"], record)
                        else:
                            exact["step_once"](record)

                    result = wc.run_once(adapters, runner=runner)
                    self.assertBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                    adapter_mock(adapters["step_once"]).assert_not_called()
                    adapter_mock(adapters["field_step"]).assert_not_called()
                    self.assertEqual(result["observed_input_log"], [])

    def test_partial_fields_and_wrong_kind_block(self):
        variants = []
        for kind in ("grass", "nurse_counter", "local", "wrong", None):
            record = dict(full_step(), kind=kind)
            record.pop("evidence")
            variants.append(record)
        record = full_step()
        record["start"]["x"] = True
        variants.append(record)
        record = full_step()
        record["generation"] = "7"
        variants.append(record)

        for index, record in enumerate(variants):
            with self.subTest(index=index):
                adapters = mock_adapters(("field_step",))
                result = wc.run_once(
                    adapters,
                    runner=lambda exact, _caps, r=record: exact["step_once"](r))
                self.assertBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                adapter_mock(adapters["step_once"]).assert_not_called()
                adapter_mock(adapters["field_step"]).assert_not_called()

    def test_full_record_still_reaches_route_owner_unchanged(self):
        adapters = mock_adapters(("field_step",))
        adapters["step_once"].__func__.return_value = movement_ok()
        planned = full_step("up")

        def runner(exact, caps):
            exact["step_once"](planned)
            returned = success(["step_once"])
            returned["caps"] = dict(caps)
            return returned

        result = wc.run_once(adapters, runner=runner)
        self.assertTrue(result["ok"], result)
        self.assertTerminalInvariants(result)
        adapter_mock(adapters["step_once"]).assert_called_once_with(
            adapters.session, "up", planned)
        self.assertIs(adapter_mock(adapters["step_once"]).call_args.args[2], planned)
        adapter_mock(adapters["field_step"]).assert_not_called()
        self.assertEqual(result["observed_input_log"], ["step_once"])


class MovementResultTests(AdversarialAssertions, unittest.TestCase):
    @staticmethod
    def _cases():
        return (
            {"status": "STEP_VERIFIED", "input_sent": True, "input_uncertain": False},
            None, False, "ok", [],
            {"ok": None, "status": "STEP_VERIFIED",
             "input_sent": True, "input_uncertain": False},
            {"ok": "yes", "status": "STEP_VERIFIED",
             "input_sent": True, "input_uncertain": False},
            {"ok": 1, "status": "STEP_VERIFIED",
             "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": 7,
             "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": "STALE_STEP",
             "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": "INPUT_DISABLED",
             "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": "ARRIVAL_PENDING",
             "input_sent": True, "input_uncertain": False},
            {"ok": False, "status": "ARRIVAL_VERIFIED",
             "input_sent": True, "input_uncertain": False},
            {"ok": False, "status": "STEP_VERIFIED",
             "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": "ARRIVAL_PENDING",
             "input_sent": True, "input_uncertain": True},
        )

    def test_invalid_movement_results_fail_closed(self):
        for index, adapter_result in enumerate(self._cases()):
            with self.subTest(index=index, result=adapter_result):
                adapters = mock_adapters(("resolve_pending",))
                adapters["step_once"].__func__.return_value = adapter_result

                def runner(exact, _caps):
                    exact["step_once"]("right", full_step())

                result = wc.run_once(adapters, runner=runner)
                self.assertBlocked(result, "MOVEMENT_RESULT_INVALID", wi.DEFAULT_CAPS)
                self.assertEqual(result["observed_input_log"], ["step_once"])
                self.assertFalse(result["zero_input_proven"])
                self.assertTerminalInvariants(result)

    def test_pending_without_input_receipt_is_uncertain_not_success(self):
        """ok=None + ARRIVAL_PENDING is a pending, not a verified success."""
        pending = {
            "ok": None, "status": "ARRIVAL_PENDING",
            "generation": 7, "plan_digest": "offline-plan", "step_index": 0,
            "input_sent": False, "input_uncertain": True,
        }
        adapters = mock_adapters(("resolve_pending",))
        adapters["step_once"].__func__.return_value = pending

        def runner(exact, caps):
            exact["step_once"]("right", full_step())
            returned = success(["step_once"])
            returned["caps"] = dict(caps)
            return returned

        result = wc.run_once(adapters, runner=runner)
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["step_once"])
        self.assertFalse(result["zero_input_proven"])
        evidence = result["evidence"]
        self.assertIn(("step_once", pending), evidence["failed_adapter_results"])
        self.assertIn(("step_once", pending), evidence["uncertain_adapter_results"])
        self.assertTerminalInvariants(result)

    def test_arrival_pending_requires_resolver_even_with_ok_true(self):
        """Dispatcher-level check must not trust ok when status is pending."""
        pending = dict(movement_ok("ARRIVAL_PENDING"))
        for ok_value in (True, False, None, "yes"):
            with self.subTest(ok=ok_value):
                record = full_step()
                journal = JournalStub()
                payload = dict(pending, ok=ok_value)
                route_call = mock.Mock(return_value=payload)

                with self.assertRaises(wc.CompositionBlocked) as caught:
                    wc._step_dispatcher(
                        route_call, object(), None, False, journal)(record)
                self.assertEqual(caught.exception.code, "RESOLVE_PENDING_REQUIRED")
                self.assertTrue(journal.errors)
                self.assertEqual(journal.errors[-1].code, "RESOLVE_PENDING_REQUIRED")

    def test_resolver_does_not_excuse_bad_pending_ok(self):
        for ok_value in (True, False):
            with self.subTest(ok=ok_value):
                adapters = mock_adapters(("resolve_pending",))
                adapters["step_once"].__func__.return_value = dict(
                    movement_ok("ARRIVAL_PENDING"), ok=ok_value)

                def runner(exact, _caps):
                    exact["step_once"]("right", full_step())

                result = wc.run_once(adapters, runner=runner)
                self.assertBlocked(result, "MOVEMENT_RESULT_INVALID", wi.DEFAULT_CAPS)

    def test_valid_movement_is_not_over_blocked(self):
        adapters = mock_adapters()
        adapters["step_once"].__func__.return_value = movement_ok()

        def runner(exact, caps):
            exact["step_once"]("right", full_step())
            returned = success(["step_once"])
            returned["caps"] = dict(caps)
            return returned

        result = wc.run_once(adapters, runner=runner)
        self.assertTrue(result["ok"], result)
        self.assertTerminalInvariants(result)


class ResolverTests(AdversarialAssertions, unittest.TestCase):
    @staticmethod
    def _bad_resolutions():
        return (
            None, False, "verified", [],
            {}, {"status": "ARRIVAL_VERIFIED"},
            {"ok": None, "status": "NO_PENDING_ARRIVAL",
             "input_sent": False, "input_uncertain": False},
            {"ok": "yes", "status": "NO_PENDING_ARRIVAL",
             "input_sent": False, "input_uncertain": False},
            {"ok": 1, "status": "NO_PENDING_ARRIVAL",
             "input_sent": False, "input_uncertain": False},
            {"ok": False, "status": "ARRIVAL_VERIFIED",
             "input_sent": False, "input_uncertain": False},
        )

    def test_missing_or_non_bool_ok_yields_pending_resolution_failed(self):
        for index, resolution in enumerate(self._bad_resolutions()):
            with self.subTest(index=index, resolution=resolution):
                adapters = mock_adapters(("resolve_pending",))
                adapters["resolve_pending"].__func__.return_value = resolution

                def runner(exact, _caps, r=resolution):
                    exact["resolve_pending"](r)

                result = wc.run_once(adapters, runner=runner)
                self.assertBlocked(
                    result, "PENDING_RESOLUTION_FAILED", wi.DEFAULT_CAPS)
                self.assertIs(result["evidence"]["resolve_pending_result"], resolution)
                self.assertEqual(result["observed_input_log"], [])
                self.assertEqual(result["evidence"]["input_sent_unknown"], [])
                self.assertFalse(result["zero_input_proven"])
                self.assertTerminalInvariants(result)

    def test_failed_resolution_is_recorded_read_only(self):
        for resolution in self._bad_resolutions():
            adapters = mock_adapters(("resolve_pending",))
            adapters["resolve_pending"].__func__.return_value = resolution

            def runner(exact, _caps, r=resolution):
                exact["resolve_pending"](r)

            result = wc.run_once(adapters, runner=runner)
            self.assertBlocked(result, "PENDING_RESOLUTION_FAILED")
            evidence = result["evidence"]
            self.assertIn(("resolve_pending", resolution),
                          evidence["read_only_results"])
            self.assertEqual(evidence.get("input_sent_by_adapter", {}), {})

    def test_successful_resolution_fields_are_checked(self):
        planned = full_step("up")
        checkpoint = checkpoint_record(3)
        variants = (
            dict(status="NO_PENDING_ARRIVAL", input_sent=False, input_uncertain=False),
            dict(status="ARRIVAL_VERIFIED", input_sent=True, input_uncertain=False),
            dict(status="ARRIVAL_VERIFIED", input_sent=False, input_uncertain=True),
            dict(status="ARRIVAL_VERIFIED", input_sent=False, input_uncertain=False),
        )
        for index, extra in enumerate(variants):
            with self.subTest(index=index):
                resolution = {
                    "ok": True,
                    "generation": planned["generation"],
                    "plan_digest": planned["plan_digest"],
                    "step_index": planned["step_index"],
                    "evidence": {"capture_seq": 3, "checkpoint": checkpoint},
                }
                resolution.update(extra)
                adapters = mock_adapters(("resolve_pending",))
                adapters["atomic_read"].__func__.return_value = atomic_sample(3)
                adapters["resolve_pending"].__func__.return_value = resolution

                def runner(exact, _caps, r=resolution):
                    exact["atomic_read"]()
                    exact["resolve_pending"](r)

                result = wc.run_once(adapters, runner=runner)
                self.assertBlocked(
                    result, "PENDING_RESOLUTION_FAILED", wi.DEFAULT_CAPS)
                self.assertEqual(result["observed_input_log"], [])
                self.assertFalse(result["zero_input_proven"])

    def test_valid_pending_then_resolution_is_a_positive_control(self):
        planned = full_step("up")
        pending = {
            "ok": None, "status": "ARRIVAL_PENDING",
            "generation": planned["generation"],
            "plan_digest": planned["plan_digest"],
            "step_index": planned["step_index"],
            "input_sent": True, "input_uncertain": True,
            "evidence": {"capture_seq": 2},
        }
        checkpoint = checkpoint_record(3)
        resolution = {
            "ok": True, "status": "ARRIVAL_VERIFIED",
            "generation": planned["generation"],
            "plan_digest": planned["plan_digest"],
            "step_index": planned["step_index"],
            "input_sent": False, "input_uncertain": False,
            "evidence": {"capture_seq": 3, "checkpoint": checkpoint},
        }
        adapters = mock_adapters(("resolve_pending",))
        adapters["step_once"].__func__.return_value = pending
        adapters["atomic_read"].__func__.return_value = atomic_sample(3)
        adapters["resolve_pending"].__func__.return_value = resolution

        def runner(exact, caps):
            exact["step_once"](planned["direction"], planned)
            fresh = exact["atomic_read"]()
            exact["resolve_pending"](fresh)
            returned = success(["step_once"])
            returned["caps"] = dict(caps)
            return returned

        result = wc.run_once(adapters, runner=runner)
        self.assertTrue(result["ok"], result)
        self.assertTerminalInvariants(result)
        self.assertEqual(result["observed_input_log"], ["step_once"])
        self.assertFalse(result["zero_input_proven"])


class FieldContextTests(AdversarialAssertions, unittest.TestCase):
    def test_field_context_schema_and_direction_agreement(self):
        valid = field_context("grass")
        invalid = (
            {}, {"kind": "grass"},
            dict(valid, extra=True),
            field_context("crossing"), field_context("local"),
            field_context("GRASS"), field_context("grass", direction="sideways"),
            field_context("grass", direction=None), field_context("grass", direction=7),
            {"kind": "grass", "position": {"zone": 319}, "direction": "right"},
            {"kind": "grass", "position": dict(valid["position"], height=1),
             "direction": "right"},
            {"kind": "grass", "position": dict(valid["position"], facing="sideways"),
             "direction": "right"},
        )
        for index, context in enumerate(invalid):
            with self.subTest(index=index, context=context):
                adapters = mock_adapters(("field_step",))
                result = wc.run_once(
                    adapters,
                    runner=lambda exact, _caps, c=context: exact["field_step"](c))
                self.assertBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                adapter_mock(adapters["field_step"]).assert_not_called()
                self.assertEqual(result["observed_input_log"], [])

        adapters = mock_adapters(("field_step",))
        context = field_context("grass", "right")
        result = wc.run_once(
            adapters,
            runner=lambda exact, _caps: exact["step_once"]("left", context))
        self.assertBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
        adapter_mock(adapters["field_step"]).assert_not_called()
        self.assertEqual(result["observed_input_log"], [])

    def test_bare_field_kind_is_rejected_by_step_once(self):
        for args in (({"kind": "grass"},), ("right", {"kind": "grass"})):
            with self.subTest(args=args):
                adapters = mock_adapters(("field_step",))
                result = wc.run_once(
                    adapters,
                    runner=lambda exact, _caps, a=args: exact["step_once"](*a))
                self.assertBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                adapter_mock(adapters["field_step"]).assert_not_called()
                self.assertEqual(result["observed_input_log"], [])

    def test_missing_field_step_blocks_instead_of_claiming_zero_input(self):
        context = field_context("nurse_counter", "up")
        for args in ((context,), ("up", context)):
            with self.subTest(args=args):
                result = wc.run_once(
                    mock_adapters(),
                    runner=lambda exact, _caps, a=args: exact["step_once"](*a))
                self.assertBlocked(result, "FIELD_STEP_REQUIRED", wi.DEFAULT_CAPS)
                self.assertEqual(result["observed_input_log"], [])
                self.assertFalse(result["zero_input_proven"])

    def test_valid_context_dispatches_as_field_step_context(self):
        for direct in (False, True):
            for two_arg in (False, True):
                with self.subTest(direct=direct, two_arg=two_arg):
                    adapters = mock_adapters(("field_step",))
                    adapters["field_step"].__func__.return_value = movement_ok()
                    context = field_context("nurse_counter", "up")

                    def runner(exact, caps, context=context, direct=direct,
                               two_arg=two_arg):
                        if direct:
                            exact["field_step"](context)
                        elif two_arg:
                            exact["step_once"]("up", context)
                        else:
                            exact["step_once"](context)
                        returned = success(["field_step"])
                        returned["caps"] = dict(caps)
                        return returned

                    result = wc.run_once(adapters, runner=runner)
                    self.assertTrue(result["ok"], result)
                    self.assertTerminalInvariants(result)
                    function = adapter_mock(adapters["field_step"])
                    function.assert_called_once_with(adapters.session, context)
                    self.assertIs(function.call_args.args[1], context)
                    adapter_mock(adapters["step_once"]).assert_not_called()
                    self.assertEqual(result["observed_input_log"], ["field_step"])
                    self.assertFalse(result["zero_input_proven"])


class UncertainInputTests(AdversarialAssertions, unittest.TestCase):
    @staticmethod
    def _adapters_for_adapter_result(payload):
        adapters = mock_adapters()
        adapters["wait"].__func__.return_value = payload
        return adapters

    def _runner(self, swallow=True):
        def runner(exact, caps):
            try:
                exact["wait"](0)
            except Exception:
                if not swallow:
                    raise
            returned = success(["wait"])
            returned["caps"] = dict(caps)
            return returned
        return runner

    def test_swallowed_exception_never_returns_success_or_zero_input(self):
        adapters = self._adapters_for_adapter_result(None)
        adapters["wait"].__func__.side_effect = RuntimeError("transport exploded")

        result = wc.run_once(adapters, runner=self._runner(swallow=True))
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["wait"])
        self.assertIsInstance(result["evidence"]["exception"], RuntimeError)
        self.assertFalse(result["zero_input_proven"])
        self.assertTerminalInvariants(result)

        raised = wc.run_once(adapters, runner=self._runner(swallow=False))
        self.assertBlocked(raised, "RUNNER_ERROR", wi.DEFAULT_CAPS)
        self.assertEqual(raised["observed_input_log"], ["wait"])
        self.assertFalse(raised["zero_input_proven"])

    def test_uncertain_or_missing_receipt_never_returns_success(self):
        payloads = (
            {"ok": True, "input_sent": True, "input_uncertain": True},
            {"ok": True, "input_sent": False, "input_uncertain": False},
            {"ok": True, "input_sent": "yes", "input_uncertain": False},
            {"ok": True, "input_uncertain": False},
            {"ok": True, "status": "STEP_VERIFIED"},
        )
        for index, payload in enumerate(payloads):
            with self.subTest(index=index, payload=payload):
                adapters = self._adapters_for_adapter_result(payload)
                result = wc.run_once(adapters, runner=self._runner())
                self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                self.assertEqual(result["observed_input_log"], ["wait"])
                self.assertFalse(result["zero_input_proven"])
                self.assertTerminalInvariants(result)

    def test_success_without_observed_input_is_not_zero_input(self):
        for label, log in (("empty", []), ("claimed_wait", ["wait"]), ("null", None)):
            with self.subTest(log=label):
                returned = success()
                returned["input_log"] = log
                result = wc.run_once(
                    mock_adapters(), runner=lambda _exact, _caps, r=returned: r)
                expected = "RESULT_INVALID" if log is None else "INPUT_UNCERTAIN"
                self.assertBlocked(result, expected, wi.DEFAULT_CAPS)
                self.assertFalse(result["zero_input_proven"])
                self.assertTerminalInvariants(result)


class ProvenanceCapabilityTests(AdversarialAssertions, unittest.TestCase):
    """Capability is explicit test provenance, not delegate-behavior proof."""

    @staticmethod
    def plain_adapters(optional=()):
        issued = mock_adapters(optional)
        plain = MockAdapterMap(issued)
        plain.session = issued.session
        return plain

    def assertPreflightBlocked(self, adapters, code):
        runner = mock.Mock(name="runner")
        result = wc.run_once(adapters, runner=runner)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["blocker"], code, result)
        self.assertTrue(result["zero_input_proven"], result)
        self.assertFalse(result["input_uncertain"], result)
        self.assertEqual(result["input_log"], [])
        self.assertEqual(result["observed_input_log"], [])
        self.assertTerminalInvariants(result)
        runner.assert_not_called()
        for name, adapter in adapters.items():
            function = adapter_mock(adapter)
            if isinstance(function, mock.Mock):
                self.assertEqual(function.call_count, 0, name)
        return result

    def test_missing_capability_blocks_plain_and_delegate_wrapper_mappings(self):
        calls = []

        def delegate(*args, **kwargs):
            calls.append((args, kwargs))
            raise AssertionError("delegate must not run")
        delegate.__module__ = "w5ram"

        def closure(*args, **kwargs):
            return delegate(*args, **kwargs)

        namespace = {"delegate": delegate, "__name__": __name__}
        exec("def global_wrapper(*args, **kwargs):\n"
             "    return delegate(*args, **kwargs)\n", namespace)
        global_wrapper = namespace["global_wrapper"]

        def default_wrapper(*args, _delegate=delegate, **kwargs):
            return _delegate(*args, **kwargs)

        wrappers = {
            "plain": None,
            "closure": closure,
            "global": global_wrapper,
            "partial_closure": functools.partial(closure),
            "default_delegate": default_wrapper,
        }
        for label, wrapper in wrappers.items():
            with self.subTest(wrapper=label):
                adapters = self.plain_adapters()
                if wrapper is not None:
                    adapters["wait"] = wrapper
                self.assertPreflightBlocked(
                    adapters, wc.OFFLINE_MOCK_CAPABILITY_REQUIRED)
        self.assertEqual(calls, [])

    def test_forged_stolen_removed_and_live_enabled_capabilities_block(self):
        for label in ("forged", "stolen", "removed", "live_flag", "reused"):
            with self.subTest(capability=label):
                if label in ("removed", "live_flag", "reused"):
                    adapters = mock_adapters()
                else:
                    adapters = self.plain_adapters()
                if label == "forged":
                    setattr(adapters, wc.OFFLINE_MOCK_CAPABILITY_ATTRIBUTE, object())
                    expected = wc.OFFLINE_MOCK_CAPABILITY_INVALID
                elif label in ("stolen", "reused"):
                    other = mock_adapters()
                    capability = getattr(other, wc.OFFLINE_MOCK_CAPABILITY_ATTRIBUTE)
                    setattr(adapters, wc.OFFLINE_MOCK_CAPABILITY_ATTRIBUTE, capability)
                    expected = wc.OFFLINE_MOCK_CAPABILITY_INVALID
                elif label == "removed":
                    delattr(adapters, wc.OFFLINE_MOCK_CAPABILITY_ATTRIBUTE)
                    expected = wc.OFFLINE_MOCK_CAPABILITY_REQUIRED
                else:
                    capability = getattr(adapters, wc.OFFLINE_MOCK_CAPABILITY_ATTRIBUTE)
                    capability.live_owner_grant = True
                    expected = wc.OFFLINE_MOCK_CAPABILITY_INVALID
                self.assertPreflightBlocked(adapters, expected)

        self.assertFalse(wc.LIVE_OWNER_GRANT_ENABLED)
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.offline_mock_adapters(self.plain_adapters(), live_owner_grant=True)
        self.assertEqual(caught.exception.code, wc.LIVE_OWNER_GRANT_DISABLED)

    def test_capability_does_not_override_direct_live_module_rejection(self):
        for label, module, partial in (
                ("ram", "w5ram", False),
                ("route", "w5route", False),
                ("partial_ram", "w5ram", True)):
            for attested in (False, True):
                with self.subTest(delegate=label, attested=attested):
                    def live(*_args, **_kwargs):
                        raise AssertionError("live delegate must not run")
                    live.__module__ = module
                    adapters = mock_adapters() if attested else self.plain_adapters()
                    adapters["atomic_read"] = functools.partial(live) if partial else live
                    self.assertPreflightBlocked(adapters, wc.LIVE_DRIVER_IMPORT)

    def test_factory_capability_preserves_offline_mock_session(self):
        source = self.plain_adapters(("field_step", "resolve_pending"))
        adapters = wc.offline_mock_adapters(source)
        self.assertIsNot(adapters, source)
        self.assertIs(adapters.session, source.session)
        capability = getattr(adapters, wc.OFFLINE_MOCK_CAPABILITY_ATTRIBUTE)
        self.assertIs(capability.adapters, adapters)
        self.assertIs(capability.live_owner_grant, False)
        exact, caps = wc.compose(adapters)
        self.assertEqual(caps, wi.DEFAULT_CAPS)
        self.assertTrue(callable(exact["step_once"]))
        self.assertTrue(callable(exact["field_step"]))
        self.assertTrue(callable(exact["resolve_pending"]))
        for name, adapter in adapters.items():
            function = adapter_mock(adapter)
            if isinstance(function, mock.Mock):
                self.assertEqual(function.call_count, 0, name)
        # Attestation belongs to the returned mapping, not its source or items.
        self.assertPreflightBlocked(source, wc.OFFLINE_MOCK_CAPABILITY_REQUIRED)

    def test_test_owned_bridge_is_accepted_only_with_factory_attestation(self):
        class Bridge:
            def __init__(self):
                self.route = mock.Mock(name="offline_route")
                self.calls = []

            def step_once(self, direction, planned):
                self.calls.append((direction, planned))
                return self.route.step_once(direction, planned)

        bridge = Bridge()
        plain = MockAdapterMap()
        plain.session = bridge
        for name in wc.ADAPTER_NAMES:
            plain[name] = (bridge.step_once if name == "step_once" else
                           types.MethodType(mock.Mock(name=name), bridge))
        self.assertPreflightBlocked(plain, wc.OFFLINE_MOCK_CAPABILITY_REQUIRED)

        adapters = wc.offline_mock_adapters(plain)
        exact, _caps = wc.compose(adapters)
        self.assertIs(adapters.session, bridge)
        self.assertTrue(callable(exact["step_once"]))
        self.assertEqual(bridge.calls, [])
        bridge.route.assert_not_called()


if __name__ == "__main__":
    unittest.main()
