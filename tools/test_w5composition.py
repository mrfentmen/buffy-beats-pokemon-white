"""Offline composition tests with mock adapters and fake owner captures/transport."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede every project import)

import ast
import copy
import dataclasses
import functools
import hashlib
from pathlib import Path
import types
from types import SimpleNamespace
import unittest
from unittest import mock

import g5battlekind
import g5rom
import w5atomic
import w5composition as wc
import w5facing
import w5iteration as wi
import w5fight
import w5nav
import w5route
import test_w5atomic as atomic_fixtures
import test_w5iteration as iteration_fixtures
import test_w5fight as fight_fixtures
import test_w5route as route_fixtures


class MockAdapterMap(dict):
    pass


def mock_adapters(optional=()):
    adapters = MockAdapterMap()
    adapters.session = mock.Mock(name="AtomicSession")
    for name in wc.ADAPTER_NAMES + tuple(optional):
        adapters[name] = types.MethodType(mock.Mock(name=name), adapters.session)
    return wc.offline_mock_adapters(adapters)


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


def field_context(kind, direction=None, position=None):
    direction = direction or ("up" if kind == "nurse_counter" else "right")
    if position is None:
        if kind == "nurse_counter":
            position = {"zone": 398, "x": 7, "y": 12, "height": 0,
                        "facing": direction}
        else:
            position = {"zone": 319, "x": 748, "y": 642, "height": 0,
                        "facing": direction}
    return {"kind": kind, "position": copy.deepcopy(position), "direction": direction}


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


class CompositionAssertions:
    def assertRootBlocked(self, result, code, caps=None):
        self.assertFalse(result["ok"], result)
        self.assertTrue({
            "ok", "state", "history", "counts", "caps", "input_log",
            "observed_input_log", "input_uncertain", "zero_input_proven",
            "blocker", "error", "evidence",
        } <= set(result))
        self.assertEqual(result["state"], wi.BLOCKED)
        self.assertEqual(result["blocker"], code)
        self.assertEqual(result["error"]["code"], code)
        self.assertIsInstance(result["error"]["message"], str)
        self.assertIsInstance(result["evidence"], dict)
        if result["input_uncertain"]:
            self.assertFalse(result["zero_input_proven"])
        else:
            self.assertEqual(result["history"], [wi.PREFLIGHT, wi.BLOCKED])
            self.assertEqual(result["counts"], {name: 0 for name in wc.COUNT_NAMES})
            self.assertEqual(result["input_log"], [])
            self.assertTrue(result["zero_input_proven"])
        if caps is not None:
            self.assertEqual(result["caps"], caps)

    def assertNoAdapterCalls(self, adapters):
        for name, adapter in adapters.items():
            function = adapter_mock(adapter)
            if isinstance(function, mock.Mock):
                self.assertEqual(function.call_count, 0, name)


class DisabledCompositionTests(CompositionAssertions, unittest.TestCase):
    def test_default_is_disabled_before_runner_or_any_adapter_call(self):
        self.assertFalse(wc.PRODUCTION_INPUT_ENABLED)
        runner = mock.Mock(name="runner")
        result = wc.run_once(runner=runner)
        self.assertRootBlocked(result, wc.PRODUCTION_DISABLED, wi.DEFAULT_CAPS)
        runner.assert_not_called()
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.compose()
        self.assertEqual(caught.exception.code, wc.PRODUCTION_DISABLED)

    def test_blocked_results_are_complete_and_independent(self):
        first = wc.blocked_result("FIRST", "first failure", {"cap": 1},
                                  input_log=[], input_uncertain=False)
        second = wc.blocked_result("SECOND", "second failure", {"cap": 2},
                                   input_log=[], input_uncertain=False)
        self.assertRootBlocked(first, "FIRST", {"cap": 1})
        first["counts"]["grass_steps"] = 99
        first["caps"]["cap"] = 99
        first["error"]["message"] = "changed"
        self.assertRootBlocked(second, "SECOND", {"cap": 2})
        self.assertEqual(second["counts"]["grass_steps"], 0)
        self.assertEqual(second["error"]["message"], "second failure")

    def test_blocked_result_needs_both_logs_empty_for_zero_input_proof(self):
        blocked = wc.blocked_result(
            "TEST_BLOCKED", "blocked", caps={}, input_log=[],
            input_uncertain=False, observed_input_log=["fight"])
        self.assertFalse(blocked["zero_input_proven"])
        self.assertFalse(blocked["input_uncertain"])
        self.assertEqual(blocked["observed_input_log"], ["fight"])
        preflight = wc.blocked_result(
            "PREFLIGHT", "blocked", caps={}, input_log=[], input_uncertain=False)
        self.assertTrue(preflight["zero_input_proven"])


class AdapterValidationTests(CompositionAssertions, unittest.TestCase):
    def test_every_missing_or_noncallable_adapter_blocks_before_runner(self):
        for index, name in enumerate(wc.ADAPTER_NAMES):
            with self.subTest(adapter=name):
                adapters = mock_adapters()
                if index % 2:
                    adapters.pop(name)
                else:
                    adapters[name] = None
                runner = mock.Mock(name="runner")
                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "ADAPTER_MISSING")
                runner.assert_not_called()
                self.assertNoAdapterCalls(adapters)
        runner = mock.Mock(name="runner")
        self.assertRootBlocked(wc.run_once([], runner=runner), "ADAPTER_MISSING")
        runner.assert_not_called()

    def test_extra_adapter_is_rejected_before_reads_or_input(self):
        adapters = mock_adapters()
        adapters["run"] = mock.Mock(name="run")
        runner = mock.Mock(name="runner")
        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "ADAPTER_UNSUPPORTED")
        runner.assert_not_called()
        self.assertNoAdapterCalls(adapters)

    def test_live_driver_provenance_is_rejected_before_runner(self):
        for module in sorted(wc.LIVE_DRIVER_MODULES):
            with self.subTest(module=module):
                def live(*_args, **_kwargs):
                    raise AssertionError("live adapter called")
                live.__module__ = module
                adapters = mock_adapters()
                adapters["atomic_read"] = live
                runner = mock.Mock(name="runner")
                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, wc.LIVE_DRIVER_IMPORT)
                runner.assert_not_called()
                self.assertNoAdapterCalls(adapters)

    def test_partial_and_live_runner_cannot_bypass_provenance_validation(self):
        def live(*_args, **_kwargs):
            raise AssertionError("live callable called")
        live.__module__ = "w5route"
        adapters = mock_adapters()
        adapters["plan_route"] = functools.partial(live)
        runner = mock.Mock(name="runner")
        self.assertRootBlocked(
            wc.run_once(adapters, runner=runner), wc.LIVE_DRIVER_IMPORT)
        runner.assert_not_called()
        self.assertNoAdapterCalls(adapters)

        adapters = mock_adapters()
        live.__module__ = "w5fight"
        self.assertRootBlocked(
            wc.run_once(adapters, runner=live), wc.LIVE_DRIVER_IMPORT)
        self.assertNoAdapterCalls(adapters)

    def test_root_import_surface_excludes_live_and_active_adapters(self):
        tree = ast.parse(Path(wc.__file__).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".", 1)[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".", 1)[0])
        self.assertTrue(imported.isdisjoint(wc.LIVE_DRIVER_MODULES), imported)
        self.assertTrue(wc.ACTIVE_ADAPTER_MODULES <= wc.LIVE_DRIVER_MODULES)
        self.assertIn("w5iteration", imported)
        self.assertIn("w5facing", imported)
        for name in wc.ACTIVE_ADAPTER_MODULES:
            self.assertNotIn(name, wc.__dict__)


class OptionalAdapterValidationTests(CompositionAssertions, unittest.TestCase):
    def test_optional_ports_are_exact_wrapped_and_called_by_no_one_at_compose(self):
        adapters = mock_adapters(wc.OPTIONAL_ADAPTER_NAMES)
        exact, _caps = wc.compose(adapters)
        self.assertEqual(tuple(exact), wc.ADAPTER_NAMES + wc.OPTIONAL_ADAPTER_NAMES)
        self.assertIs(exact["field_step"].__wrapped__, adapters["field_step"])
        self.assertIs(exact["resolve_pending"].__wrapped__, adapters["resolve_pending"])
        self.assertIs(exact["step_once"].__wrapped__, adapters["step_once"])
        self.assertNoAdapterCalls(adapters)

    def test_optional_ports_reject_bad_type_provenance_and_session(self):
        for name in wc.OPTIONAL_ADAPTER_NAMES:
            with self.subTest(name=name, case="noncallable"):
                adapters = mock_adapters()
                adapters[name] = None
                runner = mock.Mock(name="runner")
                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "ADAPTER_MISSING")
                runner.assert_not_called()
            with self.subTest(name=name, case="live"):
                def live(*_args, **_kwargs):
                    raise AssertionError("live optional adapter called")
                live.__module__ = "w5route"
                adapters = mock_adapters()
                adapters[name] = live
                runner = mock.Mock(name="runner")
                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, wc.LIVE_DRIVER_IMPORT)
                runner.assert_not_called()
            with self.subTest(name=name, case="session"):
                adapters = mock_adapters((name,))
                other = mock.Mock(name="OtherSession")
                adapters[name] = types.MethodType(mock.Mock(name="other." + name), other)
                runner = mock.Mock(name="runner")
                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "SESSION_IDENTITY_MISMATCH")
                runner.assert_not_called()
                self.assertNoAdapterCalls(adapters)


class OptionValidationTests(CompositionAssertions, unittest.TestCase):
    def test_compose_returns_exact_copy_and_full_caps(self):
        adapters = mock_adapters()
        exact, caps = wc.compose(adapters, {"max_grass_steps": 0, "wait_frames": 30})
        self.assertIsNot(exact, adapters)
        self.assertEqual(tuple(exact), wc.ADAPTER_NAMES)
        self.assertEqual(set(exact), set(wc.ADAPTER_NAMES))
        for name in wc.ADAPTER_NAMES:
            if name == "clock":
                self.assertIs(exact[name], adapters[name])
            else:
                self.assertIs(exact[name].__wrapped__, adapters[name])
        self.assertEqual(caps["max_grass_steps"], 0)
        self.assertEqual(caps["wait_frames"], 30)
        self.assertEqual(caps["max_battle_turns"], wi.DEFAULT_CAPS["max_battle_turns"])
        self.assertEqual(caps["timeout_seconds"], wi.CAP_LIMITS["timeout_seconds"])
        self.assertNoAdapterCalls(adapters)

    def test_run_passes_validated_full_caps_once_without_mutating_options(self):
        adapters = mock_adapters()
        adapters["wait"].__func__.return_value = {
            "ok": True, "input_sent": True, "input_uncertain": False,
        }
        options = {"max_grass_steps": 0, "max_battle_turns": 2}

        def run(exact, caps):
            exact["wait"](0)
            outcome = success(["wait"])
            outcome["caps"] = dict(caps)
            return outcome

        runner = mock.Mock(name="runner", side_effect=run)
        result = wc.run_once(adapters, options, runner=runner)
        self.assertTrue(result["ok"], result)
        runner.assert_called_once()
        exact, caps = runner.call_args.args
        self.assertEqual(tuple(exact), wc.ADAPTER_NAMES)
        self.assertEqual(caps, dict(wi.DEFAULT_CAPS, max_grass_steps=0, max_battle_turns=2))
        self.assertEqual(options, {"max_grass_steps": 0, "max_battle_turns": 2})
        self.assertIsNot(caps, options)
        adapters["wait"].__func__.assert_called_once_with(adapters.session, 0)

    def test_unknown_bad_types_and_every_cap_boundary_block_before_runner(self):
        cases = [[], {"unknown": 1}, {"wait_frames": 1.5}, {"timeout_seconds": 0}]
        for name, limit in wi.CAP_LIMITS.items():
            cases.extend(({name: -1}, {name: limit + 1}, {name: True}))
        for options in cases:
            with self.subTest(options=options):
                adapters = mock_adapters()
                runner = mock.Mock(name="runner")
                result = wc.run_once(adapters, options, runner=runner)
                self.assertRootBlocked(result, "INVALID_CONFIG", {})
                runner.assert_not_called()
                self.assertNoAdapterCalls(adapters)


class RunnerContractTests(CompositionAssertions, unittest.TestCase):
    def test_default_runner_is_the_offline_iteration_machine(self):
        adapters = mock_adapters()
        adapters["wait"].__func__.return_value = {
            "ok": True, "input_sent": True, "input_uncertain": False,
        }

        def run(exact, caps):
            exact["wait"](0)
            outcome = success(["wait"])
            outcome["caps"] = dict(caps)
            return outcome

        with mock.patch.object(wc.wi, "run_iteration", side_effect=run) as runner:
            result = wc.run_once(adapters, {"max_grass_steps": 1})
        self.assertTrue(result["ok"], result)
        runner.assert_called_once()
        self.assertEqual(runner.call_args.args[1]["max_grass_steps"], 1)
        adapters["wait"].__func__.assert_called_once_with(adapters.session, 0)

    def test_blocked_runner_result_is_returned_without_retry(self):
        blocked = wc.blocked_result("STEP_NOT_CONFIRMED", "failed", wi.DEFAULT_CAPS)
        runner = mock.Mock(name="runner", return_value=blocked)
        adapters = mock_adapters()
        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "STEP_NOT_CONFIRMED")
        self.assertTrue(result["input_uncertain"])
        self.assertIs(result["evidence"]["runner_evidence"], blocked["evidence"])
        runner.assert_called_once()
        self.assertNoAdapterCalls(adapters)

    def test_failed_input_is_not_retried_by_the_root(self):
        adapters = mock_adapters()
        adapters["step_once"].__func__.return_value = {
            "ok": False, "status": "STEP_NOT_CONFIRMED",
            "input_sent": True, "input_uncertain": False,
        }

        def runner(exact, caps):
            exact["step_once"]("up", full_step("up"))
            return wc.blocked_result(
                "STEP_NOT_CONFIRMED", "failed", caps,
                observed_input_log=list(exact.state.observed_input_log))

        wrapped = mock.Mock(name="runner", side_effect=runner)
        result = wc.run_once(adapters, runner=wrapped)
        self.assertRootBlocked(result, "STEP_NOT_CONFIRMED", wi.DEFAULT_CAPS)
        wrapped.assert_called_once()
        adapters["step_once"].__func__.assert_called_once_with(
            adapters.session, "up", full_step("up"))
        for name, adapter in adapters.items():
            if name != "step_once":
                adapter_mock(adapter).assert_not_called()

    def test_swallowed_fight_error_cannot_return_success(self):
        adapters = mock_adapters()
        error = w5fight.FightError(
            "TRANSPORT_TOUCH_FAILED", "swallowed by custom runner",
            {"battle_id": (1, 2, 3), "generation": 7,
             "decision_signature": "signature-1"}, input_sent=True)
        adapters["fight"].__func__.side_effect = error
        returned = success()

        def runner(exact, _caps):
            try:
                exact["fight"]("move:0")
            except w5fight.FightError as caught:
                self.assertIs(caught, error)
            return returned

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertIsNone(result["input_log"])
        self.assertEqual(result["observed_input_log"], ["fight"])
        self.assertIs(result["evidence"]["exception"], error)
        self.assertIs(result["evidence"]["runner_result"], returned)
        self.assertTrue(result["evidence"]["input_sent"])

    def test_failed_or_uncertain_adapter_result_cannot_return_success(self):
        cases = (
            ({"ok": False, "input_sent": True}, "failed_adapter_results"),
            ({"ok": True, "input_sent": True, "input_uncertain": True},
             "uncertain_adapter_results"),
        )
        for adapter_result, evidence_name in cases:
            with self.subTest(evidence_name=evidence_name):
                adapters = mock_adapters()
                adapters["step_once"].__func__.side_effect = [
                    adapter_result, {"ok": True, "input_sent": True},
                ]

                def runner(exact, _caps):
                    exact["step_once"]("right", full_step("right"))
                    exact["step_once"]("left", full_step("left"))
                    return success()

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                retained = result["evidence"][evidence_name]
                self.assertEqual(len(retained), 1)
                self.assertIs(retained[0][1], adapter_result)
                self.assertEqual(result["evidence"]["input_sent_unknown"], [])
                self.assertEqual(result["observed_input_log"], ["step_once", "step_once"])

    def test_observed_input_without_receipt_cannot_return_success(self):
        adapters = mock_adapters()
        adapters["step_once"].__func__.side_effect = [
            {"ok": True}, {"ok": True, "input_sent": True},
        ]

        def runner(exact, _caps):
            exact["step_once"]("right", full_step("right"))
            exact["step_once"]("left", full_step("left"))
            return success()

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["step_once", "step_once"])
        self.assertEqual(result["evidence"]["input_sent_unknown"], ["step_once"])
        self.assertEqual(result["evidence"]["input_receipt_log"], [
            {"adapter": "step_once", "receipt_known": False, "input_sent": None},
            {"adapter": "step_once", "receipt_known": True, "input_sent": True},
        ])
        self.assertIsNone(result["input_log"])

    def test_runner_exception_and_malformed_results_are_not_retried(self):
        adapters = mock_adapters()
        runner = mock.Mock(name="runner", side_effect=RuntimeError("boom"))
        self.assertRootBlocked(wc.run_once(adapters, runner=runner), "RUNNER_ERROR")
        runner.assert_called_once()
        self.assertNoAdapterCalls(adapters)

        for returned in (None, {}, {"ok": "yes"}, {"ok": 1}):
            with self.subTest(returned=returned):
                adapters = mock_adapters()
                runner = mock.Mock(name="runner", return_value=returned)
                self.assertRootBlocked(wc.run_once(adapters, runner=runner), "RESULT_INVALID")
                runner.assert_called_once()
                self.assertNoAdapterCalls(adapters)

    def test_one_mock_session_can_share_future_read_and_input_ports(self):
        adapters = mock_adapters()
        plan_route = mock.Mock(name="offline.plan_route")
        adapters["plan_route"] = plan_route
        adapters["fight"].__func__.return_value = {
            "ok": True, "status": "confirmed", "input_sent": True,
            "touch_count": 1, "journal": ("entry",),
        }
        captured = {}

        def runner(exact, _caps):
            captured.update(exact)
            exact["fight"]("move:0")
            outcome = success()
            outcome["input_log"] = ["fight"]
            return outcome

        wrapped = mock.Mock(name="runner", side_effect=runner)
        result = wc.run_once(adapters, runner=wrapped)
        self.assertTrue(result["ok"], result)
        wrapped.assert_called_once()
        self.assertIs(captured["atomic_read"].__wrapped__.__self__, adapters.session)
        self.assertIs(captured["fight"].__wrapped__.__self__, adapters.session)
        self.assertIs(captured["step_once"].__wrapped__.__self__, adapters.session)
        self.assertIs(captured["plan_route"].__wrapped__, plan_route)
        adapters["fight"].__func__.assert_called_once_with(adapters.session, "move:0")
        plan_route.assert_not_called()

    def test_route_and_fight_session_mismatch_blocks_before_runner(self):
        adapters = mock_adapters()
        other = mock.Mock(name="OtherSession")
        adapters["fight"] = types.MethodType(mock.Mock(name="other.fight"), other)
        runner = mock.Mock(name="runner")
        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "SESSION_IDENTITY_MISMATCH")
        runner.assert_not_called()
        self.assertNoAdapterCalls(adapters)


RAM_HASH = hashlib.sha256(b"composition ram").hexdigest()
FRAME_HASH = hashlib.sha256(b"composition frame").hexdigest()
PLAN_HASH = hashlib.sha256(b"composition plan").hexdigest()
COLLISION_HASH = hashlib.sha256(b"composition collision").hexdigest()
MODEL_HASH = hashlib.sha256(b"composition models").hexdigest()
OTHER_HASH = hashlib.sha256(b"other evidence").hexdigest()
OTHER_FRAME_HASH = hashlib.sha256(b"other frame evidence").hexdigest()
FIRST_KEY = (319, 0, 320, 1)


def evidence_position(zone, x, y, facing):
    return {"zone": zone, "x": x, "y": y, "height": 0, "facing": facing}


def script_timing(key, facing):
    """Independent test authorization; production never creates this record."""
    return {
        "authorized": True, "script_id": 9100, "timing": "after_field_init",
        "crossing_key": key, "expected_facing": facing,
    }


def arrival_evidence(key=FIRST_KEY, checkpoint="raw_initial", facing=None,
                     seq=1, generation=7, stage="arrival",
                     ram_hash=RAM_HASH, frame_hash=FRAME_HASH):
    raw = iteration_fixtures.RAW_RECORD_FIXTURES[key]
    facing = raw[3] if facing is None else facing
    return {
        "attested": True, "crossing_key": key,
        "source_exit_dir": raw[0], "target_exit_dir": raw[1],
        "stage": stage, "checkpoint": checkpoint, "expected_facing": facing,
        "generation": generation, "capture_seq": seq,
        "before_ram_sha256": ram_hash, "after_ram_sha256": ram_hash,
        "before_frame_sha256": frame_hash, "after_frame_sha256": frame_hash,
        "script_timing": script_timing(key, facing) if checkpoint == "post_script" else None,
    }


def capture_evidence(seq=1, input_seq=0, ram_hash=RAM_HASH, frame_hash=FRAME_HASH):
    endpoint = {
        "capture_seq": seq, "frame": 100 + seq, "revision": 7,
        "ram_sha256": ram_hash, "frame_sha256": frame_hash,
    }
    return {
        "driver": "Driver.Idle", "running": False, "leaseActive": False,
        "human_input": [], "external_input": [], "reset": False, "loadState": False,
        "input_seq": input_seq,
        "before": copy.deepcopy(endpoint), "after": copy.deepcopy(endpoint),
    }


def atomic_sample(position=None, arrival=None, seq=1, generation=7, input_seq=0,
                  ram_hash=RAM_HASH, frame_hash=FRAME_HASH):
    sample = {
        "ram": SimpleNamespace(sha256=ram_hash),
        "position": copy.deepcopy(position or evidence_position(319, 10, 10, "right")),
        "generation": generation, "paused": True, "torn": False,
        "evidence": capture_evidence(seq, input_seq, ram_hash, frame_hash),
    }
    if arrival is not None:
        sample["arrival_facing"] = arrival
    return sample


def route_plan(key=FIRST_KEY, checkpoint="raw_initial", facing=None):
    raw = iteration_fixtures.RAW_RECORD_FIXTURES[key]
    approach = raw[2]
    facing = raw[3] if facing is None else facing
    start = evidence_position(key[0], 10, 10, approach)
    end = evidence_position(key[2], 20, 20, facing)
    dx, dy = wi.DIRECTIONS[approach]
    timing = script_timing(key, facing) if checkpoint == "post_script" else None
    arrival = {
        "kind": "grid", "zone_id": key[2], "tile": (20, 20), "height": 0,
        "facing": facing, "facing_source": checkpoint,
    }
    if timing is not None:
        arrival["script_timing"] = timing
    crossing = {
        "verified": True,
        "source_zone": key[0], "connect_index": key[1],
        "target_zone": key[2], "target_exit": key[3],
        "source_exit_dir": raw[0], "target_exit_dir": raw[1],
        "approach_tile": (10, 10), "step_tile": (10 + dx, 10 + dy),
        "facing": approach, "arrival": arrival,
    }
    return {
        "verified": True, "generation": 7, "plan_digest": PLAN_HASH,
        "zone_path": [key[0], key[2]],
        "steps": [{
            "direction": approach, "start": start, "end": end, "crossing": crossing,
            "generation": 7, "plan_digest": PLAN_HASH, "step_index": 0,
            "evidence": {
                "collision": {"blocked_sha256": COLLISION_HASH},
                "models": {"records_sha256": MODEL_HASH},
            },
        }],
    }


class EvidenceValidationTests(CompositionAssertions, unittest.TestCase):
    def test_plan_and_sample_objects_pass_through_by_identity(self):
        plan = route_plan()
        arrival = arrival_evidence()
        sample = atomic_sample(evidence_position(320, 20, 20, "right"), arrival)
        plan_before, sample_before = copy.deepcopy(plan), copy.deepcopy(sample)
        self.assertIs(wc.validate_route_plan(plan), plan)
        self.assertIs(wc.validate_atomic_sample(sample), sample)
        self.assertEqual(plan, plan_before)
        self.assertEqual(sample, sample_before)

        adapters = mock_adapters()
        adapters["plan_route"].__func__.return_value = plan
        adapters["atomic_read"].__func__.return_value = sample
        exact, _caps = wc.compose(adapters)
        self.assertIs(exact["plan_route"](plan["steps"][0]["start"], plan["steps"][0]["end"]), plan)
        self.assertIs(exact["atomic_read"](), sample)
        self.assertIs(exact["plan_route"].__wrapped__, adapters["plan_route"])
        self.assertIs(exact["atomic_read"].__wrapped__, adapters["atomic_read"])

    def test_all_six_raw_initial_records_validate_unchanged(self):
        self.assertEqual(len(wi.RAW_FACING_ORACLE), 6)
        for key in wi.RAW_FACING_ORACLE:
            with self.subTest(key=key):
                raw = iteration_fixtures.RAW_RECORD_FIXTURES[key]
                plan = route_plan(key)
                arrival = arrival_evidence(key)
                sample = atomic_sample(evidence_position(key[2], 20, 20, raw[3]), arrival)
                self.assertIs(wc.validate_route_plan(plan), plan)
                self.assertIs(wc.validate_atomic_sample(sample), sample)
                self.assertEqual(plan["steps"][0]["crossing"]["arrival"]["facing_source"],
                                 "raw_initial")

    def test_post_script_requires_independent_authorization(self):
        key = FIRST_KEY
        plan = route_plan(key, "post_script", "up")
        arrival = arrival_evidence(key, "post_script", "up")
        sample = atomic_sample(evidence_position(key[2], 20, 20, "up"), arrival)
        self.assertIs(wc.validate_route_plan(plan), plan)
        self.assertIs(wc.validate_atomic_sample(sample), sample)

        for defect in ("missing", "unauthorized", "early", "wrong_key"):
            with self.subTest(defect=defect):
                changed = route_plan(key, "post_script", "up")
                arrival = changed["steps"][0]["crossing"]["arrival"]
                if defect == "missing":
                    arrival.pop("script_timing")
                elif defect == "unauthorized":
                    arrival["script_timing"]["authorized"] = False
                elif defect == "early":
                    arrival["script_timing"]["timing"] = "before_field_init"
                else:
                    arrival["script_timing"]["crossing_key"] = (398, 0, 397, 0)
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    wc.validate_route_plan(changed)
                self.assertEqual(caught.exception.code, "ARRIVAL_FACING_UNPROVEN")
                if defect == "missing":
                    self.assertNotIn("script_timing", arrival)

    def test_missing_and_contradictory_facing_fields_block(self):
        cases = []

        def missing(sample):
            sample["arrival_facing"] = None
            return sample, "ARRIVAL_FACING_UNPROVEN"
        cases.append(missing)

        def wrong_key(sample):
            sample["arrival_facing"]["crossing_key"] = (398, 0, 397, 0)
            return sample, "FACING_ORACLE_MISMATCH"
        cases.append(wrong_key)

        def missing_raw(sample):
            sample["arrival_facing"]["source_exit_dir"] = None
            return sample, "RAW_EXIT_DIR_UNSUPPORTED"
        cases.append(missing_raw)

        def wrong_stage(sample):
            sample["arrival_facing"]["stage"] = "post_script"
            return sample, "ARRIVAL_FACING_UNPROVEN"
        cases.append(wrong_stage)

        def wrong_facing(sample):
            sample["arrival_facing"]["expected_facing"] = "left"
            return sample, "ROUTE_FACING_MISMATCH"
        cases.append(wrong_facing)

        def wrong_generation(sample):
            sample["arrival_facing"]["generation"] += 1
            return sample, "GENERATION_EVIDENCE_INVALID"
        cases.append(wrong_generation)

        def wrong_capture(sample):
            sample["arrival_facing"]["capture_seq"] += 1
            return sample, "CAPTURE_SEQUENCE"
        cases.append(wrong_capture)

        def wrong_ram_hash(sample):
            sample["arrival_facing"]["before_ram_sha256"] = OTHER_HASH
            return sample, "RAM_HASH_MISMATCH"
        cases.append(wrong_ram_hash)

        def wrong_frame_hash(sample):
            sample["arrival_facing"]["after_frame_sha256"] = OTHER_FRAME_HASH
            return sample, "FRAME_HASH_MISMATCH"
        cases.append(wrong_frame_hash)

        def missing_timing(sample):
            sample["arrival_facing"]["checkpoint"] = "post_script"
            return sample, "ARRIVAL_FACING_UNPROVEN"
        cases.append(missing_timing)

        for edit in cases:
            with self.subTest(edit=edit.__name__):
                sample = atomic_sample(
                    evidence_position(320, 20, 20, "right"), arrival_evidence())
                changed, code = edit(sample)
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    wc.validate_atomic_sample(changed, require_arrival_facing=True)
                self.assertEqual(caught.exception.code, code)

    def test_zone_change_requires_fresh_checkpoint_and_capture_sequence(self):
        adapters = mock_adapters()
        first = atomic_sample(evidence_position(319, 10, 10, "right"), seq=1)
        missing = atomic_sample(evidence_position(320, 20, 20, "right"), seq=2)
        adapters["atomic_read"].__func__.side_effect = [first, missing]
        exact, _caps = wc.compose(adapters)
        self.assertIs(exact["atomic_read"](), first)
        with self.assertRaises(wc.CompositionBlocked) as caught:
            exact["atomic_read"]()
        self.assertEqual(caught.exception.code, "ARRIVAL_FACING_UNPROVEN")
        self.assertEqual(adapters["atomic_read"].__func__.call_count, 2)

        adapters = mock_adapters()
        stale = atomic_sample(
            evidence_position(320, 20, 20, "right"), arrival_evidence(seq=1), seq=1)
        adapters["atomic_read"].__func__.side_effect = [first, stale]
        exact, _caps = wc.compose(adapters)
        exact["atomic_read"]()
        with self.assertRaises(wc.CompositionBlocked) as caught:
            exact["atomic_read"]()
        self.assertEqual(caught.exception.code, "CAPTURE_SEQUENCE")

    def test_every_shared_fresh_field_is_required_and_current(self):
        position = evidence_position(320, 20, 20, "right")
        for field in w5facing.FRESH_FIELDS:
            with self.subTest(field=field, case="missing"):
                sample = atomic_sample(position, arrival_evidence())
                del sample["arrival_facing"][field]
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    wc.validate_atomic_sample(sample)
                self.assertIn(field, str(caught.exception))
            with self.subTest(field=field, case="mismatch"):
                sample = atomic_sample(position, arrival_evidence())
                if field == "capture_seq":
                    sample["arrival_facing"][field] = 2
                    code = "CAPTURE_SEQUENCE"
                elif "ram_sha256" in field:
                    sample["arrival_facing"][field] = OTHER_HASH
                    code = "RAM_HASH_MISMATCH"
                else:
                    sample["arrival_facing"][field] = OTHER_FRAME_HASH
                    code = "FRAME_HASH_MISMATCH"
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    wc.validate_atomic_sample(sample)
                self.assertEqual(caught.exception.code, code)

    def test_schema_aliases_do_not_replace_shared_fresh_fields(self):
        position = evidence_position(320, 20, 20, "right")
        for field, alias, code in (
            ("before_ram_sha256", "ram_sha256", "RAM_HASH_MISMATCH"),
            ("before_frame_sha256", "frame_sha256", "FRAME_HASH_MISMATCH"),
        ):
            with self.subTest(alias=alias):
                arrival = arrival_evidence()
                del arrival[field]
                arrival[alias] = RAM_HASH if "ram_sha256" in alias else FRAME_HASH
                sample = atomic_sample(position, arrival)
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    wc.validate_atomic_sample(sample)
                self.assertEqual(caught.exception.code, code)

    def test_increasing_captures_keep_identity_but_not_capture_digest(self):
        position = evidence_position(320, 20, 20, "right")
        first = atomic_sample(position, arrival_evidence(seq=1), seq=1)
        second = atomic_sample(
            position,
            arrival_evidence(seq=2, ram_hash=OTHER_HASH, frame_hash=OTHER_FRAME_HASH),
            seq=2, input_seq=1, ram_hash=OTHER_HASH, frame_hash=OTHER_FRAME_HASH)
        repeated = copy.deepcopy(second)
        adapters = mock_adapters()
        adapters["atomic_read"].__func__.side_effect = [first, second, repeated]
        exact, _caps = wc.compose(adapters)
        self.assertIs(exact["atomic_read"](), first)
        self.assertIs(exact["atomic_read"](), second)
        self.assertEqual(
            w5facing.identity_digest(first["arrival_facing"]),
            w5facing.identity_digest(second["arrival_facing"]))
        self.assertNotEqual(
            w5facing.capture_digest(first["arrival_facing"]),
            w5facing.capture_digest(second["arrival_facing"]))
        with self.assertRaises(wc.CompositionBlocked) as caught:
            exact["atomic_read"]()
        self.assertEqual(caught.exception.code, "CAPTURE_SEQUENCE")

    def test_same_zone_identity_changes_block_across_reads(self):
        for mutation in ("stage", "script_timing"):
            with self.subTest(mutation=mutation):
                checkpoint = "post_script" if mutation == "script_timing" else "raw_initial"
                facing = "up" if checkpoint == "post_script" else "right"
                position = evidence_position(320, 20, 20, facing)
                first_arrival = arrival_evidence(FIRST_KEY, checkpoint, facing, seq=1)
                second_arrival = arrival_evidence(FIRST_KEY, checkpoint, facing, seq=2)
                if mutation == "stage":
                    second_arrival["stage"] = "final_return"
                else:
                    second_arrival["script_timing"]["script_id"] = 9101
                first = atomic_sample(position, first_arrival, seq=1)
                second = atomic_sample(position, second_arrival, seq=2)
                adapters = mock_adapters()
                adapters["atomic_read"].__func__.side_effect = [first, second]
                exact, _caps = wc.compose(adapters)
                exact["atomic_read"]()
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    exact["atomic_read"]()
                self.assertEqual(caught.exception.code, "FACING_IDENTITY_CHANGED")

    def test_bool_generation_tamper_cannot_pass_same_zone_identity_check(self):
        position = evidence_position(320, 20, 20, "right")
        first = atomic_sample(position, arrival_evidence(seq=1), seq=1)
        first["generation"] = 1
        first["arrival_facing"]["generation"] = 1
        wc.validate_atomic_sample(first)
        previous_position = first["position"]
        previous_identity = w5facing.facing_identity(first["arrival_facing"])

        second = atomic_sample(position, arrival_evidence(seq=2), seq=2)
        second["generation"] = 1
        second["arrival_facing"]["generation"] = True  # True == 1, wrong type

        self.assertEqual(w5facing.facing_identity(second["arrival_facing"]),
                         previous_identity)
        self.assertNotEqual(w5facing.identity_digest(second["arrival_facing"]),
                            w5facing.identity_digest(first["arrival_facing"]))
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.validate_atomic_sample(
                second, previous_position=previous_position,
                previous_capture_seq=1, previous_input_seq=0,
                previous_facing_identity=previous_identity)
        self.assertIn(caught.exception.code,
                      ("GENERATION_EVIDENCE_INVALID", "FACING_IDENTITY_CHANGED",
                       "ARRIVAL_FACING_UNPROVEN"))

    def test_coherent_raw_flip_still_fails_the_independent_oracle(self):
        plan = route_plan()
        step = plan["steps"][0]
        crossing = step["crossing"]
        crossing["source_exit_dir"] = 1
        crossing["target_exit_dir"] = 1
        crossing["facing"] = "down"
        crossing["step_tile"] = (10, 9)
        step["direction"] = "down"
        step["end"]["facing"] = "up"
        crossing["arrival"]["facing"] = "up"
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.validate_route_plan(plan)
        self.assertEqual(caught.exception.code, "FACING_ORACLE_MISMATCH")


class ArrivalCrosscheckTests(CompositionAssertions, unittest.TestCase):
    """Captured S and route-provider P must be the same full capture."""

    def _run_pair(self, captured, provider, *, include_captured=True,
                  status="ARRIVAL_VERIFIED", swallow=True, provider_error=None,
                  owner_journal=None, runner_block=False):
        reference = captured if isinstance(captured, dict) else provider
        if not isinstance(reference, dict):
            reference = arrival_evidence(checkpoint="post_script", facing="up")
        key = tuple(reference["crossing_key"])
        position = evidence_position(
            key[2], 20, 20, reference.get("expected_facing", "up"))
        sample = atomic_sample(
            position, captured if include_captured else None,
            seq=reference["capture_seq"], generation=reference["generation"],
            ram_hash=reference["before_ram_sha256"],
            frame_hash=reference["before_frame_sha256"])
        adapters = mock_adapters()
        if owner_journal is not None:
            adapters.session.journal = owner_journal
        adapters["atomic_read"].__func__.return_value = sample
        provider_result = {
            "ok": True, "input_sent": True,
            "evidence": {"checkpoint": provider},
        }
        if status is not None:
            provider_result["status"] = status
        if provider_error is None:
            adapters["step_once"].__func__.return_value = provider_result
        else:
            adapters["step_once"].__func__.side_effect = provider_error
        observed = {"provider_result": provider_result}

        def runner(exact, _caps):
            exact["atomic_read"]()
            try:
                observed["result"] = exact["step_once"]("up", full_step("up"))
            except Exception as exc:
                observed["exception"] = exc
                if not swallow:
                    raise
            if runner_block:
                return wc.blocked_result(
                    "RUNNER_BLOCK", "runner replaced the composition blocker", wi.DEFAULT_CAPS,
                    observed_input_log=list(exact.state.observed_input_log))
            outcome = success()
            outcome["input_log"] = ["step_once"]
            return outcome

        result = wc.run_once(adapters, runner=runner)
        adapters["step_once"].__func__.assert_called_once_with(
            adapters.session, "up", full_step("up"))
        return result, observed, sample, adapters

    def assertMismatchEvidence(self, result, observed, captured, provider):
        evidence = result["evidence"]
        comparison = evidence["arrival_crosscheck"]
        self.assertIs(comparison["captured_arrival_facing"], captured)
        self.assertIs(comparison["route_provider_facing"], provider)
        self.assertIs(evidence["captured_arrival_facing"], captured)
        self.assertIs(evidence["route_provider_facing"], provider)
        self.assertIs(evidence["adapter_result"], observed["provider_result"])
        self.assertTrue(evidence["input_sent"])
        self.assertTrue(evidence["input_sent_by_adapter"]["step_once"])
        self.assertNotIn("step_once", evidence["input_sent_unknown"])
        self.assertIsNone(result["input_log"])
        self.assertEqual(result["observed_input_log"], ["step_once"])
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        return comparison

    def test_same_order_list_and_tuple_records_pass_unchanged(self):
        for captured_type, provider_type in ((list, tuple), (tuple, list)):
            for status in ("ARRIVAL_VERIFIED", None):
                with self.subTest(captured_type=captured_type,
                                  provider_type=provider_type, status=status):
                    captured = arrival_evidence(
                        checkpoint="post_script", facing="up", seq=3)
                    provider = copy.deepcopy(captured)
                    for record, container in ((captured, captured_type),
                                              (provider, provider_type)):
                        record["crossing_key"] = container(record["crossing_key"])
                        record["script_timing"]["crossing_key"] = container(
                            record["script_timing"]["crossing_key"])
                    self.assertEqual(w5facing.facing_identity(captured),
                                     w5facing.facing_identity(provider))
                    self.assertEqual(w5facing.capture_digest(captured),
                                     w5facing.capture_digest(provider))
                    result, observed, sample, _adapters = self._run_pair(
                        captured, provider, status=status)
                    self.assertTrue(result["ok"], result)
                    self.assertIs(sample["arrival_facing"], captured)
                    self.assertIs(observed["result"], observed["provider_result"])
                    self.assertIs(observed["result"]["evidence"]["checkpoint"], provider)
                    self.assertIsInstance(captured["crossing_key"], captured_type)
                    self.assertIsInstance(provider["crossing_key"], provider_type)
                    self.assertEqual(result["input_log"], ["step_once"])

    def test_order_rotation_blocks_with_both_records_and_input_receipt(self):
        for swallow in (True, False):
            with self.subTest(swallow=swallow):
                captured = arrival_evidence(
                    checkpoint="post_script", facing="up", seq=4)
                provider = copy.deepcopy(captured)
                key = provider["crossing_key"]
                rotated = key[1:] + key[:1]
                provider["crossing_key"] = rotated
                provider["script_timing"]["crossing_key"] = rotated
                self.assertNotEqual(w5facing.facing_identity(captured),
                                    w5facing.facing_identity(provider))
                self.assertNotEqual(w5facing.capture_digest(captured),
                                    w5facing.capture_digest(provider))
                result, observed, _sample, _adapters = self._run_pair(
                    captured, provider, swallow=swallow)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                comparison = self.assertMismatchEvidence(
                    result, observed, captured, provider)
                self.assertFalse(comparison["identity_equal"])
                self.assertFalse(comparison["capture_digest_equal"])
                self.assertIsInstance(observed["exception"], wc.CompositionBlocked)
                self.assertEqual(observed["exception"].code, "INPUT_UNCERTAIN")

    def test_runner_cannot_replace_the_mismatch_blocker(self):
        captured = arrival_evidence(checkpoint="post_script", facing="up", seq=4)
        provider = copy.deepcopy(captured)
        provider["capture_seq"] += 1
        result, observed, _sample, _adapters = self._run_pair(
            captured, provider, runner_block=True)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        comparison = self.assertMismatchEvidence(result, observed, captured, provider)
        self.assertTrue(comparison["identity_equal"])
        self.assertFalse(comparison["capture_digest_equal"])
        self.assertEqual(result["evidence"]["runner_error"]["code"], "RUNNER_BLOCK")
        self.assertIsInstance(observed["exception"], wc.CompositionBlocked)
        self.assertEqual(observed["exception"].code, "INPUT_UNCERTAIN")

    def test_same_script_id_capture_and_identity_decoys_block(self):
        cases = ("capture_only", "identity")
        for decoy in cases:
            with self.subTest(decoy=decoy):
                captured = arrival_evidence(
                    checkpoint="post_script", facing="up", seq=5)
                provider = copy.deepcopy(captured)
                if decoy == "capture_only":
                    provider["capture_seq"] += 1
                else:
                    provider["stage"] = "final_return"
                self.assertEqual(captured["script_timing"]["script_id"],
                                 provider["script_timing"]["script_id"])
                result, observed, _sample, _adapters = self._run_pair(captured, provider)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                comparison = self.assertMismatchEvidence(
                    result, observed, captured, provider)
                self.assertEqual(comparison["identity_equal"], decoy == "capture_only")
                self.assertFalse(comparison["capture_digest_equal"])

    def test_missing_captured_or_provider_record_blocks_before_success(self):
        for missing in ("captured", "provider"):
            with self.subTest(missing=missing):
                captured = arrival_evidence(
                    checkpoint="post_script", facing="up", seq=6)
                provider = copy.deepcopy(captured)
                result, observed, _sample, _adapters = self._run_pair(
                    captured, None if missing == "provider" else provider,
                    include_captured=missing != "captured",
                    status="ARRIVAL_VERIFIED")
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                expected_captured = None if missing == "captured" else captured
                expected_provider = None if missing == "provider" else provider
                comparison = self.assertMismatchEvidence(
                    result, observed, expected_captured, expected_provider)
                self.assertFalse(comparison["identity_equal"])
                self.assertFalse(comparison["capture_digest_equal"])

    def test_provider_exception_preserves_input_journal_and_both_evidence_sources(self):
        captured = arrival_evidence(checkpoint="post_script", facing="up", seq=7)
        provider = copy.deepcopy(captured)
        error = w5fight.FightError(
            "ROUTE_TRANSPORT_FAILED", "fake provider transport failed",
            {"checkpoint": provider, "arrival_facing": provider,
             "battle_id": (1, 2, 3), "generation": 7,
             "journal": ("entry-1",), "decision_signatures": ("signature-1",)},
            input_sent=True)
        owner_journal = SimpleNamespace(entries=("entry-1",))
        result, observed, sample, _adapters = self._run_pair(
            captured, provider, provider_error=error, swallow=True,
            owner_journal=owner_journal)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertIs(observed["exception"], error)
        evidence = result["evidence"]
        self.assertIs(evidence["exception"], error)
        self.assertIs(evidence["atomic_sample"], sample)
        self.assertIs(sample["arrival_facing"], captured)
        self.assertIs(evidence["facing_checkpoint"], provider)
        self.assertTrue(evidence["input_sent"])
        self.assertTrue(evidence["input_sent_by_adapter"]["step_once"])
        self.assertEqual(evidence["battle_id"], (1, 2, 3))
        self.assertEqual(evidence["generation"], 7)
        self.assertIs(evidence["journal_owner"], owner_journal)
        self.assertEqual(evidence["journal"], ("entry-1",))
        self.assertEqual(evidence["decision_signatures"], ("signature-1",))
        self.assertIsNone(result["input_log"])
        self.assertFalse(result["zero_input_proven"])


class ExceptionEvidenceTests(CompositionAssertions, unittest.TestCase):
    def test_transport_exception_preserves_evidence_and_uncertainty(self):
        adapters = mock_adapters()
        checkpoint = arrival_evidence()
        journal = SimpleNamespace(entries=("entry-1",))
        adapters.session.journal = journal
        error = w5fight.FightError(
            "TRANSPORT_READ_FAILED", "fake read failed after input",
            {"battle_id": (1, 2, 3), "generation": 7,
             "decision_signatures": ("signature-0", "signature-1"),
             "arrival_facing": checkpoint, "journal_entry": "entry-1"},
            input_sent=True)
        adapters["fight"].__func__.side_effect = error

        def runner(exact, _caps):
            exact["fight"]("move:0")

        wrapped = mock.Mock(name="runner", side_effect=runner)
        result = wc.run_once(adapters, runner=wrapped)
        self.assertRootBlocked(result, "RUNNER_ERROR")
        self.assertIsNone(result["input_log"])
        self.assertIsNone(result["counts"])
        self.assertIsNone(result["history"])
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        self.assertEqual(result["observed_input_log"], ["fight"])
        evidence = result["evidence"]
        self.assertIs(evidence["exception"], error)
        self.assertIs(evidence["journal_owner"], journal)
        self.assertEqual(evidence["journal"], ("entry-1",))
        self.assertIs(evidence["facing_checkpoint"], checkpoint)
        self.assertTrue(evidence["input_sent"])
        self.assertEqual(evidence["battle_id"], (1, 2, 3))
        self.assertEqual(evidence["generation"], 7)
        self.assertEqual(evidence["decision_signatures"],
                         ("signature-0", "signature-1"))
        self.assertTrue(evidence["input_sent_by_adapter"]["fight"])
        wrapped.assert_called_once()

    def test_blocked_result_preserves_machine_log_and_checkpoint(self):
        adapters = mock_adapters()
        checkpoint = arrival_evidence()
        adapters.session.arrival_facing = checkpoint
        adapters["fight"].__func__.return_value = {
            "ok": False, "input_sent": True, "battle_id": (1, 2, 3),
            "generation": 7, "decision_signature": "signature-1",
        }

        def runner(exact, _caps):
            exact["fight"]("move:0")
            return {
                "ok": False, "state": wi.BLOCKED,
                "history": [wi.PREFLIGHT, wi.BATTLE, wi.BLOCKED],
                "counts": dict(zero_counts(), battle_turns=1), "caps": dict(wi.DEFAULT_CAPS),
                "input_log": ["fight"], "blocker": "INPUT_FAILED",
                "error": {"code": "INPUT_FAILED", "message": "failed"},
            }

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "INPUT_FAILED")
        self.assertEqual(result["input_log"], ["fight"])
        self.assertEqual(result["counts"], dict(zero_counts(), battle_turns=1))
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        self.assertIs(result["evidence"]["facing_checkpoint"], checkpoint)
        self.assertTrue(result["evidence"]["input_sent"])
        self.assertEqual(result["evidence"]["decision_signature"], "signature-1")

    def test_route_block_preserves_nested_checkpoint_and_crossing_evidence(self):
        adapters = mock_adapters()
        checkpoint = arrival_evidence()
        crossing_evidence = {"key": FIRST_KEY, "facing_source": "raw_initial"}
        adapters["step_once"].__func__.return_value = {
            "ok": False, "input_sent": True, "generation": 7,
            "evidence": {"checkpoint": checkpoint,
                         "crossing_evidence": crossing_evidence},
        }

        def runner(exact, _caps):
            exact["step_once"]("right", full_step("right"))
            return {
                "ok": False, "state": wi.BLOCKED,
                "history": [wi.PREFLIGHT, wi.RETURN, wi.BLOCKED],
                "counts": dict(zero_counts(), route_steps=1),
                "caps": dict(wi.DEFAULT_CAPS), "input_log": ["step_once"],
                "blocker": "STEP_NOT_CONFIRMED",
                "error": {"code": "STEP_NOT_CONFIRMED", "message": "failed"},
            }

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "STEP_NOT_CONFIRMED")
        self.assertEqual(result["input_log"], ["step_once"])
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        self.assertIs(result["evidence"]["facing_checkpoint"], checkpoint)
        self.assertIs(result["evidence"]["crossing_evidence"], crossing_evidence)
        self.assertTrue(result["evidence"]["input_sent"])

    def test_runner_failure_without_observed_input_is_still_uncertain(self):
        adapters = mock_adapters()
        runner = mock.Mock(name="runner", side_effect=RuntimeError("before input"))
        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "RUNNER_ERROR")
        self.assertEqual(result["observed_input_log"], [])
        self.assertIsNone(result["input_log"])
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        self.assertNoAdapterCalls(adapters)


class RouteSession:
    """Test-owned provenance bridge; production owner modules remain rejected."""

    def __init__(self, route):
        self.route = route
        self.calls = []
        self.journal = SimpleNamespace(entries=())

    def step_once(self, direction, planned):
        self.calls.append((direction, planned))
        return self.route.step_once(direction, planned)

    def resolve_pending(self, sample):
        return self.route.resolve_pending(sample)


class StepDispatchTests(CompositionAssertions, unittest.TestCase):
    def _route_adapters(self, session):
        adapters = MockAdapterMap()
        adapters.session = session
        for name in wc.ADAPTER_NAMES:
            if name == "step_once":
                adapters[name] = session.step_once
            else:
                adapters[name] = types.MethodType(mock.Mock(name=name), session)
        adapters["resolve_pending"] = session.resolve_pending
        return wc.offline_mock_adapters(adapters)

    def _pending_adapters(self, with_resolver=True):
        optional = ("resolve_pending",) if with_resolver else ()
        adapters = mock_adapters(optional)
        planned = full_step("up")
        pending = {
            "ok": None, "status": "ARRIVAL_PENDING",
            "generation": planned["generation"],
            "plan_digest": planned["plan_digest"],
            "step_index": planned["step_index"],
            "input_sent": True, "input_uncertain": True,
            "evidence": {"capture_seq": 2},
        }
        adapters["step_once"].__func__.return_value = pending
        return adapters, planned, pending

    def _pending_sample(self, seq=3):
        checkpoint = arrival_evidence(
            checkpoint="post_script", facing="up", seq=seq)
        sample = atomic_sample(
            evidence_position(320, 20, 20, "up"), checkpoint, seq=seq)
        return sample, checkpoint

    def _resolution(self, planned, checkpoint, seq=3):
        return {
            "ok": True, "status": "ARRIVAL_VERIFIED",
            "generation": planned["generation"],
            "plan_digest": planned["plan_digest"],
            "step_index": planned["step_index"],
            "input_sent": False, "input_uncertain": False,
            "evidence": {"capture_seq": seq, "checkpoint": checkpoint},
        }

    def test_full_record_route_step_reaches_actual_owner_unchanged(self):
        planned = route_fixtures.local_step()
        pre = route_fixtures.make_sample(planned["start"], seq=1, ram_byte=1)
        post = route_fixtures.make_sample(planned["end"], seq=2, ram_byte=2)
        capture = mock.Mock(side_effect=[pre, post])
        press = mock.Mock(name="offline.press")
        route = w5route.RouteAdapter(
            press=press, capture=capture, models=lambda zone: [],
            arrival_facing=route_fixtures.SampleFacingProvider())
        route_fixtures.activate(route, planned)
        session = RouteSession(route)
        adapters = self._route_adapters(session)
        observed = {}

        def runner(exact, _caps):
            observed["exact"] = exact
            observed["result"] = exact["step_once"](planned["direction"], planned)
            outcome = success()
            outcome["input_log"] = ["step_once"]
            return outcome

        result = wc.run_once(adapters, runner=runner)
        self.assertTrue(result["ok"], result)
        self.assertEqual(observed["result"]["status"], "STEP_VERIFIED")
        self.assertTrue(observed["result"]["input_sent"])
        self.assertIs(session.calls[0][1], planned)
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(observed["exact"].state.observed_input_log, ["step_once"])

    def test_single_full_record_dispatches_without_copy(self):
        adapters = mock_adapters()
        planned = full_step("right")
        adapters["step_once"].__func__.return_value = {
            "ok": True, "status": "STEP_VERIFIED", "input_sent": True,
        }

        def runner(exact, _caps):
            exact["step_once"](planned)
            outcome = success()
            outcome["input_log"] = ["step_once"]
            return outcome

        result = wc.run_once(adapters, runner=runner)
        self.assertTrue(result["ok"], result)
        function = adapters["step_once"].__func__
        function.assert_called_once_with(adapters.session, "right", planned)
        self.assertIs(function.call_args.args[2], planned)

    def test_bare_grass_rejected_but_explicit_field_context_succeeds(self):
        planned = route_fixtures.local_step()
        bare = {"zone": 319, "x": 748, "y": 642, "height": 0, "facing": "right"}
        pre = route_fixtures.make_sample(bare, seq=1, ram_byte=1)
        press = mock.Mock(name="offline.press")
        route = w5route.RouteAdapter(
            press=press, capture=mock.Mock(return_value=pre), models=lambda zone: [],
            arrival_facing=route_fixtures.SampleFacingProvider())
        route_fixtures.activate(route, planned)
        rejected = route.step_once("right", bare)
        self.assertEqual(rejected["status"], "STALE_STEP")
        self.assertFalse(rejected["input_sent"])
        press.assert_not_called()

        adapters = mock_adapters()

        def bare_runner(exact, _caps):
            exact["step_once"]("right", bare)

        result = wc.run_once(adapters, runner=bare_runner)
        self.assertRootBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
        adapters["step_once"].__func__.assert_not_called()
        self.assertFalse(result["zero_input_proven"])

        for port in ("step_once", "field_step"):
            with self.subTest(port=port):
                adapters = mock_adapters(("field_step",))
                context = {"kind": "grass", "position": bare, "direction": "right"}
                adapters["field_step"].__func__.return_value = {
                    "ok": True, "status": "STEP_VERIFIED", "input_sent": True,
                }
                observed = {}

                def runner(exact, _caps):
                    observed["exact"] = exact
                    exact[port](context)
                    outcome = success()
                    outcome["input_log"] = ["field_step"]
                    return outcome

                result = wc.run_once(adapters, runner=runner)
                self.assertTrue(result["ok"], result)
                function = adapters["field_step"].__func__
                function.assert_called_once_with(adapters.session, context)
                self.assertIs(function.call_args.args[1], context)
                adapters["step_once"].__func__.assert_not_called()
                self.assertEqual(
                    observed["exact"].state.observed_input_log, ["field_step"])

    def test_missing_field_step_is_disabled_and_never_zero_input_proof(self):
        for kind in sorted(wc.FIELD_STEP_CONTEXTS):
            for swallow in (False, True):
                with self.subTest(kind=kind, swallow=swallow):
                    adapters = mock_adapters()
                    observed = {}

                    def runner(exact, _caps):
                        self.assertNotIn("field_step", exact)
                        try:
                            exact["step_once"](field_context(kind))
                        except wc.CompositionBlocked as exc:
                            observed["exception"] = exc
                            if not swallow:
                                raise
                        return success()

                    result = wc.run_once(adapters, runner=runner)
                    code = "INPUT_UNCERTAIN" if swallow else "FIELD_STEP_REQUIRED"
                    self.assertRootBlocked(result, code, wi.DEFAULT_CAPS)
                    self.assertEqual(observed["exception"].code, "FIELD_STEP_REQUIRED")
                    adapters["step_once"].__func__.assert_not_called()
                    self.assertEqual(result["observed_input_log"], [])
                    self.assertIsNone(result["input_log"])
                    self.assertFalse(result["zero_input_proven"])

    def test_nurse_counter_missing_receipt_is_input_uncertain(self):
        for port in ("step_once", "field_step"):
            with self.subTest(port=port):
                adapters = mock_adapters(("field_step",))
                context = {
                    "kind": "nurse_counter",
                    "position": evidence_position(398, 7, 12, "up"),
                    "direction": "up",
                }
                adapters["field_step"].__func__.return_value = {
                    "ok": True, "status": "COUNTER_BLOCKED",
                }

                def runner(exact, _caps):
                    exact[port](context)
                    outcome = success()
                    outcome["input_log"] = ["field_step"]
                    return outcome

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                evidence = result["evidence"]
                self.assertEqual(evidence["input_sent_unknown"], ["field_step"])
                self.assertEqual(evidence["input_receipt_log"], [{
                    "adapter": "field_step", "receipt_known": False, "input_sent": None,
                }])
                self.assertNotIn("field_step", evidence["input_sent_by_adapter"])
                self.assertEqual(result["observed_input_log"], ["field_step"])
                self.assertIsNone(result["input_log"])
                self.assertFalse(result["zero_input_proven"])
                adapters["field_step"].__func__.assert_called_once_with(
                    adapters.session, context)

    def test_counter_false_receipt_contradicts_success(self):
        adapters = mock_adapters(("field_step",))
        context = field_context("nurse_counter")
        receipt = {"ok": True, "status": "COUNTER_BLOCKED", "input_sent": False}
        adapters["field_step"].__func__.return_value = receipt

        def runner(exact, _caps):
            exact["field_step"](context)
            return success()

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        evidence = result["evidence"]
        self.assertEqual(evidence["input_sent_unknown"], [])
        self.assertEqual(evidence["input_receipt_log"], [{
            "adapter": "field_step", "receipt_known": True, "input_sent": False,
        }])
        self.assertIn(("field_step", receipt), evidence["uncertain_adapter_results"])
        self.assertFalse(evidence["input_sent_by_adapter"]["field_step"])
        self.assertFalse(result["zero_input_proven"])

    def test_pending_resolution_success_is_read_only_and_clears_match(self):
        adapters, planned, _pending = self._pending_adapters()
        sample, checkpoint = self._pending_sample()
        resolution = self._resolution(planned, checkpoint)
        adapters["atomic_read"].__func__.return_value = sample
        adapters["resolve_pending"].__func__.return_value = resolution
        observed = {}

        def runner(exact, _caps):
            observed["exact"] = exact
            exact["step_once"](planned["direction"], planned)
            fresh = exact["atomic_read"]()
            observed["resolution"] = exact["resolve_pending"](fresh)
            outcome = success()
            outcome["input_log"] = ["step_once"]
            return outcome

        result = wc.run_once(adapters, runner=runner)
        self.assertTrue(result["ok"], result)
        self.assertIs(observed["resolution"], resolution)
        state = observed["exact"].state
        self.assertEqual(state.observed_input_log, ["step_once"])
        self.assertEqual(state.evidence["pending_arrivals"], [])
        self.assertEqual(len(state.evidence["resolved_arrivals"]), 1)
        self.assertEqual(state.evidence["input_receipt_log"], [{
            "adapter": "step_once", "receipt_known": True, "input_sent": True,
        }])
        self.assertTrue(state.evidence["input_sent"])
        self.assertEqual(state.evidence["read_only_results"], [
            ("resolve_pending", resolution),
        ])
        adapters["resolve_pending"].__func__.assert_called_once_with(
            adapters.session, sample)

    def test_pending_blocks_intervening_input_and_cannot_be_resolved(self):
        adapters, planned, pending = self._pending_adapters()
        sample, checkpoint = self._pending_sample()
        resolution = self._resolution(planned, checkpoint)
        adapters["step_once"].__func__.side_effect = [
            pending,
            {"ok": True, "status": "STEP_VERIFIED",
             "input_sent": True, "input_uncertain": False},
        ]
        adapters["atomic_read"].__func__.return_value = sample
        adapters["resolve_pending"].__func__.return_value = resolution

        def runner(exact, caps):
            exact["step_once"](planned["direction"], planned)
            exact["step_once"](planned["direction"], planned)  # intervening input
            exact["atomic_read"]()
            exact["resolve_pending"](sample)
            outcome = success(["step_once", "step_once"])
            outcome["caps"] = dict(caps)
            return outcome

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["step_once", "step_once"])
        self.assertFalse(result["zero_input_proven"])

    def test_resolution_after_intervening_input_is_input_uncertain(self):
        adapters, planned, pending = self._pending_adapters()
        state = wc.validate_adapters(adapters).state
        index = state.before_input("step_once", adapters["step_once"], ((), {}))
        state.capture_result("step_once", adapters["step_once"], pending, index)
        state.before_input("field_step", adapters["step_once"], ((), {}))
        resolution = self._resolution(planned, self._pending_sample()[1])
        with self.assertRaises(wc.CompositionBlocked) as caught:
            state.capture_resolution(resolution)
        self.assertEqual(caught.exception.code, "INPUT_UNCERTAIN")
        self.assertEqual(len(state.evidence["pending_arrivals"]), 1)

    def test_actual_route_pending_resolution_success_and_stale_failure(self):
        for case in ("success", "stale"):
            with self.subTest(case=case):
                planned = route_fixtures.crossing_step()
                pre = route_fixtures.make_sample(
                    planned["start"], seq=1, ram_byte=1)
                pending_post = route_fixtures.make_sample(
                    planned["start"], kind="loading", seq=2, ram_byte=2)
                capture = mock.Mock(side_effect=[pre, pending_post])
                press = mock.Mock(name="offline.press")
                route = w5route.RouteAdapter(
                    press=press, capture=capture, models=lambda zone: [],
                    arrival_facing=route_fixtures.SampleFacingProvider())
                route_fixtures.activate(route, planned)
                session = RouteSession(route)
                adapters = self._route_adapters(session)
                seq = 3 if case == "success" else 2
                sample = route_fixtures.make_sample(
                    planned["end"], seq=seq, ram_byte=seq)
                sample["evidence"]["input_seq"] = pending_post["evidence"]["input_seq"]
                sample["arrival_facing"] = route_fixtures.fresh_record(
                    planned["crossing"]["arrival"]["checkpoint"], sample)
                adapters["atomic_read"].__func__.return_value = sample
                observed = {}

                def runner(exact, _caps):
                    observed["exact"] = exact
                    exact["step_once"](planned["direction"], planned)
                    fresh = exact["atomic_read"]()
                    observed["resolution"] = exact["resolve_pending"](fresh)
                    outcome = success()
                    outcome["input_log"] = ["step_once"]
                    return outcome

                result = wc.run_once(adapters, runner=runner)
                state = observed["exact"].state
                self.assertEqual(state.observed_input_log, ["step_once"])
                self.assertEqual(len(state.evidence["input_receipt_log"]), 1)
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)
                self.assertIs(session.calls[0][1], planned)
                if case == "success":
                    self.assertTrue(result["ok"], result)
                    self.assertEqual(observed["resolution"]["status"], "ARRIVAL_VERIFIED")
                    self.assertEqual(state.evidence["pending_arrivals"], [])
                    self.assertEqual(len(state.evidence["resolved_arrivals"]), 1)
                else:
                    self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                    self.assertEqual(observed["resolution"]["status"], "CAPTURE_SEQUENCE")
                    self.assertEqual(len(state.evidence["pending_arrivals"]), 1)
                    self.assertTrue(state.evidence["input_sent"])
                    self.assertFalse(result["zero_input_proven"])

    def test_pending_resolution_failure_and_exception_preserve_uncertainty(self):
        for case in ("failure", "exception"):
            with self.subTest(case=case):
                adapters, planned, _pending = self._pending_adapters()
                sample, checkpoint = self._pending_sample()
                adapters["atomic_read"].__func__.return_value = sample
                error = RuntimeError("offline resolver failed")
                error.input_sent = False
                if case == "failure":
                    resolution = self._resolution(planned, checkpoint, seq=2)
                    resolution.update(ok=False, status="CAPTURE_SEQUENCE",
                                      input_uncertain=True)
                    adapters["resolve_pending"].__func__.return_value = resolution
                else:
                    resolution = None
                    adapters["resolve_pending"].__func__.side_effect = error
                observed = {}

                def runner(exact, _caps):
                    observed["exact"] = exact
                    exact["step_once"](planned["direction"], planned)
                    fresh = exact["atomic_read"]()
                    try:
                        observed["resolution"] = exact["resolve_pending"](fresh)
                    except RuntimeError as exc:
                        observed["exception"] = exc
                    outcome = success()
                    outcome["input_log"] = ["step_once"]
                    return outcome

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                state = observed["exact"].state
                self.assertEqual(state.observed_input_log, ["step_once"])
                self.assertEqual(len(state.evidence["pending_arrivals"]), 1)
                self.assertTrue(state.evidence["input_sent"])
                self.assertEqual(len(state.evidence["input_receipt_log"]), 1)
                self.assertFalse(result["zero_input_proven"])
                if case == "failure":
                    self.assertIs(state.evidence["resolve_pending_result"], resolution)
                else:
                    self.assertIs(observed["exception"], error)
                    self.assertIs(state.evidence["exception"], error)

    def test_missing_resolver_and_resolution_decoys_block(self):
        adapters, planned, _pending = self._pending_adapters(with_resolver=False)

        def missing_runner(exact, _caps):
            exact["step_once"](planned["direction"], planned)

        result = wc.run_once(adapters, runner=missing_runner)
        self.assertRootBlocked(result, "RESOLVE_PENDING_REQUIRED", wi.DEFAULT_CAPS)
        self.assertTrue(result["evidence"]["input_sent"])
        self.assertEqual(len(result["evidence"]["pending_arrivals"]), 1)
        self.assertFalse(result["zero_input_proven"])

        for decoy in ("identity", "capture_seq"):
            with self.subTest(decoy=decoy):
                adapters, planned, _pending = self._pending_adapters()
                sample, checkpoint = self._pending_sample()
                resolution = self._resolution(planned, checkpoint)
                if decoy == "identity":
                    resolution["plan_digest"] = "different-plan"
                else:
                    resolution["evidence"]["capture_seq"] = 2
                adapters["atomic_read"].__func__.return_value = sample
                adapters["resolve_pending"].__func__.return_value = resolution

                def runner(exact, _caps):
                    exact["step_once"](planned["direction"], planned)
                    fresh = exact["atomic_read"]()
                    exact["resolve_pending"](fresh)

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "PENDING_RESOLUTION_FAILED", wi.DEFAULT_CAPS)
                self.assertEqual(len(result["evidence"]["pending_arrivals"]), 1)
                self.assertEqual(result["observed_input_log"], ["step_once"])
                self.assertFalse(result["zero_input_proven"])

    def test_malformed_pending_cannot_be_cleared(self):
        adapters, planned, pending = self._pending_adapters()
        pending["input_uncertain"] = False
        sample, checkpoint = self._pending_sample()
        resolution = self._resolution(planned, checkpoint)
        adapters["atomic_read"].__func__.return_value = sample
        adapters["resolve_pending"].__func__.return_value = resolution

        def runner(exact, _caps):
            exact["step_once"](planned["direction"], planned)
            fresh = exact["atomic_read"]()
            exact["resolve_pending"](fresh)

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "PENDING_RESOLUTION_FAILED", wi.DEFAULT_CAPS)
        self.assertIn(("step_once", pending), result["evidence"]["failed_adapter_results"])
        self.assertNotIn("pending_arrivals", result["evidence"])
        self.assertFalse(result["zero_input_proven"])

    def test_invalid_resolver_success_and_malformed_contexts_block(self):
        for resolution in (None, {
            "ok": True, "status": "STEP_VERIFIED",
            "input_sent": False, "input_uncertain": False,
        }):
            with self.subTest(resolution=resolution):
                adapters = mock_adapters(("resolve_pending",))
                adapters["resolve_pending"].__func__.return_value = resolution

                def resolver_runner(exact, _caps):
                    exact["resolve_pending"]({})

                result = wc.run_once(adapters, runner=resolver_runner)
                self.assertRootBlocked(result, "PENDING_RESOLUTION_FAILED", wi.DEFAULT_CAPS)
                self.assertEqual(result["observed_input_log"], [])
                self.assertIs(result["evidence"]["resolve_pending_result"], resolution)
                self.assertFalse(result["zero_input_proven"])

        records = [{"kind": []}, full_step("right")]
        records[1]["direction"] = []
        for record in records:
            with self.subTest(record=record):
                adapters = mock_adapters(("field_step",))

                def context_runner(exact, _caps):
                    exact["step_once"](record)

                result = wc.run_once(adapters, runner=context_runner)
                self.assertRootBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                self.assertNoAdapterCalls(adapters)
                self.assertFalse(result["zero_input_proven"])

    def test_standalone_resolve_failure_is_not_zero_input_proof(self):
        adapters = mock_adapters(("resolve_pending",))
        resolution = {
            "ok": False, "status": "NO_PENDING_ARRIVAL",
            "input_sent": False, "input_uncertain": True,
        }
        adapters["resolve_pending"].__func__.return_value = resolution

        def runner(exact, _caps):
            exact["resolve_pending"]({})
            return success()

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], [])
        self.assertEqual(result["evidence"]["input_sent_unknown"], [])
        self.assertIs(result["evidence"]["resolve_pending_result"], resolution)
        self.assertIsNone(result["input_log"])
        self.assertFalse(result["zero_input_proven"])
        adapters["resolve_pending"].__func__.assert_called_once_with(adapters.session, {})


class SafetyRegressionTests(CompositionAssertions, unittest.TestCase):
    def _blocked_fixture(self):
        return {
            "ok": False, "state": wi.BLOCKED,
            "history": [wi.PREFLIGHT, wi.BLOCKED], "counts": zero_counts(),
            "caps": dict(wi.DEFAULT_CAPS), "input_log": [],
            "observed_input_log": [], "input_uncertain": True,
            "zero_input_proven": False, "blocker": "TEST_BLOCKED",
            "error": {"code": "TEST_BLOCKED", "message": "blocked"},
            "evidence": {},
        }

    def test_terminal_schema_rejects_incomplete_and_contradictory_results(self):
        success_fixture = success(["wait"])
        blocked_fixture = self._blocked_fixture()
        cases = []
        for result in ({"ok": True}, {"ok": False}):
            cases.append((result, "RESULT_INVALID"))
        for mutate in (
            lambda result: result.update(state=wi.BLOCKED),
            lambda result: result.update(history=[]),
            lambda result: result.update(history=[wi.PREFLIGHT, wi.BLOCKED]),
            lambda result: result.update(caps={}),
            lambda result: result.update(counts={"battle_turns": 0}),
            lambda result: result.update(input_log="wait"),
            lambda result: result.update(input_uncertain=True),
        ):
            result = copy.deepcopy(success_fixture)
            mutate(result)
            cases.append((result, "RESULT_INVALID"))
        for mutate in (
            lambda result: result.update(state=wi.DONE),
            lambda result: result.update(history=[wi.PREFLIGHT, wi.DONE]),
            lambda result: result.update(blocker=""),
            lambda result: result.update(error={"code": "OTHER", "message": "bad"}),
        ):
            result = copy.deepcopy(blocked_fixture)
            mutate(result)
            cases.append((result, "RESULT_INVALID"))
        result = copy.deepcopy(blocked_fixture)
        result.update(input_uncertain=False, history=None, counts=None, input_log=None)
        cases.append((result, "RESULT_INVALID"))

        for index, (returned, code) in enumerate(cases):
            with self.subTest(index=index, code=code):
                result = wc.run_once(
                    mock_adapters(), runner=lambda exact, caps: returned)
                self.assertRootBlocked(result, code, wi.DEFAULT_CAPS)
                self.assertFalse(result["zero_input_proven"])

    def test_terminal_reconciliation_rejects_false_zero_and_noop_success(self):
        for mode in ("false_zero", "empty_log", "false_observed", "noop"):
            with self.subTest(mode=mode):
                adapters = mock_adapters()
                if mode != "noop":
                    adapters["step_once"].__func__.return_value = {
                        "ok": True, "status": "STEP_VERIFIED",
                        "input_sent": True, "input_uncertain": False,
                    }
                seen = {}

                def runner(exact, caps):
                    seen["exact"] = exact
                    if mode != "noop":
                        exact["step_once"]("right", full_step("right"))
                    returned = success([])
                    returned["caps"] = dict(caps)
                    if mode == "false_zero":
                        returned["zero_input_proven"] = True
                    elif mode == "false_observed":
                        returned["observed_input_log"] = []
                    return returned

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                self.assertIsNone(result["input_log"])
                self.assertFalse(result["zero_input_proven"])
                expected = [] if mode == "noop" else ["step_once"]
                self.assertEqual(result["observed_input_log"], expected)

        adapters = mock_adapters()
        adapters["wait"].__func__.return_value = {
            "ok": True, "input_sent": True, "input_uncertain": False,
        }

        def valid_runner(exact, caps):
            exact["wait"](0)
            returned = success(["wait"])
            returned["caps"] = dict(caps)
            return returned

        result = wc.run_once(adapters, runner=valid_runner)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["observed_input_log"], ["wait"])
        self.assertEqual(result["input_log"], ["wait"])
        self.assertFalse(result["zero_input_proven"])
        self.assertIsInstance(result["evidence"], dict)

    def test_route_record_schema_and_relabeling_block_before_dispatch(self):
        self.assertEqual(wc.ROUTE_STEP_FIELDS, w5route.STEP_FIELDS)
        records = []
        for kind in ("grass", "nurse_counter"):
            records.append(dict(full_step("right"), kind=kind))
        for field in sorted(wc.ROUTE_STEP_FIELDS):
            record = full_step("right")
            del record[field]
            records.append(record)
        record = full_step("right")
        record["start"]["x"] = True
        records.append(record)

        for index, record in enumerate(records):
            for two_arg in (False, True):
                with self.subTest(index=index, two_arg=two_arg):
                    adapters = mock_adapters(("field_step",))

                    def runner(exact, _caps):
                        if two_arg:
                            exact["step_once"](record.get("direction", "right"), record)
                        else:
                            exact["step_once"](record)

                    result = wc.run_once(adapters, runner=runner)
                    self.assertRootBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                    adapters["step_once"].__func__.assert_not_called()
                    adapters["field_step"].__func__.assert_not_called()
                    self.assertFalse(result["zero_input_proven"])

        adapters = mock_adapters(("field_step",))
        planned = full_step("right")
        adapters["step_once"].__func__.return_value = {
            "ok": True, "status": "STEP_VERIFIED",
            "input_sent": True, "input_uncertain": False,
        }

        def valid_runner(exact, _caps):
            exact["step_once"](planned)
            return success(["step_once"])

        result = wc.run_once(adapters, runner=valid_runner)
        self.assertTrue(result["ok"], result)
        adapters["step_once"].__func__.assert_called_once_with(
            adapters.session, "right", planned)
        adapters["field_step"].__func__.assert_not_called()

    def test_movement_result_boolean_ok_and_status_contract(self):
        cases = (
            {"status": "STALE_STEP", "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": "STALE_STEP",
             "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": "INPUT_DISABLED",
             "input_sent": True, "input_uncertain": False},
            {"ok": True, "status": "ARRIVAL_PENDING",
             "input_sent": True, "input_uncertain": False},
            {"status": "ARRIVAL_PENDING", "input_sent": True, "input_uncertain": True},
            {"ok": None, "status": "STEP_VERIFIED",
             "input_sent": True, "input_uncertain": False},
            {"ok": False, "status": "ARRIVAL_VERIFIED",
             "input_sent": True, "input_uncertain": False},
            (False, None),
        )
        for index, adapter_result in enumerate(cases):
            with self.subTest(index=index):
                adapters = mock_adapters()
                adapters["step_once"].__func__.return_value = adapter_result

                def runner(exact, _caps):
                    exact["step_once"]("right", full_step("right"))

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "MOVEMENT_RESULT_INVALID", wi.DEFAULT_CAPS)
                self.assertEqual(result["observed_input_log"], ["step_once"])
                self.assertFalse(result["zero_input_proven"])

        adapters = mock_adapters()
        planned = full_step("up")
        adapters["step_once"].__func__.return_value = {
            "ok": None, "status": "ARRIVAL_PENDING",
            "generation": planned["generation"],
            "plan_digest": planned["plan_digest"],
            "step_index": planned["step_index"],
            "input_sent": True, "input_uncertain": True,
            "evidence": {"capture_seq": 2},
        }
        result = wc.run_once(
            adapters,
            runner=lambda exact, _caps: exact["step_once"](planned["direction"], planned))
        self.assertRootBlocked(result, "RESOLVE_PENDING_REQUIRED", wi.DEFAULT_CAPS)

    def test_resolver_boolean_ok_and_read_only_contract(self):
        cases = (
            {"status": "NO_PENDING_ARRIVAL", "input_sent": False, "input_uncertain": False},
            {"ok": None, "status": "NO_PENDING_ARRIVAL",
             "input_sent": False, "input_uncertain": False},
            {"ok": "yes", "status": "NO_PENDING_ARRIVAL",
             "input_sent": False, "input_uncertain": False},
            None,
            {"ok": False, "status": "ARRIVAL_VERIFIED",
             "input_sent": False, "input_uncertain": False},
        )
        for index, resolution in enumerate(cases):
            with self.subTest(index=index):
                adapters = mock_adapters(("resolve_pending",))
                adapters["resolve_pending"].__func__.return_value = resolution

                def runner(exact, _caps):
                    exact["resolve_pending"]({})

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "PENDING_RESOLUTION_FAILED", wi.DEFAULT_CAPS)
                self.assertIs(result["evidence"]["resolve_pending_result"], resolution)
                self.assertEqual(result["observed_input_log"], [])
                self.assertEqual(result["evidence"]["input_sent_unknown"], [])
                self.assertFalse(result["zero_input_proven"])

    def test_field_context_schema_and_direction_agreement(self):
        valid = field_context("grass")
        invalid = (
            {}, {"kind": "grass"}, dict(valid, extra=True),
            field_context("crossing"),
            field_context("grass", position={"zone": 319}),
            field_context("grass", direction="sideways"),
        )
        for index, context in enumerate(invalid):
            with self.subTest(index=index):
                adapters = mock_adapters(("field_step",))

                def runner(exact, _caps):
                    exact["field_step"](context)

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                adapters["field_step"].__func__.assert_not_called()
                self.assertEqual(result["observed_input_log"], [])

        adapters = mock_adapters()
        result = wc.run_once(
            adapters, runner=lambda exact, _caps: exact["step_once"]({"kind": "grass"}))
        self.assertRootBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
        result = wc.run_once(
            mock_adapters(),
            runner=lambda exact, _caps: exact["step_once"]("right", {"kind": "grass"}))
        self.assertRootBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)

        adapters = mock_adapters(("field_step",))
        context = field_context("grass", direction="right")

        def mismatch_runner(exact, _caps):
            exact["step_once"]("left", context)

        result = wc.run_once(adapters, runner=mismatch_runner)
        self.assertRootBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
        adapters["field_step"].__func__.assert_not_called()

        adapters = mock_adapters(("field_step",))
        adapters["field_step"].__func__.return_value = {
            "ok": True, "status": "STEP_VERIFIED",
            "input_sent": True, "input_uncertain": False,
        }
        seen = {}

        def valid_runner(exact, _caps):
            seen["exact"] = exact
            exact["step_once"]("right", context)
            return success(["field_step"])

        result = wc.run_once(adapters, runner=valid_runner)
        self.assertTrue(result["ok"], result)
        function = adapters["field_step"].__func__
        function.assert_called_once_with(adapters.session, context)
        self.assertEqual(len(function.call_args.args), 2)
        self.assertIs(function.call_args.args[1], context)
        self.assertEqual(seen["exact"].state.observed_input_log, ["field_step"])


class FakeTransport:
    def __init__(self, snapshots, fail_on_touch=None):
        self.snapshots = list(snapshots)
        self.fail_on_touch = fail_on_touch
        self.reads = 0
        self.touches = []
        self.act_calls = 0

    def read(self):
        self.reads += 1
        if not self.snapshots:
            raise AssertionError("unexpected fake transport read")
        return copy.deepcopy(self.snapshots.pop(0))

    def touch(self, x, y):
        self.touches.append((x, y))
        if self.fail_on_touch == len(self.touches):
            raise RuntimeError("fake transport touch failed")

    def act(self, *_args, **_kwargs):
        self.act_calls += 1
        raise AssertionError("public act is forbidden")


class CompositionWorld(iteration_fixtures.FakeWorld):
    """Existing mocked world plus independent capture and Fight transport evidence."""

    def __init__(self, post_script=False, plan_defect=None, facing_defect=None,
                 fail_on_touch=None, fight_mode="confirmed", raw_fight_result=False):
        super().__init__()
        self.capture_seq = 0
        self.route_generation = 0
        self.plan_defect = plan_defect
        self.facing_defect = facing_defect
        self.fail_on_touch = fail_on_touch
        self.fight_mode = fight_mode
        self.raw_fight_result = raw_fight_result
        self.journal = w5fight.DecisionJournal()
        self.transport = None
        self.planner = None
        self.bridge_result = None
        self.last_sample = None
        if post_script:
            for plan_index, plan in enumerate(self.plans):
                crossings = [step for step in plan["steps"] if step["crossing"] is not None]
                for step in crossings:
                    key = iteration_fixtures.crossing_key(step)
                    arrival = step["crossing"]["arrival"]
                    facing = arrival["facing"]
                    if plan_index == 2 and step is crossings[-1]:
                        facing = "up"  # Explicitly authorized, and different from raw_initial left.
                    iteration_fixtures.authorize_post_script(
                        step, key, facing, script_id=9100 + plan_index)
        self._world_fight = self.fight
        self._install_fight_bridge()

    def _install_fight_bridge(self):
        def fight_bridge(_self, selector):
            initial = self._fight_snapshot("action")
            move = self._fight_snapshot("move", selector, initial)
            close = self._fight_snapshot("close", selector, initial)
            target = self._fight_snapshot("target", selector, initial)
            snapshots = {
                "confirmed": [initial, move, close],
                "stopped": [initial, target],
                "target_unconfirmed": [initial, move, target],
            }
            if self.fight_mode not in snapshots:
                raise AssertionError("unknown Fight mode " + self.fight_mode)
            self.transport = FakeTransport(snapshots[self.fight_mode], self.fail_on_touch)
            self.planner = w5fight.FightPlanner(
                menus=fight_fixtures.FakeMenus(), transport=self.transport,
                journal=self.journal, allow_input=True)
            plan = self.planner.plan(initial, selector)
            confirmation = self.planner.execute(plan)
            if self.fight_mode == "target_unconfirmed":
                confirmation = dataclasses.replace(
                    confirmation, status="target_unconfirmed",
                    reason="target_unconfirmed")
            signatures = tuple(entry.decision_signature for entry in confirmation.journal)
            evidence = {
                "input_sent": bool(self.transport.touches), "journal": self.journal,
                "battle_id": plan.battle_id, "generation": plan.generation,
                "decision_signature": signatures[-1] if signatures else plan.decision_signature,
                "decision_signatures": signatures,
                "confirmation": confirmation, "transport": self.transport,
            }
            if confirmation.status == "confirmed":
                result = dict(self._world_fight(selector))
            else:
                result = {"ok": False, "error": {
                    "code": confirmation.reason, "message": confirmation.reason,
                }}
            result.update(evidence)
            self.bridge_result = result
            return confirmation if self.raw_fight_result else result

        self.fight = types.MethodType(fight_bridge, self)

    @staticmethod
    def _received(result):
        if isinstance(result, dict):
            output = dict(result)
            output.setdefault("input_sent", True)
            return output
        if isinstance(result, tuple) and len(result) == 2 and type(result[0]) is bool:
            return {"ok": result[0], "input_sent": True, "evidence": result[1]}
        return {"ok": True, "input_sent": True, "result": result}

    def step_once(self, direction, start):
        result = dict(super().step_once(direction, start))
        if result.get("ok") is True:
            # This fake has no owner-internal post capture for the S/P check.
            result.pop("status", None)
            result.pop("evidence", None)
        result.setdefault("input_sent", True)
        result["position"] = copy.deepcopy(self.position)
        return result

    def field_step(self, context):
        result = dict(super().field_step(context))
        if context.get("kind") == "grass" and result.get("status") == "ENCOUNTER":
            result["ok"] = True  # The following fresh read proves the encounter.
        return result

    def advance(self):
        return self._received(super().advance())

    def interact(self):
        return self._received(super().interact())

    def choose(self, entry):
        return self._received(super().choose(entry))

    def wait(self, frames):
        return self._received(super().wait(frames))

    def plan_route(self, start, goal):
        plan = super().plan_route(start, goal)
        if plan is None:
            return None
        self.route_generation += 1
        generation = self.route_generation
        digest = hashlib.sha256(repr(plan).encode("utf-8")).hexdigest()
        plan["generation"] = generation
        plan["plan_digest"] = digest
        for index, step in enumerate(plan["steps"]):
            step["generation"] = generation
            step["plan_digest"] = digest
            step["step_index"] = index
            step.setdefault("kind", "crossing" if step.get("crossing") is not None else "local")
            step.setdefault("crossing_evidence", None)
            step["evidence"] = {
                "collision": {"blocked_sha256": COLLISION_HASH},
                "models": {"records_sha256": MODEL_HASH},
            }
        self._apply_plan_defect(plan)
        return plan

    def _apply_plan_defect(self, plan):
        if self.plan_defect is None:
            return
        step = next(step for step in plan["steps"] if step["crossing"] is not None)
        crossing = step["crossing"]
        if self.plan_defect == "missing_key":
            del crossing["target_exit"]
        elif self.plan_defect == "mismatch_key":
            crossing["connect_index"] = 99
        elif self.plan_defect == "checkpoint":
            crossing["arrival"]["facing_source"] = "controller"
        elif self.plan_defect == "script_timing":
            crossing["arrival"]["script_timing"]["authorized"] = False
        else:
            raise AssertionError("unknown plan defect " + self.plan_defect)

    def atomic_read(self):
        sample = super().atomic_read()
        self.capture_seq += 1
        seq = self.capture_seq
        ram_hash = hashlib.sha256(
            repr(sample["ram"].classification).encode("utf-8")).hexdigest()
        sample["ram"].sha256 = ram_hash
        endpoint = {
            "capture_seq": seq, "frame": 1000 + seq, "revision": self.generation,
            "ram_sha256": ram_hash, "frame_sha256": FRAME_HASH,
        }
        sample["evidence"] = {
            "driver": "Driver.Idle", "running": False, "leaseActive": False,
            "human_input": [], "external_input": [], "reset": False, "loadState": False,
            "input_seq": len(self.actions),
            "before": copy.deepcopy(endpoint), "after": copy.deepcopy(endpoint),
        }
        arrival = sample.get("arrival_facing")
        if arrival is not None:
            key = tuple(arrival["crossing_key"])
            raw = iteration_fixtures.RAW_RECORD_FIXTURES[key]
            arrival.update(
                source_exit_dir=raw[0], target_exit_dir=raw[1],
                expected_facing=sample["position"]["facing"],
                generation=sample["generation"], capture_seq=seq,
                before_ram_sha256=ram_hash, after_ram_sha256=ram_hash,
                before_frame_sha256=FRAME_HASH, after_frame_sha256=FRAME_HASH)
        self._apply_facing_defect(sample, ram_hash)
        self.last_sample = sample
        return sample

    def _apply_facing_defect(self, sample, ram_hash):
        arrival = sample.get("arrival_facing")
        if arrival is None or self.facing_defect is None:
            return
        if self.facing_defect == "missing":
            sample["arrival_facing"] = None
        elif self.facing_defect == "key":
            old_key = tuple(arrival["crossing_key"])
            new_key = next(key for key in wi.RAW_FACING_ORACLE if key != old_key)
            replacement = arrival_evidence(
                new_key, arrival["checkpoint"], sample["position"]["facing"],
                self.capture_seq, sample["generation"])
            replacement.update(
                before_ram_sha256=ram_hash, after_ram_sha256=ram_hash,
                before_frame_sha256=FRAME_HASH, after_frame_sha256=FRAME_HASH)
            sample["arrival_facing"] = replacement
        elif self.facing_defect == "checkpoint":
            arrival["checkpoint"] = ("post_script" if arrival["checkpoint"] == "raw_initial"
                                     else "raw_initial")
        elif self.facing_defect == "script_timing":
            if arrival.get("script_timing") is None:
                arrival["script_timing"] = script_timing(
                    tuple(arrival["crossing_key"]), arrival["expected_facing"])
            arrival["script_timing"]["timing"] = "before_field_init"
        else:
            raise AssertionError("unknown facing defect " + self.facing_defect)

    def _fight_party(self):
        party = []
        for index, mon in enumerate(self.party):
            row = copy.deepcopy(mon)
            row["slot"] = index + 1
            row["level"] = 10
            party.append(row)
        return party

    def _fight_snapshot(self, kind, selector="move:0", initial=None):
        if kind == "close":
            index = int(selector.rsplit(":", 1)[1])
            moves = initial["screen"]["current_pokemon"]["moves"]
            move = next(move for move in moves if move.get("slot", 0) == index)
            screen = {
                "kind": "battle_animation", "screen": 0, "awaiting": "animation",
                "entries": [],
                "action": {"kind": 1, "move_id": move["id"], "target_pos": 1},
            }
        else:
            screen = copy.deepcopy(self.screen if initial is None else initial["screen"])
            screen["party_index"] = 0
            current = copy.deepcopy(screen["current_pokemon"])
            current.update(party_index=0, species_id=self.party[0]["species_id"], level=10)
            screen["current_pokemon"] = current
            if kind == "action":
                screen.update(kind="battle_action", screen=1, awaiting="choice")
                for index, entry in enumerate(screen["entries"]):
                    entry["index"] = index
                screen["action"] = {"kind": 0, "move_id": 0, "target_pos": 6}
            elif kind == "move":
                screen.update(kind="battle_move", screen=2, awaiting="choice")
                entries = []
                for index, move in enumerate(current["moves"]):
                    slot = move.get("slot", index)
                    entries.append({
                        "id": "move:%d" % slot, "index": slot,
                        "move_id": move["id"], "label": move.get("name", "move"),
                        "pp": move["pp"], "enabled": True,
                    })
                screen["entries"] = entries
            elif kind == "target":
                screen.update(kind="battle_target", screen=3, awaiting="choice")
                screen["entries"] = [
                    {"id": "target:1", "index": 0, "view_pos": 1, "enabled": True},
                ]
                screen["action"] = {"kind": 0, "move_id": 0, "target_pos": 1}
            else:
                raise AssertionError("unknown Fight snapshot " + kind)
        snapshot = {
            "screen": screen, "classification": copy.deepcopy(self.classification),
            "party": self._fight_party(), "battle_id": self.battle_id,
            "generation": self.generation, "position": copy.deepcopy(self.position),
        }
        if self.arrival_facing is not None:
            snapshot["arrival_facing"] = copy.deepcopy(self.arrival_facing)
        return snapshot


def run_composition_world(world):
    def classify(ram):
        return copy.deepcopy(ram.classification)

    with mock.patch.object(wi.g5battlekind, "classify_battle_kind", side_effect=classify):
        return wc.run_once(wc.offline_mock_adapters(world.adapters))


class EndToEndCompositionTests(CompositionAssertions, unittest.TestCase):
    def test_full_iteration_covers_six_raw_records_and_real_fight(self):
        world = CompositionWorld()
        result = run_composition_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)
        keys = {
            iteration_fixtures.crossing_key(step)
            for plan in world.plans for step in plan["steps"]
            if step["crossing"] is not None
        }
        self.assertEqual(keys, set(wi.RAW_FACING_ORACLE))
        self.assertEqual(len(keys), 6)
        self.assertEqual(len(world.transport.touches), 2)
        self.assertEqual(world.transport.touches[0], (127, 84))
        self.assertEqual(len(world.journal.entries), 2)
        self.assertTrue(world.bridge_result["input_sent"])
        self.assertEqual(world.transport.act_calls, 0)
        self.assertEqual(result["counts"]["route_steps"], 20)

    def test_full_iteration_accepts_independent_post_script_claims(self):
        world = CompositionWorld(post_script=True)
        result = run_composition_world(world)
        self.assertTrue(result["ok"], result)
        crossings = [
            step["crossing"] for plan in world.plans for step in plan["steps"]
            if step["crossing"] is not None
        ]
        self.assertEqual(len(crossings), 6)
        for crossing in crossings:
            arrival = crossing["arrival"]
            self.assertEqual(arrival["facing_source"], "post_script")
            self.assertTrue(arrival["script_timing"]["authorized"])
            self.assertEqual(arrival["script_timing"]["timing"], "after_field_init")
        self.assertEqual(result["position"]["facing"], "up")
        self.assertEqual(len(world.journal.entries), 2)

    def test_raw_confirmed_fight_completes_the_real_iteration_machine(self):
        world = CompositionWorld(raw_fight_result=True)
        result = run_composition_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)
        confirmation = world.bridge_result["confirmation"]
        self.assertIsInstance(confirmation, w5fight.Confirmation)
        self.assertEqual(confirmation.status, "confirmed")
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual(len(world.transport.touches), 2)
        self.assertEqual(world.transport.act_calls, 0)

    def test_raw_stopped_and_target_unconfirmed_fights_block_iteration(self):
        cases = (("stopped", "stopped", 1),
                 ("target_unconfirmed", "target_unconfirmed", 2))
        for mode, status, touch_count in cases:
            with self.subTest(mode=mode):
                world = CompositionWorld(
                    fight_mode=mode, raw_fight_result=True)
                result = run_composition_world(world)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["state"], wi.BLOCKED)
                self.assertEqual(result["blocker"], "INPUT_FAILED")
                self.assertTrue(result["input_uncertain"])
                self.assertFalse(result["zero_input_proven"])
                self.assertEqual(result["observed_input_log"].count("fight"), 1)
                confirmation = world.bridge_result["confirmation"]
                self.assertIsInstance(confirmation, w5fight.Confirmation)
                self.assertEqual(confirmation.status, status)
                self.assertEqual(confirmation.touch_count, touch_count)
                self.assertIs(result["evidence"]["fight_owner_result"], confirmation)
                mapped = result["evidence"]["adapter_result"]
                self.assertIsInstance(mapped, dict)
                self.assertFalse(mapped["ok"])
                self.assertEqual(mapped["status"], status)
                self.assertTrue(mapped["input_sent"])
                self.assertTrue(mapped["input_uncertain"])
                self.assertEqual(len(world.transport.touches), touch_count)
                self.assertEqual(world.fight_calls, 0)
                self.assertEqual(world.transport.act_calls, 0)

    def test_preflight_facing_defects_block_before_any_world_input(self):
        cases = (
            ("missing_key", False, "ROUTE_EVIDENCE_INVALID"),
            ("mismatch_key", False, "FACING_ORACLE_MISMATCH"),
            ("checkpoint", False, "ARRIVAL_FACING_UNPROVEN"),
            ("script_timing", True, "ARRIVAL_FACING_UNPROVEN"),
        )
        for defect, post_script, code in cases:
            with self.subTest(defect=defect):
                world = CompositionWorld(post_script=post_script, plan_defect=defect)
                result = run_composition_world(world)
                self.assertRootBlocked(result, code)
                self.assertEqual(world.actions, [])
                self.assertEqual(result["input_log"], [])
                self.assertTrue(result["input_uncertain"])
                self.assertFalse(result["zero_input_proven"])
                self.assertIsNotNone(result["evidence"]["route_plan"])

    def test_runtime_facing_defects_preserve_attempted_input_and_evidence(self):
        for defect in ("missing", "key", "checkpoint", "script_timing"):
            with self.subTest(defect=defect):
                world = CompositionWorld(
                    post_script=defect == "script_timing", facing_defect=defect)
                result = run_composition_world(world)
                self.assertFalse(result["ok"], result)
                self.assertTrue(result["input_uncertain"])
                self.assertFalse(result["zero_input_proven"])
                self.assertTrue(result["input_log"])
                self.assertEqual(world.actions[-1][0], "step_once")
                evidence = result["evidence"]
                self.assertIs(evidence["atomic_sample"], world.last_sample)
                self.assertNotIn("step_once", evidence["input_sent_unknown"])
                self.assertTrue(evidence["input_sent_by_adapter"]["step_once"])
                self.assertIn("exception", evidence)
                if defect == "missing":
                    self.assertIsNone(evidence["facing_checkpoint"])
                else:
                    self.assertIsNotNone(evidence["facing_checkpoint"])

    def test_fight_transport_exception_preserves_journal_and_input_sent(self):
        world = CompositionWorld(fail_on_touch=2)
        result = run_composition_world(world)
        self.assertRootBlocked(result, "ADAPTER_ERROR")
        self.assertTrue(result["input_log"])
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        evidence = result["evidence"]
        self.assertIsInstance(evidence["exception"], w5fight.FightError)
        self.assertEqual(evidence["exception"].code, "TRANSPORT_TOUCH_FAILED")
        self.assertTrue(evidence["input_sent"])
        self.assertIs(evidence["journal_owner"], world.journal)
        self.assertEqual(len(evidence["journal"]), 2)
        self.assertEqual(evidence["battle_id"], iteration_fixtures.BATTLE_ID)
        self.assertEqual(evidence["generation"], world.generation)
        self.assertEqual(evidence["decision_signature"],
                         world.journal.entries[-1].decision_signature)
        self.assertEqual(len(world.transport.touches), 2)
        self.assertEqual(world.transport.reads, 2)
        self.assertEqual(world.fight_calls, 0)
        self.assertEqual(world.transport.act_calls, 0)


class FightResultMappingTests(CompositionAssertions, unittest.TestCase):
    """Exercise real non-mapping Fight results through the composition bridge."""

    @staticmethod
    def _digest(value):
        return "%064x" % value

    def _snapshot(self, screen, sequence):
        return fight_fixtures.faced_snapshot(
            screen, capture_seq=sequence,
            ram_sha256=self._digest(sequence),
            frame_sha256=self._digest(0x100 + sequence))

    def _fight_outcome(self, mode):
        planned = self._snapshot(fight_fixtures.action_screen(), 17)
        preflight = self._snapshot(fight_fixtures.action_screen(), 18)
        move = self._snapshot(fight_fixtures.move_screen(), 19)
        close = self._snapshot(fight_fixtures.close_screen(), 20)
        target = self._snapshot(fight_fixtures.target_screen(), 20)
        snapshots = {
            "confirmed": [preflight, move, close],
            "stopped": [preflight, self._snapshot(fight_fixtures.target_screen(), 19)],
            "target_unconfirmed": [preflight, move, target],
            "transport": [preflight, move],
        }
        if mode not in snapshots:
            raise AssertionError("unknown Fight outcome " + mode)
        transport = fight_fixtures.MockTransport(
            snapshots[mode], advance_captures=False,
            touch_fail_at=2 if mode == "transport" else None)
        journal = w5fight.DecisionJournal()
        planner = w5fight.FightPlanner(
            menus=fight_fixtures.FakeMenus(), transport=transport,
            journal=journal, allow_input=True)
        plan = planner.plan(planned, "move:0")
        try:
            outcome = planner.execute(plan)
        except w5fight.FightError as exc:
            if mode != "transport":
                raise
            outcome = exc
        if mode == "target_unconfirmed":
            self.assertEqual(outcome.status, "stopped")
            outcome = dataclasses.replace(
                outcome, status="target_unconfirmed", reason="target_unconfirmed")
        return outcome, planned, plan, journal, transport

    def _run_raw_outcome(self, raw_outcome, planned, plan, journal, transport,
                         swallow=True):
        adapters = mock_adapters()
        adapters.session.journal = journal
        adapters.session.arrival_facing = planned["arrival_facing"]
        adapters.session.battle_id = plan.battle_id
        adapters.session.generation = plan.generation
        if isinstance(raw_outcome, Exception):
            adapters["fight"].__func__.side_effect = raw_outcome
        else:
            adapters["fight"].__func__.return_value = raw_outcome
        observed = {}

        def runner(exact, _caps):
            try:
                observed["result"] = exact["fight"]("move:0")
            except Exception as exc:
                observed["exception"] = exc
                if not swallow:
                    raise
            outcome = success()
            outcome["input_log"] = ["fight"]
            return outcome

        result = wc.run_once(adapters, runner=runner)
        adapters["fight"].__func__.assert_called_once_with(adapters.session, "move:0")
        return result, observed, adapters

    def _run_outcome(self, mode, swallow=True):
        outcome, planned, plan, journal, transport = self._fight_outcome(mode)
        result, observed, adapters = self._run_raw_outcome(
            outcome, planned, plan, journal, transport, swallow=swallow)
        return result, observed, outcome, plan, journal, transport, adapters

    def assertConfirmationEvidence(self, result, observed, outcome, plan, journal):
        evidence = result["evidence"]
        mapped = observed["result"]
        self.assertIs(evidence["fight_owner_result"], outcome)
        self.assertIs(evidence["adapter_result"], mapped)
        self.assertIs(mapped["confirmation"], outcome)
        self.assertTrue(evidence["input_sent"])
        self.assertTrue(evidence["input_sent_by_adapter"]["fight"])
        self.assertNotIn("fight", evidence["input_sent_unknown"])
        self.assertEqual(evidence["battle_id"], plan.battle_id)
        self.assertEqual(evidence["generation"], plan.generation)
        self.assertEqual(tuple(evidence["journal"]), tuple(journal.entries))
        self.assertEqual(evidence["decision_signatures"], outcome.decision_signatures)
        arrival = outcome.arrival_facing
        self.assertIs(evidence["facing_checkpoint"], arrival)
        self.assertEqual(evidence["facing_identity"], w5facing.facing_identity(arrival))
        self.assertEqual(evidence["capture_seq"], arrival["capture_seq"])
        self.assertEqual(evidence["capture_digest"], w5facing.capture_digest(arrival))
        self.assertIsNone(result["input_log"])
        self.assertEqual(result["observed_input_log"], ["fight"])
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])

    def test_real_confirmed_confirmation_alone_maps_to_success(self):
        result, observed, outcome, plan, journal, transport, _adapters = \
            self._run_outcome("confirmed")
        self.assertTrue(result["ok"], result)
        self.assertIsInstance(outcome, w5fight.Confirmation)
        self.assertNotIsInstance(outcome, dict)
        mapped = observed["result"]
        self.assertTrue(mapped["ok"])
        self.assertFalse(mapped["input_uncertain"])
        self.assertEqual(mapped["status"], "confirmed")
        self.assertTrue(mapped["input_sent"])
        self.assertIs(mapped["confirmation"], outcome)
        self.assertEqual(mapped["battle_id"], plan.battle_id)
        self.assertEqual(mapped["generation"], plan.generation)
        self.assertEqual(mapped["journal"], outcome.journal)
        self.assertEqual(mapped["decision_signatures"], outcome.decision_signatures)
        self.assertEqual(mapped["capture_digest"], w5facing.capture_digest(outcome.arrival_facing))
        self.assertEqual(len(transport.touches), 2)
        self.assertEqual(transport.act_calls, 0)

    def test_real_stopped_and_target_unconfirmed_confirmations_are_uncertain(self):
        for mode, touch_count in (("stopped", 1), ("target_unconfirmed", 2)):
            with self.subTest(mode=mode):
                result, observed, outcome, plan, journal, transport, _adapters = \
                    self._run_outcome(mode)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                self.assertEqual(outcome.status, mode)
                mapped = observed["result"]
                self.assertFalse(mapped["ok"])
                self.assertTrue(mapped["input_uncertain"])
                self.assertTrue(mapped["input_sent"])
                self.assertEqual(mapped["status"], mode)
                self.assertEqual(
                    mapped["confirmation_error"]["code"], "FIGHT_NOT_CONFIRMED")
                self.assertConfirmationEvidence(
                    result, observed, outcome, plan, journal)
                self.assertIn(("fight", mapped), result["evidence"]["failed_adapter_results"])
                self.assertIn(("fight", mapped), result["evidence"]["uncertain_adapter_results"])
                self.assertEqual(len(transport.touches), touch_count)
                self.assertEqual(len(transport.touch_attempts), touch_count)
                self.assertEqual(transport.act_calls, 0)

    def test_fight_accepts_same_order_list_and_tuple_captures(self):
        planned = fight_fixtures.container_snapshot(
            fight_fixtures.action_screen(), 17, self._digest(17),
            self._digest(0x117), tuple)
        preflight = fight_fixtures.container_snapshot(
            fight_fixtures.action_screen(), 18, self._digest(18),
            self._digest(0x118), list)
        transition = fight_fixtures.container_snapshot(
            fight_fixtures.move_screen(), 19, self._digest(19),
            self._digest(0x119), tuple)
        after = fight_fixtures.container_snapshot(
            fight_fixtures.close_screen(), 20, self._digest(20),
            self._digest(0x120), list)
        transport = fight_fixtures.MockTransport(
            [preflight, transition, after], advance_captures=False)
        journal = w5fight.DecisionJournal()
        planner = w5fight.FightPlanner(
            menus=fight_fixtures.FakeMenus(), transport=transport,
            journal=journal, allow_input=True)
        plan = planner.plan(planned, "move:0")
        outcome = planner.execute(plan)
        self.assertEqual(outcome.status, "confirmed")
        self.assertIsInstance(outcome.arrival_facing["crossing_key"], list)
        result, observed, _adapters = self._run_raw_outcome(
            outcome, planned, plan, journal, transport)
        self.assertTrue(result["ok"], result)
        self.assertTrue(observed["result"]["ok"])
        self.assertEqual([entry.capture_seq for entry in outcome.journal], [18, 19])
        self.assertEqual(outcome.capture_seq, 20)
        self.assertEqual(len({
            w5facing.identity_digest(entry.arrival_facing) for entry in outcome.journal
        }), 1)
        self.assertEqual(len(transport.touches), 2)
        self.assertEqual(transport.act_calls, 0)

    def test_fight_order_rotation_blocks_before_any_touch(self):
        planned = fight_fixtures.container_snapshot(
            fight_fixtures.action_screen(), 17, self._digest(17),
            self._digest(0x117), tuple)
        rotated_key = (0, 320, 1, 319)
        rotated = fight_fixtures.container_snapshot(
            fight_fixtures.action_screen(), 18, self._digest(18),
            self._digest(0x118), list, key=rotated_key)
        transport = fight_fixtures.MockTransport([rotated], advance_captures=False)
        journal = w5fight.DecisionJournal()
        planner = w5fight.FightPlanner(
            menus=fight_fixtures.FakeMenus(), transport=transport,
            journal=journal, allow_input=True)
        plan = planner.plan(planned, "move:0")
        with self.assertRaises(w5fight.FightError) as caught:
            planner.execute(plan)
        error = caught.exception
        self.assertEqual(error.code, "ARRIVAL_FACING_CHANGED")
        self.assertFalse(error.input_sent)
        self.assertEqual(transport.touch_attempts, [])
        result, observed, _adapters = self._run_raw_outcome(
            error, planned, plan, journal, transport, swallow=True)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertIs(observed["exception"], error)
        self.assertIs(result["evidence"]["exception"], error)
        self.assertFalse(result["evidence"]["input_sent"])
        self.assertIsNone(result["input_log"])
        self.assertFalse(result["zero_input_proven"])
        self.assertEqual(transport.touch_attempts, [])
        self.assertEqual(transport.act_calls, 0)

    def test_confirmed_status_still_requires_journal_and_certain_markers(self):
        base = {
            "ok": True, "status": "confirmed", "input_sent": True,
            "touch_count": 1, "journal": ("entry",),
        }
        cases = (
            ("empty_journal", {"journal": ()}, "CONFIRMATION_MISSING"),
            ("empty_owner_journal", {"journal": SimpleNamespace(entries=())},
             "CONFIRMATION_MISSING"),
            ("malformed_uncertainty", {"input_uncertain": "yes"},
             "FIGHT_INPUT_UNCERTAIN"),
            ("null_uncertainty", {"input_uncertain": None}, "FIGHT_INPUT_UNCERTAIN"),
        )
        for label, change, code in cases:
            with self.subTest(label=label):
                adapters = mock_adapters()
                raw = dict(base)
                raw.update(change)
                adapters["fight"].__func__.return_value = raw
                observed = {}

                def runner(exact, _caps):
                    observed["result"] = exact["fight"]("move:0")
                    outcome = success()
                    outcome["input_log"] = ["fight"]
                    return outcome

                result = wc.run_once(adapters, runner=runner)
                self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
                self.assertFalse(observed["result"]["ok"])
                self.assertTrue(observed["result"]["input_sent"])
                self.assertEqual(observed["result"]["confirmation_error"]["code"], code)
                self.assertEqual(result["evidence"]["input_sent_unknown"], [])
                adapters["fight"].__func__.assert_called_once_with(
                    adapters.session, "move:0")

        outcome, planned, plan, journal, transport = self._fight_outcome("confirmed")
        outcome = dataclasses.replace(outcome, journal=())
        result, observed, _adapters = self._run_raw_outcome(
            outcome, planned, plan, journal, transport)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertFalse(observed["result"]["ok"])
        self.assertTrue(observed["result"]["input_sent"])
        self.assertEqual(observed["result"]["confirmation_error"]["code"],
                         "CONFIRMATION_MISSING")

    def test_missing_confirmation_is_unknown_input_not_success_or_zero(self):
        adapters = mock_adapters()
        adapters["fight"].__func__.return_value = None
        observed = {}

        def runner(exact, _caps):
            observed["result"] = exact["fight"]("move:0")
            return success()

        result = wc.run_once(adapters, runner=runner)
        self.assertRootBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        mapped = observed["result"]
        self.assertFalse(mapped["ok"])
        self.assertIsNone(mapped["status"])
        self.assertIsNone(mapped["input_sent"])
        self.assertEqual(mapped["confirmation_error"]["code"], "CONFIRMATION_MISSING")
        evidence = result["evidence"]
        self.assertIsNone(evidence["fight_owner_result"])
        self.assertEqual(evidence["input_sent_unknown"], ["fight"])
        self.assertEqual(evidence["input_receipt_log"], [
            {"adapter": "fight", "receipt_known": False, "input_sent": None},
        ])
        self.assertIsNone(result["input_log"])
        self.assertEqual(result["observed_input_log"], ["fight"])
        self.assertFalse(result["zero_input_proven"])
        adapters["fight"].__func__.assert_called_once_with(adapters.session, "move:0")

    def test_real_transport_fight_error_never_becomes_success_or_zero_input(self):
        for swallow, code in ((True, "INPUT_UNCERTAIN"), (False, "RUNNER_ERROR")):
            with self.subTest(swallow=swallow):
                result, observed, outcome, plan, journal, transport, _adapters = \
                    self._run_outcome("transport", swallow=swallow)
                self.assertRootBlocked(result, code, wi.DEFAULT_CAPS)
                self.assertIsInstance(outcome, w5fight.FightError)
                self.assertIs(observed["exception"], outcome)
                evidence = result["evidence"]
                self.assertIs(evidence["exception"], outcome)
                self.assertTrue(evidence["input_sent"])
                self.assertTrue(evidence["input_sent_by_adapter"]["fight"])
                self.assertNotIn("fight", evidence["input_sent_unknown"])
                self.assertEqual(evidence["battle_id"], plan.battle_id)
                self.assertEqual(evidence["generation"], plan.generation)
                self.assertEqual(len(evidence["journal"]), 2)
                self.assertEqual(tuple(evidence["journal"]), tuple(journal.entries))
                self.assertEqual(evidence["decision_signatures"], outcome.evidence["decision_signatures"])
                checkpoint = outcome.evidence["arrival_facing"]
                self.assertEqual(evidence["facing_checkpoint"], checkpoint)
                self.assertEqual(evidence["facing_identity"], w5facing.facing_identity(checkpoint))
                self.assertIsInstance(evidence["capture_digest"], str)
                self.assertIsNone(result["input_log"])
                self.assertEqual(result["observed_input_log"], ["fight"])
                self.assertFalse(result["zero_input_proven"])
                self.assertEqual(len(transport.touch_attempts), 2)
                self.assertEqual(len(transport.touches), 1)
                self.assertEqual(transport.act_calls, 0)


class OwnerSession:
    """Test-owned provenance bridge around actual offline owner APIs."""

    GENERATION = 4

    def __init__(self):
        self.game = g5rom.load()
        self.graph, _skipped = w5nav.build_graph(
            self.game.headers, self.game.zone_events, self.game.n_zones)
        self.start = evidence_position(319, 760, 648, "right")
        self.goal = evidence_position(320, 1, 5, "right")
        self.route = w5route.RouteAdapter(
            models=lambda zone: [], plan_facing=self._plan_facing,
            graph_loader=lambda: self.graph)
        self.sampler = w5atomic.AtomicSampler()
        self.journal = w5fight.DecisionJournal()
        self.exact = None
        self.captures = []
        self.samples = []
        self.touches = []
        self.act_calls = 0
        self.route_plan = None
        self.planner = None
        self.plan = None
        self.confirmation = None

    @property
    def adapters(self):
        return wc.offline_mock_adapters({
            "atomic_read": self.atomic_read, "plan_route": self.plan_route,
            "step_once": self.step_once, "fight": self.fight,
            "interact": self.interact, "advance": self.advance,
            "choose": self.choose, "wait": self.wait, "clock": self.clock,
        })

    def _plan_facing(self, evidence):
        key = (evidence["source_zone"], evidence["connect_index"],
               evidence["target_zone"], evidence["target_exit"])
        # Independent test authorization, never derived from ROM script timing.
        return {
            "attested": True, "crossing_key": key,
            "source_exit_dir": evidence["source_exit_dir"],
            "target_exit_dir": evidence["target_exit_dir"],
            "stage": evidence["stage"], "checkpoint": "post_script",
            "expected_facing": "right",
            "script_timing": {
                "authorized": True, "script_id": 9100,
                "timing": "after_field_init", "crossing_key": key,
                "expected_facing": "right",
            },
        }

    def plan_route(self, start, goal):
        plan = self.route.plan_route(start, goal)
        if plan.get("verified") is not True:
            raise AssertionError(plan.get("error"))
        self.route_plan = plan
        self._prepare_captures(plan)
        return plan

    def _prepare_captures(self, plan):
        step = next(step for step in plan["steps"] if step["kind"] == "crossing")
        template = copy.deepcopy(step["crossing"]["arrival"]["checkpoint"])
        if set(template) != w5route.PLAN_FACING_FIELDS:
            raise AssertionError("unexpected route facing template schema")
        position = copy.deepcopy(step["end"])
        screens = (
            fight_fixtures.action_screen(), fight_fixtures.action_screen(),
            fight_fixtures.move_screen(), fight_fixtures.close_screen(),
        )
        input_sequences = (0, 0, 1, 2)
        for index, screen in enumerate(screens):
            seq = 17 + index
            raw = atomic_fixtures.build_ram()
            raw[0] = index + 1  # Unrelated captured byte: change only the RAM digest.
            ram_hash = hashlib.sha256(bytes(raw)).hexdigest()
            frame_hash = hashlib.sha256(("owner-frame-%d" % seq).encode("utf-8")).hexdigest()
            evidence = atomic_fixtures.make_evidence(
                raw, seq=seq, input_seq=input_sequences[index])
            for endpoint in ("before", "after"):
                evidence[endpoint].update(
                    frame=1000 + seq, revision=self.GENERATION,
                    frame_sha256=frame_hash)
            record = copy.deepcopy(template)
            record.update(
                generation=self.GENERATION, capture_seq=seq,
                before_ram_sha256=ram_hash, after_ram_sha256=ram_hash,
                before_frame_sha256=frame_hash, after_frame_sha256=frame_hash)
            if set(record) != w5route.ARRIVAL_FACING_FIELDS:
                raise AssertionError("unexpected fresh facing schema")
            self.captures.append(atomic_fixtures.make_capture(
                raw, active=True, seq=seq, input_seq=input_sequences[index],
                generation=self.GENERATION, evidence=evidence,
                arrival_facing=record, position=copy.deepcopy(position),
                screen=screen, party=[fight_fixtures.party_mon()]))

    def atomic_read(self):
        if not self.captures:
            raise AssertionError("route plan must precede atomic captures")
        sample = self.sampler.read(self.captures.pop(0))
        self.samples.append(sample)
        return sample

    def _fight_snapshot(self, sample):
        snapshot = dict(sample)
        snapshot["classification"] = g5battlekind.classify_battle_kind(sample["ram"])
        return snapshot

    def read(self):
        return self._fight_snapshot(self.exact["atomic_read"]())

    def touch(self, x, y):
        if not (type(x) is int and type(y) is int and 0 <= x < 256 and 0 <= y < 192):
            raise AssertionError("non-native fake touch")
        self.touches.append((x, y))

    def act(self, *_args, **_kwargs):
        self.act_calls += 1
        raise AssertionError("public act is forbidden")

    def fight(self, selector):
        initial = self._fight_snapshot(self.exact["atomic_read"]())
        # Opt-in applies only to this fake transport, never to production input.
        self.planner = w5fight.FightPlanner(
            menus=fight_fixtures.FakeMenus(), transport=self,
            journal=self.journal, allow_input=True)
        self.plan = self.planner.plan(initial, selector)
        self.confirmation = self.planner.execute(self.plan)
        if self.confirmation.status != "confirmed":
            raise AssertionError(self.confirmation.reason)
        return self.confirmation

    def step_once(self, *_args):
        raise AssertionError("route input is not used in this two-Fight-touch test")

    def interact(self):
        raise AssertionError("unexpected interact")

    def advance(self):
        raise AssertionError("unexpected advance")

    def choose(self, *_args):
        raise AssertionError("unexpected choose")

    def wait(self, *_args):
        raise AssertionError("unexpected wait")

    def clock(self):
        return 0


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class ActualOwnerCompositionTests(CompositionAssertions, unittest.TestCase):
    def test_actual_owners_two_touches_with_fresh_captures_and_stable_identity(self):
        session = OwnerSession()

        def runner(exact, caps):
            session.exact = exact
            exact["plan_route"](session.start, session.goal)
            exact["fight"]("move:0")
            return {
                "ok": True, "state": wi.DONE, "history": [wi.PREFLIGHT, wi.DONE],
                "counts": dict(zero_counts(), battle_turns=1), "caps": dict(caps),
                "input_log": ["fight"],
            }

        result = wc.run_once(session.adapters, runner=runner)
        self.assertTrue(result["ok"], result)
        self.assertFalse(wc.PRODUCTION_INPUT_ENABLED)
        self.assertIsNone(session.route._press)
        self.assertIsInstance(session.route, w5route.RouteAdapter)
        self.assertIsInstance(session.sampler, w5atomic.AtomicSampler)
        self.assertIsInstance(session.planner, w5fight.FightPlanner)
        self.assertIsInstance(session.confirmation, w5fight.Confirmation)
        self.assertEqual(session.touches, [(127, 84), (64, 56)])
        self.assertEqual(session.act_calls, 0)
        self.assertEqual(len(session.samples), 4)
        self.assertEqual(session.captures, [])

        sequences = [sample["evidence"]["before"]["capture_seq"]
                     for sample in session.samples]
        self.assertEqual(sequences, [17, 18, 19, 20])
        self.assertEqual(len({sample["ram"].sha256 for sample in session.samples}), 4)
        self.assertEqual(len({sample["evidence"]["before"]["frame_sha256"]
                              for sample in session.samples}), 4)
        records = [sample["arrival_facing"] for sample in session.samples]
        self.assertEqual(len({w5facing.identity_digest(record) for record in records}), 1)
        self.assertEqual(len({w5facing.capture_digest(record) for record in records}), 4)
        self.assertTrue(all(record["script_timing"]["authorized"] is True
                            and record["script_timing"]["timing"] == "after_field_init"
                            for record in records))

        entries = session.confirmation.journal
        self.assertEqual(len(entries), 2)
        self.assertLess(entries[0].capture_seq, entries[1].capture_seq)
        self.assertEqual(entries[0].facing_identity, entries[1].facing_identity)
        self.assertNotEqual(entries[0].capture_digest, entries[1].capture_digest)
        self.assertEqual(session.confirmation.capture_seq, sequences[-1])


if __name__ == "__main__":
    unittest.main()
