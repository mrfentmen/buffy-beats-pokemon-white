"""Cross-owner integration tests for the offline farm/battle/heal/return loop.

Only owner APIs are exercised. Every transport is a mock; no emulator, live
RAM, controller, OCR, network, save edit, or production adapter is used.
``test_00_offline`` is imported before every project module.

These tests look for wiring and evidence mismatches between owners. They do
not claim the loop is live-ready.
"""
import copy
import os
import sys
import unittest
from types import MethodType, SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: E402,F401  (must precede all project imports)

import g5battlekind as b  # noqa: E402
import w5atomic as atomic  # noqa: E402
import w5battle  # noqa: E402
import w5composition as wc  # noqa: E402
import w5facing  # noqa: E402
import w5iteration as wi  # noqa: E402
import w5route  # noqa: E402

import test_w5atomic as atomic_fx  # noqa: E402
import test_w5battle as battle_fx  # noqa: E402
import test_w5composition as wc_fx  # noqa: E402
import test_w5facing as facing_fx  # noqa: E402
import test_w5iteration as wi_fx  # noqa: E402
import test_w5route as route_fx  # noqa: E402


class IntegrationAssertions:
    def assertBlockedCode(self, result, code):
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["state"], wi.BLOCKED, result)
        self.assertEqual(result["blocker"], code, result)
        self.assertEqual(result["error"]["code"], code, result)
        if isinstance(result["history"], list):
            self.assertEqual(result["history"][-1], wi.BLOCKED, result)


class FullLoopIntegrationTests(IntegrationAssertions, unittest.TestCase):
    def test_farm_battle_heal_return_loop_reaches_done(self):
        world = wi_fx.FakeWorld()
        machine, result, classifier = wi_fx.run_machine(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)
        self.assertEqual(result["history"], [
            wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.CENTER,
            wi.NURSE, wi.VERIFY, wi.RETURN, wi.DONE,
        ])
        self.assertEqual(result["counts"]["grass_steps"], 1)
        self.assertEqual(result["counts"]["encounters"], 1)
        self.assertEqual(result["counts"]["battle_turns"], 1)
        self.assertEqual(result["counts"]["nurse_interactions"], 1)
        self.assertEqual(result["counts"]["yes"], 1)
        self.assertEqual(result["counts"]["route_steps"], 20)
        self.assertEqual(world.route_calls_at_first_input, 3)
        self.assertEqual(
            tuple(result["position"][key] for key in ("zone", "x", "y", "height")),
            tuple(wi_fx.GRASS[key] for key in ("zone", "x", "y", "height")),
        )
        self.assertTrue(all(mon["hp"] == mon["max_hp"] for mon in world.party))
        self.assertEqual(classifier.call_count, len(world.active_rams))
        for call, ram in zip(classifier.call_args_list, world.active_rams):
            self.assertIs(call.args[0], ram)
        self.assertEqual(machine.state, wi.DONE)


class PreflightIntegrationTests(IntegrationAssertions, unittest.TestCase):
    def test_outbound_center_and_return_plans_coexist_before_input(self):
        world = wi_fx.FakeWorld()
        seen = []
        original_plan = world.plan_route

        def plan_route(start, goal):
            plan = original_plan(start, goal)
            seen.append((copy.deepcopy(start), copy.deepcopy(goal), copy.deepcopy(plan)))
            return plan

        world.plan_route = plan_route
        machine, result, _classifier = wi_fx.run_machine(world, {"max_grass_steps": 0})
        self.assertBlockedCode(result, "NO_ENCOUNTER")
        self.assertEqual(world.actions, [])
        self.assertEqual(len(seen), 3)
        self.assertEqual(
            [tuple(plan["zone_path"]) for _start, _goal, plan in seen],
            [(319, 320, 397, 398), (398,), (398, 397, 320, 319)],
        )
        self.assertEqual(len({step["plan_digest"] for _s, _g, plan in seen
                              for step in plan["steps"]}), 3)
        self.assertEqual(len(machine.plans), 3)
        self.assertTrue(seen[2][2]["verified"])
        self.assertEqual(seen[0][1], wi_fx.ARRIVAL)
        self.assertEqual(seen[1][0], wi_fx.ARRIVAL)
        self.assertEqual(seen[1][1], wi_fx.APPROACH)
        self.assertEqual(seen[2][0], wi_fx.APPROACH)


