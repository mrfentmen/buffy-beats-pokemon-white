"""Synthetic, read-only capture-path classification regressions.

Every RAM image, storage pair, outcome chain, and classifier-result mutation in
this module is synthetic. No vector comes from live RAM, a controller, OCR,
vision, or a screenshot. These tests only call read-only classifiers; battle-
bag, cursor, and throw input remain disabled and are never invoked.
"""

import os
import sys
import unittest
from contextlib import nullcontext
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5battlekind as b
import g5capture as c
import test_g5battlekind as battle_fixtures
import test_g5capture as fixtures


FULL_PARTY = (498, 506, 504, 519, 527, 532)


def synthetic_outcome(outcome):
    """Build a synthetic typed final-outcome chain for CAPTURE/VICTORY/FLEE."""
    if outcome == 5:
        kwargs = dict(setup_outcome=5, main_outcome=0, result_value=0,
                      server_handler=b.BTL_SERVER_STEP_WAIT_END)
    elif outcome == 1:
        kwargs = dict(setup_outcome=1, main_outcome=1, result_value=6,
                      server_handler=b.BTL_SERVER_STEP_SEND_WILD_WIN)
    elif outcome == 3:
        kwargs = dict(setup_outcome=3, main_outcome=7, result_value=6,
                      escaped=(0,), server_handler=b.BTL_SERVER_STEP_WAIT_END)
    else:
        raise ValueError("unsupported synthetic outcome %r" % (outcome,))
    ram, _addresses = battle_fixtures.build_ram(**kwargs)
    return ram


