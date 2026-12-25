"""Offline synthetic tests for w5atomic; no live driver, transport or input."""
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
from types import SimpleNamespace
from unittest import mock

import g5battlekind as b
import w5atomic as a
import w5facing as shared
import w5iteration as wi

BASE = 0x02200000
SPAN = 0x20000
EFFECT = 0x02210000
MAIN = 0x02212000
SETUP = 0x02214000
CORE = 0x02216000
AUX = 0x02218000
INPUT = 0x0221A000
SERVER = 0x0221C000
PLAYER_HANDLE = 0x0221E000
BATTLE_ID = (EFFECT, MAIN, SETUP)
FIELD_SIZE = b.BATTLE_EFFECT_GLOBAL - BASE + 4
FIELD_RAW = bytes(FIELD_SIZE)  # Includes a captured, explicitly zero battle root.
FRAME_HASH = hashlib.sha256(b"w5atomic synthetic frame").hexdigest()
OTHER_HASH = hashlib.sha256(b"w5atomic other bytes").hexdigest()
OTHER_FRAME_HASH = hashlib.sha256(b"w5atomic other frame").hexdigest()
UNSET = object()
SAMPLE_FIELDS = frozenset((
    "ram", "screen", "position", "party", "battle_status", "battle_id",
    "generation", "paused", "teardown", "torn", "evidence",
))
FIXED_SAMPLE_FIELDS = frozenset(("position_static", "static_move_code_authorized"))
DEFAULT_CROSSING = (319, 0, 320, 1)
RAW_RECORDS = {
    (319, 0, 320, 1): (3, 4, "right", "right"),
    (320, 0, 397, 5): (3, 4, "right", "right"),
    (397, 0, 398, 0): (2, 1, "up", "up"),
    (398, 0, 397, 0): (1, 2, "down", "down"),
    (397, 5, 320, 0): (4, 3, "left", "left"),
    (320, 1, 319, 0): (4, 3, "left", "left"),
}


class TwoFacedMapping(Mapping):
    """Iteration/get and dict normalization intentionally disagree."""

    def __init__(self, checked, normalized):
        self.checked = checked
        self.normalized = normalized
        self.keys_calls = 0

    def __iter__(self):
        return iter(self.checked)

    def __len__(self):
        return len(self.checked)

    def __getitem__(self, key):
        return self.normalized[key]

    def get(self, key, default=None):
        return self.checked.get(key, default)

    def keys(self):
        self.keys_calls += 1
        return self.normalized.keys()


def _write(raw, address, fmt, *values):
    struct.pack_into("<" + fmt, raw, address - BASE, *values)


def build_ram(final=False):
    """Build one complete wild chain in a captured 128-KiB span."""
    raw = bytearray(SPAN)
    _write(raw, b.BATTLE_EFFECT_GLOBAL, "I", EFFECT)
    _write(raw, EFFECT + b.EFFECT_MODE_OFFSET, "I", 0)
    _write(raw, EFFECT + b.EFFECT_COMPETITOR_OFFSET, "I", 0)
    _write(raw, EFFECT + b.EFFECT_MULTI_OFFSET, "I", 0)
    _write(raw, EFFECT + b.EFFECT_BATTLE_OFFSET, "I", MAIN)

    _write(raw, MAIN + b.MAIN_SETUP_OFFSET, "I", SETUP)
    _write(raw, MAIN + b.MAIN_CORE_OFFSET, "I", CORE)
    _write(raw, MAIN + b.MAIN_SERVER_OFFSET, "I", SERVER)
    _write(raw, MAIN + b.MAIN_OUTCOME_OFFSET, "I", 1 if final else 7)
    _write(raw, MAIN + b.MAIN_ESCAPED_COUNT_OFFSET, "I", 0)
    _write(raw, MAIN + b.MAIN_ESCAPED_IDS_OFFSET, "4B", *([b.CLIENT_ID_NONE] * 4))
    _write(raw, MAIN + b.MAIN_OWN_CLIENT_OFFSET, "B", 0)
    _write(raw, MAIN + b.MAIN_FLAGS_OFFSET, "B", 0)
    _write(raw, MAIN + b.MAIN_TRAINERS_OFFSET, "I", PLAYER_HANDLE)

    _write(raw, SETUP + b.SETUP_COMPETITOR_OFFSET, "I", 0)
    _write(raw, SETUP + b.SETUP_RULE_OFFSET, "I", 0)
    _write(raw, SETUP + b.SETUP_MULTI_MODE_OFFSET, "B", 0)
    _write(raw, SETUP + b.SETUP_OUTCOME_OFFSET, "I", 1)
    _write(raw, SETUP + b.SETUP_RESULT_VALUE_OFFSET, "B", b.RESULT_VALUE_NO_CAPTURE)

    _write(raw, CORE + b.CORE_CONTEXT_OFFSET, "I", MAIN)
    _write(raw, CORE + b.CORE_AUX_OFFSET, "I", AUX)
    _write(raw, AUX + b.AUX_CORE_OFFSET, "I", CORE)
    _write(raw, AUX + b.AUX_MAIN_OFFSET, "I", MAIN)
    _write(raw, AUX + b.AUX_INPUT_OFFSET, "I", INPUT)
    _write(raw, INPUT + b.INPUT_SCREEN_OFFSET, "i", 1)
    handler = (b.BTL_SERVER_STEP_SEND_WILD_WIN if final
               else b.BTL_SERVER_STEP_SELECT_COMMANDS)
    _write(raw, SERVER + b.SERVER_HANDLER_OFFSET, "I", handler | 1)
    _write(raw, SERVER + b.SERVER_MAIN_OFFSET, "I", MAIN)
    return raw


def _digest(raw):
    if isinstance(raw, a.SnapshotRam):
        return raw.sha256
    return hashlib.sha256(bytes(raw)).hexdigest()