class RouteExecutionIntegrationTests(unittest.TestCase):
    @staticmethod
    def crossing_and_local():
        crossing = route_fx.crossing_step()
        local = route_fx.local_step()
        local["generation"] = crossing["generation"]
        local["plan_digest"] = crossing["plan_digest"]
        local["step_index"] = 1
        local["start"] = copy.deepcopy(crossing["end"])
        end = dict(local["start"])
        end["x"] += 1
        local["end"] = end
        return crossing, local

    @staticmethod
    def adapter(step, samples, provider=None):
        press = mock.Mock()
        capture = mock.Mock(side_effect=samples)
        adapter = w5route.RouteAdapter(
            press=press, capture=capture, models=lambda zone: [],
            arrival_facing=provider or route_fx.SampleFacingProvider(),
        )
        route_fx.activate(adapter, step)
        adapter._last_capture_seq = None
        adapter._active_digest = None
        return adapter, press

    def test_final_crossing_confirmed_then_following_local_leg_executes(self):
        crossing, local = self.crossing_and_local()
        pre = route_fx.make_sample(crossing["start"], seq=1, ram_byte=1)
        post = route_fx.make_sample(crossing["end"], seq=2, ram_byte=2)
        post["arrival_facing"] = route_fx.fresh_record(
            crossing["crossing"]["arrival"]["checkpoint"], post)
        pre_local = route_fx.make_sample(local["start"], seq=3, ram_byte=3)
        post_local = route_fx.make_sample(local["end"], seq=4, ram_byte=4)
        adapter, press = self.adapter(crossing, [pre, post, pre_local, post_local])
        adapter._plans[crossing["plan_digest"]]["steps"] = [
            copy.deepcopy(crossing), copy.deepcopy(local),
        ]

        confirmed = adapter.step_once(crossing["direction"], copy.deepcopy(crossing))
        self.assertTrue(confirmed["ok"], confirmed["error"])
        self.assertEqual(confirmed["status"], "ARRIVAL_VERIFIED")
        self.assertEqual(confirmed["after"], crossing["end"])
        self.assertEqual(confirmed["evidence"]["actual_arrival"], crossing["end"])
        self.assertEqual(confirmed["evidence"]["checkpoint"]["capture_seq"], 2)
        next_local = adapter.step_once(local["direction"], copy.deepcopy(local))
        self.assertTrue(next_local["ok"], next_local["error"])
        self.assertEqual(next_local["status"], "STEP_VERIFIED")
        self.assertEqual(next_local["before"], crossing["end"])
        self.assertEqual(next_local["after"], local["end"])
        self.assertEqual(press.call_count, 2)
        self.assertEqual(adapter._plans[crossing["plan_digest"]]["next_index"], 2)
        self.assertIsNone(adapter._active_digest)

    def test_unconfirmed_final_crossing_blocks_following_local_leg(self):
        crossing, local = self.crossing_and_local()
        pre = route_fx.make_sample(crossing["start"], seq=1, ram_byte=1)
        post = route_fx.make_sample(crossing["end"], seq=2, ram_byte=2)
        adapter, press = self.adapter(crossing, [pre, post])
        adapter._plans[crossing["plan_digest"]]["steps"] = [
            copy.deepcopy(crossing), copy.deepcopy(local),
        ]
        denied = adapter.step_once(crossing["direction"], copy.deepcopy(crossing))
        self.assertEqual(denied["status"], "ARRIVAL_FACING_UNPROVEN")
        self.assertTrue(denied["input_sent"])
        blocked = adapter.step_once(local["direction"], copy.deepcopy(local))
        self.assertEqual(blocked["status"], "STALE_GENERATION")
        self.assertFalse(blocked["input_sent"])
        self.assertEqual(press.call_count, 1)
        self.assertFalse(adapter._plans[crossing["plan_digest"]]["valid"])


class PlannedRecordIntegrationTests(unittest.TestCase):
    def test_full_step_records_preserve_all_identity_and_evidence_fields(self):
        world = wi_fx.FakeWorld()
        for plan in world.plans:
            for step in plan["steps"]:
                if step["crossing"] is None:
                    step.setdefault("crossing_evidence", None)
        seen = []
        original_step = world.step_once

        def guarded(direction, planned):
            self.assertTrue(set(w5route.STEP_FIELDS) <= set(planned), planned)
            seen.append(copy.deepcopy(planned))
            return original_step(direction, planned)

        world.step_once = guarded
        result, _classifier = wi_fx.run_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(seen), 20)
        for index, step in enumerate(seen):
            self.assertIn(step["kind"], ("local", "crossing"))
            self.assertIsInstance(step["generation"], int)
            self.assertIsInstance(step["plan_digest"], str)
            self.assertIsInstance(step["step_index"], int)
            self.assertIn(step["direction"], wi.DIRECTIONS)
            self.assertIsInstance(step["start"], dict)
            self.assertIsInstance(step["end"], dict)
            self.assertIn("crossing", step)
            self.assertIn("crossing_evidence", step)
            self.assertIsInstance(step["evidence"], dict)
        self.assertEqual([step["step_index"] for step in seen if step["plan_digest"] == "digest-1"],
                         list(range(3)))
        self.assertEqual({step["plan_digest"] for step in seen},
                         {"digest-1", "digest-2", "digest-3"})
        self.assertEqual(
            [step["crossing_evidence"] is not None for step in seen].count(True), 6)


