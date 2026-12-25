"""Synthetic g5battlekind vectors only; none is live atomic proof.

Every RAM vector is labeled SYNTHETIC / NOT LIVE ATOMIC PROOF. These tests cover
pending -> final -> teardown, identity/address binding, corruption, and pointer
reuse. A fully consistent ABA chain remains a real-capture generation gate.
"""

import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5battlekind as b
import test_g5battlekind as fixtures

VECTOR_LABEL = "SYNTHETIC VECTOR ONLY / NOT LIVE ATOMIC PROOF"
NORMAL_PENDING_BLOCKER = "final outcome has not been written by BTL_MAIN_JudgeResult"


def vector(**kwargs):
    ram, addresses = fixtures.build_ram(**kwargs)
    ram.vector_label = VECTOR_LABEL
    addresses["vector_label"] = VECTOR_LABEL
    return ram, addresses


def classify(ram, effect_global=b.BATTLE_EFFECT_GLOBAL):
    if getattr(ram, "vector_label", None) != VECTOR_LABEL:
        raise AssertionError("unlabeled non-synthetic vector")
    return b.classify_battle_kind(ram, effect_global)


def finalize(ram, pending, outcome, handler, result_value=6):
    """Mutate one labeled vector through its published address bindings."""
    ram.write(pending["outcome_address"], "I", outcome)
    ram.write(pending["main_outcome_address"], "I", 0 if outcome == 5 else outcome)
    ram.write(pending["setup_address"] + b.SETUP_RESULT_VALUE_OFFSET, "B", result_value)
    ram.write(pending["evidence"]["server_handler_address"], "I", handler | 1)
    return classify(ram)


