"""Independent adversarial reviewer B — offline, mocks only.

Distinct angle from reviewer A: this module attacks the *composition gate*
(``w5composition``) as the single choke point that must fail closed even when
its injected adapters or runner are hostile, and re-checks the cross-owner
schema that the real ``w5route``/``w5iteration`` owners hand it.  No emulator,
controller, live RAM, OCR, network, build, cheat, RAM write, save edit or port
is used; every transport is a mock and ``test_00_offline`` is imported before
any project module.

Every case asserts a safety property, never a weaker one.  A case that starts
failing means either production regressed or the contract moved; both are
investigated, never silenced.  If an attack below is ever accepted (no block,
or a false success/zero-input proof), it is a reproducible safety hole.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede every project import)

import copy
import types
import unittest
from unittest import mock

import w5composition as wc
import w5iteration as wi
import w5route

import test_composition_adversarial as fx_comp
import test_w5iteration as fx_iter


class _Adapters(dict):
    """Mock adapter map with one shared fake session (no live driver)."""


def _mock_adapters(optional=()):
    adapters = _Adapters()
    adapters.session = mock.Mock(name="AtomicSession")
    for name in wc.ADAPTER_NAMES + tuple(optional):
        adapters[name] = types.MethodType(mock.Mock(name=name), adapters.session)
    return wc.offline_mock_adapters(adapters)


def _mock(adapter):
    return adapter.__func__ if isinstance(adapter, types.MethodType) else adapter


def _full_step(direction="right"):
    dx, dy = wi.DIRECTIONS[direction]
    start = {"zone": 319, "x": 10, "y": 10, "height": 0, "facing": direction}
    end = dict(start, x=10 + dx, y=10 + dy)
    return {
        "direction": direction, "start": start, "end": end, "kind": "local",
        "crossing": None, "crossing_evidence": None, "generation": 7,
        "plan_digest": "offline-plan", "step_index": 0, "evidence": {},
    }


def _movement_ok(status="STEP_VERIFIED", **changes):
    result = {
        "ok": True, "status": status, "input_sent": True,
        "input_uncertain": False,
    }
    result.update(changes)
    return result


def _success(input_log, caps):
    return {
        "ok": True, "state": wi.DONE, "history": [wi.PREFLIGHT, wi.DONE],
        "counts": {name: 0 for name in wc.COUNT_NAMES},
        "caps": dict(caps), "input_log": list(input_log),
    }


def _run(adapters, runner):
    return wc.run_once(adapters, runner=runner)


class _BlockAssertions:
    def assertBlocked(self, result, code, caps=None):
        self.assertIsInstance(result, dict, result)
        self.assertIs(result.get("ok"), False, result)
        self.assertEqual(result.get("state"), wi.BLOCKED, result)
        self.assertEqual(result.get("blocker"), code, result)
        error = result.get("error")
        self.assertIsInstance(error, dict, result)
        self.assertEqual(error.get("code"), code, result)
        self.assertIsInstance(error.get("message"), str, result)
        self.assertIsInstance(result.get("evidence"), dict, result)
        self.assertIs(type(result.get("input_uncertain")), bool, result)
        self.assertIs(type(result.get("zero_input_proven")), bool, result)
        self.assertFalse(result.get("zero_input_proven"), result)
        self.assertIsInstance(result.get("observed_input_log"), list, result)
        if caps is not None:
            self.assertEqual(result.get("caps"), caps, result)
        return result


class CrossOwnerSchemaDriftTests(_BlockAssertions, unittest.TestCase):
    """Three owners must agree on the full planned-record schema."""

    def test_field_sets_agree_across_route_iteration_and_composition(self):
        self.assertEqual(wc.ROUTE_STEP_FIELDS, w5route.STEP_FIELDS)
        # A real w5route step carries every field; w5iteration._plan preserves
        # them (it only rewrites crossing_evidence on crossing steps).
        local = fx_comp.full_step()
        self.assertEqual(wc.ROUTE_STEP_FIELDS <= set(local), True)
        self.assertTrue(wc._full_planned_record(local))
        planned = wi._plan(
            {"verified": True, "zone_path": (319,), "steps": [local],
             "final_return": False},
            local["start"], local["end"], (319,),
        )
        self.assertEqual(len(planned), 1)
        self.assertEqual(wc.ROUTE_STEP_FIELDS <= set(planned[0]), True)
        self.assertTrue(wc._full_planned_record(planned[0]))

    def test_drifted_or_mistyped_full_record_blocks_before_input(self):
        cases = []

        def drop_field(record):
            record.pop("crossing_evidence")

        cases.append(("missing-crossing-evidence", drop_field))

        def bool_in_position(record):
            record["start"]["x"] = True

        cases.append(("bool-in-position", bool_in_position))

        def container_position(record):
            record["start"] = [record["start"][key]
                               for key in ("zone", "x", "y", "height", "facing")]

        cases.append(("list-position", container_position))

        def bool_generation(record):
            record["generation"] = True

        cases.append(("bool-generation", bool_generation))

        def tuple_direction(record):
            record["direction"] = ("right",)

        cases.append(("tuple-direction", tuple_direction))

        for label, mutate in cases:
            with self.subTest(case=label):
                record = _full_step()
                mutate(record)
                adapters = _mock_adapters()
                _mock(adapters["step_once"]).return_value = _movement_ok()

                def runner(exact, caps, record=record):
                    exact["step_once"]("right", record)
                    return _success(["step_once"], caps)

                result = _run(adapters, runner)
                self.assertBlocked(result, "STEP_CONTEXT_INVALID", wi.DEFAULT_CAPS)
                self.assertEqual(result["observed_input_log"], [])
                _mock(adapters["step_once"]).assert_not_called()


class PendingAndResolverMatrixTests(_BlockAssertions, unittest.TestCase):
    """Pending status and resolver results must fail closed for every ok type."""

    def test_arrival_pending_ok_variants_never_become_success(self):
        for ok_value in (True, False, None, "yes", 0, 1.0):
            with self.subTest(ok=ok_value):
                adapters = _mock_adapters(("resolve_pending",))
                _mock(adapters["step_once"]).return_value = _movement_ok(
                    "ARRIVAL_PENDING", ok=ok_value)

                def runner(exact, caps):
                    exact["step_once"]("right", _full_step())
                    return _success(["step_once"], caps)

                result = _run(adapters, runner)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["observed_input_log"], ["step_once"])
                self.assertFalse(result["zero_input_proven"])

    def test_resolver_missing_or_non_bool_ok_never_clears_pending(self):
        bad_resolutions = (
            None, False, "verified", [], {},
            {"ok": None}, {"ok": 1}, {"ok": "yes"},
            {"ok": False, "status": "ARRIVAL_VERIFIED"},
        )
        for resolution in bad_resolutions:
            with self.subTest(resolution=resolution):
                adapters = _mock_adapters(("resolve_pending",))
                _mock(adapters["resolve_pending"]).return_value = resolution

                def runner(exact, caps, resolution=resolution):
                    exact["resolve_pending"](resolution)
                    return _success([], caps)

                result = _run(adapters, runner)
                self.assertFalse(result["ok"], result)
                self.assertEqual(result["observed_input_log"], [])
                self.assertFalse(result["zero_input_proven"])

    def test_pending_ok_none_still_requires_resolver_port(self):
        adapters = _mock_adapters()
        _mock(adapters["step_once"]).return_value = _movement_ok(
            "ARRIVAL_PENDING", ok=None)

        def runner(exact, caps):
            exact["step_once"]("right", _full_step())
            return _success(["step_once"], caps)

        result = _run(adapters, runner)
        self.assertBlocked(result, "RESOLVE_PENDING_REQUIRED", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["step_once"])


class AtomicArrivalFacingTests(_BlockAssertions, unittest.TestCase):
    """Contradictory checkpoint evidence must be rejected, not normalized."""

    def test_contradictory_arrival_facing_fields_block(self):
        cases = (
            ("attested", lambda s: s["arrival_facing"].__setitem__("attested", False)),
            ("generation", lambda s: s["arrival_facing"].__setitem__(
                "generation", s["generation"] + 1)),
            ("capture_seq", lambda s: s["arrival_facing"].__setitem__(
                "capture_seq", s["evidence"]["before"]["capture_seq"] + 1)),
            ("ram_hash", lambda s: s["arrival_facing"].__setitem__(
                "before_ram_sha256", "0" * 64)),
            ("script_timing", lambda s: s["arrival_facing"].__setitem__(
                "script_timing", {"authorized": True})),
            ("checkpoint", lambda s: s["arrival_facing"].__setitem__(
                "checkpoint", "post_script")),
            ("expected_facing", lambda s: s["arrival_facing"].__setitem__(
                "expected_facing", "left")),
        )
        for label, mutate in cases:
            with self.subTest(field=label):
                sample = fx_comp.atomic_sample(3)
                mutate(sample)
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    wc.validate_atomic_sample(sample, require_arrival_facing=True)
                self.assertIsInstance(caught.exception.code, str)
                self.assertTrue(caught.exception.code)

    def test_sequence_regressions_block(self):
        sample = fx_comp.atomic_sample(3)
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.validate_atomic_sample(sample, previous_capture_seq=3)
        self.assertEqual(caught.exception.code, "CAPTURE_SEQUENCE")
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.validate_atomic_sample(sample, previous_input_seq=99)
        self.assertEqual(caught.exception.code, "INPUT_SEQUENCE")

    def test_valid_arrival_facing_is_not_over_blocked(self):
        sample = fx_comp.atomic_sample(3)
        self.assertIs(wc.validate_atomic_sample(
            sample, require_arrival_facing=True), sample)


class RunnerReconciliationTests(_BlockAssertions, unittest.TestCase):
    """A runner never turns uncertain observed input into success or zero-input proof."""

    def test_swallowed_adapter_exception_cannot_become_success(self):
        adapters = _mock_adapters()
        _mock(adapters["wait"]).side_effect = RuntimeError("input exception")

        def runner(exact, caps):
            try:
                exact["wait"](0)
            except RuntimeError:
                pass
            return _success(["wait"], caps)

        result = _run(adapters, runner)
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["wait"])
        self.assertTrue(result["input_uncertain"])

    def test_success_with_missing_input_receipt_cannot_become_zero_input(self):
        adapters = _mock_adapters()
        _mock(adapters["wait"]).return_value = {"ok": True}

        def runner(exact, caps):
            exact["wait"](0)
            return _success(["wait"], caps)

        result = _run(adapters, runner)
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["wait"])

    def test_false_zero_input_proof_on_blocked_result_is_rejected(self):
        adapters = _mock_adapters()

        def runner(_exact, caps):
            result = _success([], caps)
            result["ok"] = False
            result["state"] = wi.BLOCKED
            result["history"] = [wi.PREFLIGHT, wi.BLOCKED]
            result["blocker"] = "TEST"
            result["error"] = {"code": "TEST", "message": "x"}
            result["zero_input_proven"] = True
            return result

        result = _run(adapters, runner)
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertFalse(result["zero_input_proven"])


class IterationSafetyTests(_BlockAssertions, unittest.TestCase):
    """Real w5iteration runner invariants behind the composition gate."""

    def test_early_victory_without_fight_never_reaches_done(self):
        world = fx_iter.FakeWorld()
        original_field = world.field_step

        def immediate_final(context):
            result = original_field(context)
            if context["kind"] == "grass" and wi._active_status(world.battle_status):
                world.mode = "battle_end"
                world.screen = fx_iter.screen("battle_end", "a", text=99)
                world.classification = fx_iter.final_result(1)
            return result

        world.field_step = immediate_final
        _machine, result, _classifier = fx_iter.run_machine(world)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["blocker"], "FIGHT_REQUIRED")
        self.assertEqual(result["counts"]["battle_turns"], 0)
        self.assertEqual(world.fight_calls, 0)
        self.assertNotIn(wi.DONE, result["history"])

    def test_healing_regression_hidden_between_return_samples_blocks(self):
        world = fx_iter.FakeWorld()
        holder = {}
        original_read = world.atomic_read

        def atomic_read():
            sample = original_read()
            machine = holder.get("machine")
            if (machine is not None and machine.state == wi.RETURN
                    and len(machine.input_log) == 26):
                sample["party"][0]["hp"] -= 1
                # The next sample is healthy; the bad sample must still block.
                world.party = fx_iter.party(healed=True)
            return sample

        world.atomic_read = atomic_read
        machine = wi._Machine(world.adapters, None)
        holder["machine"] = machine
        with mock.patch.object(
                wi.g5battlekind, "classify_battle_kind",
                side_effect=lambda ram: copy.deepcopy(ram.classification)):
            result = machine.run()

        self.assertFalse(result["ok"], result)
        self.assertEqual(result["blocker"], "HEAL_VERIFICATION_FAILED")
        self.assertNotIn(wi.DONE, result["history"])
        self.assertEqual(result["history"][-3:],
                         [wi.VERIFY, wi.RETURN, wi.BLOCKED])
        self.assertEqual(result["counts"]["battle_turns"], 1)


class LegacyBypassTests(_BlockAssertions, unittest.TestCase):
    """Legacy/public paths cannot emit input without validation."""

    def test_legacy_entry_points_are_disabled(self):
        import w5battle
        import w5farm
        import w5loop

        result = w5loop.run_iteration({})
        self.assertEqual(result, w5loop._disabled_result())

        for function in (w5farm.heal, w5farm.battle, w5farm.farm):
            with self.subTest(function=function.__name__):
                with self.assertRaises(w5farm.FarmError):
                    function()

        controller = w5battle.BattleInput({}, mock.Mock(), mock.Mock())
        calls = (("choose", (None,)), ("fight", ()), ("run", ()))
        for name, args in calls:
            with self.subTest(method=name):
                with self.assertRaises(w5battle.BattleInputError):
                    getattr(controller, name)(*args)

    def test_low_level_primitives_are_rejected_by_composition(self):
        import w5ram

        adapters = _mock_adapters()
        adapters["step_once"] = w5ram.press
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.compose(adapters)
        self.assertEqual(caught.exception.code, wc.LIVE_DRIVER_IMPORT)

    def test_low_level_primitives_hit_the_offline_guard(self):
        import w5ram

        for function, args in ((w5ram.press, ("a",)), (w5ram.step, ("up",))):
            with self.subTest(function=function.__name__):
                with self.assertRaisesRegex(RuntimeError, "OFFLINE_TEST_BOOTSTRAP"):
                    function(*args)


if __name__ == "__main__":
    unittest.main()
