import copy
import hashlib
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5graph  # noqa: E402
import g5rom  # noqa: E402
import w5atomic  # noqa: E402
import w5facing  # noqa: E402
import w5nav  # noqa: E402
import w5ram  # noqa: E402
import w5iteration as wi  # noqa: E402
import w5route  # noqa: E402

_GENERATION = 7
_UNSET = object()


def position(zone, x, y, facing, height=0):
    return {"zone": zone, "x": x, "y": y, "height": height, "facing": facing}


def location(value):
    return value["zone"], value["x"], value["y"], value["height"]


def spec(source, connect, target, claim="raw_initial", facing=None, stage="arrival", **kwargs):
    return {"source": source, "connect": connect, "target": target, "claim": claim,
            "facing": facing, "stage": stage, **kwargs}


def template(key, source_dir, target_dir, stage, claim, facing,
             script_id=9100, authorized=True, timing="after_field_init"):
    script_timing = None
    if claim == "post_script":
        script_timing = {
            "authorized": authorized, "script_id": script_id, "timing": timing,
            "crossing_key": key, "expected_facing": facing,
        }
    return {
        "attested": True, "crossing_key": key,
        "source_exit_dir": source_dir, "target_exit_dir": target_dir,
        "stage": stage, "checkpoint": claim, "expected_facing": facing,
        "script_timing": script_timing,
    }


def make_sample(pos, kind="overworld", seq=1, generation=_GENERATION,
                ram_byte=None, frame_hash=None, arrival=_UNSET, input_seq=None):
    ram = w5atomic.SnapshotRam(bytes([seq % 256 if ram_byte is None else ram_byte]) * 64)
    endpoint = {
        "capture_seq": seq, "frame": 1000 + seq, "revision": generation,
        "ram_sha256": ram.sha256,
        "frame_sha256": frame_hash or hashlib.sha256(("frame-%d" % seq).encode()).hexdigest(),
    }
    evidence = {
        "driver": "Driver.Idle", "running": False, "leaseActive": False,
        "human_input": [], "external_input": [], "reset": False, "loadState": False,
        "input_seq": seq if input_seq is None else input_seq,
        "before": copy.deepcopy(endpoint), "after": copy.deepcopy(endpoint),
    }
    sample = {
        "ram": ram, "screen": {"kind": kind}, "position": copy.deepcopy(pos),
        "party": [], "battle_status": 0, "battle_id": None,
        "generation": generation, "paused": True, "teardown": None, "torn": False,
        "evidence": evidence,
    }
    if arrival is not _UNSET:
        sample["arrival_facing"] = copy.deepcopy(arrival)
    return sample


def fresh_record(planned_template, sample, generation=_GENERATION):
    record = copy.deepcopy(planned_template)
    endpoint = sample["evidence"]["before"]
    record.update({
        "generation": generation, "capture_seq": endpoint["capture_seq"],
        "before_ram_sha256": sample["ram"].sha256,
        "after_ram_sha256": sample["ram"].sha256,
        "before_frame_sha256": endpoint["frame_sha256"],
        "after_frame_sha256": endpoint["frame_sha256"],
    })
    return record


def local_step():
    return {
        "direction": "right",
        "start": position(0, 0, 0, "right"),
        "end": position(0, 1, 0, "right"),
        "kind": "local", "crossing": None, "crossing_evidence": None,
        "generation": 1, "plan_digest": "digest", "step_index": 0, "evidence": {},
    }


def crossing_step(claim="raw_initial", expected=None, stage="arrival"):
    key = (320, 0, 397, 5)
    expected = expected or ("right" if claim == "raw_initial" else "up")
    planned = template(key, 3, 4, stage, claim, expected)
    step = {
        "direction": "right",
        "start": position(320, 15, 4, "right"),
        "end": position(397, 768, 647, expected),
        "kind": "crossing",
        "crossing": {
            "verified": True,
            "source_zone": 320, "connect_index": 0, "event_data_id": 320,
            "target_zone": 397, "target_exit": 5,
            "source_exit_dir": 3, "target_exit_dir": 4,
            "class": "door", "source_tile": (15, 4), "exit_info": 0x230,
            "approach_tile": (15, 4), "step_tile": (16, 4), "facing": "right",
            "stage": stage,
            "arrival": {
                "kind": "grid", "zone_id": 397, "tile": (768, 647), "height": 0,
                "facing": expected, "facing_source": claim,
                "script_timing": copy.deepcopy(planned["script_timing"]),
                "checkpoint": planned,
            },
        },
        "generation": 1, "plan_digest": "digest", "step_index": 0, "evidence": {},
    }
    step["crossing_evidence"] = wi._crossing(step["crossing"], step)
    return step


def activate(adapter, step):
    adapter._generation = step["generation"]
    adapter._plans = {step["plan_digest"]: {
        "generation": step["generation"], "plan_digest": step["plan_digest"],
        "next_index": 0, "valid": True, "steps": [copy.deepcopy(step)],
    }}
    adapter._active_digest = None
    adapter._pending = None
    adapter._last_capture_seq = None


def add_sibling(adapter, step):
    sibling = copy.deepcopy(step)
    sibling["generation"] = step["generation"] + 1
    sibling["plan_digest"] = "sibling"
    adapter._plans["sibling"] = {
        "generation": sibling["generation"], "plan_digest": "sibling",
        "next_index": 0, "valid": True, "steps": [copy.deepcopy(sibling)],
    }
    adapter._generation = sibling["generation"]
    return sibling


class SampleFacingProvider:
    def __init__(self, mutation=None):
        self.mutation = mutation
        self.calls = []

    def __call__(self, evidence, current):
        self.calls.append((copy.deepcopy(evidence), copy.deepcopy(current)))
        if "dir" in evidence["arrival"]:
            raise AssertionError("arrival.dir was exposed as facing evidence")
        record = copy.deepcopy(current.get("arrival_facing"))
        if self.mutation is not None and record is not None:
            self.mutation(record)
        return record


def run_step(step, before, after, before_kind="overworld", after_kind="overworld",
             press=None, bare=False, mutation=None, pre_sample=None, post_sample=None,
             generation=_GENERATION, provider=None):
    press = mock.Mock() if press is None else press
    pre = pre_sample or make_sample(before, before_kind, seq=1, generation=generation, ram_byte=1)
    post = post_sample or make_sample(after, after_kind, seq=2, generation=generation, ram_byte=2)
    if step["kind"] == "crossing" and "arrival_facing" not in post:
        post["arrival_facing"] = fresh_record(
            step["crossing"]["arrival"]["checkpoint"], post, generation=generation)
    provider = provider or SampleFacingProvider(mutation)
    capture = mock.Mock(side_effect=[pre, post])
    adapter = w5route.RouteAdapter(
        press=press, capture=capture, models=lambda zone: [], arrival_facing=provider,
    )
    activate(adapter, step)
    argument = copy.deepcopy(step["start"]) if bare else copy.deepcopy(step)
    result = adapter.step_once(step["direction"], argument)
    return result, adapter, press, capture, provider, pre, post