def make_evidence(raw, seq=1, input_seq=0):
    endpoint = {
        "capture_seq": seq, "frame": 100, "revision": 9,
        "ram_sha256": _digest(raw), "frame_sha256": FRAME_HASH,
    }
    return {
        "driver": "Driver.Idle", "running": False, "leaseActive": False,
        "human_input": [], "external_input": [], "reset": False, "loadState": False,
        "input_seq": input_seq,
        "before": copy.deepcopy(endpoint), "after": copy.deepcopy(endpoint),
    }


def make_capture(raw, *, active=False, seq=1, input_seq=0, generation=0,
                 battle_id=UNSET, teardown=None, evidence=None, **extra):
    if battle_id is UNSET:
        battle_id = BATTLE_ID if active else None
    capture = {
        "ram": raw,
        "screen": {"kind": "battle_action" if active else "overworld"},
        "position": {"zone": 319, "x": 748, "y": 642},
        "party": [{"pid": "tepig"}],
        "battle_status": 0x2100 if active else 0,
        "battle_id": battle_id,
        "generation": generation,
        "evidence": copy.deepcopy(evidence if evidence is not None
                                  else make_evidence(raw, seq, input_seq)),
    }
    if not isinstance(raw, a.SnapshotRam):
        capture["ram_base"] = BASE
    if teardown is not None:
        capture["teardown"] = copy.deepcopy(teardown)
    capture.update(extra)
    return capture


def arrival_record(raw, *, key=DEFAULT_CROSSING, stage="arrival",
                   checkpoint="raw_initial", expected_facing=None, seq=1, generation=0,
                   script_timing=UNSET, frame_hash=FRAME_HASH, **changes):
    source_dir, target_dir, _approach, raw_initial = RAW_RECORDS[key]
    if expected_facing is None:
        expected_facing = raw_initial
    if script_timing is UNSET:
        if checkpoint == "post_script":
            script_timing = {
                "authorized": True, "script_id": 9100,
                "timing": "after_field_init", "crossing_key": key,
                "expected_facing": expected_facing,
            }
        else:
            script_timing = None
    record = {
        "attested": True, "crossing_key": key,
        "source_exit_dir": source_dir, "target_exit_dir": target_dir,
        "stage": stage, "checkpoint": checkpoint, "expected_facing": expected_facing,
        "script_timing": copy.deepcopy(script_timing),
        "generation": generation, "capture_seq": seq,
        "before_ram_sha256": _digest(raw), "after_ram_sha256": _digest(raw),
        "before_frame_sha256": frame_hash, "after_frame_sha256": frame_hash,
    }
    record.update(changes)
    return record


def facing_capture(raw=FIELD_RAW, *, key=DEFAULT_CROSSING, stage="arrival",
                   checkpoint="raw_initial", expected_facing=None, seq=1, generation=0,
                   script_timing=UNSET, record_changes=None, **extra):
    record = arrival_record(raw, key=key, stage=stage, checkpoint=checkpoint,
                            expected_facing=expected_facing, seq=seq,
                            generation=generation, script_timing=script_timing)
    record.update(record_changes or {})
    position = extra.pop("position", UNSET)
    if position is UNSET:
        position = {"zone": key[2], "x": 1, "y": 4, "height": 0,
                    "facing": record["expected_facing"]}
    return make_capture(raw, seq=seq, generation=generation,
                        arrival_facing=record, position=position, **extra)


def _assert_blocked(test, code, function):
    with test.assertRaises(a.AtomicBlocked) as caught:
        function()
    if isinstance(code, tuple):
        test.assertIn(caught.exception.code, code)
    else:
        test.assertEqual(caught.exception.code, code)
    return caught.exception


def _final_sampler(with_pending=False, generation=4):
    sampler = a.AtomicSampler()
    seq, input_seq = 1, 0
    if with_pending:
        sampler.read(make_capture(build_ram(), active=True, seq=seq,
                                  input_seq=input_seq, generation=generation))
        seq, input_seq = 2, 1
    final = sampler.read(make_capture(build_ram(final=True), active=True, seq=seq,
                                     input_seq=input_seq, generation=generation))
    return sampler, final, seq + 1, input_seq + 1


def _teardown_record(final_sample, after_raw, current_input_seq, **changes):
    record = {
        "attested": True,
        "before_ram_sha256": final_sample["ram"].sha256,
        "after_ram_sha256": _digest(after_raw),
        "before_frame_sha256": final_sample["evidence"]["before"]["frame_sha256"],
        "after_frame_sha256": FRAME_HASH,
        "outcome_raw": struct.pack("<I", 1),
        "handler": b.BTL_SERVER_STEP_SEND_WILD_WIN,
        "battle_id": final_sample["battle_id"],
        "generation": final_sample["generation"],
        "input_seq": current_input_seq,
    }
    record.update(changes)
    return record


def _complete_teardown():
    sampler, final, seq, input_seq = _final_sampler()
    after = FIELD_RAW
    record = _teardown_record(final, after, input_seq)
    sample = sampler.read(make_capture(after, seq=seq, input_seq=input_seq,
                                      generation=final["generation"], teardown=record))
    return sampler, sample, after, record, seq + 1, input_seq


