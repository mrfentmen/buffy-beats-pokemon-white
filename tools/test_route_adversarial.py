"""Adversarial regressions for route record/pending binding.

Fixtures come from test_w5route.py; this module never edits that file or
production code. Press and capture are the only mocked boundaries.
"""
import copy
import unittest
from unittest import mock

import test_00_offline  # noqa: F401,E402

import w5atomic  # noqa: E402
import w5facing  # noqa: E402
import w5iteration as wi  # noqa: E402
import w5route  # noqa: E402
from test_w5route import (  # noqa: E402
    _GENERATION, SampleFacingProvider, activate, add_sibling, crossing_step,
    fresh_record, local_step, make_sample, position, run_step,
)


def _pending_step(step=None):
    step = step or crossing_step(claim="post_script", expected="up")
    pending, adapter, press, capture, provider, _pre, _post = run_step(
        step, step["start"], step["start"], after_kind="loading")
    sibling = add_sibling(adapter, step)
    return step, pending, adapter, sibling, press, capture, provider


def _install_steps(adapter, *steps):
    digest = steps[0]["plan_digest"]
    adapter._generation = steps[0]["generation"]
    adapter._plans = {digest: {
        "generation": steps[0]["generation"],
        "plan_digest": digest,
        "next_index": 0,
        "valid": True,
        "steps": [copy.deepcopy(step) for step in steps],
    }}
    adapter._active_digest = None
    adapter._pending = None
    adapter._last_capture_seq = None
    return digest


class RecordComparisonAdversarialTests(unittest.TestCase):
    def test_same_record_rejects_bool_int_collisions_in_nested_positions(self):
        left = {
            "start": position(0, 0, 0, "right"),
            "end": position(0, 1, 0, "right"),
            "crossing": {"arrival": {"height": 0, "checkpoint": {"attested": True}}},
        }
        forged = copy.deepcopy(left)
        forged["start"]["height"] = False
        forged["end"]["height"] = False
        forged["crossing"]["arrival"]["height"] = False
        forged["crossing"]["arrival"]["checkpoint"]["attested"] = 1
        self.assertEqual(left, forged)
        self.assertTrue(False == 0 and True == 1)
        self.assertTrue(w5route._same_record(left, copy.deepcopy(left)))
        self.assertFalse(w5route._same_record(forged, left))
        self.assertFalse(w5route._same_record(
            {"start": {"x": False}}, {"start": {"x": 0}}))
        self.assertTrue(w5route._same_record(
            {"start": {"x": 1, "y": 2}}, {"start": {"y": 2, "x": 1}}))

    def test_nested_bool_int_tamper_blocks_full_step_before_input(self):
        step = crossing_step()
        forged = copy.deepcopy(step)
        forged["start"]["height"] = False
        forged["end"]["height"] = False
        forged["crossing"]["arrival"]["height"] = False
        forged["crossing"]["arrival"]["checkpoint"]["attested"] = 1
        self.assertEqual(forged, step)
        press = mock.Mock()
        capture = mock.Mock()
        adapter = w5route.RouteAdapter(press=press, capture=capture,
                                       models=lambda zone: [])
        activate(adapter, step)
        result = adapter.step_once(step["direction"], forged)
        self.assertEqual(result["status"], "STALE_STEP")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        capture.assert_not_called()

    def test_list_tuple_distinction_blocks_full_planned_step(self):
        self.assertFalse(w5route._same_record({"x": [1, 2]}, {"x": (1, 2)}))
        step = crossing_step()
        forged = copy.deepcopy(step)
        forged["crossing"]["source_tile"] = list(step["crossing"]["source_tile"])
        forged["crossing"]["arrival"]["tile"] = list(
            step["crossing"]["arrival"]["tile"])
        forged["crossing"]["arrival"]["checkpoint"]["crossing_key"] = list(
            step["crossing"]["arrival"]["checkpoint"]["crossing_key"])
        self.assertFalse(w5route._same_record(forged, step))
        press = mock.Mock()
        capture = mock.Mock()
        adapter = w5route.RouteAdapter(press=press, capture=capture,
                                       models=lambda zone: [])
        activate(adapter, step)
        result = adapter.step_once(step["direction"], forged)
        self.assertEqual(result["status"], "STALE_STEP")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        capture.assert_not_called()