class PlanFacing:
    def __init__(self, game, graph, specifications):
        self.values = {}
        self.calls = []
        for item in specifications:
            source_zone, connect_index, target_zone = (
                item["source"], item["connect"], item["target"])
            edge = next(edge for edge in graph[source_zone]
                        if edge["connect_index"] == connect_index
                        and edge["target_zone"] == target_zone)
            target_exit = edge["target_exit"]
            key = (source_zone, connect_index, target_zone, target_exit)
            source = g5graph.zone_connects(game.headers, game.zone_events, source_zone)[connect_index]
            target = g5graph.zone_connects(game.headers, game.zone_events, target_zone)[target_exit]
            claim = item["claim"]
            facing = item["facing"]
            if facing is None:
                facing = wi.RAW_FACING_ORACLE[key][1] if claim == "raw_initial" else "up"
            for crossing in edge["crossings"]:
                self.values[key + (crossing["source_tile"],)] = template(
                    key, source["exit_dir"], target["exit_dir"], item["stage"], claim, facing,
                    script_id=item.get("script_id", 9100),
                    authorized=item.get("authorized", True),
                    timing=item.get("timing", "after_field_init"),
                )

    def __call__(self, evidence):
        self.calls.append(copy.deepcopy(evidence))
        key = (evidence["source_zone"], evidence["connect_index"],
               evidence["target_zone"], evidence["target_exit"])
        result = copy.deepcopy(self.values.get(key + (evidence["source_tile"],)))
        if result is not None and (result["source_exit_dir"] != evidence["source_exit_dir"]
                                   or result["target_exit_dir"] != evidence["target_exit_dir"]
                                   or result["stage"] != evidence["stage"]):
            raise AssertionError("fixture template contradicts independent raw evidence")
        if "dir" in evidence["arrival"]:
            raise AssertionError("arrival.dir was exposed as offline facing evidence")
        return result


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class OfflineRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = g5rom.load()
        cls.graph, _skipped = w5nav.build_graph(
            cls.game.headers, cls.game.zone_events, cls.game.n_zones)

    def adapter(self, specifications=(), connect_loader=None):
        self.press = mock.Mock()
        self.capture = mock.Mock()
        self.facing = PlanFacing(self.game, self.graph, specifications)
        self.fresh = SampleFacingProvider()
        return w5route.RouteAdapter(
            press=self.press, capture=self.capture, models=lambda zone: [],
            plan_facing=self.facing, arrival_facing=self.fresh,
            connect_loader=connect_loader,
        )

    def assert_continuous(self, plan):
        self.assertTrue(plan["ok"], plan.get("error"))
        self.assertTrue(plan["verified"])
        previous = plan["start"]
        for index, step in enumerate(plan["steps"]):
            self.assertEqual(step["step_index"], index)
            self.assertEqual(step["generation"], plan["generation"])
            self.assertEqual(step["plan_digest"], plan["plan_digest"])
            self.assertEqual(step["start"], previous)
            previous = step["end"]
            if step["kind"] == "crossing":
                crossing = step["crossing"]
                arrival = crossing["arrival"]
                planned = arrival["checkpoint"]
                self.assertEqual(set(planned), w5route.PLAN_FACING_FIELDS)
                self.assertNotIn("generation", planned)
                for field in w5facing.FRESH_FIELDS:
                    self.assertNotIn(field, planned)
                self.assertEqual(arrival["facing"], step["end"]["facing"])
                self.assertIn(arrival["facing_source"], ("raw_initial", "post_script"))
                self.assertNotIn("dir", arrival)
                self.assertEqual(planned["checkpoint"], arrival["facing_source"])
                self.assertEqual(planned["expected_facing"], step["end"]["facing"])
                self.assertEqual(planned["stage"], crossing["stage"])
                self.assertEqual(planned["source_exit_dir"], crossing["source_exit_dir"])
                self.assertEqual(planned["target_exit_dir"], crossing["target_exit_dir"])
        if plan["final_return"]:
            self.assertEqual(location(previous), location(plan["goal"]))
        else:
            self.assertEqual(previous, plan["goal"])
        self.press.assert_not_called()
        self.capture.assert_not_called()
        self.assertEqual(self.fresh.calls, [])
        for call in self.facing.calls:
            self.assertNotIn("dir", call["arrival"])

    def forward_specs(self):
        return (
            spec(319, 0, 320, facing="right"),
            spec(320, 0, 397, facing="right"),
            spec(397, 0, 398, facing="up"),
        )

    def reverse_specs(self, final_claim="raw_initial", final_facing="left",
                      final_stage="arrival", **kwargs):
        return (
            spec(398, 0, 397, facing="down"),
            spec(397, 5, 320, facing="left"),
            spec(320, 1, 319, claim=final_claim, facing=final_facing,
                 stage=final_stage, **kwargs),
        )

    def test_forward_offline_plan_raw_exit_dirs_and_raw_initial(self):
        start = position(319, 760, 648, "right")
        goal = position(398, 7, 19, "up")
        adapter = self.adapter(self.forward_specs())
        plan = adapter.plan_route(start, goal)
        self.assert_continuous(plan)
        self.assertEqual(plan["zone_path"], [319, 320, 397, 398])
        self.assertEqual([(edge["source_zone"], edge["connect_index"],
                           edge["target_zone"], edge["target_exit"], edge["class"])
                          for edge in plan["zone_evidence"]], [
            (319, 0, 320, 1, "front"), (320, 0, 397, 5, "door"),
            (397, 0, 398, 0, "front"),
        ])
        crossings = [step for step in plan["steps"] if step["kind"] == "crossing"]
        self.assertEqual([step["direction"] for step in crossings], ["right", "right", "up"])
        self.assertEqual([step["end"]["facing"] for step in crossings], ["right", "right", "up"])
        self.assertEqual([step["crossing"]["source_tile"] for step in crossings],
                         [(761, 648), (15, 5), (796, 657)])
        self.assertEqual([(step["crossing"]["source_exit_dir"],
                           step["crossing"]["target_exit_dir"]) for step in crossings],
                         [(3, 4), (3, 4), (2, 1)])

    def test_reverse_offline_plan_raw_exit_dirs_and_raw_initial(self):
        start = position(398, 7, 19, "down")
        goal = position(319, 761, 649, "left")
        adapter = self.adapter(self.reverse_specs())
        plan = adapter.plan_route(start, goal)
        self.assert_continuous(plan)
        self.assertEqual(plan["zone_path"], [398, 397, 320, 319])
        crossings = [step for step in plan["steps"] if step["kind"] == "crossing"]
        self.assertEqual([step["direction"] for step in crossings], ["down", "left", "left"])
        self.assertEqual([step["end"]["facing"] for step in crossings], ["down", "left", "left"])
        self.assertEqual([step["crossing"]["source_tile"] for step in crossings],
                         [(7, 19), (768, 649), (1, 6)])
        self.assertEqual([(step["crossing"]["source_exit_dir"],
                           step["crossing"]["target_exit_dir"]) for step in crossings],
                         [(1, 2), (4, 3), (4, 3)])

    def test_local_walk_needs_no_facing_provider_or_capture(self):
        start = position(398, 7, 19, "up")
        goal = position(398, 7, 12, "up")
        adapter = self.adapter()
        adapter._plan_facing = None
        adapter._arrival_facing = None
        plan = adapter.plan_route(start, goal)
        self.assert_continuous(plan)
        self.assertEqual(plan["zone_path"], [398])
        self.assertTrue(all(step["kind"] == "local" for step in plan["steps"]))

    def test_invalid_offline_template_fails_without_capture_or_input(self):
        start = position(319, 760, 648, "right")
        goal = position(398, 7, 19, "up")
        adapter = self.adapter(self.forward_specs())
        adapter._plan_facing = lambda evidence: {"attested": True}
        plan = adapter.plan_route(start, goal)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["error"]["code"], "ARRIVAL_FACING_UNPROVEN")
        self.capture.assert_not_called()
        self.press.assert_not_called()

    def test_replan_preserves_independent_plan_records(self):
        start = position(319, 760, 648, "right")
        goal = position(398, 7, 19, "up")
        adapter = self.adapter(self.forward_specs())
        first = adapter.plan_route(start, goal)
        first_copy = copy.deepcopy(first)
        second = adapter.plan_route(start, goal)
        self.assertTrue(first["ok"] and second["ok"])
        self.assertNotEqual(first["plan_digest"], second["plan_digest"])
        self.assertEqual(first, first_copy)
        self.assertEqual(len(adapter._plans), 2)
        self.assertTrue(all(record["valid"] and record["next_index"] == 0
                            for record in adapter._plans.values()))
        self.capture.assert_not_called()

    def test_reciprocal_raw_record_mismatch_blocks_plan(self):
        def loader(zone, index):
            record = g5graph.zone_connects(self.game.headers, self.game.zone_events, zone)[index]
            if (zone, index) == (320, 1):
                record = dict(record, zone_id=999)
            return record

        start = position(319, 760, 648, "right")
        goal = position(398, 7, 19, "up")
        adapter = self.adapter(self.forward_specs(), connect_loader=loader)
        plan = adapter.plan_route(start, goal)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["error"]["code"], "ROUTE_EVIDENCE_INVALID")
        self.capture.assert_not_called()
        self.press.assert_not_called()

    def test_checkpoint_raw_mismatch_blocks_plan(self):
        start = position(319, 760, 648, "right")
        goal = position(398, 7, 19, "up")
        adapter = self.adapter(self.forward_specs())
        provider = adapter._plan_facing

        def wrong_raw(evidence):
            result = provider(evidence)
            result["target_exit_dir"] = 1
            return result

        adapter._plan_facing = wrong_raw
        plan = adapter.plan_route(start, goal)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["error"]["code"], "ARRIVAL_FACING_UNPROVEN")
        self.capture.assert_not_called()
        self.press.assert_not_called()

    def final_plan(self, claim, facing, stage="final_return", **kwargs):
        start = position(398, 7, 12, "up")
        goal = position(319, 761, 649, "right")
        adapter = self.adapter(self.reverse_specs(
            final_claim=claim, final_facing=facing, final_stage=stage, **kwargs))
        adapter._origin = {"start": copy.deepcopy(goal), "zones": (319, 320, 397, 398)}
        plan = adapter.plan_route(start, goal)
        return plan, adapter, goal

    def test_final_return_location_is_independent_of_initial_facing(self):
        for claim, facing in (("raw_initial", "left"), ("post_script", "up")):
            with self.subTest(claim=claim):
                plan, _adapter, goal = self.final_plan(claim, facing)
                self.assert_continuous(plan)
                self.assertTrue(plan["final_return"])
                last = plan["steps"][-1]
                self.assertEqual(last["kind"], "crossing")
                self.assertEqual(location(last["end"]), location(goal))
                self.assertEqual(last["end"]["facing"], facing)
                self.assertNotEqual(last["end"]["facing"], goal["facing"])
                self.assertEqual(last["crossing"]["arrival"]["checkpoint"]["stage"], "final_return")

    def test_non_final_goal_facing_is_still_enforced(self):
        start = position(398, 7, 12, "up")
        goal = position(319, 761, 649, "right")
        adapter = self.adapter(self.reverse_specs())
        plan = adapter.plan_route(start, goal)
        self.assertFalse(plan["ok"])
        self.assertEqual(plan["error"]["code"], "FACING_EVIDENCE")
        self.capture.assert_not_called()
        self.press.assert_not_called()

    def test_final_return_missing_stage_or_timing_fails_before_input(self):
        for kwargs in ({"stage": "arrival"}, {"timing": "before_field_init"},
                       {"authorized": False}):
            with self.subTest(kwargs=kwargs):
                stage = kwargs.pop("stage", "final_return")
                plan, _adapter, _goal = self.final_plan(
                    "post_script", "up", stage=stage, **kwargs)
                self.assertFalse(plan["ok"])
                self.assertEqual(plan["error"]["code"], "ARRIVAL_FACING_UNPROVEN")
                self.capture.assert_not_called()
                self.press.assert_not_called()

    def execute_final_step(self, plan, adapter, wrong_facing=False):
        step = plan["steps"][-1]
        adapter._plans[plan["plan_digest"]]["next_index"] = step["step_index"]
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        end = dict(step["end"], facing="left") if wrong_facing else step["end"]
        post = make_sample(end, seq=2, ram_byte=2)
        post["arrival_facing"] = fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
        adapter._capture_fn = mock.Mock(side_effect=[pre, post])
        adapter._last_capture_seq = None
        adapter._arrival_facing = SampleFacingProvider()
        adapter._press = mock.Mock()
        result = adapter.step_once(step["direction"], copy.deepcopy(step))
        return result, adapter

    def test_final_return_wrong_or_missing_stage_blocks_before_input(self):
        cases = (
            ("crossing", "arrival"),
            ("checkpoint", "arrival"),
            ("both", "arrival"),
            ("crossing", None),
            ("checkpoint", None),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value):
                plan, adapter, _goal = self.final_plan("post_script", "up")
                self.assertTrue(plan["ok"], plan.get("error"))
                step = copy.deepcopy(next(
                    item for item in reversed(plan["steps"])
                    if item["kind"] == "crossing"))
                record = adapter._plans[plan["plan_digest"]]
                self.assertIs(record["final_return"], True)
                record["next_index"] = step["step_index"]
                stored = record["steps"][step["step_index"]]
                for item in (step, stored):
                    targets = []
                    if field in ("crossing", "both"):
                        targets.append(item["crossing"])
                    if field in ("checkpoint", "both"):
                        targets.append(item["crossing"]["arrival"]["checkpoint"])
                    for target in targets:
                        if value is None:
                            target.pop("stage", None)
                        else:
                            target["stage"] = value
                press = mock.Mock()
                capture = mock.Mock()
                adapter._press = press
                adapter._capture_fn = capture
                result = adapter.step_once(step["direction"], step)
                self.assertEqual(result["status"], "ARRIVAL_FACING_UNPROVEN")
                self.assertFalse(result["input_sent"])
                press.assert_not_called()
                capture.assert_not_called()

    def test_final_return_fresh_ram_facing_uses_authorized_checkpoint(self):
        plan, adapter, goal = self.final_plan("post_script", "up")
        self.assertTrue(plan["ok"], plan.get("error"))
        result, adapter = self.execute_final_step(plan, adapter)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["status"], "ARRIVAL_VERIFIED")
        self.assertEqual(result["after"]["facing"], "up")
        self.assertNotEqual(result["after"]["facing"], goal["facing"])
        self.assertEqual(result["evidence"]["checkpoint"]["stage"], "final_return")
        self.assertEqual(adapter._press.call_count, 1)

        plan, adapter, _goal = self.final_plan("post_script", "up")
        result, adapter = self.execute_final_step(plan, adapter, wrong_facing=True)
        self.assertEqual(result["status"], "ROUTE_FACING_MISMATCH")
        self.assertEqual(adapter._press.call_count, 1)

    def returned_preflight(self):
        start = position(319, 748, 642, "right")
        arrival = position(398, 7, 19, "up")
        approach = position(398, 7, 12, "up")
        adapter = self.adapter()
        adapter._plan_facing = None
        outbound = adapter.plan_route(start, arrival)
        center = adapter.plan_route(arrival, approach)
        returned = adapter.plan_route(approach, start)
        for plan in (outbound, center, returned):
            self.assertTrue(plan["ok"], plan.get("error"))
        return adapter, returned, start

    def test_reused_adapter_rejects_second_grass_origin_without_input(self):
        arrival = position(398, 7, 19, "up")
        approach = position(398, 7, 12, "up")

        def plans(router, start):
            return (
                router.plan_route(start, arrival),
                router.plan_route(arrival, approach),
                router.plan_route(approach, start),
            )

        first_adapter = self.adapter()
        first_adapter._plan_facing = None
        first_press = first_adapter._press
        first_capture = first_adapter._capture_fn
        first = plans(first_adapter, position(319, 748, 642, "right"))
        for plan in first:
            self.assertTrue(plan["ok"], plan.get("error"))
        self.assertTrue(first[2]["final_return"])
        final_crossing = next(
            item for item in reversed(first[2]["steps"])
            if item["kind"] == "crossing")
        self.assertEqual(final_crossing["crossing"]["stage"], "final_return")
        self.assertEqual(
            final_crossing["crossing"]["arrival"]["checkpoint"]["stage"],
            "final_return")

        second = plans(first_adapter, position(319, 749, 642, "right"))
        for plan in second:
            self.assertFalse(plan["ok"])
            self.assertEqual(plan["error"]["code"], "ROUTE_ORIGIN_REUSE")
        self.assertTrue(first_adapter._origin_reuse)
        blocked = first_adapter.step_once(
            final_crossing["direction"], copy.deepcopy(final_crossing))
        self.assertEqual(blocked["status"], "ROUTE_ORIGIN_REUSE")
        self.assertFalse(blocked["input_sent"])
        first_press.assert_not_called()
        first_capture.assert_not_called()

        # A new adapter is the explicit contract for a new iteration origin.
        second_adapter = self.adapter()
        second_adapter._plan_facing = None
        second_valid = plans(second_adapter, position(319, 749, 642, "right"))
        for plan in second_valid:
            self.assertTrue(plan["ok"], plan.get("error"))
        self.assertTrue(second_valid[2]["final_return"])
        second_crossing = next(
            item for item in reversed(second_valid[2]["steps"])
            if item["kind"] == "crossing")
        self.assertEqual(second_crossing["crossing"]["stage"], "final_return")
        self.assertEqual(
            second_crossing["crossing"]["arrival"]["checkpoint"]["stage"],
            "final_return")
        second_adapter._press.assert_not_called()
        second_adapter._capture_fn.assert_not_called()

    def test_final_crossing_confirmation_allows_all_final_local_legs(self):
        adapter, returned, start = self.returned_preflight()
        crossing_index = max(index for index, step in enumerate(returned["steps"])
                             if step["kind"] == "crossing")
        crossing = returned["steps"][crossing_index]
        self.assertEqual(crossing["end"], position(319, 761, 649, "left"))
        self.assertEqual(len(returned["steps"]) - crossing_index - 1, 20)
        record = adapter._plans[returned["plan_digest"]]
        record["next_index"] = crossing_index

        skipped = returned["steps"][crossing_index + 1]
        result = adapter.step_once(skipped["direction"], copy.deepcopy(skipped))
        self.assertEqual(result["status"], "STALE_STEP")
        self.assertFalse(result["input_sent"])
        self.press.assert_not_called()
        self.capture.assert_not_called()

        samples = []
        selected = returned["steps"][crossing_index:]
        for offset, step in enumerate(selected):
            seq = 2 * offset + 1
            samples.append(make_sample(step["start"], seq=seq, ram_byte=seq))
            post = make_sample(step["end"], seq=seq + 1, ram_byte=seq + 1)
            if step["kind"] == "crossing":
                post["arrival_facing"] = fresh_record(
                    step["crossing"]["arrival"]["checkpoint"], post)
            samples.append(post)
        capture = mock.Mock(side_effect=samples)
        provider = SampleFacingProvider()
        adapter._capture_fn = capture
        adapter._arrival_facing = provider
        adapter._last_capture_seq = None
        adapter._active_digest = None

        results = []
        confirmation = None
        for offset, step in enumerate(selected):
            result = adapter.step_once(step["direction"], copy.deepcopy(step))
            self.assertTrue(result["ok"], result["error"])
            self.assertTrue(result["input_sent"])
            self.assertEqual(result["after"], step["end"])
            if step["kind"] == "crossing":
                self.assertEqual(result["status"], "ARRIVAL_VERIFIED")
                self.assertEqual(result["evidence"]["actual_arrival"], step["end"])
                self.assertEqual(result["evidence"]["checkpoint"]["capture_seq"],
                                 result["evidence"]["capture_seq"])
                confirmation = result
            else:
                self.assertEqual(result["status"], "STEP_VERIFIED")
                delta = (step["end"]["x"] - step["start"]["x"],
                         step["end"]["y"] - step["start"]["y"])
                self.assertEqual(delta, wi.DIRECTIONS[step["direction"]])
                self.assertEqual(step["end"]["facing"], step["direction"])
                self.assertEqual(result["after"]["facing"], step["direction"])
                if offset == 1:
                    self.assertEqual(result["before"], confirmation["after"])
            results.append(result)
        self.assertEqual(len(results), 21)
        self.assertEqual(len(provider.calls), 1)
        self.assertEqual(capture.call_count, 42)
        self.assertEqual(self.press.call_count, 21)
        self.assertEqual(record["next_index"], len(returned["steps"]))
        self.assertIsNone(adapter._active_digest)
        self.assertEqual(location(results[-1]["after"]), location(start))
        self.assertEqual(results[-1]["after"]["facing"], "left")
        self.assertNotEqual(results[-1]["after"]["facing"], start["facing"])

    def test_unconfirmed_final_crossing_blocks_subsequent_local_legs(self):
        adapter, returned, _start = self.returned_preflight()
        crossing_index = max(index for index, step in enumerate(returned["steps"])
                             if step["kind"] == "crossing")
        crossing = returned["steps"][crossing_index]
        local = returned["steps"][crossing_index + 1]
        adapter._plans[returned["plan_digest"]]["next_index"] = crossing_index
        pre = make_sample(crossing["start"], seq=1, ram_byte=1)
        post = make_sample(crossing["end"], seq=2, ram_byte=2)
        capture = mock.Mock(side_effect=[pre, post])
        adapter._capture_fn = capture
        adapter._arrival_facing = SampleFacingProvider()
        adapter._last_capture_seq = None
        adapter._active_digest = None
        result = adapter.step_once(crossing["direction"], copy.deepcopy(crossing))
        self.assertEqual(result["status"], "ARRIVAL_FACING_UNPROVEN")
        self.assertTrue(result["input_sent"])
        self.assertEqual(self.press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        blocked = adapter.step_once(local["direction"], copy.deepcopy(local))
        self.assertEqual(blocked["status"], "STALE_GENERATION")
        self.assertFalse(blocked["input_sent"])
        self.assertEqual(self.press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

    def test_wrong_final_local_facing_blocks_after_confirmed_crossing(self):
        adapter, returned, _start = self.returned_preflight()
        crossing_index = max(index for index, step in enumerate(returned["steps"])
                             if step["kind"] == "crossing")
        crossing = returned["steps"][crossing_index]
        local = returned["steps"][crossing_index + 1]
        adapter._plans[returned["plan_digest"]]["next_index"] = crossing_index
        crossing_post = make_sample(crossing["end"], seq=2, ram_byte=2)
        crossing_post["arrival_facing"] = fresh_record(
            crossing["crossing"]["arrival"]["checkpoint"], crossing_post)
        wrong_end = dict(local["end"], facing="up")
        self.assertEqual(location(wrong_end), location(local["end"]))
        self.assertNotEqual(wrong_end["facing"], local["direction"])
        capture = mock.Mock(side_effect=[
            make_sample(crossing["start"], seq=1, ram_byte=1), crossing_post,
            make_sample(local["start"], seq=3, ram_byte=3),
            make_sample(wrong_end, seq=4, ram_byte=4),
        ])
        adapter._capture_fn = capture
        adapter._arrival_facing = SampleFacingProvider()
        adapter._last_capture_seq = None
        adapter._active_digest = None
        confirmed = adapter.step_once(crossing["direction"], copy.deepcopy(crossing))
        self.assertTrue(confirmed["ok"], confirmed["error"])
        self.assertEqual(confirmed["evidence"]["actual_arrival"], crossing["end"])
        result = adapter.step_once(local["direction"], copy.deepcopy(local))
        self.assertEqual(result["status"], "ROUTE_FACING_MISMATCH")
        self.assertTrue(result["input_sent"])
        self.assertEqual(location(result["after"]), location(local["end"]))
        self.assertEqual(self.press.call_count, 2)
        self.assertEqual(capture.call_count, 4)
        again = adapter.step_once(local["direction"], copy.deepcopy(local))
        self.assertEqual(again["status"], "STALE_GENERATION")
        self.assertEqual(self.press.call_count, 2)
        self.assertEqual(capture.call_count, 4)

    def test_w5iteration_preflight_plans_coexist_and_only_next_step_executes(self):
        start = position(319, 748, 642, "right")
        arrival = position(398, 7, 19, "up")
        approach = position(398, 7, 12, "up")
        adapter = self.adapter()
        adapter._plan_facing = None  # raw_initial is derived offline, not from a capture.
        outbound = adapter.plan_route(start, arrival)
        outbound_copy = copy.deepcopy(outbound)
        center = adapter.plan_route(arrival, approach)
        returned = adapter.plan_route(approach, start)
        for plan in (outbound, center, returned):
            self.assertTrue(plan["ok"], plan.get("error"))
        self.assertEqual(outbound, outbound_copy)
        self.assertEqual(outbound["zone_path"], [319, 320, 397, 398])
        self.assertEqual(center["zone_path"], [398])
        self.assertEqual(returned["zone_path"], [398, 397, 320, 319])
        self.assertTrue(returned["final_return"])
        self.assertEqual(returned["steps"][-1]["kind"], "local")
        self.assertEqual(location(returned["steps"][-1]["end"]), location(start))
        self.assertEqual(len(adapter._plans), 3)
        self.assertTrue(all(record["valid"] and record["next_index"] == 0
                            for record in adapter._plans.values()))
        self.capture.assert_not_called()
        self.press.assert_not_called()
        outbound_records = wi._plan(outbound, start, arrival, wi.OUTBOUND_ZONES)
        center_records = wi._plan(center, arrival, approach, (398,))
        returned_records = wi._plan(
            returned, approach, start, wi.RETURN_ZONES, final_return=True)
        self.assertEqual(outbound_records, outbound["steps"])
        self.assertEqual(center_records, center["steps"])
        self.assertEqual(returned_records, returned["steps"])

        step = outbound_records[0]
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        adapter._capture_fn = mock.Mock(side_effect=[pre, post])
        adapter._last_capture_seq = None
        result = adapter.step_once(step["direction"], copy.deepcopy(step))
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["status"], "STEP_VERIFIED")
        self.assertEqual(self.press.call_count, 1)
        self.assertEqual(adapter._plans[outbound["plan_digest"]]["next_index"], 1)
        self.assertEqual(adapter._plans[center["plan_digest"]]["next_index"], 0)
        self.assertEqual(adapter._plans[returned["plan_digest"]]["next_index"], 0)

        next_step = copy.deepcopy(outbound_records[1])
        next_step["evidence"]["models"]["records_sha256"] = "0" * 64
        tampered = adapter.step_once(next_step["direction"], next_step)
        self.assertEqual(tampered["status"], "STALE_STEP")
        self.assertFalse(tampered["input_sent"])
        stale_step = copy.deepcopy(outbound["steps"][1])
        stale_step["plan_digest"] = "0" * 64
        stale = adapter.step_once(stale_step["direction"], stale_step)
        self.assertEqual(stale["status"], "STALE_GENERATION")
        other = center["steps"][0]
        other_capture = mock.Mock(return_value=make_sample(
            outbound["steps"][1]["start"], seq=3, ram_byte=3))
        adapter._capture_fn = other_capture
        other_result = adapter.step_once(other["direction"], copy.deepcopy(other))
        self.assertEqual(other_result["status"], "OTHER_PLAN")
        self.assertFalse(other_result["input_sent"])
        other_capture.assert_not_called()
        self.assertEqual(self.press.call_count, 1)


class MockedStepTests(unittest.TestCase):
    def test_default_adapter_cannot_emit_input_and_planning_needs_no_capture(self):
        step = local_step()
        capture = mock.Mock()
        adapter = w5route.RouteAdapter(capture=capture, models=lambda zone: [])
        activate(adapter, step)
        result = adapter.step_once("right", copy.deepcopy(step))
        self.assertEqual(result["status"], "INPUT_DISABLED")
        self.assertFalse(result["input_sent"])
        capture.assert_not_called()

        cells = [(0, 0, 0)]
        collision = ((cells, set(), ()),
                     {"fmt": 1, "w": 32, "h": 32, "collision_complete": True})
        planner = w5route.RouteAdapter(
            models=lambda zone: [], graph_loader=lambda: {0: []},
            collision_loader=lambda zone: collision,
            capture=lambda: (_ for _ in ()).throw(AssertionError("planning read capture")),
        )
        plan = planner.plan_route(position(0, 0, 0, "right"), position(0, 1, 0, "right"))
        self.assertTrue(plan["ok"], plan.get("error"))
        self.assertEqual(len(plan["steps"]), 1)

    def test_missing_pre_position_fails_before_press(self):
        step = local_step()
        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            step, None, step["end"])
        self.assertEqual(result["status"], "INVALID_POSITION")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        self.assertEqual(capture.call_count, 1)

    def test_local_success_requires_full_iteration_record(self):
        step = local_step()
        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"])
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["status"], "STEP_VERIFIED")
        press.assert_called_once_with("right", hold=6, settle=25)
        self.assertEqual(capture.call_count, 2)

    def test_wrong_tile_and_wrong_zone_stop_without_retry(self):
        cases = (
            ("tile", local_step(), position(0, 2, 0, "right"), "WRONG_TILE"),
            ("zone", crossing_step(), position(398, 768, 647, "right"), "WRONG_ZONE"),
        )
        for name, step, after, expected in cases:
            with self.subTest(name=name):
                result, adapter, press, capture, _provider, _pre, _post = run_step(
                    step, step["start"], after)
                self.assertEqual(result["status"], expected)
                self.assertTrue(result["input_sent"])
                self.assertEqual(press.call_count, 1)
                again = adapter.step_once(step["direction"], copy.deepcopy(step))
                self.assertEqual(again["status"], "STALE_GENERATION")
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)

    def test_wrong_facing_before_and_after_press(self):
        step = local_step()
        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            step, position(0, 0, 0, "left"), step["end"])
        self.assertEqual(result["status"], "ROUTE_FACING_MISMATCH")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        self.assertEqual(capture.call_count, 1)

        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], position(0, 1, 0, "left"))
        self.assertEqual(result["status"], "ROUTE_FACING_MISMATCH")
        self.assertTrue(result["input_sent"])
        self.assertEqual(press.call_count, 1)
        again = adapter.step_once("right", copy.deepcopy(step))
        self.assertEqual(again["status"], "STALE_GENERATION")
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

    def test_blocked_step_has_one_press_and_no_replan_or_learned_wall(self):
        step = local_step()
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["start"])
        adapter._local_path = mock.Mock()
        learned_before = set(w5ram._LEARNED_BLOCKED)
        self.assertEqual(result["status"], "BLOCKED_STEP")
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(w5ram._LEARNED_BLOCKED, learned_before)
        again = adapter.step_once("right", copy.deepcopy(step))
        self.assertEqual(again["status"], "STALE_GENERATION")
        self.assertEqual(press.call_count, 1)
        adapter._local_path.assert_not_called()

    def test_stale_generation_and_stale_pre_position_send_no_input(self):
        step = local_step()
        press = mock.Mock()
        capture = mock.Mock()
        adapter = w5route.RouteAdapter(press=press, capture=capture, models=lambda zone: [])
        activate(adapter, step)
        stale = copy.deepcopy(step)
        stale["plan_digest"] = "stale"
        result = adapter.step_once("right", stale)
        self.assertEqual(result["status"], "STALE_GENERATION")
        press.assert_not_called()
        capture.assert_not_called()

        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            local_step(), position(0, 9, 9, "right"), local_step()["end"])
        self.assertEqual(result["status"], "WRONG_TILE")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        self.assertEqual(capture.call_count, 1)

    def test_full_step_record_must_match_the_active_plan(self):
        planned = local_step()
        forged = local_step()
        forged["direction"] = "down"
        forged["start"]["facing"] = "down"
        forged["end"] = position(0, 0, 1, "down")
        press = mock.Mock()
        capture = mock.Mock()
        adapter = w5route.RouteAdapter(press=press, capture=capture, models=lambda zone: [])
        activate(adapter, planned)
        result = adapter.step_once("down", forged)
        self.assertEqual(result["status"], "STALE_STEP")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        capture.assert_not_called()

    def test_only_full_exact_planned_records_are_accepted(self):
        planned = local_step()
        missing = copy.deepcopy(planned)
        missing.pop("evidence")
        extra = copy.deepcopy(planned)
        extra["decoy"] = True
        grass = copy.deepcopy(planned)
        grass["kind"] = "grass"
        nurse = copy.deepcopy(planned)
        nurse["kind"] = "nurse_counter"
        cases = (
            ("bare_position", copy.deepcopy(planned["start"])),
            ("bare_grass", {"kind": "grass", "direction": "right",
                            "start": copy.deepcopy(planned["start"])}),
            ("bare_nurse_counter", {"kind": "nurse_counter", "direction": "right",
                                    "start": copy.deepcopy(planned["start"])}),
            ("missing_field", missing),
            ("extra_field", extra),
            ("grass_record", grass),
            ("nurse_counter_record", nurse),
        )
        for name, record in cases:
            with self.subTest(name=name):
                press = mock.Mock()
                capture = mock.Mock()
                adapter = w5route.RouteAdapter(
                    press=press, capture=capture, models=lambda zone: [])
                activate(adapter, planned)
                result = adapter.step_once("right", record)
                self.assertEqual(result["status"], "STALE_STEP")
                self.assertFalse(result["input_sent"])
                self.assertFalse(result["input_uncertain"])
                press.assert_not_called()
                capture.assert_not_called()

    def test_active_digest_blocks_sibling_until_plan_completion(self):
        first = local_step()
        second = local_step()
        second["start"] = position(0, 1, 0, "right")
        second["end"] = position(0, 2, 0, "right")
        second["step_index"] = 1
        sibling = local_step()
        sibling["generation"] = 2
        sibling["plan_digest"] = "other"
        sibling["start"] = position(0, 1, 0, "right")
        sibling["end"] = position(0, 2, 0, "right")
        press = mock.Mock()
        capture = mock.Mock(side_effect=[
            make_sample(first["start"], seq=1, ram_byte=1),
            make_sample(first["end"], seq=2, ram_byte=2),
            make_sample(second["start"], seq=3, ram_byte=3),
            make_sample(second["end"], seq=4, ram_byte=4),
        ])
        adapter = w5route.RouteAdapter(press=press, capture=capture, models=lambda zone: [])
        adapter._generation = 2
        adapter._plans = {
            "digest": {"generation": 1, "plan_digest": "digest", "next_index": 0,
                       "valid": True, "steps": [copy.deepcopy(first), copy.deepcopy(second)]},
            "other": {"generation": 2, "plan_digest": "other", "next_index": 0,
                      "valid": True, "steps": [copy.deepcopy(sibling)]},
        }
        result = adapter.step_once("right", copy.deepcopy(first))
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(adapter._active_digest, "digest")
        blocked = adapter.step_once("right", copy.deepcopy(sibling))
        self.assertEqual(blocked["status"], "OTHER_PLAN")
        self.assertFalse(blocked["input_sent"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        result = adapter.step_once("right", copy.deepcopy(second))
        self.assertTrue(result["ok"], result["error"])
        self.assertIsNone(adapter._active_digest)
        self.assertTrue(adapter._plans["other"]["valid"])
        self.assertEqual(adapter._plans["other"]["next_index"], 0)
        self.assertEqual(press.call_count, 2)
        self.assertEqual(capture.call_count, 4)

    def test_interruption_before_and_after_press_has_exact_counts(self):
        step = local_step()
        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], before_kind="battle_action")
        self.assertEqual(result["status"], "INTERRUPTED")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        self.assertEqual(capture.call_count, 1)
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], after_kind="battle_action")
        self.assertEqual(result["status"], "INTERRUPTED")
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        again = adapter.step_once("right", copy.deepcopy(step))
        self.assertEqual(again["status"], "STALE_GENERATION")
        self.assertEqual(press.call_count, 1)

    def test_crossing_success_pending_and_explicit_resolution(self):
        step = crossing_step()
        result, _adapter, press, capture, _provider, _pre, post = run_step(
            step, step["start"], step["end"])
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["status"], "ARRIVAL_VERIFIED")
        self.assertEqual(result["after"]["facing"], "right")
        self.assertEqual(result["evidence"]["capture_seq"], 2)
        self.assertEqual(result["evidence"]["identity_digest"],
                         w5facing.identity_digest(post["arrival_facing"]))
        self.assertEqual(result["evidence"]["capture_digest"],
                         w5facing.capture_digest(post["arrival_facing"]))
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

        step = crossing_step()
        pending, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["start"], after_kind="loading")
        self.assertIsNone(pending["ok"])
        self.assertEqual(pending["status"], "ARRIVAL_PENDING")
        self.assertEqual(press.call_count, 1)
        again = adapter.step_once("right", copy.deepcopy(step))
        self.assertEqual(again["status"], "ARRIVAL_PENDING")
        self.assertFalse(again["input_sent"])
        self.assertTrue(again["input_uncertain"])
        self.assertEqual(again["evidence"]["plan_identity"]["plan_digest"], "digest")
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        add_sibling(adapter, step)
        confirmation = make_sample(step["end"], seq=3, ram_byte=3, input_seq=2)
        confirmation["arrival_facing"] = fresh_record(
            step["crossing"]["arrival"]["checkpoint"], confirmation)
        resolved = adapter.resolve_pending(confirmation)
        self.assertTrue(resolved["ok"], resolved["error"])
        self.assertEqual(resolved["status"], "ARRIVAL_VERIFIED")
        self.assertFalse(resolved["input_sent"])
        self.assertFalse(resolved["input_uncertain"])
        self.assertEqual(resolved["after"], step["end"])
        self.assertEqual(resolved["evidence"]["capture_seq"], 3)
        self.assertEqual(resolved["evidence"]["actual_arrival"], step["end"])
        self.assertEqual(resolved["evidence"]["provider_record"],
                         resolved["evidence"]["captured_record"])
        self.assertEqual(resolved["evidence"]["provider_identity_digest"],
                         resolved["evidence"]["captured_identity_digest"])
        self.assertEqual(resolved["evidence"]["provider_capture_digest"],
                         resolved["evidence"]["captured_capture_digest"])
        self.assertIsNone(adapter._pending)
        self.assertEqual(adapter._plans["digest"]["next_index"], 1)
        self.assertTrue(adapter._plans["sibling"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

    def test_missing_planned_crossing_evidence_blocks_before_input(self):
        step = crossing_step(stage="final_return")
        step["crossing_evidence"] = None
        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"])
        self.assertEqual(result["status"], "ARRIVAL_FACING_UNPROVEN")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        capture.assert_not_called()

    def test_coherent_oracle_flip_is_rejected_before_press(self):
        step = crossing_step()
        crossing = step["crossing"]
        crossing["source_exit_dir"] = 4
        crossing["target_exit_dir"] = 3
        crossing["facing"] = "left"
        crossing["step_tile"] = (14, 4)
        crossing["arrival"]["facing"] = "left"
        step["direction"] = "left"
        step["end"]["facing"] = "left"
        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"])
        self.assertEqual(result["status"], "FACING_ORACLE_MISMATCH")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        capture.assert_not_called()

    def test_post_script_missing_timing_or_authorization_fails_before_press(self):
        for field, value in (("timing", "before_field_init"), ("authorized", False)):
            with self.subTest(field=field):
                step = crossing_step(claim="post_script", expected="up")
                step["crossing"]["arrival"]["script_timing"][field] = value
                result, _adapter, press, capture, _provider, _pre, _post = run_step(
                    step, step["start"], step["end"])
                self.assertEqual(result["status"], "ARRIVAL_FACING_UNPROVEN")
                self.assertFalse(result["input_sent"])
                press.assert_not_called()
                capture.assert_not_called()

    def test_malformed_crossing_evidence_fails_before_press(self):
        step = crossing_step()
        step["crossing"]["target_zone"] = 398
        result, _adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"])
        self.assertFalse(result["ok"])
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        capture.assert_not_called()

    def test_forbidden_w5ram_execution_paths_are_not_called(self):
        step = local_step()
        with mock.patch.object(w5ram, "go_to") as go_to, \
                mock.patch.object(w5ram, "_go_local") as go_local, \
                mock.patch.object(w5ram, "_go_connect") as go_connect, \
                mock.patch.object(w5ram, "hold") as hold, \
                mock.patch.object(w5ram, "step") as ram_step, \
                mock.patch.object(w5ram, "_bfs") as bfs:
            result, _adapter, press, _capture, _provider, _pre, _post = run_step(
                step, step["start"], step["end"])
        self.assertTrue(result["ok"])
        self.assertEqual(press.call_count, 1)
        for function in (go_to, go_local, go_connect, hold, ram_step, bfs):
            function.assert_not_called()

    def test_nested_record_tampering_is_type_sensitive(self):
        cells = [(0, 0, 0)]
        collision = ((cells, set(), ()),
                     {"fmt": 1, "w": 32, "h": 32, "collision_complete": True})
        press = mock.Mock()
        capture = mock.Mock()
        adapter = w5route.RouteAdapter(
            press=press, capture=capture, models=lambda zone: [],
            graph_loader=lambda: {0: []}, collision_loader=lambda zone: collision)
        plan = adapter.plan_route(position(0, 0, 0, "right"), position(0, 1, 0, "right"))
        self.assertTrue(plan["ok"], plan.get("error"))
        step = plan["steps"][0]
        capture.side_effect = [
            make_sample(step["start"], seq=1, ram_byte=1),
            make_sample(step["end"], seq=2, ram_byte=2),
        ]
        forged = copy.deepcopy(step)
        forged["start"].update(zone=False, x=False, height=False)
        forged["end"]["height"] = False
        self.assertEqual(forged, step)  # Raw dict equality has the bool/int collision.
        result = adapter.step_once("right", forged)
        self.assertEqual(result["status"], "STALE_STEP")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        capture.assert_not_called()
        self.assertTrue(w5route._same_record(step, copy.deepcopy(step)))
        self.assertFalse(w5route._same_record(forged, step))
        self.assertFalse(w5route._same_record({"x": False}, {"x": 0}))
        self.assertFalse(w5route._same_record({"x": [1, 2]}, {"x": (1, 2)}))
        self.assertTrue(w5route._same_record(
            {"x": {"a": 1, "b": 2}}, {"x": {"b": 2, "a": 1}}))

    def test_atomic_generation_change_blocks_local_and_initial_pending(self):
        step = local_step()
        control, _adapter, _press, _capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], generation=7)
        self.assertEqual(control["status"], "STEP_VERIFIED")
        self.assertEqual(step["generation"], 1)
        self.assertEqual(control["evidence"]["pre_capture"]["generation"], 7)
        self.assertEqual(control["evidence"]["post_capture"]["generation"], 7)

        pre = make_sample(step["start"], seq=1, generation=7, ram_byte=1)
        post = make_sample(step["end"], seq=2, generation=999, ram_byte=2)
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], pre_sample=pre, post_sample=post)
        self.assertEqual(result["status"], "ARRIVAL_FACING_GENERATION")
        self.assertTrue(result["input_sent"])
        self.assertEqual(result["evidence"]["post_capture"]["generation"], 999)
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertFalse(adapter._plans["digest"]["valid"])

        step = crossing_step()
        pre = make_sample(step["start"], seq=1, generation=7, ram_byte=1)
        loading = make_sample(step["start"], kind="loading", seq=2,
                              generation=999, ram_byte=2)
        loading["arrival_facing"] = None
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["start"], pre_sample=pre, post_sample=loading)
        self.assertEqual(result["status"], "ARRIVAL_FACING_GENERATION")
        self.assertTrue(result["input_sent"])
        self.assertEqual(result["evidence"]["post_capture"]["generation"], 999)
        self.assertIsNone(adapter._pending)
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)