class BattleKindVectorTests(unittest.TestCase):
    """All vectors here are synthetic, not live atomic proof."""

    def assertIdentity(self, ram, result, setup=fixtures.SETUP):
        self.assertEqual(result["effect_address"], fixtures.EFFECT)
        self.assertEqual(result["main_address"], fixtures.MAIN)
        self.assertEqual(result["setup_address"], setup)
        self.assertEqual(result["outcome_address"], setup + b.SETUP_OUTCOME_OFFSET)
        self.assertEqual(result["main_outcome_address"],
                         fixtures.MAIN + b.MAIN_OUTCOME_OFFSET)
        pointers = result["evidence"]["pointers"]
        self.assertEqual(pointers["gBtlvEff"], fixtures.EFFECT)
        self.assertEqual(pointers["BtlMain"], fixtures.MAIN)
        self.assertEqual(pointers["BattleSetupParam"], setup)
        self.assertEqual(struct.unpack("<I", ram.bytes(b.BATTLE_EFFECT_GLOBAL, 4))[0],
                         fixtures.EFFECT)
        self.assertEqual(struct.unpack(
            "<I", ram.bytes(fixtures.EFFECT + b.EFFECT_BATTLE_OFFSET, 4))[0], fixtures.MAIN)
        self.assertEqual(struct.unpack(
            "<I", ram.bytes(fixtures.MAIN + b.MAIN_SETUP_OFFSET, 4))[0], setup)
        self.assertEqual(ram.bytes(result["outcome_address"], 4),
                         struct.pack("<I", result["setup_outcome"]))
        self.assertEqual(ram.bytes(result["main_outcome_address"], 4),
                         struct.pack("<I", result["main_outcome"]))

    def assertPending(self, result, kind):
        self.assertTrue(result["supported"])
        self.assertEqual((result["result"], result["kind"], result["class"]),
                         (kind, kind, kind))
        self.assertEqual(result["outcome_status"], "pending")
        self.assertIsNone(result["blocker"])
        self.assertEqual(result["outcome_blocker"], NORMAL_PENDING_BLOCKER)
        for key in ("outcome", "final_outcome", "outcome_raw",
                    "outcome_name", "final_outcome_name"):
            self.assertIsNone(result[key], key)
        self.assertIsNone(result["evidence"]["outcome_finality_handler"])

    def assertFinal(self, ram, result, kind, outcome, name, handler, main_outcome=None):
        self.assertTrue(result["supported"])
        self.assertEqual((result["result"], result["kind"], result["class"]),
                         (kind, kind, kind))
        self.assertEqual(result["outcome_status"], "final")
        self.assertIsNone(result["blocker"])
        self.assertIsNone(result["outcome_blocker"])
        self.assertIs(type(result["outcome"]), int)
        self.assertEqual(result["outcome"], outcome)
        self.assertEqual(result["final_outcome"], outcome)
        self.assertEqual(result["outcome_name"], name)
        self.assertEqual(result["final_outcome_name"], name)
        self.assertIs(type(result["outcome_raw"]), bytes)
        self.assertEqual(result["outcome_raw"], struct.pack("<I", outcome))
        self.assertEqual(result["outcome_raw"], ram.bytes(result["outcome_address"], 4))
        if main_outcome is not None:
            self.assertEqual(result["main_outcome"], main_outcome)
        self.assertEqual(result["evidence"]["outcome_finality_handler"], handler)
        self.assertEqual(result["evidence"]["server_handler"], handler)
        handler_address = result["evidence"]["server_handler_address"]
        self.assertEqual(struct.unpack("<I", ram.bytes(handler_address, 4))[0] & ~1,
                         handler)

    def assertUnsupported(self, result):
        self.assertFalse(result["supported"])
        self.assertEqual((result["result"], result["kind"], result["class"]),
                         ("unsupported", "unsupported", "unsupported"))
        self.assertEqual(result["outcome_status"], "unsupported")
        self.assertTrue(result["blocker"])
        for key in ("outcome", "final_outcome", "outcome_raw",
                    "outcome_name", "final_outcome_name"):
            self.assertIsNone(result[key], key)

    def test_wild_single_pending_final_teardown_vector(self):
        ram, addresses = vector(competitor=0, rule=0, multi_mode=0)
        self.assertEqual(addresses["vector_label"], VECTOR_LABEL)
        pending = classify(ram)
        self.assertIdentity(ram, pending)
        self.assertPending(pending, "wild")
        self.assertEqual((pending["competitor"], pending["rule"], pending["multi_mode"]),
                         (0, 0, 0))
        self.assertIsNone(pending["trainer_id"])

        final = finalize(ram, pending, 5, b.BTL_SERVER_STEP_WAIT_END, result_value=0)
        self.assertIdentity(ram, final)
        self.assertFinal(ram, final, "wild", 5, "CAPTURE",
                         b.BTL_SERVER_STEP_WAIT_END, main_outcome=0)
        self.assertEqual(final["evidence"]["outcome_branch"], "capture")
        for key in ("effect_address", "main_address", "setup_address",
                    "outcome_address", "main_outcome_address"):
            self.assertEqual(final[key], pending[key], key)

        retained_raw = final["outcome_raw"]
        ram.write(b.BATTLE_EFFECT_GLOBAL, "I", 0)
        self.assertUnsupported(classify(ram))
        self.assertEqual(final["outcome_status"], "final")
        self.assertEqual(final["outcome_raw"], retained_raw)

    def test_trainer_double_and_final_name_handler_matrix(self):
        cases = (
            ("wild-victory", {"competitor": 0, "rule": 0}, "wild", 0, 0,
             1, "VICTORY", b.BTL_SERVER_STEP_SEND_WILD_WIN),
            ("wild-double-defeat", {"competitor": 0, "rule": 1}, "wild", 1, 0,
             0, "DEFEAT", b.BTL_SERVER_STEP_SEND_WILD_LOSE_OR_DRAW),
            ("trainer-single", {"competitor": 1, "rule": 0,
                                "trainer_ids": {1: (123, 45)}},
             "trainer", 0, 0, 1, "VICTORY", b.BTL_SERVER_STEP_SEND_TRAINER_RESULT),
            ("trainer-double", {"competitor": 1, "rule": 1,
                                "trainer_ids": {1: (123, 45)}},
             "trainer", 1, 0, 0, "DEFEAT", b.BTL_SERVER_STEP_SEND_TRAINER_RESULT),
            ("trainer-tag-double", {"competitor": 1, "rule": 1, "multi_mode": 4,
                                    "trainer_ids": {1: (123, 45), 3: (777, 88)}},
             "trainer", 1, 4, 1, "VICTORY", b.BTL_SERVER_STEP_SEND_TRAINER_RESULT),
        )
        for name, kwargs, kind, rule, multi, outcome, outcome_name, handler in cases:
            with self.subTest(vector=name):
                ram, _ = vector(**kwargs)
                pending = classify(ram)
                self.assertIdentity(ram, pending)
                self.assertPending(pending, kind)
                self.assertEqual((pending["rule"], pending["multi_mode"]), (rule, multi))
                final = finalize(ram, pending, outcome, handler)
                self.assertIdentity(ram, final)
                self.assertFinal(ram, final, kind, outcome, outcome_name, handler)
                if kind == "trainer":
                    self.assertEqual(final["trainer_id"], 123)
                    self.assertEqual(final["trainer_kind"], 45)
                    self.assertEqual(final["trainer_ids"][1], 123)
                    if multi == 4:
                        self.assertEqual(final["trainer_ids"][3], 777)

    def test_relocated_setup_binds_new_outcome_address(self):
        ram, _ = vector()
        pending = classify(ram)
        new_setup = fixtures.SETUP + 0x1000
        ram.bytes_at(new_setup, ram.bytes(fixtures.SETUP, b.SETUP_SIZE))
        ram.write(fixtures.MAIN + b.MAIN_SETUP_OFFSET, "I", new_setup)

        moved = classify(ram)
        self.assertIdentity(ram, moved, setup=new_setup)
        self.assertPending(moved, "wild")
        self.assertEqual(moved["outcome_address"], new_setup + b.SETUP_OUTCOME_OFFSET)
        self.assertNotEqual(moved["outcome_address"], pending["outcome_address"])
        final = finalize(ram, moved, 1, b.BTL_SERVER_STEP_SEND_WILD_WIN)
        self.assertIdentity(ram, final, setup=new_setup)
        self.assertFinal(ram, final, "wild", 1, "VICTORY",
                         b.BTL_SERVER_STEP_SEND_WILD_WIN)

        # The old setup bytes remain present, but current-chain teardown still fails.
        ram.write(fixtures.MAIN + b.MAIN_SETUP_OFFSET, "I", 0)
        self.assertUnsupported(classify(ram))

    def test_independent_wrong_address_vectors(self):
        ram, _ = vector()
        self.assertPending(classify(ram), "wild")
        self.assertUnsupported(classify(ram, b.BATTLE_EFFECT_GLOBAL + 4))

        mutations = (
            (b.BATTLE_EFFECT_GLOBAL, fixtures.EFFECT + 0x100),
            (fixtures.EFFECT + b.EFFECT_BATTLE_OFFSET, fixtures.MAIN + 0x100),
            (fixtures.MAIN + b.MAIN_SETUP_OFFSET, fixtures.SETUP + 0x100),
            (fixtures.MAIN + b.MAIN_CORE_OFFSET, fixtures.CORE + 0x100),
            (fixtures.MAIN + b.MAIN_SERVER_OFFSET, fixtures.SERVER + 0x100),
            (fixtures.CORE + b.CORE_AUX_OFFSET, fixtures.AUX + 0x100),
        )
        for address, wrong in mutations:
            with self.subTest(address=hex(address), wrong=hex(wrong)):
                ram, _ = vector()
                self.assertPending(classify(ram), "wild")
                ram.write(address, "I", wrong)
                self.assertUnsupported(classify(ram))

        # A write at the wrong outcome-looking address does not change the result.
        ram, _ = vector()
        pending = classify(ram)
        final = finalize(ram, pending, 1, b.BTL_SERVER_STEP_SEND_WILD_WIN)
        wrong_address = fixtures.SETUP + 0x88
        ram.write(wrong_address, "I", 5)
        reread = classify(ram)
        self.assertFinal(ram, reread, "wild", 1, "VICTORY",
                         b.BTL_SERVER_STEP_SEND_WILD_WIN)
        self.assertEqual(ram.bytes(wrong_address, 4), struct.pack("<I", 5))
        self.assertEqual(reread["outcome_raw"], struct.pack("<I", 1))

        # The bound outcome address is authoritative and mismatch fails closed.
        ram.write(final["outcome_address"], "I", 5)
        self.assertUnsupported(classify(ram))

    def test_torn_final_looking_vector_is_not_final(self):
        ram, _ = vector()
        pending = classify(ram)
        self.assertPending(pending, "wild")
        ram.write(pending["outcome_address"], "I", 5)
        ram.write(pending["main_outcome_address"], "I", 0)
        ram.write(pending["setup_address"] + b.SETUP_RESULT_VALUE_OFFSET, "B", 0)

        torn = classify(ram)
        self.assertTrue(torn["supported"])
        self.assertEqual(torn["kind"], "wild")
        self.assertEqual(torn["outcome_status"], "pending")
        self.assertIn("lacks post-JudgeResult handler evidence", torn["outcome_blocker"])
        for key in ("outcome", "final_outcome", "outcome_raw",
                    "outcome_name", "final_outcome_name"):
            self.assertIsNone(torn[key], key)
        self.assertIsNone(torn["evidence"]["outcome_finality_handler"])

        ram.write(torn["evidence"]["server_handler_address"],
                  "I", b.BTL_SERVER_STEP_WAIT_END | 1)
        final = classify(ram)
        self.assertFinal(ram, final, "wild", 5, "CAPTURE",
                         b.BTL_SERVER_STEP_WAIT_END, main_outcome=0)

    def test_changed_chain_and_teardown_rejections(self):
        mutations = (
            (fixtures.EFFECT + b.EFFECT_MODE_OFFSET, 1),
            (fixtures.EFFECT + b.EFFECT_COMPETITOR_OFFSET, 1),
            (fixtures.CORE + b.CORE_CONTEXT_OFFSET, fixtures.MAIN + 4),
            (fixtures.AUX + b.AUX_CORE_OFFSET, fixtures.CORE + 4),
            (fixtures.AUX + b.AUX_MAIN_OFFSET, fixtures.MAIN + 4),
            (fixtures.SERVER + b.SERVER_MAIN_OFFSET, fixtures.MAIN + 4),
            (fixtures.MAIN + b.MAIN_SETUP_OFFSET, 0),
            (b.BATTLE_EFFECT_GLOBAL, 0),
        )
        for address, value in mutations:
            with self.subTest(address=hex(address), value=hex(value)):
                ram, _ = vector()
                pending = classify(ram)
                final = finalize(ram, pending, 5, b.BTL_SERVER_STEP_WAIT_END, result_value=0)
                self.assertFinal(ram, final, "wild", 5, "CAPTURE",
                                 b.BTL_SERVER_STEP_WAIT_END, main_outcome=0)
                ram.write(address, "I", value)
                self.assertUnsupported(classify(ram))

        ram, _ = vector()
        pending = classify(ram)
        final = finalize(ram, pending, 1, b.BTL_SERVER_STEP_SEND_WILD_WIN)
        self.assertFinal(ram, final, "wild", 1, "VICTORY",
                         b.BTL_SERVER_STEP_SEND_WILD_WIN)
        ram.write(pending["outcome_address"], "I", 0)
        self.assertUnsupported(classify(ram))

    def test_independent_wrong_handler_vectors(self):
        cases = (
            ({"competitor": 0}, 5, b.BTL_SERVER_STEP_SEND_WILD_WIN),
            ({"competitor": 0}, 1, b.BTL_SERVER_STEP_SEND_WILD_LOSE_OR_DRAW),
            ({"competitor": 1, "trainer_ids": {1: (123, 45)}},
             1, b.BTL_SERVER_STEP_SEND_WILD_WIN),
        )
        for kwargs, outcome, handler in cases:
            with self.subTest(kwargs=kwargs, outcome=outcome, handler=hex(handler)):
                ram, _ = vector(**kwargs)
                pending = classify(ram)
                self.assertPending(pending, "trainer" if kwargs.get("competitor") == 1 else "wild")
                result = finalize(ram, pending, outcome, handler,
                                  result_value=0 if outcome == 5 else 6)
                self.assertUnsupported(result)
                self.assertIn("contradictory post-JudgeResult handler", result["blocker"])

        ram, _ = vector()
        pending = classify(ram)
        final = finalize(ram, pending, 1, b.BTL_SERVER_STEP_WAIT_END)
        self.assertFinal(ram, final, "wild", 1, "VICTORY", b.BTL_SERVER_STEP_WAIT_END)
        ram.write(pending["evidence"]["server_handler_address"],
                  "I", b.BTL_SERVER_STEP_WAIT_END)
        result = classify(ram)
        self.assertUnsupported(result)
        self.assertIn("invalid BtlServer.handler", result["blocker"])

        ram, _ = vector()
        pending = classify(ram)
        self.assertPending(pending, "wild")
        ambiguous = finalize(ram, pending, 1, b.BTL_SERVER_STEP_SELECT_COMMANDS)
        self.assertEqual(ambiguous["outcome_status"], "pending")
        self.assertIsNone(ambiguous["outcome_raw"])
        self.assertIn("lacks post-JudgeResult handler evidence",
                      ambiguous["outcome_blocker"])

    def test_pointer_reuse_mismatch_rejected_and_consistent_aba_is_live_gate(self):
        ram, _ = vector()
        pending = classify(ram)
        self.assertPending(pending, "wild")
        other, _ = vector(competitor=1, trainer_ids={1: (123, 45)})
        other_pending = classify(other)
        other_final = finalize(other, other_pending, 1, b.BTL_SERVER_STEP_SEND_TRAINER_RESULT)
        self.assertFinal(other, other_final, "trainer", 1, "VICTORY",
                         b.BTL_SERVER_STEP_SEND_TRAINER_RESULT)

        # Reusing only the server generation leaves a contradictory wild chain.
        ram.bytes_at(fixtures.SERVER, other.bytes(fixtures.SERVER, b.SERVER_SIZE))
        ram.write(pending["main_outcome_address"], "I", 1)
        reused = classify(ram)
        self.assertUnsupported(reused)
        self.assertIn("contradictory post-JudgeResult handler", reused["blocker"])

        # A fully consistent ABA replacement is not detectable by this classifier.
        first, _ = vector()
        first_pending = classify(first)
        first_final = finalize(first, first_pending, 1, b.BTL_SERVER_STEP_SEND_WILD_WIN)
        second, _ = vector(competitor=1, trainer_ids={1: (123, 45)})
        second_pending = classify(second)
        second_final = finalize(second, second_pending, 1,
                                b.BTL_SERVER_STEP_SEND_TRAINER_RESULT)
        self.assertEqual(first_final["kind"], "wild")
        self.assertEqual(second_final["kind"], "trainer")
        self.assertEqual(first_final["main_address"], second_final["main_address"])
        self.assertEqual(first_final["setup_address"], second_final["setup_address"])

        first.data[:] = second.data
        aba = classify(first)
        self.assertIdentity(first, aba)
        self.assertFinal(first, aba, "trainer", 1, "VICTORY",
                         b.BTL_SERVER_STEP_SEND_TRAINER_RESULT)
        self.assertEqual(first_final["kind"], "wild")
        self.assertEqual(aba["kind"], "trainer")


if __name__ == "__main__":
    unittest.main()
