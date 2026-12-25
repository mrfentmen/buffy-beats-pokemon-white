"""Independent, single-run offline cycles through public owner APIs.

Every world, RAM object, classifier, adapter, and transport is mocked.  This
module proves terminal state and exact input counts only; it is not live
readiness evidence.  ``test_00_offline`` precedes every project import.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: E402,F401  (must precede every project import)

from collections import Counter
import copy
import types
import unittest
from unittest import mock

import w5composition as wc  # noqa: E402
import w5iteration as wi  # noqa: E402
import w5route  # noqa: E402
import test_w5iteration as fx  # noqa: E402  (test-owned fake adapters only)


GRASS = {"zone": 319, "x": 748, "y": 642, "height": 0, "facing": "right"}
APPROACH = {"zone": 398, "x": 7, "y": 12, "height": 0, "facing": "up"}
RETURN_GRASS = dict(GRASS, facing="left")
SUCCESS_HISTORY = [
    wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.CENTER,
    wi.NURSE, wi.VERIFY, wi.RETURN, wi.DONE,
]
SUCCESS_INPUTS = {
    "field_step": 2, "step_once": 20, "fight": 1, "advance": 5,
    "interact": 1, "choose": 1, "wait": 1,
}


def counts(**updates):
    result = {name: 0 for name in wc.COUNT_NAMES}
    result.update(updates)
    return result


SUCCESS_COUNTS = counts(
    grass_steps=1, battle_turns=1, battle_polls=4, battle_advances=2,
    advances=5, route_steps=20, encounters=1, nurse_interactions=1,
    blocked_up_steps=1, yes=1, nurse_advances=3, nurse_polls=6,
    wait_calls=1, wait_frames=30,
)


def run_public(world, options=None):
    """Call the public iteration runner once, with only its classifier mocked."""
    def classify(ram):
        return copy.deepcopy(ram.classification)

    with mock.patch.object(wi.g5battlekind, "classify_battle_kind",
                           side_effect=classify) as classifier, \
            mock.patch.object(wi, "run_iteration", wraps=wi.run_iteration) as runner:
        result = wi.run_iteration(world.adapters, options)
    runner.assert_called_once()
    return result, classifier


def pending_first_route_step(world, _match, result):
    if world.mode == "route_out" and not world.behavior.get("_pending_sent"):
        world.behavior["_pending_sent"] = True
        return {"ok": None, "status": "ARRIVAL_PENDING", "input_sent": True}
    return result


def assert_terminal(case, result, state, history, blocker=None):
    case.assertEqual(result["state"], state, result)
    case.assertEqual(result["history"], history, result)
    if blocker is None:
        case.assertTrue(result["ok"], result)
    else:
        case.assertFalse(result["ok"], result)
        case.assertEqual(result["blocker"], blocker, result)
        case.assertEqual(result["error"]["code"], blocker, result)


def assert_inputs(case, result, world, expected):
    case.assertEqual(Counter(result["input_log"]), Counter(expected))
    case.assertEqual(Counter(entry[0] for entry in world.actions), Counter(expected))
    case.assertEqual(len(result["input_log"]), sum(expected.values()))


def crossing_key(crossing):
    return (crossing["source_zone"], crossing["connect_index"],
            crossing["target_zone"], crossing["target_exit"])


def recorded_world(**behavior):
    """Record the actual samples consumed without synthesizing evidence."""
    world = fx.FakeWorld(**behavior)
    world.read_samples = []
    original_read = world.atomic_read

    def read_sample():
        sample = original_read()
        world.read_samples.append(copy.deepcopy(sample))
        return sample

    world.atomic_read = read_sample
    return world


def assert_truthful_return(case, world):
    case.assertEqual([plan["final_return"] for plan in world.plans],
                     [False, False, True])
    for index, plan in enumerate(world.plans):
        crossings = [step for step in plan["steps"] if step.get("crossing") is not None]
        for step in crossings:
            crossing = step["crossing"]
            arrival = crossing["arrival"]
            checkpoint = arrival["checkpoint"]
            expected_stage = ("final_return" if index == 2 and step is crossings[-1]
                              else "arrival")
            case.assertEqual(crossing["stage"], expected_stage)
            case.assertEqual(set(checkpoint), w5route.PLAN_FACING_FIELDS)
            case.assertEqual(checkpoint["stage"], expected_stage)
            case.assertEqual(checkpoint["checkpoint"], arrival["facing_source"])
            case.assertEqual(checkpoint["expected_facing"], step["end"]["facing"])
            case.assertEqual(checkpoint["crossing_key"], crossing_key(crossing))
            case.assertEqual(checkpoint["source_exit_dir"], crossing["source_exit_dir"])
            case.assertEqual(checkpoint["target_exit_dir"], crossing["target_exit_dir"])
            case.assertTrue(checkpoint["attested"])

    final_step = [step for step in world.plans[2]["steps"]
                  if step.get("crossing") is not None][-1]
    final_checkpoint = final_step["crossing"]["arrival"]["checkpoint"]
    case.assertEqual(final_step["crossing"]["stage"], "final_return")
    case.assertEqual(final_checkpoint["stage"], "final_return")
    final_sample = world.read_samples[-1]
    fresh = final_sample["arrival_facing"]
    case.assertIsNotNone(fresh)
    for field in w5route.PLAN_FACING_FIELDS:
        case.assertEqual(fresh.get(field), final_checkpoint.get(field), field)
    case.assertEqual(fresh["stage"], "final_return")
    case.assertEqual(final_sample["position"], final_step["end"])


class SmallCycleTests(unittest.TestCase):
    def test_successful_wild_heal_return_cycle(self):
        world = recorded_world()
        result, classifier = run_public(world)

        assert_terminal(self, result, wi.DONE, SUCCESS_HISTORY)
        assert_truthful_return(self, world)
        self.assertEqual(result["counts"], SUCCESS_COUNTS)
        self.assertEqual(result["position"], RETURN_GRASS)
        assert_inputs(self, result, world, SUCCESS_INPUTS)
        self.assertEqual(world.route_calls_at_first_input, 3)
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual(world.nurse_up_calls, 1)
        self.assertEqual(classifier.call_count, len(world.active_rams))
        self.assertEqual(len(world.active_rams), 3)
        self.assertTrue(all(ram.classification["kind"] == "wild"
                            for ram in world.active_rams))
        self.assertTrue(all(mon["hp"] == mon["max_hp"] and mon["status_raw"] == 0
                            for mon in world.party))

    def test_grass_cap_no_encounter_is_terminal(self):
        world = fx.FakeWorld(encounter=False)
        result, classifier = run_public(world, {"max_grass_steps": 2})

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.GRASS, wi.BLOCKED], "NO_ENCOUNTER")
        self.assertEqual(result["counts"], counts(grass_steps=2))
        self.assertEqual(result["position"], RETURN_GRASS)
        assert_inputs(self, result, world, {"field_step": 2})
        classifier.assert_not_called()
        self.assertEqual(world.fight_calls, 0)

    def test_battle_turn_cap_is_terminal_after_one_fight(self):
        world = fx.FakeWorld(repeat_decision=True)
        result, classifier = run_public(world, {"max_battle_turns": 1})

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.BLOCKED],
                        "BATTLE_TURN_CAP")
        self.assertEqual(result["counts"], counts(
            grass_steps=1, battle_turns=1, battle_polls=2, encounters=1))
        self.assertEqual(result["position"], GRASS)
        assert_inputs(self, result, world, {"field_step": 1, "fight": 1})
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual(world.screen["turn"], 1)
        self.assertEqual(classifier.call_count, 2)

    def test_counter_missing_receipt_stops_before_interact(self):
        world = fx.FakeWorld(counter_result={"ok": True, "status": "COUNTER_BLOCKED"})
        result, classifier = run_public(world)

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.CENTER,
                         wi.NURSE, wi.BLOCKED], "INPUT_NOT_CONFIRMED")
        self.assertEqual(result["counts"], counts(
            grass_steps=1, battle_turns=1, battle_polls=4, battle_advances=2,
            advances=2, route_steps=10, encounters=1, blocked_up_steps=1))
        self.assertEqual(result["position"], APPROACH)
        assert_inputs(self, result, world, {
            "field_step": 2, "step_once": 10, "fight": 1, "advance": 2,
        })
        self.assertEqual(world.nurse_up_calls, 1)
        self.assertNotIn("interact", result["input_log"])
        self.assertEqual(classifier.call_count, len(world.active_rams))

    def test_pending_resolution_success_is_read_only(self):
        world = recorded_world(with_resolver=True,
                               step_result=pending_first_route_step)
        result, classifier = run_public(world)

        assert_terminal(self, result, wi.DONE, SUCCESS_HISTORY)
        assert_truthful_return(self, world)
        self.assertEqual(result["counts"], SUCCESS_COUNTS)
        self.assertEqual(result["position"], RETURN_GRASS)
        assert_inputs(self, result, world, SUCCESS_INPUTS)
        self.assertEqual(len(world.resolver_calls), 1)
        self.assertEqual(world.resolver_calls[0]["position"],
                         world.plans[0]["steps"][0]["end"])
        self.assertNotIn("resolve_pending", result["input_log"])
        self.assertNotIn("resolve_pending", [entry[0] for entry in world.actions])
        self.assertEqual(classifier.call_count, len(world.active_rams))

    def test_pending_resolution_failure_is_terminal(self):
        def failed_resolution(_world, _sample):
            return {"ok": False, "status": "STALE_STEP", "input_sent": False}

        world = fx.FakeWorld(with_resolver=True,
                             step_result=pending_first_route_step,
                             resolve_result=failed_resolution)
        result, classifier = run_public(world)

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.CENTER, wi.BLOCKED],
                        "PENDING_RESOLUTION_FAILED")
        self.assertEqual(result["counts"], counts(
            grass_steps=1, battle_turns=1, battle_polls=4, battle_advances=2,
            advances=2, route_steps=1, encounters=1))
        self.assertEqual(result["position"], world.plans[0]["steps"][0]["end"])
        assert_inputs(self, result, world, {
            "field_step": 1, "step_once": 1, "fight": 1, "advance": 2,
        })
        self.assertEqual(len(world.resolver_calls), 1)
        self.assertNotIn("resolve_pending", result["input_log"])
        self.assertEqual(classifier.call_count, len(world.active_rams))

    def test_zero_fight_victory_is_rejected_before_advance(self):
        world = fx.FakeWorld()
        original_field = world.field_step

        def immediate_final(context):
            result = original_field(context)
            if context["kind"] == "grass" and world.battle_status in wi.BATTLE_STATUSES:
                world.mode = "battle_end"
                world.screen = fx.screen("battle_end", "a", text=99)
                world.classification = fx.final_result(1)
            return result

        world.field_step = immediate_final
        result, classifier = run_public(world)

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.BLOCKED],
                        "FIGHT_REQUIRED")
        self.assertEqual(result["counts"], counts(
            grass_steps=1, battle_polls=1, encounters=1))
        self.assertEqual(result["position"], GRASS)
        assert_inputs(self, result, world, {"field_step": 1})
        self.assertEqual(world.position, GRASS)
        self.assertEqual(world.fight_calls, 0)
        self.assertNotIn("fight", result["input_log"])
        self.assertNotIn("advance", result["input_log"])
        classifier.assert_called_once()

    def test_transient_return_healing_regression_blocks_done(self):
        def regress(sample):
            if (fx.location(sample["position"]) == fx.location(GRASS)
                    and sample["screen"]["kind"] == "overworld"
                    and sample["generation"] == 1
                    and sample["party"][0]["hp"] == 20):
                sample["party"][0]["hp"] = 19
            return sample

        world = fx.FakeWorld(sample_edit=regress)
        result, _classifier = run_public(world)

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.CENTER,
                         wi.NURSE, wi.VERIFY, wi.RETURN, wi.BLOCKED],
                        "HEAL_VERIFICATION_FAILED")
        self.assertEqual(result["counts"], SUCCESS_COUNTS)
        self.assertEqual(result["position"], fx.pos(320, 1, 4, "left"))
        assert_inputs(self, result, world, SUCCESS_INPUTS)
        self.assertEqual(world.position, RETURN_GRASS)
        self.assertTrue(all(mon["hp"] == mon["max_hp"] and mon["status_raw"] == 0
                            for mon in world.party))
        self.assertEqual(len(world.actions), sum(SUCCESS_INPUTS.values()))

    def test_timeout_before_any_input_has_zero_counts_and_log(self):
        world = fx.FakeWorld()
        world.clock = lambda: 601.0 if world.reads else 0.0
        result, _classifier = run_public(world)

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.BLOCKED], "TIMEOUT")
        self.assertEqual(result["counts"], counts())
        self.assertNotIn("position", result)
        assert_inputs(self, result, world, {})
        self.assertEqual(world.reads, 1)
        self.assertEqual(world.route_calls, [])

    def test_malformed_resolver_results_are_terminal_and_read_only(self):
        cases = (
            ("non_mapping", "not-a-mapping"),
            ("wrong_status", {"ok": True, "status": "STALE_STEP",
                              "input_sent": False}),
            ("input_sent_true", {"ok": True, "status": "ARRIVAL_VERIFIED",
                                 "input_sent": True}),
            ("ok_false_verified", {"ok": False, "status": "ARRIVAL_VERIFIED",
                                   "input_sent": False}),
        )
        for name, malformed in cases:
            with self.subTest(case=name):
                world = fx.FakeWorld(
                    with_resolver=True, step_result=fx.pending_first_route_step,
                    resolve_result=lambda _w, _s, m=malformed: m)
                result, _classifier = run_public(world)

                assert_terminal(self, result, wi.BLOCKED,
                                [wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.CENTER,
                                 wi.BLOCKED], "PENDING_RESOLUTION_FAILED")
                self.assertEqual(result["counts"], counts(
                    grass_steps=1, battle_turns=1, battle_polls=4,
                    battle_advances=2, advances=2, route_steps=1, encounters=1))
                self.assertEqual(result["position"], fx.pos(320, 1, 4, "right"))
                assert_inputs(self, result, world, {
                    "field_step": 1, "step_once": 1, "fight": 1, "advance": 2,
                })
                self.assertEqual(len(world.resolver_calls), 1)
                self.assertNotIn("resolve_pending", result["input_log"])
                self.assertNotIn("resolve_pending",
                                 [entry[0] for entry in world.actions])

    def test_wrong_final_return_stage_blocks_before_any_input(self):
        def wrong_stage(index, plan):
            if index == 2:
                step = [step for step in plan["steps"]
                        if step.get("crossing") is not None][-1]
                step["crossing"]["stage"] = "arrival"
                step["crossing"]["arrival"]["checkpoint"]["stage"] = "arrival"
            return plan

        world = fx.FakeWorld(plan_edit=wrong_stage)
        result, classifier = run_public(world)

        assert_terminal(self, result, wi.BLOCKED,
                        [wi.PREFLIGHT, wi.BLOCKED], "ARRIVAL_FACING_UNPROVEN")
        self.assertEqual(result["counts"], counts())
        self.assertEqual(result["position"], GRASS)
        assert_inputs(self, result, world, {})
        self.assertEqual(world.reads, 1)
        self.assertEqual(len(world.route_calls), 3)
        classifier.assert_not_called()

    def test_exception_uncertainty_is_not_zero_input(self):
        class AdapterMap(dict):
            pass

        adapters = AdapterMap()
        adapters.session = mock.Mock(name="AtomicSession")
        for name in wc.ADAPTER_NAMES:
            adapters[name] = types.MethodType(mock.Mock(name=name), adapters.session)
        error = RuntimeError("mock transport outcome unknown")
        adapters["fight"].__func__.side_effect = error
        returned = {
            "ok": True, "state": wi.DONE, "history": [wi.PREFLIGHT, wi.DONE],
            "counts": counts(), "caps": dict(wi.DEFAULT_CAPS), "input_log": ["fight"],
        }

        def runner(exact, _caps):
            try:
                exact["fight"]("move:0")
            except RuntimeError as caught:
                self.assertIs(caught, error)
            return returned

        wrapped = mock.Mock(name="single-cycle-runner", side_effect=runner)
        adapters = wc.offline_mock_adapters(adapters)
        with mock.patch.object(wc, "run_once", wraps=wc.run_once) as root:
            result = wc.run_once(adapters, runner=wrapped)
        root.assert_called_once()
        wrapped.assert_called_once()
        adapters["fight"].__func__.assert_called_once_with(adapters.session, "move:0")
        for name, adapter in adapters.items():
            if name != "fight":
                adapter.__func__.assert_not_called()

        self.assertFalse(result["ok"], result)
        self.assertEqual(result["state"], wi.BLOCKED, result)
        self.assertIsNone(result["history"])
        self.assertIsNone(result["counts"])
        self.assertEqual(result["blocker"], "INPUT_UNCERTAIN")
        self.assertEqual(result["error"]["code"], "INPUT_UNCERTAIN")
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        self.assertIsNone(result["input_log"])
        self.assertEqual(result["observed_input_log"], ["fight"])
        self.assertIs(result["evidence"]["exception"], error)
        self.assertIs(result["evidence"]["runner_result"], returned)


if __name__ == "__main__":
    unittest.main()