class SnapshotRamTests(unittest.TestCase):
    def test_strict_range_length_immutability_and_one_digest(self):
        raw = bytes(range(32))
        expected = hashlib.sha256(raw).hexdigest()
        with mock.patch.object(a.hashlib, "sha256", wraps=hashlib.sha256) as sha256:
            ram = a.SnapshotRam(bytearray(raw), BASE)
            self.assertEqual(ram.bytes(BASE, 4), raw[:4])
            self.assertEqual(ram.bytes(BASE + 28, 4), raw[-4:])
            self.assertEqual(sha256.call_count, 1)
        self.assertEqual((ram.base, ram.size, ram.sha256), (BASE, 32, expected))
        self.assertIs(type(ram.bytes(BASE, 1)), bytes)
        for address, size in ((BASE - 1, 1), (BASE + 31, 2), (BASE + 33, 1),
                              (BASE, 0), (BASE, -1), (True, 1), (BASE, True)):
            with self.subTest(address=address, size=size):
                with self.assertRaises(a.SnapshotError):
                    ram.bytes(address, size)
        for captured, base in ((b"", BASE), (bytes(2), b.RAM_BASE - 1),
                               (bytes(2), b.RAM_BASE + b.RAM_SIZE - 1),
                               (bytes(b.RAM_SIZE + 1), b.RAM_BASE)):
            with self.subTest(base=base, size=len(captured)):
                with self.assertRaises(a.SnapshotError):
                    a.SnapshotRam(captured, base)
        with self.assertRaises(AttributeError):
            ram._captured = b""
        with self.assertRaises(AttributeError):
            ram.sha256 = OTHER_HASH

    def test_reused_buffer_mutation_cannot_change_snapshot_or_classification(self):
        raw = build_ram()
        ram = a.SnapshotRam(raw, BASE)
        root = ram.bytes(b.BATTLE_EFFECT_GLOBAL, 4)
        digest = ram.sha256
        raw[b.BATTLE_EFFECT_GLOBAL - BASE:b.BATTLE_EFFECT_GLOBAL - BASE + 4] = bytes(4)
        self.assertEqual(ram.bytes(b.BATTLE_EFFECT_GLOBAL, 4), root)
        self.assertEqual(ram.sha256, digest)
        self.assertEqual(b.classify_battle_kind(ram)["result"], "wild")
        sample = a.validate_capture(make_capture(ram, active=True))
        self.assertIs(sample["ram"], ram)

    def test_short_reads_and_truncated_capture_fail_closed(self):
        ram = a.SnapshotRam(bytes(64), BASE)
        with self.assertRaises(a.SnapshotError):
            ram.bytes(BASE + 63, 2)
        self.assertFalse(b.resolve_battle_setup(ram)["valid"])
        self.assertEqual(b.classify_battle_kind(ram)["result"], "unsupported")
        capture = make_capture(bytes(64), active=True)
        _assert_blocked(self, "BATTLE_CHAIN", lambda: a.validate_capture(capture))
        capture = make_capture(bytes(64))
        _assert_blocked(self, "BATTLE_CHAIN", lambda: a.validate_capture(capture))


class CaptureValidationTests(unittest.TestCase):
    def test_valid_sample_derives_pause_and_preserves_ram_identity(self):
        sample = a.validate_capture(make_capture(FIELD_RAW, seq=7))
        self.assertEqual(set(sample), SAMPLE_FIELDS | FIXED_SAMPLE_FIELDS)
        self.assertIs(sample["paused"], True)
        self.assertIs(sample["torn"], False)
        self.assertIsNone(sample["position_static"])
        self.assertIs(sample["static_move_code_authorized"], False)
        self.assertIsNone(sample["battle_id"])
        self.assertIsNone(sample["teardown"])
        validated = a.validate_sample(sample)
        self.assertIs(validated["ram"], sample["ram"])
        self.assertEqual(validated["evidence"], sample["evidence"])
        for field in SAMPLE_FIELDS:
            with self.subTest(missing=field):
                broken = dict(sample)
                del broken[field]
                _assert_blocked(self, "ATOMIC_SAMPLE_INCOMPLETE",
                                lambda broken=broken: a.validate_sample(broken))

    def test_missing_evidence_never_assumes_pause_or_live_capture(self):
        capture = make_capture(FIELD_RAW, paused=True)
        del capture["evidence"]
        _assert_blocked(self, "INVALID_CAPTURE", lambda: a.validate_capture(capture))
        capture = make_capture(FIELD_RAW, evidence={})
        _assert_blocked(self, "MISSING_EVIDENCE", lambda: a.validate_capture(capture))
        capture = make_capture(FIELD_RAW)
        capture[1] = "bad"
        capture["unknown"] = "bad"
        _assert_blocked(self, "INVALID_CAPTURE", lambda: a.validate_capture(capture))
        capture = make_capture(FIELD_RAW)
        del capture["evidence"]["after"]["frame"]
        _assert_blocked(self, "MISSING_EVIDENCE", lambda: a.validate_capture(capture))
        sampler = a.AtomicSampler()
        _assert_blocked(self, "INVALID_CAPTURE", lambda: sampler.read(None))
        self.assertIsNone(sampler.generation)

    def test_pause_not_idle_running_or_active_lease_blocks(self):
        cases = (("driver", "Driver.Human"), ("driver", None),
                 ("running", True), ("running", 0),
                 ("leaseActive", True), ("leaseActive", 0))
        for field, value in cases:
            with self.subTest(field=field, value=value):
                capture = make_capture(FIELD_RAW)
                capture["evidence"][field] = value
                _assert_blocked(self, "PAUSE_EVIDENCE",
                                lambda capture=capture: a.validate_capture(capture))

    def test_human_external_reset_and_load_state_invalidate_capture(self):
        cases = (("human_input", ["A"], "HUMAN_INPUT"),
                 ("human_input", None, "HUMAN_INPUT"),
                 ("external_input", ["external"], "EXTERNAL_INPUT"),
                 ("reset", True, "INVALIDATED_CAPTURE"),
                 ("loadState", True, "INVALIDATED_CAPTURE"),
                 ("reset", 0, "INVALID_CAPTURE"))
        for field, value, code in cases:
            with self.subTest(field=field, value=value):
                capture = make_capture(FIELD_RAW)
                capture["evidence"][field] = value
                _assert_blocked(self, code,
                                lambda capture=capture: a.validate_capture(capture))

    def test_frame_revision_sequence_and_hash_mismatches_block(self):
        cases = ((("before", "frame"), 101, "TORN_CAPTURE"),
                 (("after", "revision"), 10, "TORN_CAPTURE"),
                 (("after", "capture_seq"), 2, "TORN_CAPTURE"),
                 (("after", "ram_sha256"), OTHER_HASH, "RAM_HASH_MISMATCH"),
                 (("after", "frame_sha256"), OTHER_FRAME_HASH, "FRAME_HASH_MISMATCH"),
                 (("before", "frame_sha256"), "bad", "INVALID_HASH"))
        for path, value, code in cases:
            with self.subTest(path=path, value=value):
                capture = make_capture(FIELD_RAW)
                endpoint = capture["evidence"][path[0]]
                endpoint[path[1]] = value
                _assert_blocked(self, code,
                                lambda capture=capture: a.validate_capture(capture))

    def test_mutation_between_reads_and_bad_actual_hash_block(self):
        raw = bytearray(32)
        capture = make_capture(raw)
        raw[0] = 1
        _assert_blocked(self, "RAM_HASH_MISMATCH", lambda: a.validate_capture(capture))

        raw = bytearray(32)
        capture = make_capture(raw)
        raw[0] = 1
        capture["evidence"]["after"]["ram_sha256"] = _digest(raw)
        _assert_blocked(self, "RAM_HASH_MISMATCH", lambda: a.validate_capture(capture))

        capture = make_capture(FIELD_RAW)
        capture["evidence"]["before"]["ram_sha256"] = OTHER_HASH
        capture["evidence"]["after"]["ram_sha256"] = OTHER_HASH
        _assert_blocked(self, "RAM_HASH_MISMATCH", lambda: a.validate_capture(capture))

    def test_claimed_pause_torn_and_inactive_chain_mismatch_block(self):
        capture = make_capture(FIELD_RAW, paused=False)
        _assert_blocked(self, "PAUSE_EVIDENCE", lambda: a.validate_capture(capture))
        capture = make_capture(FIELD_RAW, torn=True)
        _assert_blocked(self, "TORN_SAMPLE", lambda: a.validate_capture(capture))
        capture = make_capture(FIELD_RAW, battle_id=BATTLE_ID)
        _assert_blocked(self, "TORN_SAMPLE", lambda: a.validate_capture(capture))