class GenerationBindingAdversarialTests(unittest.TestCase):
    def test_post_generation_must_equal_pre_before_success_or_pending(self):
        step = local_step()
        pre = make_sample(step["start"], seq=1, generation=_GENERATION, ram_byte=1)
        post = make_sample(step["end"], seq=2, generation=999, ram_byte=2)
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], pre_sample=pre, post_sample=post)
        self.assertEqual(result["status"], "ARRIVAL_FACING_GENERATION")
        self.assertTrue(result["input_sent"])
        self.assertEqual(result["evidence"]["post_capture"]["generation"], 999)
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertIsNone(adapter._pending)
        self.assertFalse(adapter._plans["digest"]["valid"])

        step = crossing_step(claim="post_script", expected="up")
        for kind in ("loading", "overworld"):
            with self.subTest(kind=kind):
                pre = make_sample(step["start"], seq=1, generation=_GENERATION,
                                  ram_byte=1)
                pos = step["end"] if kind == "overworld" else step["start"]
                post = make_sample(pos, kind=kind, seq=2, generation=999,
                                   ram_byte=2)
                post["arrival_facing"] = fresh_record(
                    step["crossing"]["arrival"]["checkpoint"], post,
                    generation=999)
                result, adapter, press, capture, _provider, _pre, _post = run_step(
                    step, step["start"], pos, pre_sample=pre, post_sample=post)
                self.assertEqual(result["status"], "ARRIVAL_FACING_GENERATION")
                self.assertTrue(result["input_sent"])
                self.assertEqual(result["evidence"]["post_capture"]["generation"],
                                 999)
                self.assertIsNone(adapter._pending)
                self.assertFalse(adapter._plans["digest"]["valid"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)

    def test_pending_generation_must_equal_pending_on_success_and_continued(self):
        for kind in ("loading", "overworld"):
            with self.subTest(kind=kind):
                step = crossing_step(claim="post_script", expected="up")
                _step, pending, adapter, sibling, press, capture, _provider = (
                    _pending_step(step))
                self.assertEqual(pending["status"], "ARRIVAL_PENDING")
                pos = step["start"] if kind == "loading" else step["end"]
                sample = make_sample(pos, kind=kind, seq=3, generation=999,
                                     ram_byte=3, input_seq=2)
                if kind == "overworld":
                    sample["arrival_facing"] = fresh_record(
                        step["crossing"]["arrival"]["checkpoint"], sample,
                        generation=999)
                result = adapter.resolve_pending(sample)
                self.assertEqual(result["status"], "ARRIVAL_FACING_GENERATION")
                self.assertIs(result["ok"], False)
                self.assertFalse(result["input_sent"])
                self.assertTrue(result["input_uncertain"])
                self.assertEqual(result["evidence"]["cause"]["code"],
                                 "ARRIVAL_FACING_GENERATION")
                self.assertEqual(result["evidence"]["post_capture"]["generation"],
                                 999)
                self.assertIsNone(adapter._pending)
                self.assertFalse(adapter._plans["digest"]["valid"])
                self.assertFalse(adapter._plans["sibling"]["valid"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)
                again = adapter.resolve_pending(sample)
                self.assertEqual(again["status"], "NO_PENDING_ARRIVAL")
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)


class InputSequenceAdversarialTests(unittest.TestCase):
    def test_pending_evidence_keeps_input_seq_and_polls_require_exact_match(self):
        step = crossing_step(claim="post_script", expected="up")
        _step, pending, adapter, sibling, press, capture, _provider = (
            _pending_step(step))
        self.assertEqual(pending["status"], "ARRIVAL_PENDING")
        evidence = pending["evidence"]
        self.assertEqual(evidence["pre_input_seq"], 1)
        self.assertEqual(evidence["input_seq"], 2)
        self.assertEqual(evidence["post_capture"]["input_seq"], 2)
        self.assertEqual(adapter._pending["input_seq"], 2)
        self.assertEqual(adapter._pending["evidence"]["input_seq"], 2)

        poll = make_sample(step["start"], kind="loading", seq=3, ram_byte=3,
                           input_seq=2)
        again = adapter.resolve_pending(poll)
        self.assertEqual(again["status"], "ARRIVAL_PENDING")
        self.assertIsNone(again["ok"])
        self.assertFalse(again["input_sent"])
        self.assertTrue(again["input_uncertain"])
        self.assertEqual(again["evidence"]["input_seq"], 2)
        self.assertEqual(again["evidence"]["pre_input_seq"], 1)
        self.assertEqual(adapter._pending["capture_seq"], 3)
        self.assertEqual(adapter._pending["input_seq"], 2)
        self.assertEqual(adapter._pending["evidence"]["input_seq"], 2)
        self.assertTrue(adapter._plans["digest"]["valid"])
        self.assertTrue(adapter._plans["sibling"]["valid"])

        mismatch = make_sample(step["end"], seq=4, ram_byte=4, input_seq=99)
        mismatch["arrival_facing"] = fresh_record(
            step["crossing"]["arrival"]["checkpoint"], mismatch)
        result = adapter.resolve_pending(mismatch)
        self.assertEqual(result["status"], "INPUT_SEQUENCE")
        self.assertIs(result["ok"], False)
        self.assertFalse(result["input_sent"])
        self.assertTrue(result["input_uncertain"])
        self.assertEqual(result["evidence"]["input_seq"], 99)
        self.assertEqual(result["evidence"]["post_capture"]["input_seq"], 99)
        self.assertEqual(result["evidence"]["cause"]["code"], "INPUT_SEQUENCE")
        self.assertIsNone(adapter._pending)
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertFalse(adapter._plans["sibling"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

        blocked = adapter.step_once(sibling["direction"], sibling)
        self.assertEqual(blocked["status"], "STALE_GENERATION")
        self.assertFalse(blocked["input_sent"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

    def test_input_seq_mismatch_on_continued_poll_invalidates_without_input(self):
        step = crossing_step()
        _step, pending, adapter, sibling, press, capture, _provider = (
            _pending_step(step))
        self.assertEqual(pending["status"], "ARRIVAL_PENDING")
        for seq in (3, 4):
            poll = make_sample(step["start"], kind="loading", seq=seq,
                               ram_byte=seq, input_seq=2)
            result = adapter.resolve_pending(poll)
            self.assertEqual(result["status"], "ARRIVAL_PENDING")
            self.assertFalse(result["input_sent"])
            self.assertEqual(adapter._pending["input_seq"], 2)
        bad = make_sample(step["start"], kind="loading", seq=5, ram_byte=5,
                          input_seq=7)
        result = adapter.resolve_pending(bad)
        self.assertEqual(result["status"], "INPUT_SEQUENCE")
        self.assertIs(result["ok"], False)
        self.assertFalse(result["input_sent"])
        self.assertTrue(result["input_uncertain"])
        self.assertEqual(result["evidence"]["input_seq"], 7)
        self.assertEqual(result["evidence"]["cause"]["code"], "INPUT_SEQUENCE")
        self.assertIsNone(adapter._pending)
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertFalse(adapter._plans["sibling"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)


class SchemaAndIdentityAdversarialTests(unittest.TestCase):
    def test_script_timing_schema_exact_for_route_and_atomic_consumer(self):
        self.assertEqual(w5route.SCRIPT_TIMING_FIELDS,
                         w5atomic._SCRIPT_TIMING_FIELDS)
        mutations = (
            ("extra_field", lambda t: t.update(note="00ff")),
            ("missing_field", lambda t: t.pop("script_id")),
            ("authorized_int", lambda t: t.update(authorized=1)),
            ("bad_timing", lambda t: t.update(timing="before_field_init")),
        )
        for name, mutate in mutations:
            with self.subTest(case=name):
                step = crossing_step(claim="post_script", expected="up")
                timing = step["crossing"]["arrival"]["checkpoint"]["script_timing"]
                mutate(timing)
                step["crossing"]["arrival"]["script_timing"] = copy.deepcopy(timing)
                sample = make_sample(step["end"], seq=2, generation=_GENERATION,
                                     ram_byte=2)
                record = fresh_record(
                    step["crossing"]["arrival"]["checkpoint"], sample)
                with self.assertRaises(w5atomic.AtomicBlocked) as caught:
                    w5atomic._validate_arrival_facing(
                        record, ram=sample["ram"], evidence=sample["evidence"],
                        generation=_GENERATION, position=sample["position"])
                self.assertEqual(caught.exception.code,
                                 "ARRIVAL_FACING_UNPROVEN")

        step = crossing_step(claim="post_script", expected="up")
        arrival = step["crossing"]["arrival"]
        arrival["checkpoint"]["script_timing"]["note"] = "00ff"
        arrival["script_timing"] = copy.deepcopy(
            arrival["checkpoint"]["script_timing"])
        step["crossing_evidence"] = wi._crossing(step["crossing"], step)
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        post["arrival_facing"] = fresh_record(arrival["checkpoint"], post)
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], pre_sample=pre, post_sample=post)
        self.assertEqual(result["status"], "ARRIVAL_FACING_UNPROVEN")
        self.assertTrue(result["input_sent"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertFalse(adapter._plans["digest"]["valid"])

    def test_facing_identity_objects_beat_colliding_digests(self):
        step = crossing_step(claim="post_script", expected="up")
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        captured = fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
        captured["script_timing"]["script_id"] = 9101
        post["arrival_facing"] = captured

        with mock.patch.object(w5facing, "identity_digest",
                               return_value="0" * 64):
            result, adapter, press, capture, _provider, _pre, _post = run_step(
                step, step["start"], step["end"], pre_sample=pre,
                post_sample=post)
        self.assertEqual(result["status"], "FACING_IDENTITY_CHANGED")
        self.assertTrue(result["input_sent"])
        self.assertEqual(result["evidence"]["provider_identity_digest"],
                         result["evidence"]["captured_identity_digest"])
        self.assertEqual(result["evidence"]["captured_record"]["script_timing"]
                         ["script_id"], 9101)
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        captured = fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
        captured["script_timing"]["script_id"] = 9101
        post["arrival_facing"] = captured

        def provider_fix(record):
            record["script_timing"]["script_id"] = 9100

        with mock.patch.object(w5facing, "capture_digest",
                               return_value="0" * 64):
            result, adapter, press, capture, _provider, _pre, _post = run_step(
                step, step["start"], step["end"], mutation=provider_fix,
                pre_sample=pre, post_sample=post)
        self.assertEqual(result["status"], "CAPTURE_RECORD_MISMATCH")
        self.assertTrue(result["input_sent"])
        evidence = result["evidence"]
        self.assertEqual(evidence["provider_capture_digest"],
                         evidence["captured_capture_digest"])
        self.assertEqual(evidence["provider_record"]["script_timing"]
                         ["script_id"], 9100)
        self.assertEqual(evidence["captured_record"]["script_timing"]
                         ["script_id"], 9101)
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)


class FlowAdversarialTests(unittest.TestCase):
    def test_local_step_and_direct_crossing_have_exact_press_capture_counts(self):
        step = local_step()
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"])
        self.assertEqual(result["status"], "STEP_VERIFIED")
        self.assertTrue(result["ok"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(adapter._plans["digest"]["next_index"], 1)
        self.assertIsNone(adapter._active_digest)

        step = crossing_step(claim="post_script", expected="up")
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"])
        self.assertEqual(result["status"], "ARRIVAL_VERIFIED")
        self.assertTrue(result["ok"])
        self.assertEqual(result["evidence"]["actual_arrival"], step["end"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(adapter._plans["digest"]["next_index"], 1)
        self.assertIsNone(adapter._pending)

    def test_pending_crossing_gates_and_then_allows_final_local_legs(self):
        crossing = crossing_step(claim="post_script", expected="up")
        leg = {
            "direction": "right",
            "start": copy.deepcopy(crossing["end"]),
            "end": position(397, crossing["end"]["x"] + 1, crossing["end"]["y"],
                            "right"),
            "kind": "local", "crossing": None, "crossing_evidence": None,
            "generation": crossing["generation"],
            "plan_digest": crossing["plan_digest"], "step_index": 1,
            "evidence": {},
        }
        press = mock.Mock()
        capture = mock.Mock(side_effect=[
            make_sample(crossing["start"], seq=1, generation=_GENERATION,
                        ram_byte=1),
            make_sample(crossing["start"], kind="loading", seq=2,
                        generation=_GENERATION, ram_byte=2),
        ])
        provider = SampleFacingProvider()
        adapter = w5route.RouteAdapter(press=press, capture=capture,
                                       models=lambda zone: [],
                                       arrival_facing=provider)
        _install_steps(adapter, crossing, leg)

        pending = adapter.step_once("right", copy.deepcopy(crossing))
        self.assertEqual(pending["status"], "ARRIVAL_PENDING")
        self.assertTrue(pending["input_sent"])
        self.assertEqual(adapter._plans["digest"]["next_index"], 0)

        blocked = adapter.step_once("right", copy.deepcopy(crossing))
        self.assertEqual(blocked["status"], "ARRIVAL_PENDING")
        self.assertFalse(blocked["input_sent"])
        self.assertTrue(blocked["input_uncertain"])
        self.assertEqual(blocked["evidence"]["plan_identity"]["step_index"], 0)
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

        confirmation = make_sample(crossing["end"], seq=3, generation=_GENERATION,
                                   ram_byte=3, input_seq=2)
        confirmation["arrival_facing"] = fresh_record(
            crossing["crossing"]["arrival"]["checkpoint"], confirmation)
        verified = adapter.resolve_pending(confirmation)
        self.assertEqual(verified["status"], "ARRIVAL_VERIFIED")
        self.assertTrue(verified["ok"], verified["error"])
        self.assertFalse(verified["input_sent"])
        self.assertIsNone(adapter._pending)
        self.assertEqual(adapter._plans["digest"]["next_index"], 1)

        adapter._capture_fn = mock.Mock(side_effect=[
            make_sample(leg["start"], seq=4, generation=_GENERATION, ram_byte=4),
            make_sample(leg["end"], seq=5, generation=_GENERATION, ram_byte=5),
        ])
        final = adapter.step_once("right", copy.deepcopy(leg))
        self.assertEqual(final["status"], "STEP_VERIFIED")
        self.assertTrue(final["ok"], final["error"])
        self.assertEqual(final["after"], leg["end"])
        self.assertEqual(adapter._plans["digest"]["next_index"], 2)
        self.assertIsNone(adapter._active_digest)
        self.assertEqual(press.call_count, 2)
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(adapter._capture_fn.call_count, 2)


if __name__ == "__main__":
    unittest.main()
