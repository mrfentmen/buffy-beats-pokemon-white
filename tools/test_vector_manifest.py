"""Offline validator tests for evidence/w5iteration-vector-manifest.json.

Hardening over the prefix-plus-existence validator (swarm-test-audit turn 12
finding #5):

* Cited test names resolve through AST parsing of the cited file (module-level
  and class-body function defs), not a ``test_`` prefix plus file existence.
  AST resolution proves the name exists in this snapshot; it does not prove
  the test passes or asserts what the record's scope claims.
* Every captured artifact and every companion in ``related_source_paths`` is
  hash/byte verified, not only the first.
* A canonical ID registry pins each record's (vector, section, class, mocked)
  tuple, so coordinated section/class/mocked=false/live-status relabeling
  cannot launder mocked evidence into public_report or live_verified.

Trust limit: CANONICAL_RECORDS is the smallest local deterministic registry.
It makes any relabeling fail closed unless this test file is edited in the
same change; it is not a signature and cannot defend against co-editing of
both files. It pins existing classifications only and invents no live
evidence. The manifest keeps zero live_proof=true records and four
unverified gates.
"""
import ast
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402

MANIFEST_PATH = Path(ROOT) / "evidence" / "w5iteration-vector-manifest.json"
VECTOR_NAMES = frozenset((
    "atomic_snapshots",
    "battle_generations_teardown",
    "bidirectional_routing",
    "fight_input",
    "nurse_context",
))
GATE_NAMES = frozenset((
    "live_atomicity",
    "production_fight",
    "live_round_trip",
    "nurse_acceptance",
))
SECTION_CLASSES = {
    "captured_evidence": "captured_artifact",
    "reported_evidence": "public_report",
    "offline_evidence": "offline_test",
    "mocked_contracts": "mocked_contract",
}
LIVE_LABELS = frozenset((
    "live",
    "live_proof",
    "live_verified",
    "verified_live",
    "production_live",
    "production_verified",
    "captured_live",
))

# Canonical id -> (vector, section, evidence_class, mocked). See module
# docstring for the trust limit: local, deterministic, not a signature.
CANONICAL_RECORDS = {
    'historical-route2-ram-dump': ('atomic_snapshots', 'captured_evidence', 'captured_artifact', False),
    'atomic-requirements-public-report': ('atomic_snapshots', 'reported_evidence', 'public_report', False),
    'mocked-atomic-classifier-binding': ('atomic_snapshots', 'mocked_contracts', 'mocked_contract', True),
    'mocked-torn-sample-rejection': ('atomic_snapshots', 'mocked_contracts', 'mocked_contract', True),
    'mocked-chain-identity-rejection': ('atomic_snapshots', 'mocked_contracts', 'mocked_contract', True),
    'battle-chain-public-report': ('battle_generations_teardown', 'reported_evidence', 'public_report', False),
    'mocked-generation-change-guard': ('battle_generations_teardown', 'mocked_contracts', 'mocked_contract', True),
    'mocked-teardown-attestation-guard': ('battle_generations_teardown', 'mocked_contracts', 'mocked_contract', True),
    'mocked-double-generation-guard': ('battle_generations_teardown', 'mocked_contracts', 'mocked_contract', True),
    'mocked-pending-final-guard': ('battle_generations_teardown', 'mocked_contracts', 'mocked_contract', True),
    'historical-one-way-zone-report': ('bidirectional_routing', 'reported_evidence', 'public_report', False),
    'offline-319-320-round-trip-geometry': ('bidirectional_routing', 'offline_evidence', 'offline_test', False),
    'offline-bidirectional-rom-approaches': ('bidirectional_routing', 'offline_evidence', 'offline_test', False),
    'offline-398-reverse-vector': ('bidirectional_routing', 'offline_evidence', 'offline_test', False),
    'mocked-route-zone-guard': ('bidirectional_routing', 'mocked_contracts', 'mocked_contract', True),
    'mocked-missing-route-guard': ('bidirectional_routing', 'mocked_contracts', 'mocked_contract', True),
    'mocked-route-adapter-contract': ('bidirectional_routing', 'mocked_contracts', 'mocked_contract', True),
    'fight-current-public-status': ('fight_input', 'reported_evidence', 'public_report', False),
    'mocked-fight-disabled-guard': ('fight_input', 'mocked_contracts', 'mocked_contract', True),
    'mocked-fight-screen-guard': ('fight_input', 'mocked_contracts', 'mocked_contract', True),
    'mocked-fight-readiness-guard': ('fight_input', 'mocked_contracts', 'mocked_contract', True),
    'mocked-fight-input-count': ('fight_input', 'mocked_contracts', 'mocked_contract', True),
    'mocked-attack-run-disabled': ('fight_input', 'mocked_contracts', 'mocked_contract', True),
    'historical-nurse-interaction-report': ('nurse_context', 'reported_evidence', 'public_report', False),
    'nurse-offline-public-limit': ('nurse_context', 'reported_evidence', 'public_report', False),
    'offline-nurse-heal-chain': ('nurse_context', 'offline_evidence', 'offline_test', False),
    'offline-nurse-profile-gate': ('nurse_context', 'offline_evidence', 'offline_test', False),
    'offline-nurse-arrival-geometry': ('nurse_context', 'offline_evidence', 'offline_test', False),
    'mocked-nurse-context-guard': ('nurse_context', 'mocked_contracts', 'mocked_contract', True),
    'mocked-nurse-profile-guard': ('nurse_context', 'mocked_contracts', 'mocked_contract', True),
    'mocked-nurse-script-guard': ('nurse_context', 'mocked_contracts', 'mocked_contract', True),
    'mocked-nurse-yes-guard': ('nurse_context', 'mocked_contracts', 'mocked_contract', True),
    'mocked-nurse-adapter-guard': ('nurse_context', 'mocked_contracts', 'mocked_contract', True),
}