class BattleIdentityTests(unittest.TestCase):
    def test_identical_snapshot_reaches_resolver_and_classifier(self):
        seen = []
        real_resolve = b.resolve_battle_setup
        real_classify = b.classify_battle_kind

        def resolve_spy(ram, *args, **kwargs):
            seen.append(("resolve", ram))
            return real_resolve(ram, *args, **kwargs)

        def classify_spy(ram, *args, **kwargs):
            seen.append(("classify", ram))
            return real_classify(ram, *args, **kwargs)

        with mock.patch.object(b, "resolve_battle_setup", new=resolve_spy), \
                mock.patch.object(b, "classify_battle_kind", new=classify_spy):
            sample = a.validate_capture(facing_capture(build_ram(), active=True))
        self.assertEqual([name for name, _ram in seen], ["resolve", "classify"])
        self.assertIs(seen[0][1], seen[1][1])
        self.assertIs(seen[0][1], sample["ram"])
        self.assertEqual(sample["battle_id"], BATTLE_ID)
        self.assertIsNotNone(sample["arrival_facing"])
        self.assertIsNone(sample["position_static"])
        self.assertIs(sample["static_move_code_authorized"], False)
        self.assertTrue(real_resolve(sample["ram"])["valid"])
        self.assertEqual(real_classify(sample["ram"])["result"], "wild")
        self.assertIs(a.validate_sample(sample)["ram"], sample["ram"])

    def test_chain_identity_and_outcome_address_mismatches_block(self):
        capture = make_capture(build_ram(), active=True,
                               battle_id=(EFFECT, MAIN, SETUP + 4))
        _assert_blocked(self, "BATTLE_ID_MISMATCH", lambda: a.validate_capture(capture))

        raw = build_ram()
        _write(raw, CORE + b.CORE_CONTEXT_OFFSET, "I", 0)
        capture = make_capture(raw, active=True)
        _assert_blocked(self, "BATTLE_CHAIN", lambda: a.validate_capture(capture))

        capture = make_capture(build_ram())
        _assert_blocked(self, "TORN_SAMPLE", lambda: a.validate_capture(capture))

        real_classify = b.classify_battle_kind
        for field, code in (("main_address", "CLASSIFIER_IDENTITY_MISMATCH"),
                            ("outcome_address", "OUTCOME_ADDRESS_MISMATCH")):
            with self.subTest(field=field):
                def wrong_classifier(ram, _field=field):
                    result = real_classify(ram)
                    result[_field] += 4
                    return result
                with mock.patch.object(b, "classify_battle_kind", new=wrong_classifier):
                    capture = make_capture(build_ram(), active=True)
                    _assert_blocked(self, code, lambda: a.validate_capture(capture))


