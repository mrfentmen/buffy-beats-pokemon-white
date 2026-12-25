import copy
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
sys.path.insert(0, os.path.join(HERE, "agent"))
import w5facing

RAM_A = "11" * 32
RAM_B = "22" * 32
FRAME_A = "aa" * 32
FRAME_B = "bb" * 32


def _v2_digest(canonical):
    payload = json.dumps(
        canonical, ensure_ascii=False, allow_nan=False,
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(b"w5facing-canonical-v2\0" + payload).hexdigest()


def make_record():
    return {
        "capture_seq": 7,
        "before_ram_sha256": RAM_A,
        "after_ram_sha256": RAM_A,
        "before_frame_sha256": FRAME_A,
        "after_frame_sha256": FRAME_A,
        "generation": {"battle": 3, "chain": ["a", {"x": 1}]},
        "script_timing": {"frames": 12, "nested": {"pause": 2}},
        "crossing": {"zone": 319, "connect": 0, "exit": 1},
        "facing": "left",
        "extra": {"blob": b"\x00\xff", "label": "é"},
    }


class FacingContractTests(unittest.TestCase):
    def test_fresh_fields_and_identity_deep_copy(self):
        self.assertEqual(w5facing.FRESH_FIELDS, (
            "capture_seq",
            "before_ram_sha256",
            "after_ram_sha256",
            "before_frame_sha256",
            "after_frame_sha256",
        ))
        record = make_record()
        identity = w5facing.facing_identity(record)
        for field in w5facing.FRESH_FIELDS:
            self.assertNotIn(field, identity)
        for field in ("generation", "script_timing", "crossing", "facing", "extra"):
            self.assertIn(field, identity)
        self.assertIsNot(identity["generation"], record["generation"])
        self.assertIsNot(identity["script_timing"], record["script_timing"])
        identity["generation"]["chain"][1]["x"] = 99
        identity["script_timing"]["nested"]["pause"] = 99
        self.assertEqual(record["generation"]["chain"][1]["x"], 1)
        self.assertEqual(record["script_timing"]["nested"]["pause"], 2)

    def test_freshness_accepts_exact_sample_and_deep_copies_full_record(self):
        record = make_record()
        result = w5facing.validate_capture_freshness(record, RAM_A, FRAME_A, 7)
        self.assertEqual(result, record)
        self.assertIsNot(result, record)
        self.assertIsNot(result["generation"], record["generation"])
        for field in w5facing.FRESH_FIELDS:
            self.assertIn(field, result)
        result["generation"]["chain"][1]["x"] = 100
        result["capture_seq"] = 100
        self.assertEqual(record["generation"]["chain"][1]["x"], 1)
        self.assertEqual(record["capture_seq"], 7)

    def test_identity_ignores_fresh_fields_but_capture_digest_journals_them(self):
        record = make_record()
        identity = w5facing.identity_digest(record)
        capture = w5facing.capture_digest(record)
        for field in w5facing.FRESH_FIELDS:
            with self.subTest(field=field):
                changed = copy.deepcopy(record)
                if field == "capture_seq":
                    changed[field] = 8
                elif "ram" in field:
                    changed[field] = RAM_B
                else:
                    changed[field] = FRAME_B
                self.assertEqual(w5facing.identity_digest(changed), identity)
                self.assertNotEqual(w5facing.capture_digest(changed), capture)

        changed = copy.deepcopy(record)
        changed["capture_seq"] = 99
        changed["before_ram_sha256"] = RAM_B
        changed["after_ram_sha256"] = RAM_B
        changed["before_frame_sha256"] = FRAME_B
        changed["after_frame_sha256"] = FRAME_B
        self.assertEqual(w5facing.identity_digest(changed), identity)
        self.assertNotEqual(w5facing.capture_digest(changed), capture)

    def test_identity_changes_for_crossing_timing_facing_and_generation(self):
        record = make_record()
        baseline = w5facing.identity_digest(record)
        mutations = (
            ("crossing", {"zone": 320, "connect": 0, "exit": 1}),
            ("script_timing", {"frames": 13, "nested": {"pause": 2}}),
            ("facing", "right"),
            ("generation", {"battle": 4, "chain": ["a", {"x": 1}]}),
        )
        for field, value in mutations:
            with self.subTest(field=field):
                changed = copy.deepcopy(record)
                changed[field] = value
                self.assertNotEqual(w5facing.identity_digest(changed), baseline)
        changed = copy.deepcopy(record)
        changed["script_timing"]["nested"]["pause"] = 3
        self.assertNotEqual(w5facing.identity_digest(changed), baseline)

    def test_every_fresh_field_mismatch_is_rejected(self):
        record = make_record()
        for field in w5facing.FRESH_FIELDS:
            with self.subTest(field=field):
                changed = copy.deepcopy(record)
                if field == "capture_seq":
                    changed[field] = 8
                elif "ram" in field:
                    changed[field] = RAM_B
                else:
                    changed[field] = FRAME_B
                with self.assertRaises(ValueError):
                    w5facing.validate_capture_freshness(changed, RAM_A, FRAME_A, 7)

    def test_current_sample_mismatches_are_rejected(self):
        record = make_record()
        for args in ((RAM_B, FRAME_A, 7), (RAM_A, FRAME_B, 7), (RAM_A, FRAME_A, 8)):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    w5facing.validate_capture_freshness(record, *args)

    def test_missing_fields_and_schema_aliases_are_rejected(self):
        record = make_record()
        for field in w5facing.FRESH_FIELDS:
            with self.subTest(field=field):
                changed = copy.deepcopy(record)
                del changed[field]
                with self.assertRaises(ValueError):
                    w5facing.validate_capture_freshness(changed, RAM_A, FRAME_A, 7)
        aliased = copy.deepcopy(record)
        del aliased["capture_seq"]
        aliased["seq"] = 7
        with self.assertRaises(ValueError):
            w5facing.validate_capture_freshness(aliased, RAM_A, FRAME_A, 7)

    def test_capture_seq_must_be_an_integer_not_bool_or_float(self):
        record = make_record()
        for value in (True, 7.0, "7", None):
            with self.subTest(record_value=value):
                changed = copy.deepcopy(record)
                changed["capture_seq"] = value
                with self.assertRaises(ValueError):
                    w5facing.validate_capture_freshness(changed, RAM_A, FRAME_A, 7)
        for value in (True, 7.0, "7", None):
            with self.subTest(current_value=value):
                with self.assertRaises(ValueError):
                    w5facing.validate_capture_freshness(record, RAM_A, FRAME_A, value)

    def test_null_hash_values_are_rejected(self):
        record = make_record()
        for field in w5facing.FRESH_FIELDS[1:]:
            with self.subTest(field=field):
                changed = copy.deepcopy(record)
                changed[field] = None
                with self.assertRaises(ValueError):
                    w5facing.validate_capture_freshness(changed, RAM_A, FRAME_A, 7)

    def test_canonical_capture_digest_bytes_order_and_unicode(self):
        first = {"z": b"\x00\xff", "a": "é", "nested": {"b": b"\x01", "a": 2}}
        second = {"nested": {"a": 2, "b": b"\x01"}, "a": "é", "z": b"\x00\xff"}
        canonical = ["dict", [
            [["str", "a"], ["str", "é"]],
            [["str", "nested"], ["dict", [
                [["str", "a"], ["int", 2]],
                [["str", "b"], ["bytes", "01"]],
            ]]],
            [["str", "z"], ["bytes", "00ff"]],
        ]]
        expected = _v2_digest(canonical)
        self.assertEqual(w5facing.capture_digest(first), expected)
        self.assertEqual(w5facing.capture_digest(second), expected)

    def test_canonical_identity_and_capture_digests_have_exact_scope(self):
        record = {
            "capture_seq": 4,
            "before_ram_sha256": "r",
            "after_ram_sha256": "r",
            "before_frame_sha256": "f",
            "after_frame_sha256": "f",
            "z": b"\x00\xff",
            "a": "é",
        }
        identity_canonical = ["dict", [
            [["str", "a"], ["str", "é"]],
            [["str", "z"], ["bytes", "00ff"]],
        ]]
        capture_canonical = ["dict", [
            [["str", "a"], ["str", "é"]],
            [["str", "after_frame_sha256"], ["str", "f"]],
            [["str", "after_ram_sha256"], ["str", "r"]],
            [["str", "before_frame_sha256"], ["str", "f"]],
            [["str", "before_ram_sha256"], ["str", "r"]],
            [["str", "capture_seq"], ["int", 4]],
            [["str", "z"], ["bytes", "00ff"]],
        ]]
        self.assertEqual(
            w5facing.identity_digest(record),
            _v2_digest(identity_canonical),
        )
        self.assertEqual(
            w5facing.capture_digest(record),
            _v2_digest(capture_canonical),
        )

    def test_canonical_type_tags_prevent_value_and_key_collisions(self):
        pairs = (
            ({"payload": b"\x00\xff"}, {"payload": "00ff"}),
            ({"payload": bytearray(b"\x00\xff")}, {"payload": "00ff"}),
            ({b"\x00\xff": 1}, {"00ff": 1}),
        )
        for left, right in pairs:
            for digest in (w5facing.identity_digest, w5facing.capture_digest):
                with self.subTest(digest=digest.__name__, left=left, right=right):
                    self.assertNotEqual(digest(left), digest(right))

    def test_canonical_type_tags_reject_lookalikes_and_version_domain(self):
        pairs = (
            ({"payload": b"\x00\xff"}, {"payload": ["bytes", "00ff"]}),
            ({"payload": b"\x00\xff"}, {"payload": {"bytes": "00ff"}}),
            ({"payload": ["str", "00ff"]}, {"payload": "00ff"}),
        )
        for left, right in pairs:
            with self.subTest(left=left, right=right):
                self.assertNotEqual(w5facing.identity_digest(left),
                                    w5facing.identity_digest(right))
                self.assertNotEqual(w5facing.capture_digest(left),
                                    w5facing.capture_digest(right))

        record = {"a": 1}
        canonical = ["dict", [[["str", "a"], ["int", 1]]]]
        self.assertEqual(w5facing.capture_digest(record), _v2_digest(canonical))
        legacy = hashlib.sha256(b'{"a":1}').hexdigest()
        self.assertNotEqual(w5facing.capture_digest(record), legacy)

    def test_cross_owner_same_order_list_tuple_equivalence(self):
        list_record = make_record()
        tuple_record = copy.deepcopy(list_record)
        list_record["crossing"]["path"] = [1, {"step": [2, 3]}]
        tuple_record["crossing"]["path"] = (1, {"step": (2, 3)})

        list_identity = w5facing.facing_identity(list_record)
        tuple_identity = w5facing.facing_identity(tuple_record)
        self.assertEqual(list_identity, tuple_identity)
        self.assertIsInstance(list_identity["crossing"]["path"], tuple)
        self.assertIsInstance(list_identity["crossing"]["path"][1]["step"], tuple)
        self.assertIsInstance(list_record["crossing"]["path"], list)
        self.assertIsInstance(tuple_record["crossing"]["path"], tuple)
        self.assertEqual(
            w5facing.identity_digest(list_record),
            w5facing.identity_digest(tuple_record),
        )
        self.assertEqual(
            w5facing.capture_digest(list_record),
            w5facing.capture_digest(tuple_record),
        )

        # The normalization boundary does not change freshness copies.
        validated_list = w5facing.validate_capture_freshness(list_record, RAM_A, FRAME_A, 7)
        validated_tuple = w5facing.validate_capture_freshness(tuple_record, RAM_A, FRAME_A, 7)
        self.assertIsInstance(validated_list["crossing"]["path"], list)
        self.assertIsInstance(validated_tuple["crossing"]["path"], tuple)

    def test_cross_owner_order_rotation_remains_different(self):
        first = make_record()
        second = copy.deepcopy(first)
        first["crossing"]["path"] = [1, 2, 3]
        second["crossing"]["path"] = (2, 3, 1)
        first_identity = w5facing.facing_identity(first)
        second_identity = w5facing.facing_identity(second)
        self.assertEqual(first_identity["crossing"]["path"], (1, 2, 3))
        self.assertEqual(second_identity["crossing"]["path"], (2, 3, 1))
        self.assertNotEqual(first_identity, second_identity)
        self.assertNotEqual(
            w5facing.identity_digest(first),
            w5facing.identity_digest(second),
        )
        self.assertNotEqual(
            w5facing.capture_digest(first),
            w5facing.capture_digest(second),
        )

    def test_nested_containers_bytes_and_digest_scope_are_consistent(self):
        list_record = make_record()
        tuple_record = copy.deepcopy(list_record)
        list_record["extra"]["nested"] = [
            {"blob": b"\x00\xff", "values": [1, (2, 3)]}
        ]
        tuple_record["extra"]["nested"] = (
            {"blob": b"\x00\xff", "values": (1, (2, 3))},
        )
        list_identity = w5facing.facing_identity(list_record)
        tuple_identity = w5facing.facing_identity(tuple_record)
        self.assertEqual(list_identity, tuple_identity)
        normalized = list_identity["extra"]["nested"]
        self.assertIsInstance(normalized, tuple)
        self.assertIsInstance(normalized[0]["values"], tuple)
        self.assertIsInstance(normalized[0]["values"][1], tuple)
        self.assertIsInstance(normalized[0]["blob"], bytes)
        self.assertEqual(normalized[0]["blob"], b"\x00\xff")
        self.assertEqual(
            w5facing.identity_digest(list_record),
            w5facing.identity_digest(tuple_record),
        )
        self.assertEqual(
            w5facing.capture_digest(list_record),
            w5facing.capture_digest(tuple_record),
        )

        changed_seq = copy.deepcopy(tuple_record)
        changed_seq["capture_seq"] = 8
        self.assertEqual(
            w5facing.identity_digest(changed_seq),
            w5facing.identity_digest(tuple_record),
        )
        self.assertNotEqual(
            w5facing.capture_digest(changed_seq),
            w5facing.capture_digest(tuple_record),
        )
        changed_bytes = copy.deepcopy(tuple_record)
        changed_bytes["extra"]["nested"][0]["blob"] = b"\x00\xfe"
        self.assertNotEqual(
            w5facing.identity_digest(changed_bytes),
            w5facing.identity_digest(tuple_record),
        )
        self.assertNotEqual(
            w5facing.capture_digest(changed_bytes),
            w5facing.capture_digest(tuple_record),
        )


if __name__ == "__main__":
    unittest.main()
