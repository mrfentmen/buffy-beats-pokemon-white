"""Offline tests for tools/g5story.py. No emulator, RAM, input, or network.

Evidence claims are checked against the local docs, gen5data.json and
rom/white.nds only. Every stage/fact here is a symbolic assertion, never
proof that the game was played.
"""
import test_00_offline  # noqa: F401  (must precede project imports)

import unittest
from pathlib import Path

import g5story as s

EV = s.Evidence(s.DOCUMENTED, "symbolic-assertion",
                (s.BEAT_PLAN, s.GAME_INFO))
EXPECTED_ORDER = (
    "nuvema", "accumula", "striaton", "trio_badge", "basic_badge",
    "insect_badge", "bolt_badge", "quake_badge", "jet_badge",
    "freeze_badge", "legend_badge", "victory_road", "elite_four",
    "n_castle", "zekrom", "n_battle", "ghetsis", "hall_of_fame", "credits",
)


def walk(graph, through=None):
    """Complete stages symbolically; stage-granted gates are earned, not asserted."""
    state = s.StoryState()
    limit = through or graph.order[-1]
    for key in graph.order:
        for gate in graph.stages[key].gates:
            if gate not in graph.granted_by:
                state = graph.assert_fact(state, gate, EV)
        state = graph.apply(key, state, EV)
        if key == limit:
            break
    return state


class BootstrapTests(unittest.TestCase):
    def test_bootstrap_import_precedes_project_imports(self):
        text = Path(__file__).read_text()
        self.assertLess(text.index("import test_00_offline"),
                        text.index("import g5story as s"))
        self.assertEqual(test_00_offline._mc.URL, "http://offline.invalid/mcp")


class EvidenceTests(unittest.TestCase):
    def test_assertable_needs_value_and_source(self):
        with self.assertRaises(ValueError):
            s.Evidence(s.DOCUMENTED, None, (s.BEAT_PLAN,))
        with self.assertRaises(ValueError):
            s.Evidence(s.DOCUMENTED, 1, ())
        with self.assertRaises(ValueError):
            s.Evidence("INVENTED", 1, (s.BEAT_PLAN,))

    def test_unknown_and_blocked_never_carry_value(self):
        for status in (s.UNKNOWN, s.BLOCKED):
            with self.assertRaises(ValueError):
                s.Evidence(status, 1, (s.BEAT_PLAN,), "reason")
            with self.assertRaises(ValueError):
                s.Evidence(status, None, (s.BEAT_PLAN,))
            evidence = s.Evidence(status, None, (s.BEAT_PLAN,), "reason")
            self.assertFalse(evidence.assertable)
            self.assertIsNone(evidence.value)

    def test_state_is_immutable(self):
        state = walk(s.load_story_graph())
        with self.assertRaises(TypeError):
            state.facts["badge:trio"] = EV
        with self.assertRaises(AttributeError):
            state.completed.add("extra")

    def test_completion_properties_require_valid_grant_evidence(self):
        properties = (
            ("flag:hall_of_fame", "hall_of_fame", "hall_of_fame_asserted", "hall_of_fame"),
            ("flag:credits", "credits", "credits_asserted", "credits"),
        )
        cases = (
            (s.UNKNOWN, False, False),
            (s.BLOCKED, False, False),
            (s.DOCUMENTED, True, False),
            (s.TABLE_DECODED, True, False),
            (s.ROM_DECODED, True, True),
        )
        for status, asserted, strict in cases:
            if status in (s.UNKNOWN, s.BLOCKED):
                evidence = s.Evidence(status, None, (s.BEAT_PLAN,), "regression")
            else:
                evidence = s.Evidence(status, "grant", ("test:g5story",))
            for key, stage, asserted_name, strict_name in properties:
                with self.subTest(status=status, property=strict_name):
                    state = s.StoryState(
                        completed=frozenset((stage,)), facts={key: evidence},
                        stage_evidence={stage: evidence})
                    self.assertEqual(getattr(state, asserted_name), asserted)
                    self.assertEqual(getattr(state, strict_name), strict)

        rom = s.Evidence(s.ROM_DECODED, "grant", ("test:g5story",))
        for key, stage, asserted_name, strict_name in properties:
            bare = s.StoryState(facts={key: rom})
            mismatched = s.StoryState(
                completed=frozenset((stage,)), facts={key: rom},
                stage_evidence={stage: EV})
            for state in (bare, mismatched):
                with self.subTest(property=strict_name, state="bare-or-mismatched"):
                    self.assertFalse(getattr(state, asserted_name))
                    self.assertFalse(getattr(state, strict_name))


class LocalEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = s.decode_rom_evidence()
        cls.graph = s.load_story_graph()

    def test_rom_hash_matches_documented_hash(self):
        doc = (Path(s.ROOT) / "docs" / "GAME_INFO.md").read_text()
        self.assertIn(s.ROM_SHA256, doc)
        self.assertEqual(self.book.rom_sha256, s.ROM_SHA256)
        self.assertEqual(s._file_sha256(s.ROM_PATH), s.ROM_SHA256)

    def test_unexpected_rom_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "unexpected .* ROM SHA-256"):
            s.decode_rom_evidence(rom_path=s.DATA_PATH)

    def test_zone_ids_decode_from_local_table_and_rom_headers(self):
        expected = {"Nuvema Town": 389, "Accumula Town": 397,
                    "Striaton City": 6, "Striaton City's gym": 7,
                    "Victory Road": 214, "Pokémon League": 136,
                    "N's Castle": 264}
        for name, zone_id in expected.items():
            with self.subTest(zone=name):
                evidence = self.book.zones[name]
                self.assertEqual(evidence.status, s.ROM_DECODED)
                self.assertEqual(evidence.value, zone_id)
                self.assertIn("zone-%d" % zone_id, evidence.sources[1])

    def test_ambiguous_or_absent_zones_stay_unknown(self):
        unknown = [k for k, stage in self.graph.stages.items()
                   if stage.zone.status == s.UNKNOWN]
        self.assertEqual(unknown, ["hall_of_fame", "credits"])
        for name in ("Nimbasa City", "Driftveil City", "Icirrus City"):
            with self.subTest(zone=name):
                self.assertEqual(self.book.zones[name].status, s.UNKNOWN)
                self.assertIsNone(self.book.zones[name].value)

    def test_unique_item_names_decode_from_local_table(self):
        expected = {"Town Map": 442, "HM01": 420, "Dowsing Machine": 471,
                    "Dark Stone": 617, "Master Ball": 1, "Ultra Ball": 2}
        for name, item_id in expected.items():
            with self.subTest(item=name):
                evidence = self.book.items[name]
                self.assertEqual(evidence.status, s.TABLE_DECODED)
                self.assertEqual(evidence.value, item_id)
        for name in ("Pokédex", "C-Gear"):
            self.assertNotIn(name, self.book.items)

    def test_no_invented_flag_badge_or_defeat_identifiers(self):
        kinds = (s.GateKind.FLAG, s.GateKind.BADGE, s.GateKind.DEFEAT,
                 s.GateKind.CAPTURE, s.GateKind.CAPACITY)
        for key, gate in self.graph.gates.items():
            if gate.kind in kinds:
                with self.subTest(gate=key):
                    self.assertEqual(gate.identifier.status, s.UNKNOWN)
                    self.assertIsNone(gate.identifier.value)
                    self.assertTrue(gate.identifier.note)


class GraphShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = s.load_story_graph()

    def test_stage_order_matches_documented_route(self):
        self.assertEqual(self.graph.order, EXPECTED_ORDER)
        self.assertEqual(len(self.graph.stages), 19)
        self.assertEqual(len(self.graph.gates), 53)

    def test_badge_order_is_sequential(self):
        badges = [k for k in s.BADGE_KEYS]
        self.assertEqual(badges, [
            "badge:trio", "badge:basic", "badge:insect", "badge:bolt",
            "badge:quake", "badge:jet", "badge:freeze", "badge:legend"])
        for badge, stage in zip(badges, EXPECTED_ORDER[3:11]):
            self.assertIn(badge, self.graph.stages[stage].grants)

    def test_all_eight_badges_and_four_elites_gate_hall_of_fame(self):
        required = self.graph.stages["hall_of_fame"].gates
        for key in s.BADGE_KEYS + s.ELITE_KEYS:
            self.assertIn(key, required)
        self.assertIn("capture:zekrom", required)
        self.assertIn("defeat:n_final", required)
        self.assertIn("defeat:ghetsis", required)

    def test_hm03_surf_conflict_is_blocked_not_asserted(self):
        gate = self.graph.gates["item:hm03_surf"]
        self.assertEqual(gate.name.status, s.BLOCKED)
        self.assertFalse(gate.required)
        for stage in self.graph.stages.values():
            self.assertNotIn(gate.key, stage.gates + stage.grants)
        doc = (Path(s.ROOT) / "docs" / "GAME_INFO.md").read_text()
        self.assertIn("Only Cut is required for the main story", doc)

    def test_empty_book_marks_all_zones_unknown(self):
        graph = s.build_story_graph()
        self.assertTrue(all(st.zone.status == s.UNKNOWN
                            for st in graph.stages.values()))
        self.assertEqual(len(graph.required_verification_gaps()), 63)


class ValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = s.load_story_graph()

    def test_missing_prerequisites_fail_closed(self):
        empty = s.StoryState()
        decision = self.graph.check("accumula", empty)
        self.assertEqual(decision.status, s.MISSING)
        self.assertIn("stage:nuvema", decision.reasons)
        with self.assertRaises(s.StoryBlocked) as caught:
            self.graph.apply("accumula", empty, EV)
        self.assertEqual(caught.exception.decision.status, s.MISSING)
        self.assertEqual(empty.completed, frozenset())

    def test_wrong_badge_order_is_blocked(self):
        state = walk(self.graph, "basic_badge")
        self.assertIn("badge:basic", state.facts)
        self.assertNotIn("badge:insect", state.facts)
        decision = self.graph.check("bolt_badge", state)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.status, s.MISSING)
        self.assertIn("gate:badge:insect", decision.reasons)
        with self.assertRaises(s.StoryBlocked):
            self.graph.apply("bolt_badge", state, EV)

    def test_unsupported_stage_key_and_jump_are_rejected(self):
        empty = s.StoryState()
        unknown = self.graph.check("elite_four_extra", empty)
        self.assertEqual(unknown.status, s.UNSUPPORTED)
        self.assertIn("unknown stage", unknown.reasons)
        jump = self.graph.check("ghetsis", empty)
        self.assertFalse(jump.allowed)
        self.assertIn("stage:n_battle", jump.reasons)
        with self.assertRaises(s.StoryBlocked) as caught:
            self.graph.apply("ghetsis", empty, EV)
        self.assertFalse(caught.exception.decision.allowed)
        with self.assertRaises(s.StoryBlocked) as bad_gate:
            self.graph.assert_fact(empty, "flag:not_a_gate", EV)
        self.assertEqual(bad_gate.exception.decision.status, s.UNSUPPORTED)

    def test_replaying_completed_stage_is_unsupported(self):
        done = walk(self.graph, "nuvema")
        decision = self.graph.check("nuvema", done)
        self.assertEqual(decision.status, s.UNSUPPORTED)
        self.assertIn("stage already completed", decision.reasons)

    def test_unassertable_evidence_is_rejected(self):
        empty = s.StoryState()
        unknown = s.Evidence(s.UNKNOWN, None, (s.BEAT_PLAN,), "no source")
        blocked = s.Evidence(s.BLOCKED, None, (s.BEAT_PLAN,), "conflict")
        for bad in (unknown, blocked, None, "yes"):
            with self.subTest(evidence=bad):
                with self.assertRaises(s.StoryBlocked):
                    self.graph.apply("nuvema", empty, bad)
                with self.assertRaises(s.StoryBlocked):
                    self.graph.assert_fact(empty, "badge:trio", bad)

    def test_blocked_gate_name_cannot_be_asserted(self):
        with self.assertRaises(s.StoryBlocked) as caught:
            self.graph.assert_fact(s.StoryState(), "item:hm03_surf", EV)
        self.assertEqual(caught.exception.decision.status, s.BLOCKED)

    def test_full_symbolic_route_reaches_credits(self):
        state = walk(self.graph)
        self.assertEqual(len(state.completed), 19)
        self.assertEqual(len(state.facts), 46)
        self.assertEqual(len(state.stage_evidence), 19)
        self.assertTrue(state.hall_of_fame_asserted)
        self.assertTrue(state.credits_asserted)
        self.assertFalse(state.hall_of_fame)
        self.assertFalse(state.credits)
        self.assertFalse(self.graph.verify_hall_of_fame(state).verified)

    def test_final_completion_without_all_gates_is_blocked(self):
        complete = walk(self.graph, "ghetsis")
        self.assertTrue(self.graph.check("hall_of_fame", complete).allowed)
        for key in self.graph.stages["hall_of_fame"].gates:
            with self.subTest(gate=key):
                facts = dict(complete.facts)
                del facts[key]
                broken = s.StoryState(complete.completed, facts, complete.stage_evidence)
                decision = self.graph.check("hall_of_fame", broken)
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.status, s.BLOCKED)
                self.assertTrue(any(key in reason for reason in decision.reasons))
                self.assertFalse(self.graph.verify_hall_of_fame(broken).verified)
                with self.assertRaises(s.StoryBlocked):
                    self.graph.apply("hall_of_fame", broken, EV)

    def test_verify_blocks_without_rom_decoded_identifiers(self):
        full = walk(self.graph)
        result = self.graph.verify_hall_of_fame(full)
        self.assertFalse(result.verified)
        self.assertEqual(result.status, s.BLOCKED)
        self.assertEqual(result.missing, ())
        self.assertIn("id:badge:trio=UNKNOWN", result.gaps)
        self.assertIn("zone:hall_of_fame=UNKNOWN", result.gaps)
        self.assertTrue(any(gap.startswith("stage-evidence:")
                            for gap in result.gaps))

    def test_required_verification_gaps_inventory(self):
        gaps = self.graph.required_verification_gaps()
        self.assertEqual(len(gaps), 46)
        self.assertTrue(all(gap.startswith(("id:", "zone:")) for gap in gaps))
        self.assertNotIn("ROM_DECODED", gaps)
        self.assertFalse(any("hm03_surf" in gap or "master_ball" in gap
                             for gap in gaps))
        statuses = [getattr(self.graph.gates.get(gap[3:].split("=")[0]),
                            "identifier", None) for gap in gaps
                    if gap.startswith("id:")]
        self.assertTrue(statuses)
        self.assertTrue(all(item is not None and
                            item.status != s.ROM_DECODED for item in statuses))


if __name__ == "__main__":
    unittest.main()