class SyntheticCapturePathTests(unittest.TestCase):
    """All vectors here are synthetic and all classification is read-only."""

    def assertOutcomeBlocked(self, before, after, outcome_ram, battle_result=None):
        """Require outcome rejection before any storage classification read."""
        classifier = (mock.patch.object(
            c._battlekind, "classify_battle_kind", return_value=battle_result)
            if battle_result is not None else nullcontext())
        with classifier, mock.patch.object(
                c, "classify_capture", wraps=c.classify_capture) as storage:
            with self.assertRaises(c.EvidenceError) as caught:
                c.classify_capture_with_outcome(before[0], after[0], outcome_ram)
            storage.assert_not_called()
        return str(caught.exception)

    def test_synthetic_party_capture_uses_typed_party_and_capture(self):
        before, after = fixtures.capture_pair([498], [498, 506])
        with mock.patch("gen5ram.battle_state",
                        side_effect=AssertionError("legacy outcome must not be used")):
            result = c.classify_capture_with_outcome(
                before[0], after[0], synthetic_outcome(5))
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["storage"], "party")
        self.assertEqual(result["outcome"], 5)
        self.assertEqual(result["outcome_name"], "CAPTURE")
        self.assertEqual(result["party_change"], "added")
        self.assertEqual(result["box_change"], "unchanged")
        self.assertEqual(result["location"]["slot"], 1)
        self.assertEqual(result["location"]["species_id"], 506)
        self.assertEqual(result["location"]["tid"], 0x1001)
        self.assertEqual(result["location"]["sid"], 0x2001)
        self.assertIs(result["location"]["exists"], True)
        self.assertIsNone(result["blocker"])

    def test_synthetic_full_party_capture_routes_to_box(self):
        before, after = fixtures.capture_pair(FULL_PARTY, FULL_PARTY)
        fixtures.set_box_mon(after[0], after[1], 2, 3, fixtures.mon(499, 99))
        result = c.classify_capture_with_outcome(
            before[0], after[0], synthetic_outcome(5))
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["storage"], "box")
        self.assertEqual(result["party_change"], "unchanged")
        self.assertEqual(result["box_change"], "added")
        self.assertEqual(result["location"]["box"], 2)
        self.assertEqual(result["location"]["slot"], 3)
        self.assertEqual(result["location"]["species_id"], 499)
        self.assertIs(result["location"]["exists"], True)
        self.assertIsNone(result["blocker"])

    def test_synthetic_occupied_box_replacement_is_ambiguous(self):
        before, after = fixtures.capture_pair(FULL_PARTY, FULL_PARTY)
        fixtures.set_box_mon(before[0], before[1], 0, 0, fixtures.mon(499, 90))
        fixtures.set_box_mon(after[0], after[1], 0, 0, fixtures.mon(500, 91))
        result = c.classify_capture_with_outcome(
            before[0], after[0], synthetic_outcome(5))
        self.assertEqual(result["result"], "ambiguous")
        self.assertEqual(result["storage"], "ambiguous")
        self.assertEqual(result["box_change"], "ambiguous")
        self.assertIsNone(result["location"])
        self.assertIn("conflicting", result["blocker"])

    def test_synthetic_egg_and_bad_egg_insertions_are_not_normal_captures(self):
        for destination in ("party", "box"):
            for kwargs, kind in (({"egg": True}, "egg"),
                                 ({"checksum_failed": True}, "bad_egg")):
                with self.subTest(destination=destination, kind=kind):
                    if destination == "party":
                        before_ram, before_addresses = fixtures.build_ram()
                        after_ram, after_addresses = fixtures.build_ram()
                        normal = fixtures.mon(498, 0, party=True)
                        fixtures.set_party(before_ram, before_addresses, [normal])
                        fixtures.set_party(
                            after_ram, after_addresses,
                            [normal, fixtures.mon(499, 1, party=True, **kwargs)])
                        before = (before_ram, before_addresses)
                        after = (after_ram, after_addresses)
                    else:
                        before, after = fixtures.capture_pair(FULL_PARTY, FULL_PARTY)
                        fixtures.set_box_mon(
                            after[0], after[1], 0, 0,
                            fixtures.mon(499, 99, **kwargs))
                    result = c.classify_capture_with_outcome(
                        before[0], after[0], synthetic_outcome(5))
                    self.assertEqual(result["result"], "ambiguous")
                    self.assertEqual(result["storage"], destination)
                    self.assertEqual(result["candidate_kind"], kind)
                    self.assertIsNotNone(result["location"])
                    self.assertIn(kind.replace("_", " "), result["blocker"])

    def test_synthetic_checksum_failure_blocks_classification(self):
        before, after = fixtures.capture_pair([498], [498, 506])
        corrupt = bytearray(fixtures.mon(
            506, 1, party=True, party_decoded=True, box_decoded=True))
        corrupt[6] ^= 1
        fixtures.set_party(after[0], after[1], [
            fixtures.mon(498, 0, party=True), bytes(corrupt)])
        with self.assertRaisesRegex(c.EvidenceError, "checksum mismatch"):
            c.classify_capture_with_outcome(
                before[0], after[0], synthetic_outcome(5))

    def test_synthetic_ball_inventory_counts_and_rejects_wrong_pocket(self):
        ram, addresses = fixtures.build_ram()
        for index, item_id, quantity in ((0, 1, 2), (1, 1, 3),
                                         (2, 576, 4), (3, 492, 1)):
            fixtures.write_slot(ram, addresses, "items", index, item_id, quantity)
        inventory = c.ball_inventory(ram)
        self.assertEqual(set(inventory["counts"]), set(c.BALL_IDS))
        self.assertEqual(inventory["counts"][1], 5)
        self.assertEqual(inventory["counts"][576], 4)
        self.assertEqual(inventory["counts"][492], 1)
        self.assertEqual(inventory["total"], 10)
        bag = c.read_bag(ram)
        expected = sum(slot["qty"] for slots in bag.values() for slot in slots
                       if slot["id"] in c.BALL_IDS)
        self.assertEqual(inventory["total"], expected)

        empty, _addresses = fixtures.build_ram()
        empty_inventory = c.ball_inventory(empty)
        self.assertEqual(empty_inventory["total"], 0)
        self.assertTrue(all(value == 0 for value in empty_inventory["counts"].values()))

        wrong, wrong_addresses = fixtures.build_ram()
        fixtures.write_slot(wrong, wrong_addresses, "medicine", 0, 1, 1)
        with self.assertRaisesRegex(c.EvidenceError, "expected items"):
            c.ball_inventory(wrong)

    def test_synthetic_final_capture_and_non_capture_outcomes(self):
        before, after = fixtures.capture_pair([498], [498])
        captured = c.classify_capture_with_outcome(
            before[0], after[0], synthetic_outcome(5))
        self.assertEqual(captured["result"], "captured")
        self.assertEqual(captured["outcome_name"], "CAPTURE")
        self.assertEqual(captured["storage"], "unknown")
        self.assertIsNone(captured["location"])
        self.assertIn("storage", captured["blocker"])

        for outcome, name in ((1, "VICTORY"), (3, "FLEE")):
            with self.subTest(outcome=name):
                result = c.classify_capture_with_outcome(
                    before[0], after[0], synthetic_outcome(outcome))
                self.assertEqual(result["result"], "not_captured")
                self.assertEqual(result["outcome"], outcome)
                self.assertEqual(result["outcome_name"], name)
                self.assertEqual(result["storage"], "none")
                self.assertIsNone(result["location"])
                self.assertIsNone(result["blocker"])

        before, after = fixtures.capture_pair([498], [498, 506])
        conflict = c.classify_capture_with_outcome(
            before[0], after[0], synthetic_outcome(1))
        self.assertEqual(conflict["result"], "ambiguous")
        self.assertEqual(conflict["storage"], "party")
        self.assertIn("VICTORY", conflict["blocker"])
        self.assertIn("party", conflict["blocker"])

    def test_synthetic_missing_and_contradictory_outcome_address_ram(self):
        before, after = fixtures.capture_pair([498], [498, 506])
        missing_setup = synthetic_outcome(5)
        missing_setup.write(battle_fixtures.MAIN + b.MAIN_SETUP_OFFSET, "I", 0)
        missing_main = synthetic_outcome(5)
        missing_main.write(battle_fixtures.EFFECT + b.EFFECT_BATTLE_OFFSET, "I", 0)
        contradictory = synthetic_outcome(1)
        contradictory.write(battle_fixtures.MAIN + b.MAIN_OUTCOME_OFFSET, "I", 2)
        cases = (
            ("missing setup outcome address", missing_setup, "pointer"),
            ("missing main outcome address", missing_main, "pointer"),
            ("contradictory setup/main outcome addresses", contradictory, "mismatch"),
        )
        for name, outcome_ram, message in cases:
            with self.subTest(name=name):
                classified = b.classify_battle_kind(outcome_ram)
                self.assertEqual(classified["result"], "unsupported")
                self.assertIn(message, classified["blocker"])
                error = self.assertOutcomeBlocked(before, after, outcome_ram)
                self.assertIn(message, error)

    def test_synthetic_classifier_outcome_address_metadata_fail_closed(self):
        outcome_ram = synthetic_outcome(5)
        valid = b.classify_battle_kind(outcome_ram)
        before, after = fixtures.capture_pair([498], [498, 506])
        cases = (
            ("missing outcome address", {"outcome_address": None}),
            ("missing main outcome address", {"main_outcome_address": None}),
            ("contradictory outcome address",
             {"outcome_address": valid["outcome_address"] + 4}),
            ("contradictory main outcome address",
             {"main_outcome_address": valid["main_outcome_address"] + 4}),
        )
        for name, changes in cases:
            with self.subTest(name=name):
                broken = dict(valid)
                broken.update(changes)
                self.assertOutcomeBlocked(before, after, outcome_ram, broken)

    def test_synthetic_capture_input_remains_disabled(self):
        state = c.capture_command_state()
        self.assertEqual(state, {
            "available": False,
            "blocker": c.CAPTURE_COMMAND_BLOCKER,
        })
        self.assertIn("battle-bag", state["blocker"])
        self.assertIn("throw", state["blocker"])


if __name__ == "__main__":
    unittest.main()
