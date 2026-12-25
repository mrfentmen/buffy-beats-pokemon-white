"""Adversarial offline regressions for the w5iteration safety contract.

Fixtures come from test_w5iteration; no production or fixture file is edited.
Every transport is mocked and test_00_offline hard-blocks network access.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede game modules)

import copy
import unittest
from unittest import mock

import test_w5iteration as tw
import w5iteration as wi


def _run(world, options=None, sample_hook=None, machine_hook=None):
    """Run one machine with a mocked classifier and optional observation hooks."""
    original_read = world.atomic_read
    holder = {}

    def atomic_read():
        sample = original_read()
        if sample_hook is not None:
            sample_hook(holder.get("machine"), sample)
        return sample

    world.atomic_read = atomic_read
    with mock.patch.object(
            wi.g5battlekind, "classify_battle_kind",
            side_effect=lambda ram: copy.deepcopy(ram.classification)):
        machine = wi._Machine(world.adapters, options)
        holder["machine"] = machine
        if machine_hook is not None:
            machine_hook(machine)
        result = machine.run()
    return machine, result


def _baseline():
    world = tw.FakeWorld()
    machine, result = _run(world)
    if not result["ok"]:
        raise AssertionError("baseline iteration must succeed: %s" % result)
    return machine, result, world


def _input_names(world):
    return [entry[0] for entry in world.actions]


def _damage(sample, defect):
    mon = sample["party"][0]
    if defect == "hp":
        mon["hp"] -= 1
    elif defect == "pp":
        mon["moves"][0]["pp"] -= 1
    elif defect == "pp_slot2":
        mon["moves"][1]["pp"] -= 1
    elif defect == "status":
        mon["status_raw"] = 1
    else:
        raise AssertionError("unknown defect %s" % defect)


def _seeded_machine(state, world):
    healthy = tw.party(healed=True)
    machine = wi._Machine(world.adapters, None)
    machine.state = state
    machine.original_identity = wi._validate_party(healthy, healed=True)
    machine.original_static = wi._party_static(healthy)
    return machine


class HealingEverySampleTests(tw.ResultAssertions, unittest.TestCase):
    def test_read_rejects_every_healing_defect_in_verify_and_return(self):
        for state in (wi.VERIFY, wi.RETURN):
            for defect in ("hp", "pp", "status", "max_pp", "low_pp"):
                with self.subTest(state=state, defect=defect):
                    world = tw.FakeWorld()
                    world.party = tw.party(healed=True, defect=defect)
                    machine = _seeded_machine(state, world)
                    with self.assertRaises(wi.IterationBlocked) as caught:
                        machine._read()
                    self.assertEqual(caught.exception.code, "HEAL_VERIFICATION_FAILED")
                    self.assertEqual(world.reads, 1)
                    self.assertEqual(world.actions, [])
                    self.assertEqual(machine.input_log, [])
            with self.subTest(state=state, defect="healthy"):
                world = tw.FakeWorld()
                world.party = tw.party(healed=True)
                machine = _seeded_machine(state, world)
                sample = machine._read()
                self.assertEqual(sample["party"], tw.party(healed=True))

    def test_defective_verify_sample_blocks_before_any_return_input(self):
        base_log = _baseline()[1]["input_log"]
        for defect in ("hp", "pp", "pp_slot2", "status"):
            with self.subTest(defect=defect):
                world = tw.FakeWorld()
                seen = []

                def hook(machine, sample, defect=defect):
                    if (machine.state == wi.NURSE
                            and len(machine.input_log) == 21
                            and sample["position"] == tw.APPROACH
                            and sample["screen"].get("kind") == "overworld"):
                        seen.append(copy.deepcopy(sample["party"][0]))
                        _damage(sample, defect)
                        world.party = tw.party(healed=True)

                machine, result = _run(world, sample_hook=hook)
                self.assertBlocked(result, "HEAL_VERIFICATION_FAILED")
                self.assertEqual(result["history"][-3:],
                                 [wi.NURSE, wi.VERIFY, wi.BLOCKED])
                self.assertNotIn(wi.DONE, result["history"])
                self.assertEqual(len(seen), 1)
                self.assertEqual(result["input_log"], base_log[:21])
                self.assertEqual(_input_names(world), base_log[:21])
                self.assertEqual(result["counts"]["route_steps"], 10)

    def test_every_return_sample_defect_blocks_done_after_recovery(self):
        base_log = _baseline()[1]["input_log"]
        for read_index in range(22, 32):
            for defect in ("hp", "pp", "pp_slot2", "status"):
                with self.subTest(read_index=read_index, defect=defect):
                    world = tw.FakeWorld()
                    seen = []

                    def hook(machine, sample, read_index=read_index, defect=defect):
                        if (machine.state == wi.RETURN
                                and len(machine.input_log) == read_index):
                            seen.append(len(machine.input_log))
                            _damage(sample, defect)
                            # Only this sample is bad; the real party recovers at once.
                            world.party = tw.party(healed=True)

                    machine, result = _run(world, sample_hook=hook)
                    self.assertBlocked(result, "HEAL_VERIFICATION_FAILED")
                    self.assertEqual(seen, [read_index])
                    self.assertEqual(result["history"][-3:],
                                     [wi.VERIFY, wi.RETURN, wi.BLOCKED])
                    self.assertNotIn(wi.DONE, result["history"])
                    self.assertEqual(result["input_log"], base_log[:read_index])
                    self.assertEqual(_input_names(world), base_log[:read_index])
                    self.assertEqual(result["counts"]["route_steps"], read_index - 11)
                    self.assertEqual(world.fight_calls, 1)

    def test_final_return_sample_regression_cannot_complete(self):
        base_log = _baseline()[1]["input_log"]
        world = tw.FakeWorld()
        observed = []

        def hook(machine, sample):
            if machine.state == wi.RETURN and len(machine.input_log) == 31:
                mon = sample["party"][0]
                observed.append((mon["hp"], mon["moves"][0]["pp"], mon["status_raw"]))
                mon["status_raw"] = 1
                world.party = tw.party(healed=True)

        machine, result = _run(world, sample_hook=hook)
        self.assertBlocked(result, "HEAL_VERIFICATION_FAILED")
        self.assertEqual(observed, [(20, 56, 0)])
        self.assertNotIn(wi.DONE, result["history"])
        self.assertEqual(result["input_log"], base_log)
        self.assertEqual(_input_names(world), base_log)
        self.assertEqual(result["counts"]["route_steps"], 20)


class FightRequirementTests(tw.ResultAssertions, unittest.TestCase):
    def test_immediate_victory_with_zero_battle_turns_never_completes(self):
        for handler in (None, wi.g5battlekind.BTL_SERVER_STEP_WAIT_END):
            with self.subTest(handler=handler):
                world = tw.FakeWorld()
                original_field = world.field_step

                def immediate_final(context):
                    result = original_field(context)
                    if (context["kind"] == "grass"
                            and wi._active_status(world.battle_status)):
                        world.mode = "battle_end"
                        world.screen = tw.screen("battle_end", "a", text=99)
                        world.classification = tw.final_result(1, handler=handler)
                    return result

                world.field_step = immediate_final
                machine, result = _run(world)
                self.assertBlocked(result, "FIGHT_REQUIRED")
                self.assertEqual(result["history"][-2:], [wi.BATTLE, wi.BLOCKED])
                self.assertNotIn(wi.DONE, result["history"])
                self.assertEqual(result["counts"]["battle_turns"], 0)
                self.assertEqual(result["counts"]["advances"], 0)
                self.assertEqual(world.fight_calls, 0)
                self.assertEqual(result["input_log"], ["field_step"])
                self.assertEqual([entry[0] for entry in world.actions], ["field_step"])

    def test_battle_advance_without_fight_is_not_a_confirmed_turn(self):
        world = tw.FakeWorld()
        original_field = world.field_step

        def intro(context):
            result = original_field(context)
            if (context["kind"] == "grass"
                    and wi._active_status(world.battle_status)):
                world.mode = "battle_message"
                world.screen = tw.screen("battle_message", "printing", text=-1)
                world.classification = tw.pending_result()
            return result

        world.field_step = intro
        machine, result = _run(world)
        self.assertBlocked(result, "FIGHT_REQUIRED")
        self.assertNotIn(wi.DONE, result["history"])
        self.assertEqual(result["counts"]["battle_turns"], 0)
        self.assertEqual(result["counts"]["advances"], 1)
        self.assertEqual(world.fight_calls, 0)
        self.assertEqual(result["input_log"], ["field_step", "advance"])

    def test_one_confirmed_fight_and_victory_completes(self):
        machine, result = _run(tw.FakeWorld())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)
        self.assertEqual(result["counts"]["battle_turns"], 1)
        self.assertEqual(result["counts"]["advances"], 5)


class TimeoutCounterTests(tw.ResultAssertions, unittest.TestCase):
    @staticmethod
    def _snapshots():
        world = tw.FakeWorld()
        snapshots = {}

        def hook(machine):
            before = machine._before_input

            def before_input():
                snapshots[len(machine.input_log)] = copy.deepcopy(machine.counts)
                before()

            machine._before_input = before_input

        machine, result = _run(world, machine_hook=hook)
        if not result["ok"]:
            raise AssertionError("baseline iteration must succeed: %s" % result)
        return snapshots, result["input_log"]

    def test_timeout_before_first_grass_input_consumes_nothing(self):
        world = tw.FakeWorld()
        calls = {"count": 0}

        def clock():
            calls["count"] += 1
            return 601.0 if calls["count"] >= 2 else 0.0

        world.clock = clock
        machine, result = _run(world)
        self.assertBlocked(result, "TIMEOUT")
        self.assertEqual(result["counts"],
                         dict.fromkeys(result["counts"], 0))
        self.assertEqual(result["counts"]["grass_steps"], 0)
        self.assertEqual(result["input_log"], [])
        self.assertEqual(world.actions, [])
        self.assertNotIn(wi.DONE, result["history"])

    def test_timeout_before_every_adapter_preserves_exact_counters(self):
        snapshots, base_log = self._snapshots()
        for index in range(len(base_log)):
            with self.subTest(input_index=index, action=base_log[index]):
                world = tw.FakeWorld()

                def hook(machine, index=index, world=world):
                    before = machine._before_input

                    def before_input():
                        if len(machine.input_log) == index:
                            world.now = 601.0
                        before()

                    machine._before_input = before_input

                machine, result = _run(world, machine_hook=hook)
                self.assertBlocked(result, "TIMEOUT")
                self.assertEqual(result["counts"], snapshots[index])
                self.assertEqual(result["input_log"], base_log[:index])
                self.assertEqual(_input_names(world), base_log[:index])
                self.assertNotIn(wi.DONE, result["history"])
                if index == 0:
                    self.assertEqual(result["counts"]["grass_steps"], 0)
                    self.assertEqual(world.actions, [])

    def test_exact_timeout_boundary_still_completes(self):
        world = tw.FakeWorld()

        def hook(machine):
            before = machine._before_input

            def before_input():
                world.now = float(wi.DEFAULT_CAPS["timeout_seconds"])
                before()

            machine._before_input = before_input

        machine, result = _run(world, machine_hook=hook)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)


class NoRetryTests(tw.ResultAssertions, unittest.TestCase):
    def test_failed_movement_inputs_stop_without_another_input(self):
        base_log = _baseline()[1]["input_log"]

        def grass_blocked(world):
            world.behavior.update(encounter=False, fail_step=True)

        def grass_disabled(world):
            def disabled(context):
                world._record("field_step", context)
                return {"ok": None, "status": "INPUT_DISABLED", "input_sent": False}

            world.field_step = disabled

        def stale_step(world):
            world.behavior["step_result"] = (
                lambda _world, _step, _result: {
                    "ok": False, "status": "STALE_STEP", "input_sent": False})

        cases = (
            ("grass-blocked", grass_blocked, "STEP_NOT_CONFIRMED", base_log[:1]),
            ("grass-disabled", grass_disabled, "INPUT_DISABLED", base_log[:1]),
            ("stale-route", stale_step, "STALE_STEP", base_log[:5]),
        )
        for name, setup, code, expected_log in cases:
            with self.subTest(case=name):
                world = tw.FakeWorld()
                setup(world)
                machine, result = _run(world)
                self.assertBlocked(result, code)
                self.assertNotIn(wi.DONE, result["history"])
                self.assertEqual(result["input_log"], expected_log)
                self.assertEqual(_input_names(world), expected_log)

    def test_ambiguous_pending_and_final_stop_before_next_input(self):
        base_log = _baseline()[1]["input_log"]

        def pending_edit(classification):
            classification["final_outcome"] = 1
            classification["final_outcome_name"] = wi.g5battlekind.OUTCOME_NAMES[1]
            return classification

        def final_edit(classification):
            if classification.get("outcome_status") == "final":
                classification["final_outcome"] = 2
                classification["final_outcome_name"] = wi.g5battlekind.OUTCOME_NAMES[2]
            return classification

        cases = (
            ("ambiguous-pending", pending_edit, "AMBIGUOUS_PENDING", base_log[:1]),
            ("ambiguous-final", final_edit, "AMBIGUOUS_FINAL", base_log[:3]),
        )
        for name, edit, code, expected_log in cases:
            with self.subTest(case=name):
                world = tw.FakeWorld(result_edit=edit)
                machine, result = _run(world)
                self.assertBlocked(result, code)
                self.assertNotIn(wi.DONE, result["history"])
                self.assertEqual(result["input_log"], expected_log)
                self.assertEqual(_input_names(world), expected_log)

    def test_uncertain_adapter_failure_consumes_one_attempt_only(self):
        base_log = _baseline()[1]["input_log"]
        world = tw.FakeWorld()
        original_fight = world.fight

        def uncertain(selector):
            original_fight(selector)
            raise RuntimeError("uncertain")

        world.fight = uncertain
        machine, result = _run(world)
        self.assertBlocked(result, "ADAPTER_ERROR")
        self.assertNotIn(wi.DONE, result["history"])
        self.assertEqual(result["counts"]["battle_turns"], 1)
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual(result["input_log"], base_log[:2])
        self.assertEqual(_input_names(world), base_log[:2])

    def test_pending_resolution_is_read_only_and_single_and_failure_terminal(self):
        base_log = _baseline()[1]["input_log"]
        world = tw.FakeWorld(with_resolver=True,
                             step_result=tw.pending_first_route_step)
        machine, result = _run(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)
        self.assertEqual(len(world.resolver_calls), 1)
        self.assertNotIn("resolve_pending", result["input_log"])
        self.assertEqual(result["input_log"], base_log)

        failed = tw.FakeWorld(
            with_resolver=True, step_result=tw.pending_first_route_step,
            resolve_result=lambda _world, _sample: {
                "ok": False, "status": "ARRIVAL_PENDING", "input_sent": False})
        machine, result = _run(failed)
        self.assertBlocked(result, "PENDING_RESOLUTION_FAILED")
        self.assertNotIn(wi.DONE, result["history"])
        self.assertEqual(len(failed.resolver_calls), 1)
        self.assertEqual(result["input_log"], base_log[:5])

    def test_nurse_counter_receipt_is_mandatory(self):
        base_log = _baseline()[1]["input_log"]
        world = tw.FakeWorld(counter_result={
            "ok": True, "status": "COUNTER_BLOCKED", "input_sent": False})
        machine, result = _run(world)
        self.assertBlocked(result, "INPUT_NOT_CONFIRMED")
        self.assertNotIn(wi.DONE, result["history"])
        self.assertEqual(world.nurse_up_calls, 1)
        self.assertEqual(result["input_log"], base_log[:15])
        self.assertEqual(_input_names(world), base_log[:15])

    def test_caps_config_and_receipt_constants_are_preserved(self):
        expected_caps = {
            "max_grass_steps": 32, "max_battle_turns": 8,
            "max_battle_polls": 240, "max_route_steps": 300,
            "max_encounters": 1, "max_nurse_interactions": 1,
            "max_blocked_up_steps": 1, "max_yes": 1, "max_advances": 16,
            "max_nurse_polls": 32, "wait_frames": 30,
            "timeout_seconds": 600,
        }
        self.assertEqual(wi.DEFAULT_CAPS, expected_caps)
        cases = (
            ({"max_grass_steps": 0}, "NO_ENCOUNTER"),
            ({"max_encounters": 0}, "ENCOUNTER_CAP"),
            ({"max_battle_turns": 0}, "BATTLE_TURN_CAP"),
            ({"max_advances": 0}, "ADVANCE_CAP"),
            ({"max_route_steps": 0}, "ROUTE_STEP_CAP"),
        )
        for options, code in cases:
            with self.subTest(options=options):
                machine, result = _run(tw.FakeWorld(), options)
                self.assertBlocked(result, code)
                self.assertNotIn(wi.DONE, result["history"])
        result = wi.run_iteration(tw.FakeWorld().adapters, {"unknown_cap": 1})
        self.assertBlocked(result, "INVALID_CONFIG")


if __name__ == "__main__":
    unittest.main()
