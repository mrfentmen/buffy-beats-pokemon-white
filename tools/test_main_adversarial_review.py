"""Independent adversarial reviewer A: reproducer regressions.

Every case here is offline, mock-only and never edits production or fixtures.
A case FAILS on the current tree exactly when a validated path accepts a
contradiction it must reject.  Nothing in this module is silenced to make the
suite green; the failing assertions are the finding.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede project imports)

import copy
import unittest

import w5composition as wc  # noqa: E402
import w5facing as wf  # noqa: E402
import w5iteration as wi  # noqa: E402
from test_composition_adversarial import (  # noqa: E402
    AdversarialAssertions, atomic_sample, checkpoint_record, full_step,
    mock_adapters, success,
)


class SameZoneFacingIdentityTests(unittest.TestCase):
    """w5facing canonical digests separate bool from int; Python == does not."""

    def test_bool_generation_tamper_cannot_same_zone_identity_stability(self):
        first = atomic_sample(3)
        first["generation"] = 1
        first["arrival_facing"]["generation"] = 1
        wc.validate_atomic_sample(first)
        previous_position = first["position"]
        previous_identity = wf.facing_identity(first["arrival_facing"])

        second = atomic_sample(4)
        second["generation"] = 1
        second["arrival_facing"]["generation"] = True  # True == 1, wrong type

        # Prove the collision the validator relies on is real.
        self.assertEqual(wf.facing_identity(second["arrival_facing"]),
                         previous_identity)
        self.assertNotEqual(wf.identity_digest(second["arrival_facing"]),
                            wf.identity_digest(first["arrival_facing"]))
        with self.assertRaises(wc.CompositionBlocked) as caught:
            wc.validate_atomic_sample(
                second, previous_position=previous_position,
                previous_capture_seq=3, previous_input_seq=0,
                previous_facing_identity=previous_identity,
            )
        self.assertIn(caught.exception.code,
                      ("GENERATION_EVIDENCE_INVALID", "FACING_IDENTITY_CHANGED",
                       "ARRIVAL_FACING_UNPROVEN"))


class PendingInterveningInputTests(AdversarialAssertions, unittest.TestCase):
    """ARRIVAL_PENDING blocks further input until read-only resolution."""

    def test_pending_cleared_after_intervening_input_is_not_success(self):
        adapters = mock_adapters(("resolve_pending",))
        planned = full_step("right")
        pending = {
            "ok": None, "status": "ARRIVAL_PENDING",
            "generation": planned["generation"],
            "plan_digest": planned["plan_digest"], "step_index": 0,
            "input_sent": True, "input_uncertain": True,
            "evidence": {"capture_seq": 2},
        }
        clean = {
            "ok": True, "status": "STEP_VERIFIED",
            "input_sent": True, "input_uncertain": False,
        }
        resolution = {
            "ok": True, "status": "ARRIVAL_VERIFIED",
            "generation": planned["generation"],
            "plan_digest": planned["plan_digest"], "step_index": 0,
            "input_sent": False, "input_uncertain": False,
            "evidence": {"capture_seq": 3, "checkpoint": checkpoint_record(3)},
        }
        adapters["step_once"].__func__.side_effect = [pending, clean]
        adapters["atomic_read"].__func__.return_value = atomic_sample(3)
        adapters["resolve_pending"].__func__.return_value = resolution

        def runner(exact, caps):
            exact["step_once"](planned["direction"], planned)
            exact["step_once"](planned["direction"], planned)  # intervening input
            exact["atomic_read"]()
            exact["resolve_pending"](atomic_sample(3))
            result = success(["step_once", "step_once"])
            result["caps"] = dict(caps)
            result["zero_input_proven"] = False
            return result

        result = wc.run_once(adapters, runner=runner)
        self.assertBlocked(result, "INPUT_UNCERTAIN", wi.DEFAULT_CAPS)
        self.assertEqual(result["observed_input_log"], ["step_once", "step_once"])


class PublicTerminalInvariantTests(unittest.TestCase):
    """Public terminal builders must not claim zero input over observed input."""

    def test_blocked_result_cannot_prove_zero_input_with_observed_input(self):
        result = wc.blocked_result(
            "TEST_BLOCKED", "blocked", caps={}, input_log=[],
            input_uncertain=False, observed_input_log=["fight"],
        )
        self.assertFalse(result["zero_input_proven"], result)
        self.assertFalse(result["input_uncertain"], result)
        self.assertEqual(result["observed_input_log"], ["fight"])


if __name__ == "__main__":
    unittest.main()