class AdversarialSafetyTests(unittest.TestCase):
    def _state(self, sampler):
        return (
            sampler.generation, sampler.battle_id, sampler.capture_seq,
            sampler.input_seq, sampler.teardown_complete,
            copy.deepcopy(sampler._final),
        )

    def test_snapshot_ram_subclasses_are_rejected_before_reads(self):
        class RootFlipRam(a.SnapshotRam):
            def __init__(self, raw):
                super().__init__(raw, BASE)
                object.__setattr__(self, "root_reads", 0)

            def bytes(self, address, size):
                if address == b.BATTLE_EFFECT_GLOBAL:
                    object.__setattr__(self, "root_reads", self.root_reads + 1)
                    if self.root_reads == 1:
                        return bytes(size)
                return super().bytes(address, size)

        ram = RootFlipRam(build_ram())
        _assert_blocked(self, "INVALID_RAM",
                        lambda: a.validate_capture(make_capture(ram)))
        self.assertEqual(ram.root_reads, 0)

        class DigestFlipRam(a.SnapshotRam):
            @property
            def sha256(self):
                return OTHER_HASH

        ram = DigestFlipRam(FIELD_RAW, BASE)
        _assert_blocked(self, "INVALID_RAM",
                        lambda: a.validate_capture(make_capture(ram)))

    def test_two_faced_arrival_and_position_mappings_block_before_output(self):
        checked = arrival_record(FIELD_RAW)
        normalized_records = (
            dict(checked, attested=False),
            dict(checked, extra="payload"),
        )
        for normalized in normalized_records:
            with self.subTest(normalized=normalized):
                mapping = TwoFacedMapping(checked, normalized)
                capture = facing_capture()
                capture["arrival_facing"] = mapping
                _assert_blocked(self, "ARRIVAL_FACING_UNPROVEN",
                                lambda: a.validate_capture(capture))
                self.assertEqual(mapping.keys_calls, 1)

        valid = {"zone": 320, "x": 1, "y": 4, "height": 0, "facing": "right"}
        positions = (
            ({"zone": 319, "x": 9, "y": 9, "height": 0, "facing": "down"},
             "ARRIVAL_FACING_MISMATCH"),
            ({"zone": 320, "x": 1, "y": 4, "height": 0, "facing": "down"},
             "ROUTE_FACING_MISMATCH"),
        )
        for normalized, code in positions:
            with self.subTest(normalized=normalized):
                mapping = TwoFacedMapping(valid, normalized)
                capture = facing_capture()
                capture["position"] = mapping
                _assert_blocked(self, code, lambda: a.validate_capture(capture))
                self.assertEqual(mapping.keys_calls, 1)

    def test_two_faced_teardown_blocks_without_any_state_commit(self):
        sampler, final, seq, input_seq = _final_sampler()
        before = self._state(sampler)
        checked = _teardown_record(final, FIELD_RAW, input_seq)
        mapping = TwoFacedMapping(checked, dict(checked, attested=False))
        capture = make_capture(FIELD_RAW, seq=seq, input_seq=input_seq,
                               generation=final["generation"])
        capture["teardown"] = mapping
        _assert_blocked(self, "INVALID_TEARDOWN", lambda: sampler.read(capture))
        self.assertEqual(self._state(sampler), before)
        self.assertEqual(mapping.keys_calls, 1)

    def test_normalized_teardown_attestation_is_required_at_commit(self):
        sampler, final, seq, input_seq = _final_sampler()
        before = self._state(sampler)
        record = _teardown_record(final, FIELD_RAW, input_seq)
        capture = make_capture(FIELD_RAW, seq=seq, input_seq=input_seq,
                               generation=final["generation"], teardown=record)
        original = a._validate_teardown

        def flip_attestation(value):
            normalized = original(value)
            normalized["attested"] = False
            return normalized

        with mock.patch.object(a, "_validate_teardown", new=flip_attestation):
            _assert_blocked(self, "INVALID_TEARDOWN", lambda: sampler.read(capture))
        self.assertEqual(self._state(sampler), before)