class FreshCaptureTests(unittest.TestCase):
    def pending_adapter(self, step):
        pending, adapter, press, capture, provider, _pre, _post = run_step(
            step, step["start"], step["start"], after_kind="loading")
        self.assertEqual(pending["status"], "ARRIVAL_PENDING")
        self.assertTrue(pending["input_uncertain"])
        sibling = add_sibling(adapter, step)
        return adapter, sibling, press, capture, provider

    def test_pending_missing_stale_torn_and_decoy_samples_fail_read_only(self):
        for mode, expected in (("missing", "ATOMIC_SAMPLE_INCOMPLETE"),
                               ("stale", "CAPTURE_SEQUENCE"),
                               ("torn", "TORN_CAPTURE"),
                               ("decoy", "CAPTURE_RECORD_MISMATCH")):
            with self.subTest(mode=mode):
                step = crossing_step(claim="post_script", expected="up")
                adapter, sibling, press, capture, _provider = self.pending_adapter(step)
                sample = None
                if mode != "missing":
                    seq = 2 if mode == "stale" else 3
                    sample = make_sample(step["end"], seq=seq, ram_byte=seq, input_seq=2)
                    sample["arrival_facing"] = fresh_record(
                        step["crossing"]["arrival"]["checkpoint"], sample)
                    if mode == "torn":
                        sample["evidence"]["after"]["capture_seq"] = seq + 1
                    elif mode == "decoy":
                        sample["arrival_facing"]["script_timing"]["script_id"] = 9101
                        adapter._arrival_facing = SampleFacingProvider(
                            lambda record: record["script_timing"].update(script_id=9100))
                result = adapter.resolve_pending(sample)
                self.assertEqual(result["status"], expected)
                self.assertFalse(result["input_sent"])
                self.assertTrue(result["input_uncertain"])
                self.assertEqual(result["evidence"]["cause"]["code"], expected)
                self.assertEqual(result["evidence"]["plan_identity"]["plan_digest"], "digest")
                self.assertIsNotNone(result["evidence"]["post_sample"])
                self.assertIsNone(adapter._pending)
                self.assertFalse(adapter._plans["digest"]["valid"])
                self.assertFalse(adapter._plans["sibling"]["valid"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)
                if mode == "decoy":
                    self.assertEqual(
                        result["evidence"]["provider_record"]["script_timing"]["script_id"],
                        9100)
                    self.assertEqual(
                        result["evidence"]["captured_record"]["script_timing"]["script_id"],
                        9101)
                again = adapter.step_once(sibling["direction"], sibling)
                self.assertEqual(again["status"], "STALE_GENERATION")
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)

    def test_pending_wrong_stage_and_full_record_tamper_fail_closed(self):
        for mode, expected in (("checkpoint_stage", "ARRIVAL_FACING_UNPROVEN"),
                               ("pending_kind", "STALE_STEP")):
            with self.subTest(mode=mode):
                stage = "final_return" if mode == "checkpoint_stage" else "arrival"
                step = crossing_step(claim="post_script", expected="up", stage=stage)
                adapter, _sibling, press, capture, _provider = self.pending_adapter(step)
                confirmation = make_sample(step["end"], seq=3, ram_byte=3, input_seq=2)
                record = fresh_record(step["crossing"]["arrival"]["checkpoint"], confirmation)
                if mode == "checkpoint_stage":
                    record["stage"] = "arrival"
                else:
                    adapter._pending["step_record"]["kind"] = "local"
                    adapter._plans["digest"]["steps"][0]["kind"] = "local"
                confirmation["arrival_facing"] = record
                result = adapter.resolve_pending(confirmation)
                self.assertEqual(result["status"], expected)
                self.assertFalse(result["input_sent"])
                self.assertTrue(result["input_uncertain"])
                self.assertEqual(result["evidence"]["cause"]["code"], expected)
                self.assertFalse(adapter._plans["digest"]["valid"])
                self.assertFalse(adapter._plans["sibling"]["valid"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)
                if mode == "checkpoint_stage":
                    self.assertEqual(result["evidence"]["provider_record"]["stage"], "arrival")
                    self.assertEqual(result["evidence"]["captured_record"]["stage"], "arrival")
                else:
                    self.assertIsNone(result["evidence"]["post_capture"])

    def test_provider_consumer_schema_and_identity_rotation(self):
        for claim, facing in (("raw_initial", "right"), ("post_script", "up")):
            with self.subTest(claim=claim):
                step = crossing_step(claim=claim, expected=facing)
                pre = make_sample(step["start"], seq=1, ram_byte=1)
                post = make_sample(step["end"], seq=2, ram_byte=2)
                record = fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
                record["crossing_key"] = list(record["crossing_key"])
                if record["script_timing"] is not None:
                    record["script_timing"]["crossing_key"] = list(
                        record["script_timing"]["crossing_key"])
                post["arrival_facing"] = record
                self.assertEqual(set(record), w5route.ARRIVAL_FACING_FIELDS)
                self.assertEqual(set(record), w5atomic._ARRIVAL_FACING_FIELDS)
                consumed = w5atomic._validate_arrival_facing(
                    record, ram=post["ram"], evidence=post["evidence"],
                    generation=_GENERATION, position=post["position"])
                self.assertEqual(consumed["expected_facing"], facing)
                provider = SampleFacingProvider()
                capture = mock.Mock(side_effect=[pre, post])
                press = mock.Mock()
                adapter = w5route.RouteAdapter(
                    press=press, capture=capture, models=lambda zone: [],
                    arrival_facing=provider)
                activate(adapter, step)
                result = adapter.step_once(step["direction"], copy.deepcopy(step))
                self.assertTrue(result["ok"], result["error"])
                self.assertEqual(result["evidence"]["identity_digest"],
                                 w5facing.identity_digest(record))
                self.assertEqual(result["evidence"]["capture_digest"],
                                 w5facing.capture_digest(record))
                self.assertEqual(provider.calls[0][1]["capture_seq"], 2)
                self.assertNotIn("dir", provider.calls[0][0]["arrival"])

                rotated_sample = make_sample(step["end"], seq=3, ram_byte=3)
                rotated = fresh_record(step["crossing"]["arrival"]["checkpoint"], rotated_sample)
                self.assertEqual(w5facing.identity_digest(rotated),
                                 w5facing.identity_digest(record))
                self.assertNotEqual(w5facing.capture_digest(rotated),
                                    w5facing.capture_digest(record))
                validated = w5facing.validate_capture_freshness(
                    rotated, rotated_sample["ram"].sha256,
                    rotated_sample["evidence"]["before"]["frame_sha256"], 3)
                self.assertEqual(validated, rotated)
                self.assertIsNot(validated, rotated)

    def test_missing_fresh_fields_and_schema_aliases_fail_closed(self):
        def missing(field):
            def mutate(record):
                record.pop(field)
            return mutate

        def alias(record):
            record["ram_sha256"] = record.pop("before_ram_sha256")
            record["frame_sha256"] = record.pop("before_frame_sha256")

        cases = [(field, missing(field), "ARRIVAL_FACING_UNPROVEN")
                 for field in w5facing.FRESH_FIELDS]
        cases.append(("aliases", alias, "ARRIVAL_FACING_UNPROVEN"))
        for name, mutation, expected in cases:
            with self.subTest(name=name):
                step = crossing_step()
                result, adapter, press, capture, _provider, _pre, _post = run_step(
                    step, step["start"], step["end"], mutation=mutation)
                self.assertEqual(result["status"], expected)
                self.assertTrue(result["input_sent"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)
                again = adapter.step_once(step["direction"], copy.deepcopy(step))
                self.assertEqual(again["status"], "STALE_GENERATION")
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)

    def test_stale_sequence_hashes_and_generation_fail_closed(self):
        def sequence(record):
            record["capture_seq"] = 1

        def ram(record):
            record["before_ram_sha256"] = "0" * 64

        def frame(record):
            record["after_frame_sha256"] = "0" * 64

        def generation(record):
            record["generation"] += 1

        cases = (("sequence", sequence, "CAPTURE_SEQUENCE"),
                 ("ram", ram, "RAM_HASH_MISMATCH"),
                 ("frame", frame, "FRAME_HASH_MISMATCH"),
                 ("generation", generation, "ARRIVAL_FACING_GENERATION"))
        for name, mutation, expected in cases:
            with self.subTest(name=name):
                step = crossing_step()
                result, _adapter, press, _capture, _provider, _pre, _post = run_step(
                    step, step["start"], step["end"], mutation=mutation)
                self.assertEqual(result["status"], expected)
                self.assertTrue(result["input_sent"])
                self.assertEqual(press.call_count, 1)

    def test_identity_changes_fail_even_with_current_capture_hashes(self):
        def script_id(record):
            record["script_timing"]["script_id"] = 9101

        def facing(record):
            record["expected_facing"] = "left"
            record["script_timing"]["expected_facing"] = "left"

        for name, mutation in (("script_id", script_id), ("facing", facing)):
            with self.subTest(name=name):
                step = crossing_step(claim="post_script", expected="up")
                result, _adapter, press, _capture, _provider, _pre, _post = run_step(
                    step, step["start"], step["end"], mutation=mutation)
                self.assertEqual(result["status"], "FACING_IDENTITY_CHANGED")
                self.assertTrue(result["input_sent"])
                self.assertEqual(press.call_count, 1)

    def test_decoy_captured_record_and_stale_capture_are_terminal(self):
        for mode, expected in (("script_id", "CAPTURE_RECORD_MISMATCH"),
                               ("capture_seq", "CAPTURE_SEQUENCE")):
            with self.subTest(mode=mode):
                step = crossing_step(claim="post_script", expected="up")
                pre = make_sample(step["start"], seq=1, ram_byte=1)
                post = make_sample(step["end"], seq=2, ram_byte=2)
                captured = fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
                if mode == "script_id":
                    captured["script_timing"]["script_id"] = 9101
                else:
                    captured["capture_seq"] = 1
                post["arrival_facing"] = captured

                def provider_record(record):
                    if mode == "script_id":
                        record["script_timing"]["script_id"] = 9100
                    else:
                        record["capture_seq"] = 2

                result, adapter, press, capture, _provider, _pre, _post = run_step(
                    step, step["start"], step["end"], mutation=provider_record,
                    pre_sample=pre, post_sample=post)
                self.assertEqual(result["status"], expected)
                self.assertTrue(result["input_sent"])
                self.assertTrue(result["input_uncertain"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)
                evidence = result["evidence"]
                provider = evidence["provider_record"]
                captured_result = evidence["captured_record"]
                self.assertIsNotNone(provider)
                self.assertIsNotNone(captured_result)
                self.assertEqual(evidence["provider_identity_digest"],
                                 w5facing.identity_digest(provider))
                self.assertEqual(evidence["provider_capture_digest"],
                                 w5facing.capture_digest(provider))
                self.assertEqual(evidence["captured_identity_digest"],
                                 w5facing.identity_digest(captured_result))
                self.assertEqual(evidence["captured_capture_digest"],
                                 w5facing.capture_digest(captured_result))
                if mode == "script_id":
                    self.assertEqual(provider["script_timing"]["script_id"], 9100)
                    self.assertEqual(captured_result["script_timing"]["script_id"], 9101)
                    for field in w5facing.FRESH_FIELDS:
                        self.assertEqual(provider[field], captured_result[field])
                    self.assertNotEqual(evidence["provider_identity_digest"],
                                        evidence["captured_identity_digest"])
                    self.assertNotEqual(evidence["provider_capture_digest"],
                                        evidence["captured_capture_digest"])
                else:
                    self.assertEqual(provider["capture_seq"], 2)
                    self.assertEqual(captured_result["capture_seq"], 1)
                    self.assertEqual(evidence["cause"]["code"], "CAPTURE_SEQUENCE")
                self.assertFalse(adapter._plans["digest"]["valid"])
                again = adapter.step_once(step["direction"], copy.deepcopy(step))
                self.assertEqual(again["status"], "STALE_GENERATION")
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)

    def test_in_place_provider_cannot_rewrite_captured_sample(self):
        class InPlaceProvider:
            def __init__(self):
                self.calls = []

            def __call__(self, evidence, current):
                self.calls.append((copy.deepcopy(evidence), copy.deepcopy(current)))
                current["arrival_facing"]["script_timing"]["script_id"] = 9100
                return current["arrival_facing"]

        step = crossing_step(claim="post_script", expected="up")
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        captured = fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
        captured["script_timing"]["script_id"] = 9101
        post["arrival_facing"] = captured
        provider = InPlaceProvider()
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], pre_sample=pre, post_sample=post,
            provider=provider)
        self.assertEqual(result["status"], "CAPTURE_RECORD_MISMATCH")
        self.assertTrue(result["input_sent"])
        self.assertTrue(result["input_uncertain"])
        self.assertEqual(result["evidence"]["provider_record"]["script_timing"]["script_id"],
                         9100)
        self.assertEqual(result["evidence"]["captured_record"]["script_timing"]["script_id"],
                         9101)
        self.assertEqual(post["arrival_facing"]["script_timing"]["script_id"], 9101)
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertFalse(adapter._plans["digest"]["valid"])

    def test_press_failure_preserves_transport_evidence_and_invalidates_siblings(self):
        step = crossing_step(claim="post_script", expected="up")
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        press = mock.Mock(side_effect=RuntimeError("press boom"))
        capture = mock.Mock(return_value=pre)
        provider = SampleFacingProvider()
        adapter = w5route.RouteAdapter(
            press=press, capture=capture, models=lambda zone: [], arrival_facing=provider)
        activate(adapter, step)
        sibling = add_sibling(adapter, step)
        result = adapter.step_once(step["direction"], copy.deepcopy(step))
        self.assertEqual(result["status"], "EVIDENCE_ERROR")
        self.assertTrue(result["input_sent"])
        self.assertTrue(result["input_uncertain"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 1)
        self.assertEqual(provider.calls, [])
        evidence = result["evidence"]
        self.assertTrue(evidence["input_uncertain"])
        self.assertEqual(evidence["pre_capture"]["capture_seq"], 1)
        self.assertEqual(evidence["pre_capture"]["ram_sha256"], pre["ram"].sha256)
        self.assertEqual(evidence["pre_capture"]["frame_sha256"],
                         pre["evidence"]["before"]["frame_sha256"])
        self.assertEqual(evidence["pre_sample"]["evidence"]["before"]["capture_seq"], 1)
        self.assertIsNone(evidence["post_capture"])
        self.assertIsNone(evidence["post_sample"])
        self.assertEqual(evidence["plan_identity"]["plan_digest"], "digest")
        self.assertEqual(evidence["journal_identity"]["plan_digest"], "digest")
        self.assertEqual(evidence["journal_identity"]["capture_seq"], 1)
        self.assertEqual(evidence["crossing_evidence"], step["crossing_evidence"])
        self.assertIsNone(evidence["identity_digest"])
        self.assertIsNone(evidence["capture_digest"])
        self.assertEqual(evidence["cause"]["type"], "RuntimeError")
        self.assertEqual(evidence["cause"]["message"], "press boom")
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertFalse(adapter._plans["sibling"]["valid"])
        again = adapter.step_once(sibling["direction"], sibling)
        self.assertEqual(again["status"], "STALE_GENERATION")
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 1)
        evidence["pre_capture"]["capture_seq"] = 99
        self.assertEqual(pre["evidence"]["before"]["capture_seq"], 1)

    def test_torn_post_capture_preserves_metadata_and_invalidates_siblings(self):
        step = crossing_step(claim="post_script", expected="up")
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        post["arrival_facing"] = fresh_record(
            step["crossing"]["arrival"]["checkpoint"], post)
        post["evidence"]["after"]["capture_seq"] = 3
        press = mock.Mock()
        capture = mock.Mock(side_effect=[pre, post])
        provider = SampleFacingProvider()
        adapter = w5route.RouteAdapter(
            press=press, capture=capture, models=lambda zone: [], arrival_facing=provider)
        activate(adapter, step)
        sibling = add_sibling(adapter, step)
        result = adapter.step_once(step["direction"], copy.deepcopy(step))
        self.assertEqual(result["status"], "TORN_CAPTURE")
        self.assertTrue(result["input_sent"])
        self.assertTrue(result["input_uncertain"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(provider.calls, [])
        evidence = result["evidence"]
        self.assertEqual(evidence["pre_capture"]["capture_seq"], 1)
        self.assertIsNone(evidence["post_capture"])
        self.assertEqual(evidence["post_sample"]["evidence"]["before"]["capture_seq"], 2)
        self.assertEqual(evidence["post_sample"]["evidence"]["after"]["capture_seq"], 3)
        self.assertEqual(evidence["post_sample"]["ram_sha256"], post["ram"].sha256)
        self.assertEqual(evidence["post_sample"]["evidence"]["before"]["frame_sha256"],
                         post["evidence"]["before"]["frame_sha256"])
        self.assertEqual(evidence["post_sample"]["arrival_facing"]["capture_seq"], 2)
        self.assertEqual(evidence["crossing_evidence"], step["crossing_evidence"])
        self.assertEqual(evidence["plan_identity"]["plan_digest"], "digest")
        self.assertEqual(evidence["journal_identity"]["capture_seq"], 1)
        self.assertIsNone(evidence["capture_seq"])
        self.assertIsNone(evidence["ram_sha256"])
        self.assertIsNone(evidence["frame_sha256"])
        self.assertEqual(evidence["cause"]["code"], "TORN_CAPTURE")
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertFalse(adapter._plans["sibling"]["valid"])
        again = adapter.step_once(sibling["direction"], sibling)
        self.assertEqual(again["status"], "STALE_GENERATION")
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

    def test_stale_pre_capture_and_torn_post_capture_have_exact_input_counts(self):
        step = local_step()
        press = mock.Mock()
        capture = mock.Mock(return_value=make_sample(step["start"], seq=2, ram_byte=2))
        adapter = w5route.RouteAdapter(press=press, capture=capture, models=lambda zone: [])
        activate(adapter, step)
        adapter._last_capture_seq = 2
        result = adapter.step_once("right", copy.deepcopy(step))
        self.assertEqual(result["status"], "CAPTURE_SEQUENCE")
        self.assertFalse(result["input_sent"])
        press.assert_not_called()
        self.assertEqual(capture.call_count, 1)

        step = local_step()
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        post["evidence"]["after"]["capture_seq"] = 3
        result, _adapter, press, _capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], pre_sample=pre, post_sample=post)
        self.assertEqual(result["status"], "TORN_CAPTURE")
        self.assertTrue(result["input_sent"])
        self.assertEqual(press.call_count, 1)

    def test_pending_record_bool_int_tamper_fails_before_capture(self):
        step = crossing_step(claim="post_script", expected="up")
        adapter, sibling, press, capture, _provider = self.pending_adapter(step)
        planned = adapter._plans["digest"]["steps"][0]
        adapter._pending["step_record"]["start"]["height"] = False
        self.assertEqual(adapter._pending["step_record"], planned)
        confirmation = make_sample(step["end"], seq=3, ram_byte=3, input_seq=2)
        confirmation["arrival_facing"] = fresh_record(
            step["crossing"]["arrival"]["checkpoint"], confirmation)
        result = adapter.resolve_pending(confirmation)
        self.assertEqual(result["status"], "STALE_STEP")
        self.assertIs(result["ok"], False)
        self.assertFalse(result["input_sent"])
        self.assertTrue(result["input_uncertain"])
        self.assertIsNone(result["evidence"]["post_capture"])
        self.assertIsNone(adapter._pending)
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertFalse(adapter._plans["sibling"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

    def test_pending_generation_change_blocks_every_poll(self):
        for kind in ("loading", "overworld"):
            with self.subTest(kind=kind):
                step = crossing_step(claim="post_script", expected="up")
                adapter, sibling, press, capture, _provider = self.pending_adapter(step)
                pos = step["start"] if kind == "loading" else step["end"]
                sample = make_sample(pos, kind=kind, seq=3, generation=999,
                                     ram_byte=3, input_seq=2)
                if kind == "overworld":
                    sample["arrival_facing"] = fresh_record(
                        step["crossing"]["arrival"]["checkpoint"], sample, generation=999)
                result = adapter.resolve_pending(sample)
                self.assertEqual(result["status"], "ARRIVAL_FACING_GENERATION")
                self.assertIs(result["ok"], False)
                self.assertFalse(result["input_sent"])
                self.assertTrue(result["input_uncertain"])
                self.assertEqual(result["evidence"]["cause"]["code"],
                                 "ARRIVAL_FACING_GENERATION")
                self.assertEqual(result["evidence"]["post_capture"]["generation"], 999)
                self.assertIsNone(adapter._pending)
                self.assertFalse(adapter._plans["digest"]["valid"])
                self.assertFalse(adapter._plans["sibling"]["valid"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)

    def test_pending_input_seq_mismatch_blocks_every_poll(self):
        for kind in ("loading", "overworld"):
            with self.subTest(kind=kind):
                step = crossing_step(claim="post_script", expected="up")
                adapter, sibling, press, capture, _provider = self.pending_adapter(step)
                pos = step["start"] if kind == "loading" else step["end"]
                sample = make_sample(pos, kind=kind, seq=3, generation=7,
                                     ram_byte=3, input_seq=99)
                if kind == "overworld":
                    sample["arrival_facing"] = fresh_record(
                        step["crossing"]["arrival"]["checkpoint"], sample)
                result = adapter.resolve_pending(sample)
                self.assertEqual(result["status"], "INPUT_SEQUENCE")
                self.assertIs(result["ok"], False)
                self.assertFalse(result["input_sent"])
                self.assertTrue(result["input_uncertain"])
                self.assertEqual(result["evidence"]["cause"]["code"], "INPUT_SEQUENCE")
                self.assertEqual(result["evidence"]["input_seq"], 99)
                self.assertEqual(result["evidence"]["post_capture"]["input_seq"], 99)
                self.assertIsNone(adapter._pending)
                self.assertFalse(adapter._plans["digest"]["valid"])
                self.assertFalse(adapter._plans["sibling"]["valid"])
                self.assertEqual(press.call_count, 1)
                self.assertEqual(capture.call_count, 2)

        step = crossing_step(claim="post_script", expected="up")
        adapter, sibling, press, capture, _provider = self.pending_adapter(step)
        poll = make_sample(step["start"], kind="loading", seq=3,
                           generation=7, ram_byte=3, input_seq=2)
        pending = adapter.resolve_pending(poll)
        self.assertEqual(pending["status"], "ARRIVAL_PENDING")
        self.assertIsNone(pending["ok"])
        self.assertFalse(pending["input_sent"])
        self.assertEqual(pending["evidence"]["pre_input_seq"], 1)
        self.assertEqual(pending["evidence"]["input_seq"], 2)
        self.assertEqual(adapter._pending["capture_seq"], 3)
        self.assertEqual(adapter._pending["input_seq"], 2)
        self.assertTrue(adapter._plans["digest"]["valid"])
        self.assertTrue(adapter._plans["sibling"]["valid"])
        confirmation = make_sample(step["end"], seq=4, generation=7,
                                   ram_byte=4, input_seq=2)
        confirmation["arrival_facing"] = fresh_record(
            step["crossing"]["arrival"]["checkpoint"], confirmation)
        resolved = adapter.resolve_pending(confirmation)
        self.assertEqual(resolved["status"], "ARRIVAL_VERIFIED")
        self.assertTrue(resolved["ok"], resolved["error"])
        self.assertEqual(resolved["evidence"]["input_seq"], 2)
        self.assertEqual(resolved["evidence"]["post_capture"]["input_seq"], 2)
        self.assertIsNone(adapter._pending)
        self.assertEqual(adapter._plans["digest"]["next_index"], 1)
        self.assertTrue(adapter._plans["sibling"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)

    def test_post_script_timing_schema_is_exact(self):
        self.assertEqual(w5route.SCRIPT_TIMING_FIELDS, w5atomic._SCRIPT_TIMING_FIELDS)
        step = crossing_step(claim="post_script", expected="up")
        arrival = step["crossing"]["arrival"]
        arrival["checkpoint"]["script_timing"]["note"] = "00ff"
        arrival["script_timing"]["note"] = "00ff"
        step["crossing_evidence"] = wi._crossing(step["crossing"], step)
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        post["arrival_facing"] = fresh_record(arrival["checkpoint"], post)
        result, adapter, press, capture, _provider, _pre, _post = run_step(
            step, step["start"], step["end"], pre_sample=pre, post_sample=post)
        self.assertEqual(result["status"], "ARRIVAL_FACING_UNPROVEN")
        self.assertTrue(result["input_sent"])
        self.assertEqual(result["evidence"]["cause"]["code"],
                         "ARRIVAL_FACING_UNPROVEN")
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)
        with self.assertRaises(w5atomic.AtomicBlocked) as caught:
            w5atomic._validate_arrival_facing(
                post["arrival_facing"], ram=post["ram"], evidence=post["evidence"],
                generation=7, position=post["position"])
        self.assertEqual(caught.exception.code, "ARRIVAL_FACING_UNPROVEN")

    def test_facing_identity_objects_are_checked_when_digests_collide(self):
        step = crossing_step(claim="post_script", expected="up")
        pre = make_sample(step["start"], seq=1, ram_byte=1)
        post = make_sample(step["end"], seq=2, ram_byte=2)
        captured = fresh_record(step["crossing"]["arrival"]["checkpoint"], post)
        captured["script_timing"]["script_id"] = 9101
        post["arrival_facing"] = captured
        with mock.patch.object(w5facing, "identity_digest", return_value="0" * 64):
            result, adapter, press, capture, _provider, _pre, _post = run_step(
                step, step["start"], step["end"], pre_sample=pre, post_sample=post)
        self.assertEqual(result["status"], "FACING_IDENTITY_CHANGED")
        self.assertTrue(result["input_sent"])
        self.assertEqual(result["evidence"]["provider_record"]["script_timing"]["script_id"],
                         9101)
        self.assertEqual(result["evidence"]["captured_record"]["script_timing"]["script_id"],
                         9101)
        self.assertFalse(adapter._plans["digest"]["valid"])
        self.assertEqual(press.call_count, 1)
        self.assertEqual(capture.call_count, 2)


if __name__ == "__main__":
    unittest.main()
