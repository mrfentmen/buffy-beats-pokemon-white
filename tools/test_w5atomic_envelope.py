"""Offline source tests for the versioned w5atomic continuity envelope; not run in this draft."""
import copy
import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.environ.get("POKEMON_WHITE_ROOT", "/Users/test/Desktop/pokemon-white")
TOOLS = os.path.join(PROJECT, "tools")
sys.path.insert(0, TOOLS)
import test_00_offline  # noqa: F401,E402  (repository offline-test bootstrap)

sys.path.insert(0, os.path.join(TOOLS, "agent"))
sys.path.insert(0, os.path.join(HERE, "agent"))  # Draft w5atomic must win over the repo copy.

import g5battlekind as b  # noqa: E402
import w5atomic as a  # noqa: E402

BASE = 0x02200000
SPAN = 0x20000
ROOT_END = b.BATTLE_EFFECT_GLOBAL - BASE + 4
if not 0 < ROOT_END <= SPAN:
    raise RuntimeError("inactive fixture does not include the complete battle root")
FIELD_RAW = bytes(SPAN)  # Inactive fixture includes an explicitly zero battle root.
FRAME_HASH = hashlib.sha256(b"w5atomic envelope synthetic frame").hexdigest()
_UNSET = object()


def make_envelope(*, run_id="run-a", reset_seq=0, load_state_seq=0,
                  status_frame_count=100, offline=True, pause_while_thinking=False):
    return {
        "version": 1,
        "run_id": run_id,
        "reset_seq": reset_seq,
        "loadState_seq": load_state_seq,
        "status_frame_count": status_frame_count,
        "offline": offline,
        "pauseWhileThinking": pause_while_thinking,
    }


def make_capture(*, seq=1, input_seq=0, envelope=_UNSET, include_envelope=True):
    endpoint = {
        "capture_seq": seq,
        "frame": 1000 + seq,
        "revision": 20 + seq,
        "ram_sha256": hashlib.sha256(FIELD_RAW).hexdigest(),
        "frame_sha256": FRAME_HASH,
    }
    capture = {
        "ram": FIELD_RAW,
        "ram_base": BASE,
        "screen": {"kind": "overworld"},
        "position": {"zone": 319, "x": 748, "y": 642},
        "party": [],
        "battle_status": 0,
        "battle_id": None,
        "generation": 0,
        "evidence": {
            "driver": "Driver.Idle",
            "running": False,
            "leaseActive": False,
            "human_input": [],
            "external_input": [],
            "reset": False,
            "loadState": False,
            "input_seq": input_seq,
            "before": copy.deepcopy(endpoint),
            "after": copy.deepcopy(endpoint),
        },
    }
    if include_envelope:
        capture["envelope"] = copy.deepcopy(
            make_envelope() if envelope is _UNSET else envelope
        )
    return capture