class ArrivalFacingTests(unittest.TestCase):
    def test_raw_initial_six_records_survive_normalization_and_consumer(self):
        for key, (source, target, _approach, initial) in RAW_RECORDS.items():
            with self.subTest(key=key):
                sample = a.validate_capture(facing_capture(key=key, seq=7, generation=2))
                fresh = sample["arrival_facing"]
                self.assertEqual(fresh["crossing_key"], key)
                self.assertEqual((fresh["source_exit_dir"], fresh["target_exit_dir"]),
                                 (source, target))
                self.assertEqual(fresh["checkpoint"], "raw_initial")
                self.assertEqual(fresh["stage"], "arrival")
                self.assertEqual(fresh["expected_facing"], initial)
                self.assertIsNone(fresh["script_timing"])
                self.assertEqual((fresh["generation"], fresh["capture_seq"]), (2, 7))
                self.assertEqual(fresh["before_ram_sha256"], sample["ram"].sha256)
                self.assertEqual(fresh["after_ram_sha256"], sample["ram"].sha256)
                self.assertEqual(fresh["before_frame_sha256"], FRAME_HASH)
                self.assertEqual(fresh["after_frame_sha256"], FRAME_HASH)
                self.assertIsNone(sample["position_static"])
                self.assertIs(sample["static_move_code_authorized"], False)
                step = {"crossing_evidence": {
                    "key": key, "facing_source": "raw_initial", "stage": "arrival",
                    "raw_initial_facing": initial, "script_timing": None,
                }}
                self.assertIsNone(wi._Machine._confirm_arrival_facing(
                    SimpleNamespace(sample=sample), step))
                validated = a.validate_sample(sample)
                self.assertIs(validated["ram"], sample["ram"])
                self.assertEqual(validated["arrival_facing"], fresh)

    def test_authorized_post_script_survives_without_using_raw_initial_as_final(self):
        key = (320, 1, 319, 0)
        sample = a.validate_capture(facing_capture(
            key=key, stage="final_return", checkpoint="post_script", expected_facing="up",
            seq=4, generation=3,
        ))
        fresh = sample["arrival_facing"]
        self.assertEqual(fresh["stage"], "final_return")
        timing = fresh["script_timing"]
        self.assertEqual(timing, {
            "authorized": True, "script_id": 9100, "timing": "after_field_init",
            "crossing_key": key, "expected_facing": "up",
        })
        self.assertEqual(fresh["expected_facing"], "up")
        self.assertEqual(sample["position"]["facing"], "up")
        self.assertNotEqual(sample["position"]["facing"], "left")
        self.assertIsNone(sample["position_static"])
        self.assertIs(sample["static_move_code_authorized"], False)
        step = {"crossing_evidence": {
            "key": key, "facing_source": "post_script", "stage": "final_return",
            "raw_initial_facing": "left", "script_timing": copy.deepcopy(timing),
        }}
        self.assertIsNone(wi._Machine._confirm_arrival_facing(
            SimpleNamespace(sample=sample), step))

    def test_normalized_output_matches_shared_freshness_and_stable_identity(self):
        key = (320, 1, 319, 0)
        first_capture = facing_capture(
            key=key, stage="final_return", checkpoint="post_script",
            expected_facing="up", seq=4, generation=3,
        )
        first = a.validate_capture(first_capture)
        first_record = first["arrival_facing"]
        self.assertEqual(set(first_record), set(first_capture["arrival_facing"]))
        self.assertEqual(set(first["evidence"]), set(first_capture["evidence"]))
        self.assertNotIn("identity_digest", first_record)
        self.assertNotIn("capture_digest", first_record)
        checked = shared.validate_capture_freshness(
            first_record, first["ram"].sha256,
            first["evidence"]["before"]["frame_sha256"],
            first["evidence"]["before"]["capture_seq"],
        )
        self.assertEqual(checked, first_record)
        self.assertIsNot(checked, first_record)
        self.assertIsNot(checked["script_timing"], first_record["script_timing"])

        baseline_identity = shared.identity_digest(first_record)
        baseline_capture = shared.capture_digest(first_record)
        identity = shared.facing_identity(first_record)
        for field in shared.FRESH_FIELDS:
            self.assertNotIn(field, identity)
        for field in ("generation", "script_timing", "crossing_key", "stage",
                      "checkpoint", "expected_facing"):
            self.assertEqual(identity[field], first_record[field])
        self.assertIsNot(identity["script_timing"], first_record["script_timing"])
        identity["script_timing"]["script_id"] = 1
        self.assertEqual(first_record["script_timing"]["script_id"], 9100)

        raw = bytearray(FIELD_RAW)
        raw[0] = 1
        evidence = make_evidence(raw, seq=5, input_seq=0)
        for endpoint in ("before", "after"):
            evidence[endpoint]["frame_sha256"] = OTHER_FRAME_HASH
        second_record = arrival_record(
            raw, key=key, stage="final_return", checkpoint="post_script",
            expected_facing="up", seq=5, generation=3, frame_hash=OTHER_FRAME_HASH,
        )
        second_capture = make_capture(
            raw, seq=5, generation=3, evidence=evidence,
            arrival_facing=second_record,
            position={"zone": key[2], "x": 1, "y": 4, "height": 0, "facing": "up"},
        )
        second = a.validate_capture(second_capture)
        second_record = second["arrival_facing"]
        self.assertEqual(shared.validate_capture_freshness(
            second_record, second["ram"].sha256,
            second["evidence"]["before"]["frame_sha256"],
            second["evidence"]["before"]["capture_seq"],
        ), second_record)
        for field in shared.FRESH_FIELDS:
            self.assertNotEqual(first_record[field], second_record[field])
        self.assertEqual(shared.facing_identity(first_record),
                         shared.facing_identity(second_record))
        self.assertEqual(shared.identity_digest(second_record), baseline_identity)
        self.assertNotEqual(shared.capture_digest(second_record), baseline_capture)

    def test_crossing_timing_facing_and_generation_identity_changes_block(self):
        key = (320, 1, 319, 0)
        sample = a.validate_capture(facing_capture(
            key=key, stage="final_return", checkpoint="post_script",
            expected_facing="up", seq=4, generation=3,
        ))
        baseline = shared.identity_digest(sample["arrival_facing"])
        cases = (("crossing", "FACING_ORACLE_MISMATCH"),
                 ("timing", "ARRIVAL_FACING_UNPROVEN"),
                 ("facing", "ARRIVAL_FACING_MISMATCH"),
                 ("generation", "ARRIVAL_FACING_GENERATION"))
        for case, code in cases:
            with self.subTest(case=case):
                changed = dict(sample)
                changed["arrival_facing"] = copy.deepcopy(sample["arrival_facing"])
                changed["position"] = copy.deepcopy(sample["position"])
                record = changed["arrival_facing"]
                if case == "crossing":
                    record["crossing_key"] = DEFAULT_CROSSING
                    record["script_timing"]["crossing_key"] = DEFAULT_CROSSING
                elif case == "timing":
                    record["script_timing"]["timing"] = "before_field_init"
                elif case == "facing":
                    record["expected_facing"] = "down"
                elif case == "generation":
                    record["generation"] = 99
                self.assertNotEqual(shared.identity_digest(record), baseline)
                _assert_blocked(self, code,
                                lambda changed=changed: a.validate_sample(changed))

    def test_missing_or_invalid_post_script_timing_blocks(self):
        key = (320, 1, 319, 0)
        cases = ("missing", "null", "unauthorized", "wrong_timing",
                 "negative_script", "missing_script", "wrong_key")
        for case in cases:
            with self.subTest(case=case):
                capture = facing_capture(key=key, checkpoint="post_script",
                                         expected_facing="up")
                fresh = capture["arrival_facing"]
                if case == "missing":
                    del fresh["script_timing"]
                elif case == "null":
                    fresh["script_timing"] = None
                else:
                    timing = fresh["script_timing"]
                    if case == "unauthorized":
                        timing["authorized"] = False
                    elif case == "wrong_timing":
                        timing["timing"] = "before_field_init"
                    elif case == "negative_script":
                        timing["script_id"] = -1
                    elif case == "missing_script":
                        del timing["script_id"]
                    elif case == "wrong_key":
                        timing["crossing_key"] = DEFAULT_CROSSING
                _assert_blocked(self, "ARRIVAL_FACING_UNPROVEN",
                                lambda capture=capture: a.validate_capture(capture))

    def test_checkpoint_hash_sequence_generation_and_raw_mismatches_block(self):
        cases = (("before_ram_sha256", OTHER_HASH, "ARRIVAL_FACING_HASH_MISMATCH"),
                 ("after_ram_sha256", OTHER_HASH, "ARRIVAL_FACING_HASH_MISMATCH"),
                 ("before_frame_sha256", OTHER_FRAME_HASH, "ARRIVAL_FACING_HASH_MISMATCH"),
                 ("after_frame_sha256", OTHER_FRAME_HASH, "ARRIVAL_FACING_HASH_MISMATCH"),
                 ("capture_seq", 99, "ARRIVAL_FACING_SEQUENCE"),
                 ("generation", 99, "ARRIVAL_FACING_GENERATION"),
                 ("source_exit_dir", 1, "FACING_ORACLE_MISMATCH"),
                 ("target_exit_dir", 0, "RAW_EXIT_DIR_UNSUPPORTED"),
                 ("expected_facing", "left", "ARRIVAL_FACING_MISMATCH"),
                 ("checkpoint", "controller", "ARRIVAL_FACING_UNPROVEN"),
                 ("stage", "unknown", "ARRIVAL_FACING_UNPROVEN"),
                 ("attested", False, "ARRIVAL_FACING_UNPROVEN"))
        for field, value, code in cases:
            with self.subTest(field=field, value=value):
                capture = facing_capture(record_changes={field: value})
                _assert_blocked(self, code,
                                lambda capture=capture: a.validate_capture(capture))

    def test_fresh_ram_mutation_and_stale_checkpoint_do_not_commit_state(self):
        sampler = a.AtomicSampler()
        sampler.read(facing_capture(FIELD_RAW, seq=1, generation=2))
        raw = bytearray(FIELD_RAW)
        capture = facing_capture(raw, seq=2, generation=2)
        raw[0] = 1
        digest = _digest(raw)
        capture["evidence"]["before"]["ram_sha256"] = digest
        capture["evidence"]["after"]["ram_sha256"] = digest
        _assert_blocked(self, "ARRIVAL_FACING_HASH_MISMATCH",
                        lambda: sampler.read(capture))
        self.assertEqual((sampler.generation, sampler.capture_seq), (2, 1))

        capture = facing_capture(FIELD_RAW, seq=2, generation=2,
                                 record_changes={"capture_seq": 1})
        _assert_blocked(self, "ARRIVAL_FACING_SEQUENCE", lambda: sampler.read(capture))
        capture = facing_capture(FIELD_RAW, seq=2, generation=3)
        _assert_blocked(self, "GENERATION_CHANGED", lambda: sampler.read(capture))
        self.assertEqual((sampler.generation, sampler.capture_seq), (2, 1))

    def test_position_contradictions_and_arrival_dir_are_not_facing_evidence(self):
        capture = facing_capture()
        capture["position"]["facing"] = "left"
        _assert_blocked(self, "ROUTE_FACING_MISMATCH",
                        lambda: a.validate_capture(capture))
        capture = facing_capture()
        capture["position"]["zone"] = 319
        _assert_blocked(self, "ARRIVAL_FACING_MISMATCH",
                        lambda: a.validate_capture(capture))
        capture = facing_capture()
        capture["arrival_facing"]["arrival"] = {"dir": 4}
        _assert_blocked(self, "ARRIVAL_FACING_UNPROVEN",
                        lambda: a.validate_capture(capture))

    def test_missing_checkpoint_remains_optional_until_a_crossing_consumes_it(self):
        sample = a.validate_capture(make_capture(FIELD_RAW, arrival_facing=None))
        self.assertIn("arrival_facing", sample)
        self.assertIsNone(sample["arrival_facing"])
        key = DEFAULT_CROSSING
        step = {"crossing_evidence": {
            "key": key, "facing_source": "raw_initial",
            "raw_initial_facing": "right", "script_timing": None,
        }}
        with self.assertRaises(wi.IterationBlocked) as caught:
            wi._Machine._confirm_arrival_facing(SimpleNamespace(sample=sample), step)
        self.assertEqual(caught.exception.code, "ARRIVAL_FACING_UNPROVEN")

    def test_static_move_fields_stay_disabled(self):
        sample = a.validate_capture(make_capture(FIELD_RAW))
        self.assertIsNone(sample["position_static"])
        self.assertIs(sample["static_move_code_authorized"], False)
        for field in FIXED_SAMPLE_FIELDS:
            with self.subTest(field=field):
                capture = facing_capture(**{field: True})
                _assert_blocked(self, "STATIC_MOVE_UNAUTHORIZED",
                                lambda capture=capture: a.validate_capture(capture))


