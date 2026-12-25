"""Adversarial trust-boundary regressions for w5atomic/w5facing.

Offline and synthetic only: fixtures come from test_w5atomic.py and
test_w5facing.py, which are imported but never edited. This module adds the
cross-stage attacks their focused tests do not cover: a SnapshotRam subclass
that forges an active battle root, mappings whose four read paths disagree,
attestation flipped after validation but before commit, canonical digest
lookalikes, and the stateless/stateful freshness contrast.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede project imports)

import copy
import hashlib
import struct
import unittest
from collections.abc import Mapping
from unittest import mock

import g5battlekind as b
import w5atomic as a
import w5facing as shared
import test_w5atomic as fixtures
import test_w5facing as facing_fixtures


def _sampler_state(sampler):
    return (
        sampler.generation, sampler.battle_id, sampler.capture_seq,
        sampler.input_seq, sampler.teardown_complete,
        copy.deepcopy(sampler._final),
    )


def _assert_same_sample(test, left, right):
    for field in left:
        if field == "ram":
            test.assertEqual(left[field].sha256, right[field].sha256)
        else:
            test.assertEqual(left[field], right[field], field)


class FourFacedMapping(Mapping):
    """Every read path disagrees; only keys()+__getitem__ is canonical.

    CPython's ``dict(mapping)`` calls ``keys()`` once and ``__getitem__`` per
    key, so ``_plain_data`` resolves this to exactly one plain dict. The
    iter/get/items views here are traps that must never reach validation or
    output.
    """

    def __init__(self, checked, normalized, items_view=None):
        self.checked = checked
        self.normalized = normalized
        self.items_view = checked if items_view is None else items_view
        self.calls = []

    def __iter__(self):
        self.calls.append("iter")
        return iter(self.checked)

    def __len__(self):
        return len(self.checked)

    def __getitem__(self, key):
        self.calls.append("getitem")
        return self.normalized[key]

    def get(self, key, default=None):
        self.calls.append("get")
        return self.checked.get(key, default)

    def keys(self):
        self.calls.append("keys")
        return self.normalized.keys()

    def items(self):
        self.calls.append("items")
        return iter(self.items_view.items())

    def assert_normalized_only(self, test):
        test.assertEqual(self.calls.count("keys"), 1)
        test.assertEqual(self.calls.count("getitem"), len(self.normalized))
        for trap in ("iter", "get", "items"):
            test.assertNotIn(trap, self.calls)


class SnapshotBoundaryAdversarialTests(unittest.TestCase):
    def test_subclass_cannot_flip_inactive_root_into_an_active_chain(self):
        class RootActiveRam(a.SnapshotRam):
            def __init__(self, raw):
                super().__init__(raw, fixtures.BASE)
                object.__setattr__(self, "bytes_calls", 0)
                object.__setattr__(self, "sha_calls", 0)

            def bytes(self, address, size):
                object.__setattr__(self, "bytes_calls", self.bytes_calls + 1)
                if address == b.BATTLE_EFFECT_GLOBAL:
                    return struct.pack("<I", fixtures.EFFECT)
                return super().bytes(address, size)

            @property
            def sha256(self):
                object.__setattr__(self, "sha_calls", self.sha_calls + 1)
                return hashlib.sha256(bytes(fixtures.FIELD_RAW)).hexdigest()

        ram = RootActiveRam(fixtures.FIELD_RAW)
        capture = fixtures.make_capture(
            ram, evidence=fixtures.make_evidence(fixtures.FIELD_RAW))
        seen = []
        real_resolve = b.resolve_battle_setup
        real_classify = b.classify_battle_kind

        def resolve_spy(value, *args, **kwargs):
            seen.append("resolve")
            return real_resolve(value, *args, **kwargs)

        def classify_spy(value, *args, **kwargs):
            seen.append("classify")
            return real_classify(value, *args, **kwargs)

        with mock.patch.object(b, "resolve_battle_setup", new=resolve_spy), \
                mock.patch.object(b, "classify_battle_kind", new=classify_spy):
            fixtures._assert_blocked(
                self, "INVALID_RAM", lambda: a.validate_capture(capture))
            sample = a.validate_capture(fixtures.make_capture(fixtures.FIELD_RAW))
            tampered = dict(sample)
            tampered["ram"] = ram
            fixtures._assert_blocked(
                self, "INVALID_RAM", lambda: a.validate_sample(tampered))
        self.assertEqual(seen, [])
        self.assertEqual(ram.bytes_calls, 0)
        self.assertEqual(ram.sha_calls, 0)

    def test_snapshot_reads_are_immutable_copies_of_captured_bytes(self):
        raw = bytearray(fixtures.build_ram())
        ram = a.SnapshotRam(raw, fixtures.BASE)
        root = struct.pack("<I", fixtures.EFFECT)
        self.assertEqual(ram.bytes(b.BATTLE_EFFECT_GLOBAL, 4), root)
        raw[b.BATTLE_EFFECT_GLOBAL - fixtures.BASE:
            b.BATTLE_EFFECT_GLOBAL - fixtures.BASE + 4] = bytes(4)
        first = ram.bytes(fixtures.BASE, 8)
        self.assertIs(type(first), bytes)
        self.assertEqual(first, ram.bytes(fixtures.BASE, 8))
        self.assertEqual(ram.bytes(b.BATTLE_EFFECT_GLOBAL, 4), root)
        self.assertEqual(b.classify_battle_kind(ram)["result"], "wild")

        view = memoryview(bytes(range(32)))
        copied = a.SnapshotRam(view, fixtures.BASE)
        self.assertEqual(copied.bytes(fixtures.BASE, 4), b"\x00\x01\x02\x03")
        self.assertEqual(copied.sha256,
                         hashlib.sha256(bytes(range(32))).hexdigest())


class TwoFacedNormalizationTests(unittest.TestCase):
    def test_four_way_mapping_feeds_schema_attestation_position_and_output(self):
        normalized = fixtures.make_capture(
            fixtures.build_ram(), active=True, seq=5, input_seq=3, generation=2)
        checked = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=99, input_seq=88, generation=77)
        checked["screen"] = {"kind": "overworld"}
        checked["position"] = {"zone": 1, "x": 2, "y": 3}
        checked["party"] = [{"pid": "checked"}]
        mapping = FourFacedMapping(checked, normalized, items_view=checked)

        expected = a.validate_capture(normalized)
        sample = a.validate_capture(mapping)
        _assert_same_sample(self, sample, expected)
        self.assertEqual(sample["battle_status"], 0x2100)
        self.assertEqual(sample["battle_id"], fixtures.BATTLE_ID)
        self.assertEqual(sample["generation"], 2)
        self.assertEqual(sample["evidence"]["before"]["capture_seq"], 5)
        self.assertEqual(sample["position"], normalized["position"])
        self.assertEqual(sample["screen"], normalized["screen"])
        self.assertEqual(sample["party"], normalized["party"])
        self.assertNotIn("checked", repr(sample))
        mapping.assert_normalized_only(self)

        incomplete = dict(normalized)
        del incomplete["position"]
        missing = FourFacedMapping(checked, incomplete, items_view=checked)
        fixtures._assert_blocked(
            self, "INVALID_CAPTURE", lambda: a.validate_capture(missing))
        missing.assert_normalized_only(self)

        reset_evidence = dict(normalized)
        reset_evidence["evidence"] = dict(normalized["evidence"], reset=True)
        reset = FourFacedMapping(checked, reset_evidence, items_view=checked)
        fixtures._assert_blocked(
            self, "INVALIDATED_CAPTURE", lambda: a.validate_capture(reset))
        reset.assert_normalized_only(self)

    def test_position_mapping_uses_normalized_view_for_checkpoint_and_output(self):
        capture = fixtures.facing_capture()
        checked = {"zone": 319, "x": 9, "y": 9, "height": 0, "facing": "down"}
        normalized = dict(capture["position"])
        mapping = FourFacedMapping(checked, normalized, items_view=checked)
        capture["position"] = mapping
        sample = a.validate_capture(capture)
        self.assertEqual(sample["position"], normalized)
        self.assertEqual(sample["arrival_facing"]["expected_facing"],
                         normalized["facing"])
        mapping.assert_normalized_only(self)

        wrong = FourFacedMapping(
            normalized, dict(normalized, facing="down"), items_view=normalized)
        capture = fixtures.facing_capture()
        capture["position"] = wrong
        fixtures._assert_blocked(
            self, "ROUTE_FACING_MISMATCH", lambda: a.validate_capture(capture))
        wrong.assert_normalized_only(self)

    def test_teardown_mapping_uses_one_view_for_schema_and_commit(self):
        for canonical_attested in (True, False):
            with self.subTest(attested=canonical_attested):
                sampler, final, seq, input_seq = fixtures._final_sampler()
                before = _sampler_state(sampler)
                normalized = fixtures._teardown_record(
                    final, fixtures.FIELD_RAW, input_seq,
                    attested=canonical_attested)
                checked = dict(normalized, attested=not canonical_attested)
                mapping = FourFacedMapping(
                    checked, normalized, items_view=checked)
                capture = fixtures.make_capture(
                    fixtures.FIELD_RAW, seq=seq, input_seq=input_seq,
                    generation=final["generation"])
                capture["teardown"] = mapping
                if canonical_attested:
                    exited = sampler.read(capture)
                    self.assertEqual(exited["generation"],
                                     final["generation"] + 1)
                    self.assertIs(exited["teardown"]["attested"], True)
                    self.assertEqual(
                        _sampler_state(sampler),
                        (5, fixtures.BATTLE_ID, seq, input_seq, True, None))
                else:
                    fixtures._assert_blocked(
                        self, "INVALID_TEARDOWN",
                        lambda sampler=sampler, capture=capture:
                        sampler.read(capture))
                    self.assertEqual(_sampler_state(sampler), before)
                mapping.assert_normalized_only(self)

    def test_imported_two_faced_mapping_cannot_hide_reset_evidence(self):
        valid = fixtures.make_evidence(fixtures.FIELD_RAW, seq=4, input_seq=2)
        checked = dict(valid)
        normalized = dict(valid, reset=True)
        mapping = fixtures.TwoFacedMapping(checked, normalized)
        capture = fixtures.make_capture(fixtures.FIELD_RAW, seq=4, input_seq=2)
        capture["evidence"] = mapping
        fixtures._assert_blocked(
            self, "INVALIDATED_CAPTURE", lambda: a.validate_capture(capture))
        self.assertEqual(mapping.keys_calls, 1)


class TeardownCommitAdversarialTests(unittest.TestCase):
    def test_attestation_flip_after_check_blocks_at_commit_without_state_change(self):
        sampler, final, seq, input_seq = fixtures._final_sampler()
        before = _sampler_state(sampler)
        record = fixtures._teardown_record(
            final, fixtures.FIELD_RAW, input_seq)
        capture = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=seq, input_seq=input_seq,
            generation=final["generation"], teardown=record)
        original = a._check_teardown

        def flip_after_check(normalized, sample, *args, **kwargs):
            original(normalized, sample, *args, **kwargs)
            normalized["attested"] = False

        with mock.patch.object(a, "_check_teardown", new=flip_after_check):
            fixtures._assert_blocked(
                self, "INVALID_TEARDOWN", lambda: sampler.read(capture))
        self.assertEqual(_sampler_state(sampler), before)

    def test_committed_state_is_untouched_by_every_later_failed_read(self):
        sampler, final, seq, input_seq = fixtures._final_sampler()
        record = fixtures._teardown_record(
            final, fixtures.FIELD_RAW, input_seq)
        exited = sampler.read(fixtures.make_capture(
            fixtures.FIELD_RAW, seq=seq, input_seq=input_seq,
            generation=final["generation"], teardown=record))
        self.assertEqual(exited["generation"], final["generation"] + 1)
        self.assertIsNone(exited["battle_id"])
        committed = _sampler_state(sampler)
        self.assertEqual(
            committed, (5, fixtures.BATTLE_ID, seq, input_seq, True, None))

        reset = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=seq + 1, input_seq=input_seq,
            generation=5, teardown=record)
        reset["evidence"]["reset"] = True
        replay = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=seq, input_seq=input_seq, generation=5)
        backwards = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=seq + 1, input_seq=input_seq - 1,
            generation=5)
        jumped = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=seq + 1, input_seq=input_seq, generation=6)
        doubled = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=seq + 1, input_seq=input_seq,
            generation=5, teardown=record)
        cases = (
            ("INVALIDATED_CAPTURE", reset), ("CAPTURE_SEQUENCE", replay),
            ("INPUT_SEQUENCE", backwards), ("GENERATION_CHANGED", jumped),
            ("DOUBLE_TEARDOWN", doubled),
        )
        for code, capture in cases:
            with self.subTest(code=code):
                fixtures._assert_blocked(
                    self, code,
                    lambda sampler=sampler, capture=capture: sampler.read(capture))
                self.assertEqual(_sampler_state(sampler), committed)


class CanonicalDigestAdversarialTests(unittest.TestCase):
    def test_type_tags_distinguish_bytes_strings_and_keys_at_depth(self):
        pairs = (
            ({"outer": {"payload": b"\x00\xff"}},
             {"outer": {"payload": "00ff"}}),
            ({"outer": [b"\x00\xff"]}, {"outer": ["00ff"]}),
            ({b"\x00\xff": {"a": 1}}, {"00ff": {"a": 1}}),
            ({b"a": 1}, {"a": 1}),
        )
        for left, right in pairs:
            for digest in (shared.identity_digest, shared.capture_digest):
                with self.subTest(digest=digest.__name__, left=left, right=right):
                    self.assertNotEqual(digest(left), digest(right))

    def test_bytes_like_values_share_one_tag_but_never_a_string_tag(self):
        values = (b"\x00\xff", bytearray(b"\x00\xff"),
                  memoryview(b"\x00\xff"))
        digests = {shared.capture_digest({"p": value}) for value in values}
        self.assertEqual(len(digests), 1)
        self.assertNotIn(shared.capture_digest({"p": "00ff"}), digests)
        self.assertNotEqual(shared.capture_digest({b"k": 1}),
                            shared.capture_digest({"k": 1}))

    def test_bytes_like_key_ambiguity_and_unsupported_keys_fail(self):
        class DuplicateBytesLikeKey(dict):
            def items(self):
                return iter([(b"k", 1), (bytearray(b"k"), 2)])

        with self.assertRaisesRegex(ValueError, "duplicate canonical JSON object key"):
            shared.capture_digest(DuplicateBytesLikeKey())
        for record in ({1: "a"}, {(1, 2): "a"}):
            with self.subTest(record=record):
                with self.assertRaises(TypeError):
                    shared.capture_digest(record)

    def test_same_order_list_tuple_equivalence_is_intentional_at_each_boundary(self):
        list_record = facing_fixtures.make_record()
        tuple_record = copy.deepcopy(list_record)
        list_record["crossing"]["path"] = [1, {"step": [2, 3]}]
        tuple_record["crossing"]["path"] = (1, {"step": (2, 3)})
        self.assertEqual(shared.facing_identity(list_record),
                         shared.facing_identity(tuple_record))
        self.assertEqual(shared.identity_digest(list_record),
                         shared.identity_digest(tuple_record))
        self.assertEqual(shared.capture_digest(list_record),
                         shared.capture_digest(tuple_record))
        args = (facing_fixtures.RAM_A, facing_fixtures.FRAME_A, 7)
        list_copy = shared.validate_capture_freshness(list_record, *args)
        tuple_copy = shared.validate_capture_freshness(tuple_record, *args)
        self.assertIsInstance(list_copy["crossing"]["path"], list)
        self.assertIsInstance(tuple_copy["crossing"]["path"], tuple)

        list_party = fixtures.make_capture(
            fixtures.FIELD_RAW, party=[{"pid": "tepig"}])
        tuple_party = fixtures.make_capture(
            fixtures.FIELD_RAW, party=({"pid": "tepig"},))
        list_sample = a.validate_capture(list_party)
        tuple_sample = a.validate_capture(tuple_party)
        self.assertIsInstance(list_sample["party"], list)
        self.assertIsInstance(tuple_sample["party"], tuple)
        self.assertEqual(shared.capture_digest({"party": list_sample["party"]}),
                         shared.capture_digest({"party": tuple_sample["party"]}))
        swapped = fixtures.make_capture(
            fixtures.FIELD_RAW, party=[{"pid": "a"}, {"pid": "b"}])
        rotated = fixtures.make_capture(
            fixtures.FIELD_RAW, party=({"pid": "b"}, {"pid": "a"}))
        self.assertNotEqual(shared.capture_digest({"party": swapped["party"]}),
                            shared.capture_digest({"party": rotated["party"]}))


class StatelessStatefulContrastTests(unittest.TestCase):
    def test_stateless_revalidation_is_not_replay_proof(self):
        capture = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=5, input_seq=4, generation=2)
        original = copy.deepcopy(capture)
        first = a.validate_capture(capture)
        second = a.validate_capture(capture)
        _assert_same_sample(self, first, second)
        self.assertEqual(capture, original)

        sampler = a.AtomicSampler()
        committed = sampler.read(capture)
        self.assertEqual(committed["generation"], 2)
        state = (sampler.generation, sampler.battle_id, sampler.capture_seq,
                 sampler.input_seq, sampler.teardown_complete)
        fixtures._assert_blocked(
            self, "CAPTURE_SEQUENCE", lambda: sampler.read(capture))
        self.assertEqual((sampler.generation, sampler.battle_id,
                          sampler.capture_seq, sampler.input_seq,
                          sampler.teardown_complete), state)

        stale = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=5, input_seq=4, generation=2)
        jumped = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=6, input_seq=4, generation=3)
        backwards = fixtures.make_capture(
            fixtures.FIELD_RAW, seq=6, input_seq=3, generation=2)
        a.validate_capture(stale)
        a.validate_capture(jumped)
        a.validate_capture(backwards)
        fixtures._assert_blocked(
            self, "CAPTURE_SEQUENCE", lambda: sampler.read(stale))
        fixtures._assert_blocked(
            self, "GENERATION_CHANGED", lambda: sampler.read(jumped))
        fixtures._assert_blocked(
            self, "INPUT_SEQUENCE", lambda: sampler.read(backwards))
        self.assertEqual((sampler.generation, sampler.battle_id,
                          sampler.capture_seq, sampler.input_seq,
                          sampler.teardown_complete), state)


if __name__ == "__main__":
    unittest.main()