class ContextIsolationIntegrationTests(unittest.TestCase):
    def test_grass_and_nurse_contexts_cannot_be_mistaken_for_outbound_steps(self):
        adapters = wc_fx.mock_adapters(("field_step", "resolve_pending"))
        # Composition now requires an explicit boolean ok receipt from every
        # movement adapter; the Mock default is not a MovementResult.
        receipt = {
            "ok": True, "status": "STEP_VERIFIED",
            "input_sent": True, "input_uncertain": False,
        }
        adapters["step_once"].__func__.return_value = receipt
        adapters["field_step"].__func__.return_value = receipt
        exact, _caps = wc.compose(adapters)
        planned = wc_fx.full_step("right")
        exact["step_once"](copy.deepcopy(planned))
        adapters["step_once"].__func__.assert_called_once_with(
            adapters.session, "right", planned)
        adapters["field_step"].__func__.assert_not_called()

        grass = {"kind": "grass", "position": copy.deepcopy(wi_fx.GRASS),
                 "direction": "right"}
        exact["step_once"](copy.deepcopy(grass))
        nurse = {"kind": "nurse_counter", "position": copy.deepcopy(wi_fx.APPROACH),
                 "direction": "up"}
        exact["step_once"]("up", copy.deepcopy(nurse))
        self.assertEqual(adapters["field_step"].__func__.call_count, 2)
        self.assertEqual(adapters["field_step"].__func__.call_args_list[0].args,
                         (adapters.session, grass))
        self.assertEqual(adapters["field_step"].__func__.call_args_list[1].args,
                         (adapters.session, nurse))
        self.assertEqual(adapters["step_once"].__func__.call_count, 1)

        with self.assertRaises(wc.CompositionBlocked) as caught:
            exact["field_step"](dict(planned, kind="crossing"))
        self.assertEqual(caught.exception.code, "STEP_CONTEXT_INVALID")
        with self.assertRaises(wc.CompositionBlocked) as caught:
            exact["field_step"]("not-a-context")
        self.assertEqual(caught.exception.code, "STEP_CONTEXT_INVALID")

        no_field = wc_fx.mock_adapters()
        exact_no_field, _caps = wc.compose(no_field)
        with self.assertRaises(wc.CompositionBlocked) as caught:
            exact_no_field["step_once"](copy.deepcopy(nurse))
        self.assertEqual(caught.exception.code, "FIELD_STEP_REQUIRED")
        no_field["step_once"].__func__.assert_not_called()

        route = w5route.RouteAdapter(capture=mock.Mock(), models=lambda zone: [])
        route_fx.activate(route, wc_fx.full_step("right"))
        for kind in ("grass", "nurse_counter"):
            record = dict(wc_fx.full_step("right"), kind=kind)
            result = route.step_once("right", record)
            self.assertEqual(result["status"], "STALE_STEP")
            self.assertFalse(result["input_sent"])

    def test_field_context_requires_an_explicit_field_kind(self):
        adapters = wc_fx.mock_adapters(("field_step",))
        exact, _caps = wc.compose(adapters)
        for context in ({}, None, "grass", {"kind": "outbound"},
                        {"kind": "crossing", "position": wi_fx.GRASS, "direction": "right"}):
            with self.subTest(context=context):
                with self.assertRaises(wc.CompositionBlocked) as caught:
                    exact["field_step"](context)
                self.assertEqual(caught.exception.code, "STEP_CONTEXT_INVALID")
        adapters["field_step"].__func__.assert_not_called()