class ManifestError(ValueError):
    pass


def load_manifest():
    with MANIFEST_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def _require(condition, message):
    if not condition:
        raise ManifestError(message)


def _walk_dicts(value, path="$"):
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            yield from _walk_dicts(child, "%s.%s" % (path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_dicts(child, "%s[%d]" % (path, index))


def _live_label(value):
    if not isinstance(value, str):
        return False
    normalized = value.strip().lower().replace("-", "_").replace(" ", "_")
    return normalized in LIVE_LABELS


def _check_source_path(path):
    _require(isinstance(path, str) and bool(path), "empty source path")
    candidate = Path(path)
    _require(not candidate.is_absolute() and ".." not in candidate.parts,
             "source path must be repository-relative: %s" % path)


def iter_source_paths(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "source_path":
                yield child
            elif key in ("source_paths", "related_source_paths"):
                for path in child:
                    yield path
            else:
                yield from iter_source_paths(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_source_paths(child)


def iter_records(manifest):
    for vector_name, vector in manifest["vectors"].items():
        for section in SECTION_CLASSES:
            for record in vector[section]:
                yield vector_name, section, record


def first_mocked(manifest):
    for vector_name, vector in manifest["vectors"].items():
        if vector["mocked_contracts"]:
            return vector_name, vector["mocked_contracts"][0]
    raise ManifestError("no mocked contract available for mutation test")


_AST_CACHE = {}


def _test_names_in_file(path):
    """Module-level and class-body function names via AST; None if unreadable."""
    key = str(path)
    if key not in _AST_CACHE:
        try:
            tree = ast.parse(Path(path).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            _AST_CACHE[key] = None
        else:
            names = set()
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.add(node.name)
                elif isinstance(node, ast.ClassDef):
                    for child in node.body:
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            names.add(child.name)
            _AST_CACHE[key] = names
    return _AST_CACHE[key]


def _resolve_test_name(root, source_path, test_name):
    names = _test_names_in_file(Path(root) / source_path)
    return names is not None and test_name in names


def _verify_captured_artifact(root, record, path):
    """Hash/byte-verify the artifact and every companion, not only the first."""
    source = Path(root) / record["source_path"]
    _require(source.is_file(), "%s: artifact missing %s" % (path, record["source_path"]))
    raw = source.read_bytes()
    _require(len(raw) == record["bytes"], "%s: artifact byte count mismatch" % path)
    _require(hashlib.sha256(raw).hexdigest() == record["sha256"],
             "%s: artifact sha256 mismatch" % path)
    companions = record.get("related_source_paths")
    _require(isinstance(companions, list) and companions,
             "%s: captured artifact needs companion paths" % path)
    for companion_path in companions:
        _check_source_path(companion_path)
        companion_file = Path(root) / companion_path
        _require(companion_file.is_file(),
                 "%s: companion missing %s" % (path, companion_path))
        try:
            with companion_file.open(encoding="utf-8") as handle:
                companion = json.load(handle)
        except (OSError, ValueError) as exc:
            raise ManifestError("%s: companion unreadable %s: %s" %
                                (path, companion_path, exc)) from exc
        _require(isinstance(companion, dict)
                 and companion.get("sha256") == record["sha256"]
                 and companion.get("bytes") == record["bytes"],
                 "%s: companion hash/bytes mismatch %s" % (path, companion_path))


def validate_manifest(manifest, root=ROOT):
    """Validate schema, citations, artifacts, and fail closed on live claims."""
    _require(isinstance(manifest, dict), "manifest must be an object")
    for key in ("manifest_version", "scope", "production_input", "readiness_claims",
                "required_gates", "vectors"):
        _require(key in manifest, "missing top-level key %s" % key)
    _require(manifest["manifest_version"] == 1, "unsupported manifest version")
    _require(manifest["readiness_claims"] == [], "readiness claims are forbidden")

    production = manifest["production_input"]
    _require(isinstance(production, dict), "production_input must be an object")
    _require(production.get("status") == "disabled", "production input must be disabled")
    _require(production.get("enabled") is False, "production input must be disabled")
    _require(production.get("fail_closed") is True, "production input must fail closed")

    gates = manifest["required_gates"]
    _require(isinstance(gates, dict) and set(gates) == GATE_NAMES,
             "required gate set mismatch")
    for name in sorted(GATE_NAMES):
        gate = gates[name]
        _require(isinstance(gate, dict), "gate %s must be an object" % name)
        _require(gate.get("status") == "unverified", "gate %s must be unverified" % name)
        _require(gate.get("live_proof") is False, "gate %s claims live proof" % name)
        _require(gate.get("fail_closed") is True, "gate %s must fail closed" % name)
        _require(gate.get("production_input") == "disabled",
                 "gate %s must keep input disabled" % name)
        _require(isinstance(gate.get("required_evidence"), str)
                 and bool(gate["required_evidence"].strip()),
                 "gate %s needs required evidence" % name)
        _require(isinstance(gate.get("source_paths"), list)
                 and bool(gate["source_paths"]),
                 "gate %s needs source paths" % name)

    vectors = manifest["vectors"]
    _require(isinstance(vectors, dict) and set(vectors) == VECTOR_NAMES,
             "vector category set mismatch")
    ids = set()
    for vector_name in sorted(VECTOR_NAMES):
        vector = vectors[vector_name]
        _require(isinstance(vector, dict), "vector %s must be an object" % vector_name)
        _require(isinstance(vector.get("gate_ids"), list)
                 and set(vector["gate_ids"]) <= GATE_NAMES,
                 "vector %s has unknown gates" % vector_name)
        for section, expected_class in SECTION_CLASSES.items():
            records = vector.get(section)
            _require(isinstance(records, list), "%s.%s must be a list" %
                     (vector_name, section))
            for index, record in enumerate(records):
                path = "%s.%s[%d]" % (vector_name, section, index)
                _require(isinstance(record, dict), "%s must be an object" % path)
                for field in ("id", "evidence_class", "source_path", "locator",
                              "scope", "live_proof", "mocked"):
                    _require(field in record, "%s missing %s" % (path, field))
                _require(record["evidence_class"] == expected_class,
                         "%s has wrong evidence class" % path)
                _require(record["mocked"] is (expected_class == "mocked_contract"),
                         "%s has wrong mocked marker" % path)
                _require(record["live_proof"] is False,
                         "%s claims current live proof" % path)
                _require(isinstance(record["id"], str) and record["id"],
                         "%s needs an id" % path)
                _require(record["id"] not in ids, "duplicate evidence id %s" %
                         record["id"])
                ids.add(record["id"])
                canonical = CANONICAL_RECORDS.get(record["id"])
                _require(canonical is not None,
                         "%s: unregistered evidence id %s" % (path, record["id"]))
                _require(canonical == (vector_name, section, expected_class,
                                       record["mocked"]),
                         "%s: id %s relabeled from canonical %r" %
                         (path, record["id"], canonical))
                _check_source_path(record["source_path"])
                if expected_class in ("offline_test", "mocked_contract"):
                    _require(isinstance(record.get("test_name"), str)
                             and record["test_name"].startswith("test_"),
                             "%s needs a public test name" % path)
                    _require(_resolve_test_name(root, record["source_path"],
                                                record["test_name"]),
                             "%s: cited test %s not resolved via AST in %s" %
                             (path, record["test_name"], record["source_path"]))
                if expected_class == "captured_artifact":
                    _require(isinstance(record.get("sha256"), str)
                             and len(record["sha256"]) == 64,
                             "%s needs a sha256" % path)
                    _require(type(record.get("bytes")) is int
                             and record["bytes"] >= 0,
                             "%s needs a byte count" % path)
                    _verify_captured_artifact(root, record, path)
    _require(ids == set(CANONICAL_RECORDS),
             "manifest/registry id set mismatch: missing %s, unregistered %s" %
             (sorted(set(CANONICAL_RECORDS) - ids), sorted(ids - set(CANONICAL_RECORDS))))

    # Check nested fields too, so moving or relabeling a mocked record cannot
    # bypass the section checks above.
    for path, obj in _walk_dicts(manifest):
        is_mocked = obj.get("evidence_class") == "mocked_contract" or obj.get("mocked") is True
        if is_mocked:
            _require(obj.get("evidence_class") == "mocked_contract"
                     and obj.get("mocked") is True,
                     "%s: mocked field mislabeled" % path)
            _require(obj.get("live_proof") is False,
                     "%s: mocked field mislabeled as live proof" % path)
            for key, value in obj.items():
                if key in ("id", "source_path", "locator", "test_name", "scope"):
                    continue
                _require(not _live_label(value),
                         "%s.%s: mocked field has live status" % (path, key))
        if "live_proof" in obj:
            _require(obj["live_proof"] is False,
                     "%s: current live proof is forbidden" % path)
        for key in ("current_live_proof", "live_verified", "is_live_proof"):
            if key in obj:
                _require(obj[key] is False, "%s.%s claims live proof" % (path, key))

    for path in iter_source_paths(manifest):
        _check_source_path(path)
    return True


class VectorManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = load_manifest()

    def test_schema_and_evidence_separation(self):
        self.assertTrue(validate_manifest(self.manifest))
        self.assertEqual(set(self.manifest["vectors"]), VECTOR_NAMES)
        records = list(iter_records(self.manifest))
        self.assertTrue(any(record["evidence_class"] == "captured_artifact"
                            for _vector, _section, record in records))
        self.assertEqual(set(CANONICAL_RECORDS),
                         {record["id"] for _v, _s, record in records})
        for vector_name, vector in self.manifest["vectors"].items():
            with self.subTest(vector=vector_name):
                self.assertTrue(vector["mocked_contracts"])
                for record in vector["mocked_contracts"]:
                    self.assertEqual(record["evidence_class"], "mocked_contract")
                    self.assertIs(record["mocked"], True)
                    self.assertIs(record["live_proof"], False)

    def test_required_gates_and_production_input_fail_closed(self):
        self.assertEqual(set(self.manifest["required_gates"]), GATE_NAMES)
        for name, gate in self.manifest["required_gates"].items():
            with self.subTest(gate=name):
                self.assertEqual(gate["status"], "unverified")
                self.assertIs(gate["live_proof"], False)
                self.assertIs(gate["fail_closed"], True)
                self.assertEqual(gate["production_input"], "disabled")
        self.assertIs(self.manifest["production_input"]["enabled"], False)
        self.assertIs(self.manifest["production_input"]["fail_closed"], True)
        self.assertEqual(self.manifest["readiness_claims"], [])

    def test_zero_live_proof_records_and_four_unverified_gates(self):
        live_true = []
        live_keys = 0
        for path, obj in _walk_dicts(self.manifest):
            if "live_proof" in obj:
                live_keys += 1
                if obj["live_proof"] is not False:
                    live_true.append(path)
        self.assertEqual(live_true, [])
        self.assertEqual(live_keys, len(CANONICAL_RECORDS) + len(GATE_NAMES))
        gates = self.manifest["required_gates"]
        self.assertEqual(len(gates), 4)
        for name, gate in gates.items():
            with self.subTest(gate=name):
                self.assertEqual(gate["status"], "unverified")
                self.assertIs(gate["live_proof"], False)

    def test_all_source_paths_exist(self):
        paths = list(iter_source_paths(self.manifest))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue((Path(ROOT) / path).is_file(), path)

    def test_cited_test_names_resolve_via_ast(self):
        citations = [(record["source_path"], record["test_name"])
                     for _v, _s, record in iter_records(self.manifest)
                     if "test_name" in record]
        self.assertEqual(len(citations), 26)
        for source_path, test_name in citations:
            with self.subTest(source_path=source_path, test_name=test_name):
                self.assertTrue(_resolve_test_name(ROOT, source_path, test_name))

    def test_captured_artifact_hash_and_companion(self):
        artifacts = [record for _v, section, record in iter_records(self.manifest)
                     if section == "captured_evidence"]
        self.assertTrue(artifacts)
        for artifact in artifacts:
            with self.subTest(artifact=artifact["id"]):
                raw = (Path(ROOT) / artifact["source_path"]).read_bytes()
                self.assertEqual(len(raw), artifact["bytes"])
                self.assertEqual(hashlib.sha256(raw).hexdigest(), artifact["sha256"])
                companions = artifact["related_source_paths"]
                self.assertTrue(companions)
                for companion_path in companions:
                    with self.subTest(companion=companion_path):
                        with (Path(ROOT) / companion_path).open(encoding="utf-8") as handle:
                            companion = json.load(handle)
                        self.assertEqual(companion["sha256"], artifact["sha256"])
                        self.assertEqual(companion["bytes"], artifact["bytes"])

    def test_rejects_mocked_live_proof_flag(self):
        mutated = copy.deepcopy(self.manifest)
        _vector, record = first_mocked(mutated)
        record["live_proof"] = True
        with self.assertRaisesRegex(ManifestError, "live proof"):
            validate_manifest(mutated)

    def test_rejects_mocked_class_and_section_relabeling(self):
        for mutation in ("class", "section"):
            with self.subTest(mutation=mutation):
                mutated = copy.deepcopy(self.manifest)
                vector_name, record = first_mocked(mutated)
                vector = mutated["vectors"][vector_name]
                if mutation == "class":
                    record["evidence_class"] = "captured_artifact"
                else:
                    vector["mocked_contracts"].remove(record)
                    record["evidence_class"] = "captured_artifact"
                    vector["captured_evidence"].append(record)
                with self.assertRaises(ManifestError):
                    validate_manifest(mutated)

    def test_rejects_mocked_live_status_label(self):
        for field, value in (("status", "live_verified"), ("proof_class", "live")):
            with self.subTest(field=field):
                mutated = copy.deepcopy(self.manifest)
                _vector, record = first_mocked(mutated)
                record[field] = value
                with self.assertRaisesRegex(ManifestError, "mocked field has live status"):
                    validate_manifest(mutated)

    def test_rejects_coordinated_mocked_laundering(self):
        artifact = next(record for _v, section, record in iter_records(self.manifest)
                        if section == "captured_evidence")
        offline = next(record for _v, section, record in iter_records(self.manifest)
                       if section == "offline_evidence")

        def launder(mutated, vector_name, record, target_section, target_class):
            record["evidence_class"] = target_class
            record["mocked"] = False
            record["live_proof"] = False
            vector = mutated["vectors"][vector_name]
            vector["mocked_contracts"].remove(record)
            vector[target_section].append(record)

        def to_public_report(mutated, vector_name, record):
            launder(mutated, vector_name, record, "reported_evidence", "public_report")

        def to_captured_artifact(mutated, vector_name, record):
            launder(mutated, vector_name, record, "captured_evidence", "captured_artifact")
            record["sha256"] = artifact["sha256"]
            record["bytes"] = artifact["bytes"]
            record["related_source_paths"] = list(artifact["related_source_paths"])

        def to_offline_test(mutated, vector_name, record):
            launder(mutated, vector_name, record, "offline_evidence", "offline_test")
            record["test_name"] = offline["test_name"]
            record["source_path"] = offline["source_path"]

        def to_public_report_live_status(mutated, vector_name, record):
            to_public_report(mutated, vector_name, record)
            record["status"] = "live_verified"

        for name, mutate in (("public_report", to_public_report),
                             ("captured_artifact", to_captured_artifact),
                             ("offline_test", to_offline_test),
                             ("public_report_live_status", to_public_report_live_status)):
            with self.subTest(laundering=name):
                mutated = copy.deepcopy(self.manifest)
                vector_name, record = first_mocked(mutated)
                mutate(mutated, vector_name, record)
                with self.assertRaises(ManifestError):
                    validate_manifest(mutated)

    def test_rejects_mocked_laundered_into_live_verified(self):
        mutated = copy.deepcopy(self.manifest)
        _vector, record = first_mocked(mutated)
        record["live_verified"] = True
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

        mutated = copy.deepcopy(self.manifest)
        vector_name, record = first_mocked(mutated)
        record["evidence_class"] = "public_report"
        record["mocked"] = False
        record["live_verified"] = True
        vector = mutated["vectors"][vector_name]
        vector["mocked_contracts"].remove(record)
        vector["reported_evidence"].append(record)
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

    def test_rejects_unresolvable_test_name(self):
        mutated = copy.deepcopy(self.manifest)
        _vector, record = first_mocked(mutated)
        record["test_name"] = "test_not_present_in_any_snapshot"
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

        mutated = copy.deepcopy(self.manifest)
        _vector, record = first_mocked(mutated)
        record["source_path"] = "tools/test_g5graph.py"
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

    def test_rejects_artifact_tampering(self):
        def first_artifact(manifest):
            return next(record for _v, section, record in iter_records(manifest)
                        if section == "captured_evidence")

        mutated = copy.deepcopy(self.manifest)
        first_artifact(mutated)["sha256"] = "0" * 64
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

        mutated = copy.deepcopy(self.manifest)
        first_artifact(mutated)["bytes"] += 1
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

        mutated = copy.deepcopy(self.manifest)
        first_artifact(mutated)["related_source_paths"] = [
            "evidence/w5iteration-vector-manifest.json"]
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

        mutated = copy.deepcopy(self.manifest)
        del first_artifact(mutated)["related_source_paths"]
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

    def test_rejects_registry_drift(self):
        mutated = copy.deepcopy(self.manifest)
        vector_name, record = first_mocked(mutated)
        mutated["vectors"][vector_name]["mocked_contracts"].remove(record)
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

        mutated = copy.deepcopy(self.manifest)
        vector_name, record = first_mocked(mutated)
        forged = copy.deepcopy(record)
        forged["id"] = "mocked-forged-new-record"
        mutated["vectors"][vector_name]["mocked_contracts"].append(forged)
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

        mutated = copy.deepcopy(self.manifest)
        vector_name, record = first_mocked(mutated)
        target = next(name for name in sorted(VECTOR_NAMES) if name != vector_name)
        mutated["vectors"][vector_name]["mocked_contracts"].remove(record)
        mutated["vectors"][target]["mocked_contracts"].append(record)
        with self.assertRaises(ManifestError):
            validate_manifest(mutated)

    def test_rejects_missing_gate_and_enabled_input(self):
        for mutation in ("gate", "input"):
            with self.subTest(mutation=mutation):
                mutated = copy.deepcopy(self.manifest)
                if mutation == "gate":
                    del mutated["required_gates"]["live_round_trip"]
                else:
                    mutated["production_input"]["enabled"] = True
                with self.assertRaises(ManifestError):
                    validate_manifest(mutated)


if __name__ == "__main__":
    unittest.main()