class EnvelopeTest(unittest.TestCase):
    def assertBlocked(self, code, function):
        with self.assertRaises(a.AtomicBlocked) as caught:
            function()
        self.assertEqual(code, caught.exception.code)
        return caught.exception

    def test_strict_evidence_is_unchanged_and_legacy_mode_remains_opt_in(self):
        normalized = a.validate_capture(make_capture())
        self.assertEqual(set(normalized["evidence"]), a._EVIDENCE_FIELDS)
        self.assertEqual(normalized["envelope"], make_envelope())
        self.assertNotIn("reset_seq", normalized["evidence"])
        self.assertNotIn("loadState_seq", normalized["evidence"])

        legacy = make_capture(include_envelope=False)
        a.AtomicSampler().read(legacy)
        self.assertBlocked(
            "MISSING_ENVELOPE",
            lambda: a.AtomicSampler(require_envelope=True).read(legacy),
        )
        self.assertBlocked("MISSING_ENVELOPE", lambda: a.validate_capture(make_capture(envelope=None)))

    def test_reset_and_load_between_samples_block_without_committing_failed_reads(self):
        sampler = a.AtomicSampler(require_envelope=True)
        sampler.read(make_capture(seq=1))

        self.assertBlocked(
            "RESET_SEQUENCE",
            lambda: sampler.read(make_capture(seq=2, envelope=make_envelope(reset_seq=1))),
        )
        # The rejected reset did not commit capture_seq=2 or reset_seq=1.
        sampler.read(make_capture(seq=2, envelope=make_envelope(status_frame_count=101)))

        self.assertBlocked(
            "LOAD_STATE_SEQUENCE",
            lambda: sampler.read(make_capture(seq=3, envelope=make_envelope(load_state_seq=1))),
        )
        sampler.read(make_capture(seq=3, envelope=make_envelope(status_frame_count=102)))
        self.assertEqual(3, sampler.capture_seq)
        self.assertEqual(0, sampler.envelope["reset_seq"])
        self.assertEqual(0, sampler.envelope["loadState_seq"])

    def test_run_mismatch_and_status_regression_block(self):
        sampler = a.AtomicSampler(require_envelope=True)
        sampler.read(make_capture(seq=1))
        self.assertBlocked(
            "RUN_ID_MISMATCH",
            lambda: sampler.read(make_capture(seq=2, envelope=make_envelope(run_id="run-b"))),
        )
        self.assertBlocked(
            "STATUS_SEQUENCE",
            lambda: sampler.read(make_capture(
                seq=2, envelope=make_envelope(status_frame_count=99),
            )),
        )
        # Equal status is valid because no frame is required between two reads.
        sampler.read(make_capture(seq=2, envelope=make_envelope(status_frame_count=100)))
        sampler.read(make_capture(seq=3, envelope=make_envelope(status_frame_count=101)))

    def test_missing_unknown_and_invalid_envelope_fields_fail_closed(self):
        self.assertBlocked(
            "MISSING_ENVELOPE",
            lambda: a.AtomicSampler(require_envelope=True).read(make_capture(include_envelope=False)),
        )
        unknown = make_envelope()
        unknown["unexpected"] = True
        self.assertBlocked("INVALID_ENVELOPE", lambda: a.validate_capture(make_capture(envelope=unknown)))
        missing = make_envelope()
        del missing["reset_seq"]
        self.assertBlocked("INVALID_ENVELOPE", lambda: a.validate_capture(make_capture(envelope=missing)))
        self.assertBlocked(
            "ENVELOPE_VERSION",
            lambda: a.validate_capture(make_capture(envelope=dict(make_envelope(), version=2))),
        )
        self.assertBlocked(
            "EXTERNAL_INPUT",
            lambda: a.validate_capture(make_capture(envelope=make_envelope(offline=False))),
        )
        self.assertBlocked(
            "INVALID_ENVELOPE",
            lambda: a.validate_capture(make_capture(
                envelope=dict(make_envelope(), pauseWhileThinking="false"),
            )),
        )

    def test_enveloped_to_legacy_transition_is_blocked(self):
        sampler = a.AtomicSampler()
        sampler.read(make_capture(seq=1))
        self.assertBlocked(
            "MISSING_ENVELOPE",
            lambda: sampler.read(make_capture(seq=2, include_envelope=False)),
        )
        sampler.read(make_capture(seq=2))

    def test_legacy_to_enveloped_transition_cannot_reset_the_baseline(self):
        compatibility = a.AtomicSampler()
        compatibility.read(make_capture(seq=1, include_envelope=False))
        self.assertBlocked(
            "ENVELOPE_TRANSITION",
            lambda: compatibility.read(make_capture(seq=2)),
        )
        # The rejected transition committed no envelope or capture sequence.
        compatibility.read(make_capture(seq=2, include_envelope=False))
        self.assertEqual(2, compatibility.capture_seq)
        self.assertIsNone(compatibility.envelope)
        self.assertBlocked(
            "ENVELOPE_TRANSITION",
            lambda: compatibility.read(make_capture(seq=3)),
        )

        phase2 = a.AtomicSampler(require_envelope=True)
        self.assertBlocked(
            "MISSING_ENVELOPE",
            lambda: phase2.read(make_capture(seq=1, include_envelope=False)),
        )

    def test_capture_and_input_sequence_checks_remain_active(self):
        sampler = a.AtomicSampler(require_envelope=True)
        sampler.read(make_capture(seq=1, input_seq=4))
        self.assertBlocked(
            "CAPTURE_SEQUENCE",
            lambda: sampler.read(make_capture(seq=1, input_seq=4)),
        )
        self.assertBlocked(
            "INPUT_SEQUENCE",
            lambda: sampler.read(make_capture(seq=2, input_seq=3)),
        )
        sampler.read(make_capture(seq=2, input_seq=4))

    def test_pause_setting_is_reported_not_inferred_as_pause_evidence(self):
        sampler = a.AtomicSampler(require_envelope=True)
        sampler.read(make_capture(seq=1, envelope=make_envelope(pause_while_thinking=False)))
        sample = sampler.read(make_capture(
            seq=2,
            envelope=make_envelope(status_frame_count=100, pause_while_thinking=True),
        ))
        self.assertIs(sample["evidence"]["running"], False)
        self.assertIs(sample["envelope"]["pauseWhileThinking"], True)


if __name__ == "__main__":
    unittest.main()