class CounterReceiptIntegrationTests(IntegrationAssertions, unittest.TestCase):
    def test_counter_input_needs_a_real_receipt_even_if_position_is_unchanged(self):
        world = wi_fx.FakeWorld(counter_result={
            "ok": True, "input_sent": False, "status": "COUNTER_BLOCKED",
        })
        _machine, result, _classifier = wi_fx.run_machine(world)
        self.assertBlockedCode(result, "INPUT_NOT_CONFIRMED")
        self.assertEqual(world.position, wi_fx.APPROACH)
        self.assertEqual(world.nurse_up_calls, 1)

        world = wi_fx.FakeWorld(counter_result={
            "ok": True, "input_sent": True, "status": "STALE_STEP",
        })
        _machine, result, _classifier = wi_fx.run_machine(world)
        self.assertBlockedCode(result, "STALE_STEP")

        world = wi_fx.FakeWorld()
        _machine, result, _classifier = wi_fx.run_machine(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(world.nurse_up_calls, 1)
        self.assertEqual(world.position, wi_fx.RETURN_GRASS)


class ResolvePendingIntegrationTests(IntegrationAssertions, unittest.TestCase):
    def test_iteration_resolves_pending_read_only_and_never_logs_it_as_input(self):
        world = wi_fx.FakeWorld(with_resolver=True,
                                step_result=wi_fx.pending_first_route_step)
        machine, result, _classifier = wi_fx.run_machine(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(world.resolver_calls), 1)
        self.assertEqual(world.resolver_calls[0]["position"],
                         world.plans[0]["steps"][0]["end"])
        self.assertNotIn("resolve_pending", result["input_log"])
        self.assertNotIn("resolve_pending", [entry[0] for entry in world.actions])
        self.assertEqual(result["input_log"].count("step_once"), 20)
        key = (319, 0, 320, 1)
        self.assertIn(key, machine.confirmed_arrival_samples)

        world = wi_fx.FakeWorld(step_result=wi_fx.pending_first_route_step)
        _machine, result, _classifier = wi_fx.run_machine(world)
        self.assertBlockedCode(result, "ADAPTER_MISSING")
        self.assertEqual(world.resolver_calls, [])
        self.assertEqual(result["counts"]["route_steps"], 1)

    def test_route_resolve_pending_fails_closed_on_missing_stale_torn_and_decoy(self):
        def pending():
            step = route_fx.crossing_step(claim="post_script", expected="up")
            pre = route_fx.make_sample(step["start"], seq=1, ram_byte=1)
            post = route_fx.make_sample(step["start"], seq=2, ram_byte=2, kind="loading")
            press = mock.Mock()
            capture = mock.Mock(side_effect=[pre, post])
            adapter = w5route.RouteAdapter(
                press=press, capture=capture, models=lambda zone: [],
                arrival_facing=route_fx.SampleFacingProvider(),
            )
            route_fx.activate(adapter, step)
            adapter._last_capture_seq = None
            adapter._active_digest = None
            outcome = adapter.step_once(step["direction"], copy.deepcopy(step))
            self.assertEqual(outcome["status"], "ARRIVAL_PENDING")
            route_fx.add_sibling(adapter, step)
            return step, adapter, press

        def confirmation(step, seq=3, torn=False, decoy=False):
            # The pending crossing records input_seq=2 from its loading post
            # sample; a resolver sample must prove the same input generation.
            sample = route_fx.make_sample(step["end"], seq=seq, ram_byte=seq,
                                          input_seq=2)
            record = route_fx.fresh_record(
                step["crossing"]["arrival"]["checkpoint"], sample)
            if decoy:
                record["script_timing"]["script_id"] = 9101
            sample["arrival_facing"] = record
            if torn:
                sample["evidence"]["after"]["capture_seq"] = seq + 1
            return sample

        cases = (
            ("missing", lambda step: None, "ATOMIC_SAMPLE_INCOMPLETE", None),
            ("stale", lambda step: confirmation(step, seq=2), "CAPTURE_SEQUENCE", None),
            ("torn", lambda step: confirmation(step, torn=True), "TORN_CAPTURE", None),
            ("decoy", lambda step: confirmation(step, decoy=True),
             "CAPTURE_RECORD_MISMATCH", "decoy"),
        )
        for name, build, code, provider in cases:
            with self.subTest(case=name):
                step, adapter, press = pending()
                if provider == "decoy":
                    adapter._arrival_facing = route_fx.SampleFacingProvider(
                        lambda record: record["script_timing"].update(script_id=9100))
                result = adapter.resolve_pending(build(step))
                self.assertEqual(result["status"], code)
                self.assertFalse(result["input_sent"])
                self.assertTrue(result["input_uncertain"])
                self.assertEqual(result["evidence"]["cause"]["code"], code)
                self.assertIsNone(adapter._pending)
                self.assertFalse(adapter._plans["digest"]["valid"])
                self.assertFalse(adapter._plans["sibling"]["valid"])
                self.assertEqual(press.call_count, 1)

        step, adapter, press = pending()
        resolved = adapter.resolve_pending(confirmation(step))
        self.assertTrue(resolved["ok"], resolved["error"])
        self.assertEqual(resolved["status"], "ARRIVAL_VERIFIED")
        self.assertFalse(resolved["input_sent"])
        self.assertIsNone(adapter._pending)
        self.assertEqual(press.call_count, 1)

    def test_composition_rejects_malformed_resolution_of_real_pending_crossing(self):
        step = route_fx.crossing_step()
        pre = route_fx.make_sample(step["start"], seq=1, ram_byte=1)
        post = route_fx.make_sample(step["start"], seq=2, ram_byte=2, kind="loading")
        press = mock.Mock()
        route = w5route.RouteAdapter(
            press=press, capture=mock.Mock(side_effect=[pre, post]),
            models=lambda zone: [], arrival_facing=route_fx.SampleFacingProvider(),
        )
        route_fx.activate(route, step)
        route._last_capture_seq = None
        route._active_digest = None
        session = wc_fx.RouteSession(route)
        adapters = wc.offline_mock_adapters(wc_fx.MockAdapterMap())
        adapters.session = session
        for name in wc.ADAPTER_NAMES:
            adapters[name] = (session.step_once if name == "step_once"
                              else MethodType(mock.Mock(name=name), session))
        malformed = {"ok": True, "status": "STEP_VERIFIED",
                     "input_sent": False, "input_uncertain": False}
        session.resolve_pending = MethodType(
            lambda _session, sample, receipt=malformed: receipt, session)
        adapters["resolve_pending"] = session.resolve_pending
        adapters["atomic_read"].__func__.return_value = post

        def runner(exact, _caps):
            pending = exact["step_once"](step["direction"], copy.deepcopy(step))
            self.assertEqual(pending["status"], "ARRIVAL_PENDING")
            exact["resolve_pending"](exact["atomic_read"]())
            return wc_fx.success()

        with mock.patch.object(wc, "run_once", wraps=wc.run_once) as root:
            result = wc.run_once(adapters, runner=runner)
        root.assert_called_once()
        self.assertBlockedCode(result, "PENDING_RESOLUTION_FAILED")
        self.assertEqual(result["observed_input_log"], ["step_once"])
        self.assertNotIn("resolve_pending", result["observed_input_log"])
        self.assertTrue(result["input_uncertain"])
        self.assertFalse(result["zero_input_proven"])
        self.assertEqual(len(result["evidence"]["pending_arrivals"]), 1)
        self.assertIs(result["evidence"]["resolve_pending_result"], malformed)
        self.assertEqual(press.call_count, 1)
        self.assertEqual(len(session.calls), 1)

    def test_composition_requires_a_resolver_for_arrival_pending(self):
        adapters = wc_fx.mock_adapters()
        exact, _caps = wc.compose(adapters)
        adapters["step_once"].__func__.return_value = {
            "ok": None, "status": "ARRIVAL_PENDING", "input_sent": True,
        }

        def runner(exact_adapters, _caps):
            exact_adapters["step_once"]("right", wc_fx.full_step("right"))
            return wc_fx.success()

        result = wc.run_once(adapters, runner=runner)
        self.assertBlockedCode(result, "RESOLVE_PENDING_REQUIRED")
        self.assertEqual(result["observed_input_log"], ["step_once"])


class FacingProvenanceIntegrationTests(unittest.TestCase):
    def test_raw_initial_and_post_script_keep_identity_across_new_captures(self):
        for checkpoint, facing in (("raw_initial", "right"), ("post_script", "up")):
            with self.subTest(checkpoint=checkpoint):
                key = (320, 1, 319, 0) if checkpoint == "post_script" else (319, 0, 320, 1)
                first = atomic.validate_capture(atomic_fx.facing_capture(
                    atomic_fx.FIELD_RAW, key=key, stage="final_return" if checkpoint == "post_script"
                    else "arrival", checkpoint=checkpoint, expected_facing=facing,
                    seq=4, generation=3,
                ))
                second_raw = bytearray(atomic_fx.FIELD_RAW)
                second_raw[0] = 1
                frame = atomic_fx.OTHER_FRAME_HASH
                evidence = atomic_fx.make_evidence(second_raw, seq=5, input_seq=0)
                for endpoint in ("before", "after"):
                    evidence[endpoint]["frame_sha256"] = frame
                second_record = atomic_fx.arrival_record(
                    second_raw, key=key, stage="final_return" if checkpoint == "post_script"
                    else "arrival", checkpoint=checkpoint, expected_facing=facing,
                    seq=5, generation=3, frame_hash=frame,
                )
                second = atomic.validate_capture(atomic_fx.facing_capture(
                    second_raw, key=key, stage="final_return" if checkpoint == "post_script"
                    else "arrival", checkpoint=checkpoint, expected_facing=facing,
                    seq=5, generation=3, record_changes=second_record, evidence=evidence,
                ))
                first_facing = first["arrival_facing"]
                second_facing = second["arrival_facing"]
                self.assertGreater(second_facing["capture_seq"], first_facing["capture_seq"])
                for field in w5facing.FRESH_FIELDS:
                    self.assertNotEqual(first_facing[field], second_facing[field])
                self.assertEqual(w5facing.facing_identity(first_facing),
                                 w5facing.facing_identity(second_facing))
                self.assertEqual(w5facing.identity_digest(first_facing),
                                 w5facing.identity_digest(second_facing))
                self.assertNotEqual(w5facing.capture_digest(first_facing),
                                    w5facing.capture_digest(second_facing))
                self.assertEqual(second_facing["generation"], 3)

                adapters = wc_fx.mock_adapters()
                adapters["atomic_read"].__func__.side_effect = [first, second]
                exact, _caps = wc.compose(adapters)
                self.assertIs(exact["atomic_read"](), first)
                self.assertIs(exact["atomic_read"](), second)

    def test_route_provider_and_captured_records_share_identity_and_capture(self):
        for claim, facing in (("raw_initial", "right"), ("post_script", "up")):
            with self.subTest(claim=claim):
                step = route_fx.crossing_step(claim=claim, expected=facing)
                pre = route_fx.make_sample(step["start"], seq=1, ram_byte=1)
                post = route_fx.make_sample(step["end"], seq=2, ram_byte=2)
                record = route_fx.fresh_record(
                    step["crossing"]["arrival"]["checkpoint"], post)
                post["arrival_facing"] = record
                press = mock.Mock()
                adapter = w5route.RouteAdapter(
                    press=press, capture=mock.Mock(side_effect=[pre, post]),
                    models=lambda zone: [],
                    arrival_facing=route_fx.SampleFacingProvider(),
                )
                route_fx.activate(adapter, step)
                adapter._last_capture_seq = None
                result = adapter.step_once(step["direction"], copy.deepcopy(step))
                self.assertTrue(result["ok"], result["error"])
                self.assertEqual(result["evidence"]["identity_digest"],
                                 w5facing.identity_digest(record))
                self.assertEqual(result["evidence"]["capture_digest"],
                                 w5facing.capture_digest(record))
                self.assertEqual(result["evidence"]["provider_record"],
                                 result["evidence"]["captured_record"])


class BattleEvidenceIntegrationTests(unittest.TestCase):
    def test_classification_outcome_identity_and_teardown_bind_one_atomic_sample(self):
        sampler, final, seq, input_seq = atomic_fx._final_sampler()
        ram = final["ram"]
        seen = []
        classify = b.classify_battle_kind

        def spy(captured):
            seen.append(captured)
            return classify(captured)

        with mock.patch.object(b, "classify_battle_kind", new=spy):
            sample = atomic.validate_capture(
                atomic_fx.make_capture(atomic_fx.build_ram(), active=True))
        self.assertEqual(len(seen), 1)
        self.assertIs(seen[0], sample["ram"])
        classification = classify(final["ram"])
        self.assertEqual(
            (classification["kind"], classification["result"], classification["class"]),
            ("wild", "wild", "wild"),
        )
        self.assertEqual(classification["outcome_name"], b.OUTCOME_NAMES[1])
        self.assertEqual(classification["final_outcome_name"], b.OUTCOME_NAMES[1])
        self.assertEqual(classification["outcome_address"],
                         final["battle_id"][2] + b.SETUP_OUTCOME_OFFSET)
        self.assertEqual(classification["main_outcome_address"],
                         final["battle_id"][1] + b.MAIN_OUTCOME_OFFSET)
        self.assertEqual(
            (classification["effect_address"], classification["main_address"],
             classification["setup_address"]),
            final["battle_id"],
        )
        self.assertEqual(final["generation"], 4)

        result = wi_fx.final_result()
        self.assertEqual(wi._Machine._final_outcome(None, result), 1)
        for field, value in (("outcome_name", "DEFEAT"),
                             ("final_outcome_name", "DEFEAT")):
            with self.subTest(field=field):
                broken = dict(result)
                broken[field] = value
                with self.assertRaises(wi.IterationBlocked) as caught:
                    wi._Machine._final_outcome(None, broken)
                self.assertEqual(caught.exception.code, "AMBIGUOUS_FINAL")

        sample = {
            "battle_status": 0x2100, "screen": {"kind": "battle_action"},
            "ram": final["ram"], "battle_id": final["battle_id"],
        }
        self.assertEqual(wi._Machine._classify(None, sample)["outcome"], 1)
        for field, value, code in (
            ("outcome_address", classification["outcome_address"] + 4,
             "BATTLE_OUTCOME_ADDRESS_MISMATCH"),
            ("main_outcome_address", classification["main_outcome_address"] + 4,
             "BATTLE_OUTCOME_ADDRESS_MISMATCH"),
            ("kind", "trainer", "TRAINER_BATTLE_UNSUPPORTED"),
        ):
            with self.subTest(field=field):
                broken = dict(classification)
                broken[field] = value
                with mock.patch.object(b, "classify_battle_kind", return_value=broken):
                    with self.assertRaises(wi.IterationBlocked) as caught:
                        wi._Machine._classify(None, sample)
                self.assertEqual(caught.exception.code, code)

        record = atomic_fx._teardown_record(final, atomic_fx.FIELD_RAW, input_seq)
        exited = sampler.read(atomic_fx.make_capture(
            atomic_fx.FIELD_RAW, seq=seq, input_seq=input_seq,
            generation=final["generation"], teardown=record,
        ))
        self.assertEqual(exited["generation"], final["generation"] + 1)
        self.assertEqual(exited["teardown"]["battle_id"], final["battle_id"])
        self.assertEqual(exited["teardown"]["generation"], final["generation"])
        self.assertEqual(exited["teardown"]["outcome_raw"], b"\x01\x00\x00\x00")
        self.assertEqual(exited["teardown"]["handler"], b.BTL_SERVER_STEP_SEND_WILD_WIN)
        self.assertIsNone(exited["battle_id"])

    def test_explicit_target_chosen_false_stops_target_confirmation(self):
        controller, io, _menus = battle_fx.W5BattleTests().controller()
        after = battle_fx.animation(move_id=33, target_pos=1, target_chosen=False)
        with self.assertRaises(w5battle.BattleInputError) as caught:
            controller._require_target_action(after, 1)
        self.assertEqual(caught.exception.code, "TARGET_NOT_CONFIRMED")
        self.assertEqual(io.reads, 0)
        self.assertEqual(io.touches, [])
        self.assertIsNone(controller._require_target_action(
            battle_fx.animation(move_id=33, target_pos=1, target_chosen=True), 1))


class UncertaintyIntegrationTests(IntegrationAssertions, unittest.TestCase):
    def test_swallowed_exception_and_uncertain_input_never_return_zero_input(self):
        adapters = wc_fx.mock_adapters()
        error = w5battle.BattleInputError("TRANSPORT_TOUCH_FAILED", "swallowed")
        adapters["fight"].__func__.side_effect = error
        returned = wc_fx.success()

        def runner(exact, _caps):
            try:
                exact["fight"]("move:0")
            except w5battle.BattleInputError:
                pass
            return returned

        result = wc.run_once(adapters, runner=runner)
        self.assertBlockedCode(result, "INPUT_UNCERTAIN")
        self.assertIsNone(result["input_log"])
        self.assertEqual(result["observed_input_log"], ["fight"])
        self.assertFalse(result["zero_input_proven"])
        self.assertIs(result["evidence"]["exception"], error)
        self.assertIs(result["evidence"]["runner_result"], returned)

        adapters = wc_fx.mock_adapters()
        adapters["step_once"].__func__.return_value = {"ok": True}

        def uncertain(exact, _caps):
            exact["step_once"]("right", wc_fx.full_step("right"))
            return wc_fx.success()

        result = wc.run_once(adapters, runner=uncertain)
        self.assertBlockedCode(result, "INPUT_UNCERTAIN")
        self.assertEqual(result["evidence"]["input_sent_unknown"], ["step_once"])
        self.assertFalse(result["zero_input_proven"])

    def test_preflight_failure_proves_zero_input_but_runner_failure_does_not(self):
        result = wc.run_once(runner=mock.Mock(name="runner"))
        self.assertBlockedCode(result, wc.PRODUCTION_DISABLED)
        self.assertTrue(result["zero_input_proven"])
        self.assertEqual(result["input_log"], [])
        self.assertEqual(result["counts"], {name: 0 for name in wc.COUNT_NAMES})

        adapters = wc_fx.mock_adapters()
        result = wc.run_once(adapters, runner=mock.Mock(side_effect=RuntimeError("boom")))
        self.assertBlockedCode(result, "RUNNER_ERROR")
        self.assertFalse(result["zero_input_proven"])
        self.assertIsNone(result["input_log"])


class ContainerNormalizationIntegrationTests(unittest.TestCase):
    def test_same_order_list_and_tuple_containers_are_equal_for_all_owners(self):
        base = facing_fx.make_record()
        listed = copy.deepcopy(base)
        tupled = copy.deepcopy(base)
        listed["crossing"]["path"] = [1, {"step": [2, 3]}]
        tupled["crossing"]["path"] = (1, {"step": (2, 3)})
        self.assertEqual(w5facing.facing_identity(listed),
                         w5facing.facing_identity(tupled))
        self.assertEqual(w5facing.identity_digest(listed),
                         w5facing.identity_digest(tupled))
        self.assertEqual(w5facing.capture_digest(listed),
                         w5facing.capture_digest(tupled))

        key = (320, 1, 319, 0)
        for checkpoint, facing in (("raw_initial", "left"), ("post_script", "up")):
            with self.subTest(checkpoint=checkpoint):
                for container in (list, tuple):
                    record = atomic_fx.arrival_record(
                        atomic_fx.FIELD_RAW, key=key, stage="final_return",
                        checkpoint=checkpoint, expected_facing=facing,
                        seq=4, generation=3,
                    )
                    record["crossing_key"] = container(record["crossing_key"])
                    if record["script_timing"] is not None:
                        record["script_timing"]["crossing_key"] = container(
                            record["script_timing"]["crossing_key"])
                    capture = atomic_fx.facing_capture(
                        atomic_fx.FIELD_RAW, key=key, stage="final_return",
                        checkpoint=checkpoint, expected_facing=facing,
                        seq=4, generation=3, record_changes=record,
                    )
                    sample = atomic.validate_capture(capture)
                    self.assertEqual(sample["arrival_facing"]["crossing_key"], key)
                    self.assertEqual(w5facing.identity_digest(sample["arrival_facing"]),
                                     w5facing.identity_digest(record))
                    self.assertIs(wc.validate_atomic_sample(sample), sample)

        providers = [
            wc_fx.arrival_evidence(checkpoint="post_script", facing="up", seq=3),
            wc_fx.arrival_evidence(checkpoint="post_script", facing="up", seq=3),
        ]
        for record, container in zip(providers, (list, tuple)):
            record["crossing_key"] = container(record["crossing_key"])
            record["script_timing"]["crossing_key"] = container(
                record["script_timing"]["crossing_key"])
        self.assertEqual(w5facing.facing_identity(providers[0]),
                         w5facing.facing_identity(providers[1]))
        sample = wc_fx.atomic_sample(
            wc_fx.evidence_position(320, 20, 20, "up"), providers[0], seq=3)
        self.assertIs(wc.validate_atomic_sample(sample), sample)

        step = route_fx.crossing_step(claim="post_script", expected="up")
        pre = route_fx.make_sample(step["start"], seq=1, ram_byte=1)
        post = route_fx.make_sample(step["end"], seq=2, ram_byte=2)
        record = route_fx.fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
        record["crossing_key"] = list(record["crossing_key"])
        record["script_timing"]["crossing_key"] = list(
            record["script_timing"]["crossing_key"])
        post["arrival_facing"] = record
        adapter = w5route.RouteAdapter(
            press=mock.Mock(), capture=mock.Mock(side_effect=[pre, post]),
            models=lambda zone: [], arrival_facing=route_fx.SampleFacingProvider(),
        )
        route_fx.activate(adapter, step)
        adapter._last_capture_seq = None
        result = adapter.step_once(step["direction"], copy.deepcopy(step))
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["evidence"]["identity_digest"],
                         w5facing.identity_digest(record))
        self.assertEqual(result["evidence"]["capture_digest"],
                         w5facing.capture_digest(record))


if __name__ == "__main__":
    unittest.main()