class AtomicSamplerTests(unittest.TestCase):
    def test_capture_input_and_generation_sequences_fail_without_commit(self):
        sampler = a.AtomicSampler()
        first = sampler.read(make_capture(FIELD_RAW, seq=5, input_seq=4, generation=2))
        self.assertEqual(first["generation"], 2)
        _assert_blocked(self, "CAPTURE_SEQUENCE", lambda: sampler.read(
            make_capture(FIELD_RAW, seq=5, input_seq=4, generation=2)))
        _assert_blocked(self, "INPUT_SEQUENCE", lambda: sampler.read(
            make_capture(FIELD_RAW, seq=6, input_seq=3, generation=2)))
        _assert_blocked(self, "GENERATION_CHANGED", lambda: sampler.read(
            make_capture(FIELD_RAW, seq=6, input_seq=4, generation=3)))
        self.assertEqual((sampler.generation, sampler.capture_seq, sampler.input_seq),
                         (2, 5, 4))
        accepted = sampler.read(make_capture(FIELD_RAW, seq=6, input_seq=4, generation=2))
        self.assertEqual(accepted["generation"], 2)

    def test_one_final_hash_bound_teardown_increments_generation_once(self):
        sampler = a.AtomicSampler()
        sampler.read(make_capture(build_ram(), active=True, seq=1,
                                  input_seq=0, generation=4))
        final = sampler.read(make_capture(build_ram(final=True), active=True, seq=2,
                                         input_seq=1, generation=4))
        self.assertEqual(b.classify_battle_kind(final["ram"])["outcome_status"], "final")
        after = FIELD_RAW
        record = _teardown_record(final, after, 2)
        exited = sampler.read(make_capture(after, seq=3, input_seq=2,
                                          generation=4, teardown=record))
        self.assertEqual(exited["generation"], 5)
        self.assertIsNone(exited["battle_id"])
        self.assertIs(exited["paused"], True)
        self.assertIs(exited["torn"], False)
        self.assertEqual(exited["teardown"]["generation"], 4)
        self.assertEqual(exited["teardown"]["battle_id"], BATTLE_ID)
        self.assertIs(exited["teardown"]["attested"], True)
        self.assertEqual(sampler.generation, 5)
        self.assertTrue(sampler.teardown_complete)
        self.assertEqual(a.validate_sample(exited)["generation"], 5)

        post = sampler.read(make_capture(FIELD_RAW, seq=4, input_seq=2, generation=5))
        self.assertEqual(post["generation"], 5)
        self.assertIsNone(post["teardown"])
        self.assertEqual(sampler.generation, 5)

    def test_missing_teardown_or_final_evidence_blocks_exit(self):
        sampler, final, seq, input_seq = _final_sampler()
        capture = make_capture(FIELD_RAW, seq=seq, input_seq=input_seq,
                               generation=final["generation"])
        _assert_blocked(self, "MISSING_TEARDOWN", lambda: sampler.read(capture))
        self.assertEqual(sampler.generation, 4)
        self.assertFalse(sampler.teardown_complete)

        sampler = a.AtomicSampler()
        pending = sampler.read(make_capture(build_ram(), active=True, seq=1,
                                           input_seq=0, generation=4))
        after = FIELD_RAW
        record = _teardown_record(pending, after, 1)
        capture = make_capture(after, seq=2, input_seq=1, generation=4, teardown=record)
        _assert_blocked(self, "FINAL_EVIDENCE_REQUIRED", lambda: sampler.read(capture))
        self.assertEqual(sampler.generation, 4)
        self.assertFalse(sampler.teardown_complete)

    def test_double_teardown_and_new_encounter_block(self):
        sampler, exited, after, record, seq, input_seq = _complete_teardown()
        capture = make_capture(after, seq=seq, input_seq=input_seq,
                               generation=exited["generation"], teardown=record)
        _assert_blocked(self, "DOUBLE_TEARDOWN", lambda: sampler.read(capture))
        self.assertEqual(sampler.generation, 5)
        capture = make_capture(build_ram(), active=True, seq=seq,
                               input_seq=input_seq, generation=5)
        _assert_blocked(self, "ENCOUNTER_AFTER_TEARDOWN", lambda: sampler.read(capture))
        self.assertEqual(sampler.generation, 5)
        self.assertTrue(sampler.teardown_complete)

    def test_reset_load_state_human_or_external_input_cannot_count_teardown(self):
        cases = (("reset", True, "INVALIDATED_CAPTURE"),
                 ("loadState", True, "INVALIDATED_CAPTURE"),
                 ("human_input", ["A"], "HUMAN_INPUT"),
                 ("external_input", ["external"], "EXTERNAL_INPUT"))
        for field, value, code in cases:
            with self.subTest(field=field):
                sampler, final, seq, input_seq = _final_sampler()
                after = FIELD_RAW
                record = _teardown_record(final, after, input_seq)
                capture = make_capture(after, seq=seq, input_seq=input_seq,
                                       generation=4, teardown=record)
                capture["evidence"][field] = value
                _assert_blocked(self, code, lambda sampler=sampler, capture=capture:
                                sampler.read(capture))
                self.assertEqual(sampler.generation, 4)
                self.assertFalse(sampler.teardown_complete)

    def test_every_teardown_binding_field_is_checked(self):
        cases = (("before_ram_sha256", OTHER_HASH),
                 ("after_ram_sha256", OTHER_HASH),
                 ("before_frame_sha256", OTHER_FRAME_HASH),
                 ("after_frame_sha256", OTHER_FRAME_HASH),
                 ("outcome_raw", struct.pack("<I", 0)),
                 ("handler", b.BTL_SERVER_STEP_SEND_WILD_LOSE_OR_DRAW),
                 ("battle_id", (EFFECT, MAIN, SETUP + 4)),
                 ("generation", 3), ("input_seq", 999))
        for field, value in cases:
            with self.subTest(field=field):
                sampler, final, seq, input_seq = _final_sampler()
                after = FIELD_RAW
                record = _teardown_record(final, after, input_seq, **{field: value})
                capture = make_capture(after, seq=seq, input_seq=input_seq,
                                       generation=4, teardown=record)
                _assert_blocked(self, "TEARDOWN_MISMATCH",
                                lambda sampler=sampler, capture=capture: sampler.read(capture))
                self.assertEqual(sampler.generation, 4)
                self.assertFalse(sampler.teardown_complete)

    def test_malformed_teardown_outcome_handler_hash_and_attestation_block(self):
        cases = (("outcome_raw", b"\x01\x00\x00", "INVALID_TEARDOWN"),
                 ("handler", b.BTL_SERVER_STEP_SELECT_COMMANDS, "INVALID_TEARDOWN"),
                 ("before_ram_sha256", "bad", "INVALID_HASH"),
                 ("attested", False, "INVALID_TEARDOWN"))
        for field, value, code in cases:
            with self.subTest(field=field):
                sampler, final, seq, input_seq = _final_sampler()
                after = FIELD_RAW
                record = _teardown_record(final, after, input_seq, **{field: value})
                capture = make_capture(after, seq=seq, input_seq=input_seq,
                                       generation=4, teardown=record)
                _assert_blocked(self, code,
                                lambda sampler=sampler, capture=capture: sampler.read(capture))
                self.assertEqual(sampler.generation, 4)

    def test_final_evidence_cannot_regress_before_teardown(self):
        sampler, final, seq, input_seq = _final_sampler()
        capture = make_capture(build_ram(), active=True, seq=seq,
                               input_seq=input_seq, generation=4)
        _assert_blocked(self, "FINAL_EVIDENCE_REGRESSION", lambda: sampler.read(capture))
        self.assertEqual(sampler.generation, 4)
        self.assertFalse(sampler.teardown_complete)


if __name__ == "__main__":
    unittest.main()
