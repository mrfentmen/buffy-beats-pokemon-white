import copy
import copy
import json
import os
import sys
import unittest
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402  (must precede project imports)
sys.path.insert(0, os.path.join(HERE, "agent"))
import w5facing
import w5fight


ACTION_REGIONS = [
    (24, 144, 0, 255), (144, 192, 0, 80),
    (144, 192, 176, 255), (152, 192, 88, 168),
]
MOVE_REGIONS = [
    (32, 80, 0, 128), (32, 80, 128, 255),
    (80, 128, 0, 128), (80, 128, 128, 255),
    (144, 192, 176, 255),
]
MOVE_IDS = (33, 39, 52, 316)
RAM_HASH = "0" * 64
FRAME_HASH = "1" * 64
NEXT_RAM_HASH = "2" * 64
NEXT_FRAME_HASH = "3" * 64


class FakeMenus:
    def __init__(self, action=None, move=None):
        self.menus = {
            "action": SimpleNamespace(regions=ACTION_REGIONS if action is None else action),
            "move": SimpleNamespace(regions=MOVE_REGIONS if move is None else move),
        }
        self.requests = []

    def menu(self, name):
        self.requests.append(name)
        return self.menus[name]


class MockTransport:
    def __init__(self, snapshots=(), read_fail_at=None, touch_fail_at=None,
                 advance_captures=True):
        self.snapshots = list(snapshots)
        self.read_fail_at = read_fail_at
        self.touch_fail_at = touch_fail_at
        self.advance_captures = advance_captures
        self.capture_seq = next((
            sample["evidence"]["before"]["capture_seq"] for sample in self.snapshots
            if isinstance(sample.get("arrival_facing"), dict)
            and isinstance(sample.get("evidence"), dict)
            and isinstance(sample["evidence"].get("before"), dict)
            and type(sample["evidence"]["before"].get("capture_seq")) is int
        ), None)
        self.read_capture_seqs = []
        self.reads = 0
        self.touches = []
        self.touch_attempts = []
        self.act_calls = 0

    def read(self):
        self.reads += 1
        if self.reads == self.read_fail_at:
            raise RuntimeError("mock read failure")
        if not self.snapshots:
            raise AssertionError("unexpected transport read")
        sample = copy.deepcopy(self.snapshots.pop(0))
        arrival = sample.get("arrival_facing")
        evidence = sample.get("evidence")
        before = evidence.get("before") if isinstance(evidence, dict) else None
        if isinstance(arrival, dict) and isinstance(before, dict):
            sequence = before.get("capture_seq")
            self.read_capture_seqs.append(sequence)
            consistent = (type(sequence) is int and sequence >= 0
                          and arrival.get("capture_seq") == sequence)
            if self.advance_captures and consistent:
                self.capture_seq = (sequence if self.capture_seq is None
                                    else self.capture_seq + 1)
                before["capture_seq"] = self.capture_seq
                arrival["capture_seq"] = self.capture_seq
                self.read_capture_seqs[-1] = self.capture_seq
        return sample

    def touch(self, x, y):
        self.touch_attempts.append((x, y))
        if len(self.touch_attempts) == self.touch_fail_at:
            raise RuntimeError("mock touch failure")
        if not (type(x) is int and type(y) is int and 0 <= x < 256 and 0 <= y < 192):
            raise AssertionError("non-native touch")
        self.touches.append((x, y))

    def act(self, *_args, **_kwargs):
        self.act_calls += 1
        raise AssertionError("public act is forbidden")


def current_mon():
    return {
        "address": 0x02246200, "client": 0, "slot": 0, "party_index": 0,
        "species_id": 498, "level": 10, "hp": 11, "max_hp": 33,
        "moves": [
            {"id": move_id, "name": "move %d" % move_id, "pp": 30, "max_pp": 30}
            for move_id in MOVE_IDS
        ],
    }


def party_mon():
    return {
        "slot": 1, "species_id": 498, "level": 10, "hp": 11, "max_hp": 33,
        "pid": "12345678", "nickname": "TEPIG",
        "moves": [
            {"id": move_id, "slot": index, "pp": 30, "max_pp": 30}
            for index, move_id in enumerate(MOVE_IDS)
        ],
    }


def classification():
    return {
        "class": "wild", "kind": "wild", "result": "wild", "supported": True,
        "rule": 0, "multi_mode": 0, "outcome_status": "pending",
        "outcome": None, "final_outcome": None, "pending": True,
    }


def readiness(kind, number):
    return {
        "kind": kind, "screen": number, "awaiting": "choice",
        "busy": False, "input_locked": False, "input_enabled": True,
        "choice_made": False, "pending": -1, "party_index": 0,
        "current_pokemon": current_mon(),
        "action": {"kind": 0, "move_id": 0, "target_pos": 6},
    }


def action_screen():
    screen = readiness("battle_action", 1)
    screen["entries"] = [
        {"id": "battle:" + label.lower(), "index": index, "label": label, "enabled": True}
        for index, label in enumerate(("Fight", "Bag", "Pokémon", "Run"))
    ]
    return screen


def move_screen():
    screen = readiness("battle_move", 2)
    screen["entries"] = [
        {"id": "move:%d" % index, "index": index, "move_id": move_id,
         "label": "move %d" % move_id, "pp": 30, "enabled": True}
        for index, move_id in enumerate(MOVE_IDS)
    ]
    screen["entries"].append({"id": "battle:back", "index": 4, "label": "Back", "enabled": True})
    return screen


def target_screen():
    screen = readiness("battle_target", 3)
    screen["entries"] = [{"id": "target:1", "index": 0, "view_pos": 1, "enabled": True}]
    return screen


def close_screen(kind="battle_animation", move_id=33):
    return {
        "kind": kind, "screen": 0, "awaiting": "animation", "entries": [],
        "action": {"kind": 1, "move_id": move_id, "target_pos": 1},
    }


def snapshot(screen, **evidence):
    raw = {
        "screen": screen, "classification": classification(), "party": [party_mon()],
        "battle_id": (0x02240000, 0x02241000, 0x02241000), "generation": 4,
        "position": {"zone": 319, "x": 1, "y": 4, "height": 0, "facing": "down"},
    }
    raw.update(copy.deepcopy(evidence))
    return raw


def faced_position(zone=320, facing="right"):
    return {"zone": zone, "x": 1, "y": 4, "height": 0, "facing": facing}


def post_script_facing(capture_seq=17, ram_sha256=RAM_HASH, frame_sha256=FRAME_HASH):
    key = (319, 0, 320, 1)
    return {
        "attested": True, "crossing_key": key, "checkpoint": "post_script",
        "stage": "arrival", "expected_facing": "right", "generation": 4,
        "capture_seq": capture_seq,
        "before_ram_sha256": ram_sha256, "after_ram_sha256": ram_sha256,
        "before_frame_sha256": frame_sha256, "after_frame_sha256": frame_sha256,
        "script_timing": {
            "authorized": True, "script_id": 9100, "timing": "after_field_init",
            "crossing_key": key, "expected_facing": "right",
        },
    }


def raw_initial_facing(capture_seq=17, ram_sha256=RAM_HASH, frame_sha256=FRAME_HASH):
    return {
        "attested": True, "crossing_key": (319, 0, 320, 1),
        "checkpoint": "raw_initial", "stage": "arrival", "expected_facing": "right",
        "generation": 4, "capture_seq": capture_seq,
        "before_ram_sha256": ram_sha256, "after_ram_sha256": ram_sha256,
        "before_frame_sha256": frame_sha256, "after_frame_sha256": frame_sha256,
    }


def faced_snapshot(screen, arrival=None, capture_seq=17,
                   ram_sha256=RAM_HASH, frame_sha256=FRAME_HASH):
    if arrival is None:
        arrival = post_script_facing(capture_seq, ram_sha256, frame_sha256)
    raw = snapshot(screen, position=faced_position(), arrival_facing=arrival)
    raw["ram"] = SimpleNamespace(sha256=ram_sha256)
    raw["evidence"] = {"before": {
        "capture_seq": capture_seq, "frame_sha256": frame_sha256,
    }}
    return raw


def container_snapshot(screen, capture_seq, ram_sha256, frame_sha256,
                       container, key=None):
    raw = faced_snapshot(screen, capture_seq=capture_seq,
                         ram_sha256=ram_sha256, frame_sha256=frame_sha256)
    arrival = raw["arrival_facing"]
    if key is None:
        key = arrival["crossing_key"]
    raw["position"]["zone"] = key[2]
    arrival["crossing_key"] = container(key)
    arrival["script_timing"]["crossing_key"] = container(key)
    return raw


def canonical_identity(record):
    return json.dumps(w5facing.facing_identity(record), ensure_ascii=False,
                      sort_keys=True, separators=(",", ":"))


class FightTests(unittest.TestCase):
    def planner(self, transport=None, allow_input=False, menus=None, journal=None):
        return w5fight.FightPlanner(
            menus=menus if menus is not None else FakeMenus(), transport=transport,
            journal=journal if journal is not None else w5fight.DecisionJournal(),
            allow_input=allow_input,
        )

    def assertError(self, code, function, *args):
        with self.assertRaises(w5fight.FightError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_selector_accepts_only_canonical_move_slots(self):
        for index in range(4):
            with self.subTest(index=index):
                selected = w5fight.validate_selector("move:%d" % index)
                self.assertEqual(selected.index, index)
                self.assertEqual(selected.selector, "move:%d" % index)
        for selector in (None, 0, True, b"move:0", "0", "move:00", "move:4",
                         "move:-1", "move:1 ", "move:foo", "battle:fight"):
            with self.subTest(selector=selector):
                self.assertError("INVALID_SELECTOR", w5fight.validate_selector, selector)

    def test_readiness_missing_fields_fail_closed(self):
        for field in ("kind", "screen", "awaiting", "busy", "input_locked",
                      "input_enabled", "choice_made", "pending"):
            with self.subTest(field=field):
                screen = move_screen()
                del screen[field]
                self.assertError("READINESS_INVALID",
                                 w5fight.validate_readiness, screen, "move")

    def test_readiness_wrong_types_and_values_fail_closed(self):
        cases = {
            "busy": (0, 1, None, "False", True),
            "input_locked": (0, 1, None, "False", True),
            "input_enabled": (1, 0, None, "True", False),
            "choice_made": (0, 1, None, "False", True),
            "pending": (True, -1.0, "-1", 0, None),
            "awaiting": (None, 1, "animation"),
        }
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    screen = move_screen()
                    screen[field] = value
                    self.assertError("READINESS_INVALID", w5fight.validate_readiness, screen, "move")
        for field, value, code in (("kind", "battle_action", "SCREEN_MISMATCH"),
                                   ("screen", True, "READINESS_INVALID"),
                                   ("screen", 1, "SCREEN_MISMATCH")):
            with self.subTest(field=field, value=value):
                screen = move_screen()
                screen[field] = value
                self.assertError(code, w5fight.validate_readiness, screen, "move")
        inferred = w5fight.validate_readiness(move_screen())
        self.assertEqual(inferred.kind, "battle_move")

    def test_classification_requires_wild_single_pending(self):
        evidence = w5fight.validate_classification(classification())
        self.assertEqual(evidence.kind, "wild")
        self.assertEqual(evidence.rule, 0)
        self.assertEqual(evidence.multi_mode, 0)
        self.assertEqual(evidence.outcome_status, "pending")
        cases = (
            ("class", "trainer", "NON_WILD_BATTLE_UNSUPPORTED"),
            ("rule", 1, "NON_SINGLE_BATTLE_UNSUPPORTED"),
            ("multi_mode", 1, "NON_SINGLE_BATTLE_UNSUPPORTED"),
            ("outcome_status", "final", "BATTLE_NOT_PENDING"),
            ("supported", False, "CLASSIFICATION_UNSUPPORTED"),
            ("final_outcome", 1, "BATTLE_NOT_PENDING"),
        )
        for field, value, code in cases:
            with self.subTest(field=field):
                changed = classification()
                changed[field] = value
                self.assertError(code, w5fight.validate_classification, changed)
        for field in ("class", "rule", "multi_mode", "outcome_status"):
            with self.subTest(missing=field):
                changed = classification()
                del changed[field]
                self.assertError("CLASSIFICATION_INVALID", w5fight.validate_classification, changed)

    def test_action_plan_has_typed_fight_and_predicted_move_touches(self):
        plan = self.planner().plan(snapshot(action_screen()), "move:0")
        self.assertIsInstance(plan, w5fight.FightPlan)
        self.assertEqual(plan.start_screen, "battle_action")
        self.assertEqual(plan.touch_count, 2)
        self.assertEqual(plan.fight_touch.point, (127, 84))
        self.assertEqual(plan.move_touch.point, (64, 56))
        self.assertEqual(plan.move_evidence.move_id, 33)
        self.assertFalse(plan.move_evidence.entry_validated)
        self.assertEqual(len(plan.base_hash), 64)
        self.assertEqual(len(plan.context_hash), 64)
        self.assertEqual(len(plan.screen_hash), 64)
        self.assertEqual(len(plan.journal_signatures), 2)

    def test_move_plan_validates_each_rom_slot(self):
        expected = ((64, 56), (191, 56), (64, 104), (191, 104))
        for index, point in enumerate(expected):
            with self.subTest(index=index):
                plan = self.planner().plan(snapshot(move_screen()), "move:%d" % index)
                self.assertIsNone(plan.fight_touch)
                self.assertEqual(plan.touch_count, 1)
                self.assertEqual(plan.move_touch.point, point)
                self.assertEqual(plan.move_evidence.move_id, MOVE_IDS[index])
                self.assertTrue(plan.move_evidence.entry_validated)

    def test_duplicate_move_entries_and_slots_are_rejected(self):
        duplicate_id = move_screen()
        duplicate_id["entries"].append(dict(duplicate_id["entries"][0]))
        self.assertError("DUPLICATE_ENTRY_ID", self.planner().plan,
                         snapshot(duplicate_id), "move:0")
        duplicate_index = move_screen()
        duplicate_index["entries"][1]["index"] = 0
        self.assertError("DUPLICATE_ENTRY_INDEX", self.planner().plan,
                         snapshot(duplicate_index), "move:0")
        wrong_slot = move_screen()
        wrong_slot["entries"][0]["index"] = 1
        wrong_slot["entries"][1]["index"] = 0
        self.assertError("MOVE_SLOT_MISMATCH", self.planner().plan,
                         snapshot(wrong_slot), "move:0")
        duplicate_move_id = move_screen()
        duplicate_move_id["entries"][1]["move_id"] = 33
        self.assertError("DUPLICATE_MOVE_ID", self.planner().plan,
                         snapshot(duplicate_move_id), "move:0")

    def test_move_id_pp_and_enabled_mismatches_are_rejected(self):
        wrong_id = move_screen()
        wrong_id["entries"][0]["move_id"] = 999
        self.assertError("MOVE_ID_MISMATCH", self.planner().plan, snapshot(wrong_id), "move:0")
        for pp in (0, -1, True, 1.5, "30", None):
            with self.subTest(pp=pp):
                changed = move_screen()
                changed["entries"][0]["pp"] = pp
                self.assertError("PP_INVALID" if pp != 30 else "PP_MISMATCH",
                                 self.planner().plan, snapshot(changed), "move:0")
        wrong_pp = move_screen()
        wrong_pp["entries"][0]["pp"] = 29
        self.assertError("PP_MISMATCH", self.planner().plan, snapshot(wrong_pp), "move:0")
        for enabled in (False, 1, None):
            with self.subTest(enabled=enabled):
                changed = move_screen()
                changed["entries"][0]["enabled"] = enabled
                self.assertError("MOVE_DISABLED", self.planner().plan, snapshot(changed), "move:0")

    def test_party_slot_species_move_and_pp_identity_are_enforced(self):
        missing = snapshot(move_screen())
        del missing["screen"]["party_index"]
        self.assertError("PARTY_IDENTITY_MISSING", self.planner().plan, missing, "move:0")
        wrong_index = snapshot(move_screen())
        wrong_index["screen"]["current_pokemon"]["party_index"] = 1
        self.assertError("PARTY_SLOT_MISMATCH", self.planner().plan, wrong_index, "move:0")
        wrong_slot = snapshot(move_screen())
        wrong_slot["party"][0]["slot"] = 2
        self.assertError("PARTY_SLOT_MISMATCH", self.planner().plan, wrong_slot, "move:0")
        duplicate_slot = snapshot(move_screen())
        duplicate_slot["party"].append(copy.deepcopy(duplicate_slot["party"][0]))
        self.assertError("DUPLICATE_PARTY_SLOT", self.planner().plan, duplicate_slot, "move:0")
        wrong_species = snapshot(move_screen())
        wrong_species["party"][0]["species_id"] = 509
        self.assertError("PARTY_SPECIES_MISMATCH", self.planner().plan, wrong_species, "move:0")
        wrong_move = snapshot(move_screen())
        wrong_move["party"][0]["moves"][0]["id"] = 999
        self.assertError("PARTY_MOVE_MISMATCH", self.planner().plan, wrong_move, "move:0")
        wrong_party_pp = snapshot(move_screen())
        wrong_party_pp["party"][0]["moves"][0]["pp"] = 29
        self.assertError("PARTY_PP_MISMATCH", self.planner().plan, wrong_party_pp, "move:0")

    def test_snapshot_aliases_are_accepted_only_when_consistent(self):
        aliased = snapshot(move_screen())
        aliased["team"] = aliased.pop("party")
        aliased["battle_kind"] = aliased.pop("classification")
        plan = self.planner().plan(aliased, "move:0")
        self.assertEqual(plan.move_id, 33)
        conflict = snapshot(move_screen())
        conflict["team"] = []
        self.assertError("SNAPSHOT_CONFLICT", self.planner().plan, conflict, "move:0")

    def test_default_transport_is_disabled_before_any_io(self):
        initial = snapshot(move_screen())
        transport = MockTransport([initial])
        planner = self.planner(transport=transport, allow_input=False)
        plan = planner.plan(initial, "move:0")
        self.assertIsNone(planner._transport)
        self.assertError("FIGHT_INPUT_DISABLED", planner.execute, plan)
        self.assertEqual(transport.reads, 0)
        self.assertEqual(transport.touches, [])
        self.assertEqual(transport.act_calls, 0)
        self.assertError("FIGHT_INPUT_DISABLED", planner._read_base, plan, [], [])
        self.assertError("FIGHT_INPUT_DISABLED", planner._emit,
                         plan, plan.move_touch, plan.screen_hash, [], [], plan._snapshot)
        self.assertEqual(transport.reads, 0)
        self.assertEqual(transport.touches, [])
        no_transport = self.planner(transport=None, allow_input=True)
        plan = no_transport.plan(initial, "move:0")
        self.assertError("FIGHT_INPUT_DISABLED", no_transport.execute, plan)
        self.assertError("INPUT_FLAG_INVALID", self.planner, None, 1)

    def test_action_execution_has_exactly_two_touches_and_typed_evidence(self):
        initial = snapshot(action_screen())
        transport = MockTransport([initial, snapshot(move_screen()), snapshot(close_screen())])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        result = planner.execute(plan)
        self.assertIsInstance(result, w5fight.Confirmation)
        self.assertEqual(result.status, "confirmed")
        self.assertEqual(result.reason, "move_accepted")
        self.assertEqual(result.touch_count, 2)
        self.assertEqual(transport.touches, [(127, 84), (64, 56)])
        self.assertEqual(transport.reads, 3)
        self.assertEqual(transport.act_calls, 0)
        self.assertIsInstance(result.screen, w5fight.ScreenEvidence)
        self.assertEqual(result.screen.action.move_id, 33)
        self.assertTrue(result.move_evidence.entry_validated)
        self.assertEqual(len(result.journal), 2)
        for entry, touch in zip(result.journal, result.touches):
            self.assertEqual(entry.battle_id, plan.battle_id)
            self.assertEqual(entry.generation, plan.generation)
            self.assertEqual(entry.decision_signature, touch.decision_signature)
        self.assertFalse(hasattr(result, "outcome"))

    def test_move_only_execution_has_exactly_one_touch(self):
        initial = snapshot(move_screen())
        transport = MockTransport([initial, snapshot(close_screen(move_id=39))])
        planner = self.planner(transport=transport, allow_input=True)
        result = planner.execute(planner.plan(initial, "move:1"))
        self.assertEqual(result.status, "confirmed")
        self.assertEqual(result.touch_count, 1)
        self.assertEqual(transport.touches, [(191, 56)])
        self.assertEqual(transport.reads, 2)
        self.assertEqual(transport.act_calls, 0)

    def test_journal_prevents_a_second_touch_even_with_another_planner(self):
        initial = snapshot(move_screen())
        transport = MockTransport([initial, snapshot(close_screen())])
        journal = w5fight.DecisionJournal()
        first = self.planner(transport=transport, allow_input=True, journal=journal)
        plan = first.plan(initial, "move:0")
        first.execute(plan)
        before = (transport.reads, list(transport.touches))
        second = self.planner(transport=transport, allow_input=True, journal=journal)
        self.assertError("DUPLICATE_DECISION", second.execute, plan)
        self.assertEqual((transport.reads, transport.touches), before)
        self.assertEqual(len(journal.entries), 1)

    def test_stale_preflight_hash_sends_no_touch(self):
        initial = snapshot(move_screen())
        stale = copy.deepcopy(initial)
        stale["screen"]["cursor"] = 99
        transport = MockTransport([stale])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        self.assertError("STALE_SCREEN_HASH", planner.execute, plan)
        self.assertEqual(transport.touches, [])
        self.assertEqual(transport.reads, 1)

    def test_stale_context_after_fight_stops_before_move_touch(self):
        initial = snapshot(action_screen())
        changed = snapshot(move_screen())
        changed["classification"]["rule"] = 1
        transport = MockTransport([initial, changed])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        self.assertError("STALE_CONTEXT_HASH", planner.execute, plan)
        self.assertEqual(transport.touches, [(127, 84)])
        self.assertEqual(transport.reads, 2)

    def test_target_after_fight_stops_with_one_touch(self):
        initial = snapshot(action_screen())
        transport = MockTransport([initial, snapshot(target_screen())])
        planner = self.planner(transport=transport, allow_input=True)
        result = planner.execute(planner.plan(initial, "move:0"))
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.reason, "target_unsupported")
        self.assertEqual(result.touch_count, 1)
        self.assertEqual(transport.touches, [(127, 84)])
        self.assertEqual(transport.reads, 2)

    def test_unchanged_screen_after_fight_stops_without_retry(self):
        initial = snapshot(action_screen())
        transport = MockTransport([initial, initial])
        planner = self.planner(transport=transport, allow_input=True)
        result = planner.execute(planner.plan(initial, "move:0"))
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.reason, "unchanged_screen")
        self.assertEqual(result.touch_count, 1)
        self.assertEqual(transport.touches, [(127, 84)])

    def test_post_move_target_level_up_and_unexpected_stop(self):
        cases = (
            (target_screen(), "target_unsupported"),
            (dict(close_screen("battle_level_up"), level_up={"state": 8}), "level_up_unsupported"),
            (action_screen(), "unexpected_transition"),
        )
        for after, reason in cases:
            with self.subTest(reason=reason):
                initial = snapshot(move_screen())
                transport = MockTransport([initial, snapshot(after)])
                planner = self.planner(transport=transport, allow_input=True)
                result = planner.execute(planner.plan(initial, "move:0"))
                self.assertEqual(result.status, "stopped")
                self.assertEqual(result.reason, reason)
                self.assertEqual(result.touch_count, 1)
                self.assertEqual(transport.touches, [(64, 56)])

    def test_post_move_unchanged_screen_is_not_retried(self):
        initial = snapshot(move_screen())
        transport = MockTransport([initial, initial])
        planner = self.planner(transport=transport, allow_input=True)
        result = planner.execute(planner.plan(initial, "move:0"))
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.reason, "unchanged_screen")
        self.assertEqual(result.touch_count, 1)
        self.assertEqual(transport.touches, [(64, 56)])
        self.assertEqual(transport.reads, 2)

    def test_coordinate_boundaries_are_native_and_fail_closed(self):
        self.assertEqual(w5fight.region_center((0, 0, 0, 0)), (0, 0))
        self.assertEqual(w5fight.region_center((191, 191, 255, 255)), (255, 191))
        for region in ((192, 192, 0, 0), (0, 0, 256, 256),
                       (2, 1, 0, 1), (0, 1, 2, 1),
                       (0, 1, 0, True), (0, 1, 0)):
            with self.subTest(region=region):
                self.assertError(("COORDINATE_OUT_OF_BOUNDS" if region == (192, 192, 0, 0)
                                  else "REGION_INVALID"), w5fight.region_center, region)

    def test_action_region_and_move_coordinate_mismatch_are_rejected(self):
        bad_action = list(ACTION_REGIONS)
        bad_action[0] = (24, 144, 1, 255)
        self.assertError("ACTION_REGION_MISMATCH", self.planner(menus=FakeMenus(action=bad_action)).plan,
                         snapshot(action_screen()), "move:0")
        bad_move = list(MOVE_REGIONS)
        bad_move[0] = (32, 80, 0, 256)
        self.assertError("REGION_INVALID", self.planner(menus=FakeMenus(move=bad_move)).plan,
                         snapshot(move_screen()), "move:0")
        overlapping = list(ACTION_REGIONS)
        overlapping[1] = overlapping[0]
        self.assertError("AMBIGUOUS_ROM_LAYOUT",
                         self.planner(menus=FakeMenus(action=overlapping)).plan,
                         snapshot(action_screen()), "move:0")


class FacingCorrectionTests(unittest.TestCase):
    def planner(self, transport=None, allow_input=False, journal=None):
        return w5fight.FightPlanner(
            menus=FakeMenus(), transport=transport,
            journal=journal if journal is not None else w5fight.DecisionJournal(),
            allow_input=allow_input,
        )

    def assertError(self, code, function, *args):
        with self.assertRaises(w5fight.FightError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def test_position_and_facing_are_validated_deep_copies(self):
        raw = faced_snapshot(move_screen())
        original_position = copy.deepcopy(raw["position"])
        original_arrival = copy.deepcopy(raw["arrival_facing"])
        plan = self.planner().plan(raw, "move:0")
        self.assertEqual(plan.position, original_position)
        self.assertEqual(plan.arrival_facing, original_arrival)
        self.assertTrue(plan.arrival_facing_present)
        self.assertIsInstance(plan.facing_evidence, w5fight.FacingEvidence)

        raw["position"]["x"] = 99
        raw["arrival_facing"]["crossing_key"] = (1, 2, 3, 4)
        raw["arrival_facing"]["script_timing"]["script_id"] = 1
        self.assertEqual(plan.position, original_position)
        self.assertEqual(plan.arrival_facing, original_arrival)

        plan.position["x"] = 88
        plan.arrival_facing["script_timing"]["script_id"] = 2
        self.assertEqual(plan.position, original_position)
        self.assertEqual(plan.arrival_facing, original_arrival)

    def test_missing_null_and_decoy_evidence_fails_before_io(self):
        missing_position = faced_snapshot(move_screen())
        del missing_position["position"]
        null_position = snapshot(move_screen(), position=None)
        uncertain_position = snapshot(
            move_screen(), position=faced_position(facing="unknown"))
        outcome_position = snapshot(move_screen(), position=dict(
            faced_position(), outcome=1))
        uncertainty_position = snapshot(move_screen(), position=dict(
            faced_position(), uncertainty="high"))
        null_arrival = snapshot(move_screen(), position=faced_position(), arrival_facing=None)
        outcome_arrival = faced_snapshot(move_screen())
        outcome_arrival["arrival_facing"]["outcome"] = 0
        uncertainty_arrival = faced_snapshot(move_screen())
        uncertainty_arrival["arrival_facing"]["uncertainty"] = "high"
        missing_checkpoint = faced_snapshot(move_screen())
        del missing_checkpoint["arrival_facing"]["checkpoint"]
        missing_key = faced_snapshot(move_screen())
        del missing_key["arrival_facing"]["crossing_key"]
        uncertain_facing = faced_snapshot(move_screen())
        uncertain_facing["arrival_facing"]["expected_facing"] = "unknown"
        unauthorized = faced_snapshot(move_screen())
        unauthorized["arrival_facing"]["script_timing"]["authorized"] = 1
        missing_ram = faced_snapshot(move_screen())
        del missing_ram["ram"]
        missing_capture_seq = faced_snapshot(move_screen())
        del missing_capture_seq["evidence"]["before"]["capture_seq"]
        missing_record_seq = faced_snapshot(move_screen())
        del missing_record_seq["arrival_facing"]["capture_seq"]
        aliased_seq = faced_snapshot(move_screen())
        aliased_seq["arrival_facing"]["seq"] = aliased_seq["arrival_facing"].pop("capture_seq")

        cases = (
            (missing_position, "POSITION_MISSING"),
            (null_position, "POSITION_MISSING"),
            (uncertain_position, "POSITION_FACING_INVALID"),
            (outcome_position, "POSITION_INVALID"),
            (uncertainty_position, "POSITION_INVALID"),
            (null_arrival, "ARRIVAL_FACING_MISSING"),
            (outcome_arrival, "ARRIVAL_FACING_UNPROVEN"),
            (uncertainty_arrival, "ARRIVAL_FACING_UNPROVEN"),
            (missing_checkpoint, "CHECKPOINT_MISSING"),
            (missing_key, "CROSSING_KEY_MISSING"),
            (uncertain_facing, "ARRIVAL_FACING_MISMATCH"),
            (unauthorized, "ARRIVAL_TIMING_UNAUTHORIZED"),
            (missing_ram, "CAPTURE_EVIDENCE_MISSING"),
            (missing_capture_seq, "CAPTURE_EVIDENCE_MISSING"),
            (missing_record_seq, "ARRIVAL_FACING_UNPROVEN"),
            (aliased_seq, "ARRIVAL_FACING_UNPROVEN"),
        )
        for raw, code in cases:
            with self.subTest(code=code):
                transport = MockTransport([raw])
                planner = self.planner(transport=transport, allow_input=True)
                self.assertError(code, planner.plan, raw, "move:0")
                self.assertEqual(transport.reads, 0)
                self.assertEqual(transport.touch_attempts, [])

    def test_preflight_position_change_or_removal_sends_no_touch(self):
        initial = faced_snapshot(move_screen())
        missing = faced_snapshot(move_screen())
        del missing["position"]
        nulled = faced_snapshot(move_screen())
        nulled["position"] = None
        changed = faced_snapshot(move_screen())
        changed["position"]["x"] = 9
        plain_initial = snapshot(move_screen())
        plain_changed = snapshot(move_screen())
        plain_changed["position"]["facing"] = "left"
        cases = (
            (initial, missing, "POSITION_MISSING"),
            (initial, nulled, "POSITION_MISSING"),
            (initial, changed, "POSITION_CHANGED"),
            (plain_initial, plain_changed, "POSITION_CHANGED"),
        )
        for original, fresh, code in cases:
            with self.subTest(code=code, fresh=fresh.get("position")):
                transport = MockTransport([fresh])
                planner = self.planner(transport=transport, allow_input=True)
                plan = planner.plan(original, "move:0")
                error = self.assertError(code, planner.execute, plan)
                self.assertFalse(error.input_sent)
                self.assertEqual(transport.reads, 1)
                self.assertEqual(transport.touch_attempts, [])
                self.assertEqual(error.evidence["touch_count"], 0)
                self.assertEqual(error.evidence["journal"], ())
                self.assertEqual(error.evidence["position"], plan.position)
                if code == "POSITION_CHANGED":
                    self.assertEqual(error.evidence["actual_position"], fresh["position"])
                    self.assertEqual(len(error.evidence["actual_position_hash"]), 64)

    def test_preflight_facing_checkpoint_and_timing_changes_send_no_touch(self):
        initial = faced_snapshot(move_screen())
        removed = faced_snapshot(move_screen())
        del removed["arrival_facing"]
        nulled = faced_snapshot(move_screen())
        nulled["arrival_facing"] = None
        stable = faced_snapshot(move_screen())
        stable["arrival_facing"]["stage"] = "final_return"
        checkpoint = faced_snapshot(move_screen(), raw_initial_facing())
        timing = faced_snapshot(move_screen())
        timing["arrival_facing"]["script_timing"]["script_id"] += 1
        missing_timing = faced_snapshot(move_screen())
        del missing_timing["arrival_facing"]["script_timing"]
        missing_script = faced_snapshot(move_screen())
        del missing_script["arrival_facing"]["script_timing"]["script_id"]
        unauthorized = faced_snapshot(move_screen())
        unauthorized["arrival_facing"]["script_timing"]["authorized"] = False
        wrong_timing = faced_snapshot(move_screen())
        wrong_timing["arrival_facing"]["script_timing"]["timing"] = "before_field_init"
        wrong_key = faced_snapshot(move_screen())
        wrong_key["arrival_facing"]["script_timing"]["crossing_key"] = (319, 0, 320, 2)
        wrong_facing = faced_snapshot(move_screen())
        wrong_facing["arrival_facing"]["script_timing"]["expected_facing"] = "left"
        generation = faced_snapshot(move_screen())
        generation["arrival_facing"]["generation"] = 5
        sequence = faced_snapshot(move_screen())
        sequence["arrival_facing"]["capture_seq"] = -1
        crossing = faced_snapshot(move_screen())
        key = (319, 0, 321, 1)
        crossing["position"]["zone"] = 321
        crossing["arrival_facing"]["crossing_key"] = key
        crossing["arrival_facing"]["script_timing"]["crossing_key"] = key
        facing = faced_snapshot(move_screen())
        facing["position"]["facing"] = "left"
        facing["arrival_facing"]["expected_facing"] = "left"
        facing["arrival_facing"]["script_timing"]["expected_facing"] = "left"
        cases = (
            (removed, "ARRIVAL_FACING_MISSING"),
            (nulled, "ARRIVAL_FACING_MISSING"),
            (stable, "ARRIVAL_FACING_CHANGED"),
            (checkpoint, "ARRIVAL_FACING_CHANGED"),
            (timing, "ARRIVAL_FACING_CHANGED"),
            (missing_timing, "ARRIVAL_TIMING_MISSING"),
            (missing_script, "ARRIVAL_TIMING_INVALID"),
            (unauthorized, "ARRIVAL_TIMING_UNAUTHORIZED"),
            (wrong_timing, "ARRIVAL_TIMING_INVALID"),
            (wrong_key, "ARRIVAL_TIMING_MISMATCH"),
            (wrong_facing, "ARRIVAL_TIMING_MISMATCH"),
            (generation, "ARRIVAL_FACING_GENERATION"),
            (sequence, "ARRIVAL_FACING_SEQUENCE"),
            (crossing, "ARRIVAL_FACING_CHANGED"),
            (facing, "ARRIVAL_FACING_CHANGED"),
        )
        for fresh, code in cases:
            with self.subTest(code=code):
                transport = MockTransport([fresh])
                planner = self.planner(transport=transport, allow_input=True)
                plan = planner.plan(initial, "move:0")
                error = self.assertError(code, planner.execute, plan)
                self.assertFalse(error.input_sent)
                self.assertEqual(transport.reads, 1)
                self.assertEqual(transport.touch_attempts, [])
                self.assertEqual(error.evidence["journal"], ())
                self.assertEqual(error.evidence["position"], plan.position)
                self.assertEqual(error.evidence["arrival_facing"], plan.arrival_facing)

    def test_arrival_presence_appearance_blocks_preflight_and_second_touch(self):
        plain = snapshot(move_screen())
        faced = faced_snapshot(move_screen())
        transport = MockTransport([faced])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(plain, "move:0")
        error = self.assertError("ARRIVAL_FACING_CHANGED", planner.execute, plan)
        self.assertFalse(error.input_sent)
        self.assertEqual(transport.touch_attempts, [])
        self.assertTrue(error.evidence["actual_arrival_facing_present"])

        plain_action = snapshot(action_screen())
        transport = MockTransport([plain_action, faced])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(plain_action, "move:0")
        error = self.assertError("ARRIVAL_FACING_CHANGED", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.touch_attempts, [(127, 84)])
        self.assertEqual(len(error.evidence["journal"]), 1)

    def test_changed_evidence_after_fight_allows_no_second_touch(self):
        initial = faced_snapshot(action_screen())
        position = faced_snapshot(move_screen())
        position["position"]["x"] = 9
        missing_position = faced_snapshot(move_screen())
        del missing_position["position"]
        missing_facing = faced_snapshot(move_screen())
        del missing_facing["arrival_facing"]
        stable = faced_snapshot(move_screen())
        stable["arrival_facing"]["stage"] = "final_return"
        timing = faced_snapshot(move_screen())
        timing["arrival_facing"]["script_timing"]["script_id"] += 1
        missing_timing = faced_snapshot(move_screen())
        del missing_timing["arrival_facing"]["script_timing"]
        checkpoint = faced_snapshot(move_screen(), raw_initial_facing())
        unauthorized = faced_snapshot(move_screen())
        unauthorized["arrival_facing"]["script_timing"]["authorized"] = False
        cases = (
            (position, "POSITION_CHANGED"),
            (missing_position, "POSITION_MISSING"),
            (missing_facing, "ARRIVAL_FACING_MISSING"),
            (stable, "ARRIVAL_FACING_CHANGED"),
            (timing, "ARRIVAL_FACING_CHANGED"),
            (missing_timing, "ARRIVAL_TIMING_MISSING"),
            (checkpoint, "ARRIVAL_FACING_CHANGED"),
            (unauthorized, "ARRIVAL_TIMING_UNAUTHORIZED"),
        )
        for transition, code in cases:
            with self.subTest(code=code):
                transport = MockTransport([initial, transition])
                planner = self.planner(transport=transport, allow_input=True)
                plan = planner.plan(initial, "move:0")
                error = self.assertError(code, planner.execute, plan)
                self.assertTrue(error.input_sent)
                self.assertEqual(transport.reads, 2)
                self.assertEqual(transport.touches, [(127, 84)])
                self.assertEqual(transport.touch_attempts, [(127, 84)])
                self.assertEqual(error.evidence["touch_count"], 1)
                self.assertEqual(error.evidence["successful_touch_count"], 1)
                self.assertEqual(len(error.evidence["journal"]), 1)
                self.assertEqual(len(planner._journal.entries), 1)
                entry = error.evidence["journal"][0]
                self.assertEqual(error.evidence["decision_signatures"],
                                 (entry.decision_signature,))
                self.assertEqual(entry.stable_decision_signature,
                                 plan.fight_touch.stable_decision_signature)
                self.assertNotEqual(entry.decision_signature,
                                    plan.fight_touch.decision_signature)
                self.assertEqual(entry.position, plan.position)
                self.assertEqual(entry.facing_identity, plan.facing_identity)
                self.assertEqual(entry.capture_seq, 18)

    def test_confirmation_and_journal_retain_independent_facing_copies(self):
        initial = faced_snapshot(move_screen())
        after = faced_snapshot(close_screen())
        transport = MockTransport([initial, after])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        result = planner.execute(plan)
        self.assertEqual(result.status, "confirmed")
        self.assertEqual(result.position, plan.position)
        self.assertTrue(result.arrival_facing_present)
        self.assertEqual(result.facing_identity, plan.facing_identity)
        self.assertEqual(result.checkpoint_identity, plan.facing_evidence.checkpoint_identity)
        self.assertEqual(result.authorized_timing_digest,
                         plan.facing_evidence.authorized_timing_digest)
        self.assertEqual(result.capture_seq, 19)
        self.assertEqual(result.capture_digest, w5facing.capture_digest(result.arrival_facing))
        self.assertNotEqual(result.capture_digest, plan.capture_digest)
        self.assertEqual(result.arrival_facing_hash, result.capture_digest)
        self.assertEqual(result.position_hash, plan.position_hash)
        self.assertNotEqual(result.decision_signatures, plan.journal_signatures)
        self.assertEqual(tuple(entry.stable_decision_signature for entry in result.journal),
                         plan.stable_journal_signatures)
        self.assertFalse(hasattr(result, "outcome"))

        entry = result.journal[0]
        self.assertEqual(entry.position, plan.position)
        self.assertEqual(entry.facing_identity, plan.facing_identity)
        self.assertEqual(entry.capture_seq, 18)
        self.assertEqual(entry.capture_digest, w5facing.capture_digest(entry.arrival_facing))
        self.assertNotEqual(entry.decision_signature, plan.move_touch.decision_signature)
        self.assertEqual(entry.stable_decision_signature,
                         plan.move_touch.stable_decision_signature)
        self.assertEqual(entry.crossing_key, (319, 0, 320, 1))
        self.assertEqual(entry.checkpoint_identity, plan.facing_evidence.checkpoint_identity)
        self.assertEqual(entry.authorized_timing_digest,
                         plan.facing_evidence.authorized_timing_digest)
        result.position["x"] = 99
        result.arrival_facing["script_timing"]["script_id"] = 1
        self.assertEqual(entry.position["x"], 1)
        self.assertEqual(entry.arrival_facing["script_timing"]["script_id"], 9100)
        self.assertEqual(planner._journal.entries[0].arrival_facing["script_timing"]["script_id"],
                         9100)

    def test_stopped_and_uncertain_confirmations_retain_typed_evidence(self):
        initial = faced_snapshot(action_screen())
        target = faced_snapshot(target_screen())
        transport = MockTransport([initial, target])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        stopped = planner.execute(plan)
        self.assertEqual(stopped.status, "stopped")
        self.assertEqual(stopped.reason, "target_unsupported")
        self.assertEqual(stopped.position, plan.position)
        self.assertEqual(stopped.facing_identity, plan.facing_identity)
        self.assertEqual(stopped.checkpoint_identity, plan.facing_evidence.checkpoint_identity)
        self.assertEqual(stopped.capture_seq, 19)
        self.assertNotEqual(stopped.capture_digest, plan.capture_digest)
        self.assertEqual(len(stopped.journal), 1)
        self.assertEqual(stopped.journal[0].capture_seq, 18)
        self.assertEqual(stopped.journal[0].stable_decision_signature,
                         plan.fight_touch.stable_decision_signature)

        move_initial = faced_snapshot(move_screen())
        uncertain = faced_snapshot(close_screen())
        uncertain["screen"]["action"]["kind"] = "uncertain"
        transport = MockTransport([move_initial, uncertain])
        planner = self.planner(transport=transport, allow_input=True)
        result = planner.execute(planner.plan(move_initial, "move:0"))
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.reason, "action_unconfirmed")
        self.assertIsNone(result.screen.action)
        self.assertEqual(result.position, faced_position())
        self.assertFalse(hasattr(result, "outcome"))

    def test_signatures_bind_crossing_checkpoint_and_timing(self):
        initial = faced_snapshot(action_screen())
        baseline = self.planner().plan(initial, "move:0")

        timing_raw = faced_snapshot(action_screen())
        timing_raw["arrival_facing"]["script_timing"]["script_id"] += 1
        timing = self.planner().plan(timing_raw, "move:0")
        self.assertNotEqual(timing.facing_evidence.checkpoint_identity,
                            baseline.facing_evidence.checkpoint_identity)
        self.assertNotEqual(timing.facing_evidence.authorized_timing_digest,
                            baseline.facing_evidence.authorized_timing_digest)

        capture_raw = faced_snapshot(action_screen(), capture_seq=18,
                                     ram_sha256=NEXT_RAM_HASH, frame_sha256=NEXT_FRAME_HASH)
        capture = self.planner().plan(capture_raw, "move:0")
        self.assertEqual(capture.facing_evidence.checkpoint_identity,
                         baseline.facing_evidence.checkpoint_identity)
        self.assertEqual(capture.facing_evidence.authorized_timing_digest,
                         baseline.facing_evidence.authorized_timing_digest)
        self.assertNotEqual(capture.capture_digest, baseline.capture_digest)
        self.assertEqual(capture.stable_journal_signatures, baseline.stable_journal_signatures)
        self.assertNotEqual(capture.fight_touch.decision_signature,
                            baseline.fight_touch.decision_signature)
        self.assertNotEqual(capture.move_touch.decision_signature,
                            baseline.move_touch.decision_signature)

        stage_raw = faced_snapshot(action_screen())
        stage_raw["arrival_facing"]["stage"] = "final_return"
        stage = self.planner().plan(stage_raw, "move:0")
        self.assertNotEqual(stage.facing_evidence.checkpoint_identity,
                            baseline.facing_evidence.checkpoint_identity)
        self.assertEqual(stage.facing_evidence.authorized_timing_digest,
                         baseline.facing_evidence.authorized_timing_digest)

        crossing_raw = faced_snapshot(action_screen())
        key = (319, 0, 321, 1)
        crossing_raw["position"]["zone"] = 321
        crossing_raw["arrival_facing"]["crossing_key"] = key
        crossing_raw["arrival_facing"]["script_timing"]["crossing_key"] = key
        crossing = self.planner().plan(crossing_raw, "move:0")
        self.assertEqual(crossing.facing_evidence.crossing_key, key)

        checkpoint = self.planner().plan(
            faced_snapshot(action_screen(), raw_initial_facing()), "move:0")
        for changed in (timing, stage, crossing, checkpoint):
            with self.subTest(checkpoint=changed.facing_evidence.checkpoint,
                              stage=changed.arrival_facing.get("stage")):
                self.assertNotEqual(changed.fight_touch.stable_decision_signature,
                                    baseline.fight_touch.stable_decision_signature)
                self.assertNotEqual(changed.move_touch.stable_decision_signature,
                                    baseline.move_touch.stable_decision_signature)
                self.assertNotEqual(changed.fight_touch.decision_signature,
                                    baseline.fight_touch.decision_signature)
                self.assertNotEqual(changed.move_touch.decision_signature,
                                    baseline.move_touch.decision_signature)

        identity = w5facing.facing_identity(capture_raw["arrival_facing"])
        self.assertEqual(set(identity), set(capture_raw["arrival_facing"]) - set(w5facing.FRESH_FIELDS))
        self.assertEqual(identity["generation"], 4)
        self.assertIn("script_timing", identity)
        identity["script_timing"]["script_id"] = 1
        self.assertEqual(capture_raw["arrival_facing"]["script_timing"]["script_id"], 9100)
        self.assertEqual(baseline.facing_evidence.checkpoint_identity,
                         w5facing.identity_digest(baseline.arrival_facing))
        self.assertEqual(capture.capture_digest, w5facing.capture_digest(capture.arrival_facing))

    def test_journal_rejects_changed_replan_without_another_touch(self):
        initial = faced_snapshot(move_screen())
        after = faced_snapshot(close_screen())
        transport = MockTransport([initial, after])
        journal = w5fight.DecisionJournal()
        first = self.planner(transport=transport, allow_input=True, journal=journal)
        original_plan = first.plan(initial, "move:0")
        first.execute(original_plan)
        before = (transport.reads, list(transport.touches), list(transport.touch_attempts))

        changed = faced_snapshot(move_screen(), capture_seq=20)
        changed["arrival_facing"]["stage"] = "final_return"
        second = self.planner(transport=transport, allow_input=True, journal=journal)
        changed_plan = second.plan(changed, "move:0")
        self.assertNotEqual(changed_plan.decision_signature, original_plan.decision_signature)
        self.assertNotEqual(changed_plan.stable_decision_signature,
                            original_plan.stable_decision_signature)
        error = self.assertError("DECISION_EVIDENCE_CHANGED", second.execute, changed_plan)
        self.assertTrue(error.input_sent)
        self.assertEqual((transport.reads, transport.touches, transport.touch_attempts), before)
        self.assertEqual(error.evidence["attempted_position"], changed["position"])
        self.assertEqual(error.evidence["attempted_arrival_facing"]["capture_seq"], 20)
        self.assertEqual(error.evidence["journal_entry"].position, original_plan.position)

        capture_only = faced_snapshot(move_screen(), capture_seq=21,
                                      ram_sha256=NEXT_RAM_HASH, frame_sha256=NEXT_FRAME_HASH)
        capture_plan = second.plan(capture_only, "move:0")
        self.assertEqual(capture_plan.stable_decision_signature,
                         original_plan.stable_decision_signature)
        self.assertNotEqual(capture_plan.decision_signature, original_plan.decision_signature)
        self.assertError("DUPLICATE_DECISION", second.execute, capture_plan)
        self.assertEqual((transport.reads, transport.touches, transport.touch_attempts), before)

        third = self.planner(transport=transport, allow_input=True, journal=journal)
        duplicate = self.assertError("DUPLICATE_DECISION", third.execute, original_plan)
        self.assertTrue(duplicate.input_sent)
        self.assertEqual((transport.reads, transport.touches, transport.touch_attempts), before)

        manual_journal = w5fight.DecisionJournal()
        manual = self.planner(journal=manual_journal)
        manual_plan = manual.plan(faced_snapshot(move_screen()), "move:0")
        manual_journal.record(manual_plan.battle_id, manual_plan.generation,
                              manual_plan.move_touch, manual_plan.screen_hash,
                              snapshot=manual_plan._snapshot)
        self.assertError("DECISION_EVIDENCE_CHANGED", manual_journal.record,
                         manual_plan.battle_id, manual_plan.generation, manual_plan.move_touch,
                         manual_plan.screen_hash, changed)
        self.assertEqual(len(manual_journal.entries), 1)

    def test_read_exceptions_retain_input_journal_and_evidence(self):
        move_initial = faced_snapshot(move_screen())
        action_initial = faced_snapshot(action_screen())
        transition = faced_snapshot(move_screen())
        after = faced_snapshot(close_screen())
        cases = (
            (move_initial, [move_initial], 1, []),
            (action_initial, [action_initial, transition], 2, [(127, 84)]),
            (move_initial, [move_initial, after], 2, [(64, 56)]),
        )
        for initial, snapshots, fail_at, expected_touches in cases:
            with self.subTest(fail_at=fail_at, expected_touches=expected_touches):
                transport = MockTransport(snapshots, read_fail_at=fail_at)
                planner = self.planner(transport=transport, allow_input=True)
                plan = planner.plan(initial, "move:0")
                error = self.assertError("TRANSPORT_READ_FAILED", planner.execute, plan)
                self.assertEqual(error.input_sent, bool(expected_touches))
                self.assertEqual(transport.reads, fail_at)
                self.assertEqual(transport.touches, expected_touches)
                self.assertEqual(transport.touch_attempts, expected_touches)
                self.assertEqual(error.evidence["touch_count"], len(expected_touches))
                self.assertEqual(len(error.evidence["journal"]), len(expected_touches))
                self.assertEqual(error.evidence["position"], plan.position)
                self.assertEqual(error.evidence["arrival_facing"], plan.arrival_facing)
                self.assertEqual(error.evidence["facing_evidence"], plan.facing_evidence)

    def test_touch_exceptions_retain_attempted_journal_and_never_retry(self):
        initial = faced_snapshot(action_screen())
        transition = faced_snapshot(move_screen())
        transport = MockTransport([initial, transition], touch_fail_at=1)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        error = self.assertError("TRANSPORT_TOUCH_FAILED", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.reads, 1)
        self.assertEqual(transport.touches, [])
        self.assertEqual(transport.touch_attempts, [(127, 84)])
        self.assertEqual(error.evidence["touch_count"], 1)
        self.assertEqual(error.evidence["successful_touch_count"], 0)
        self.assertEqual(len(error.evidence["journal"]), 1)
        self.assertEqual(len(planner._journal.entries), 1)
        entry = error.evidence["journal"][0]
        self.assertEqual(entry.position, plan.position)
        self.assertEqual(entry.facing_identity, plan.facing_identity)
        self.assertEqual(entry.capture_seq, 18)
        self.assertEqual(entry.stable_decision_signature,
                         plan.fight_touch.stable_decision_signature)
        self.assertNotEqual(entry.decision_signature, plan.fight_touch.decision_signature)
        self.assertError("DUPLICATE_DECISION", planner.execute, plan)
        self.assertEqual(transport.reads, 1)
        self.assertEqual(transport.touch_attempts, [(127, 84)])

        transport = MockTransport([initial, transition], touch_fail_at=2)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        error = self.assertError("TRANSPORT_TOUCH_FAILED", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.reads, 2)
        self.assertEqual(transport.touches, [(127, 84)])
        self.assertEqual(transport.touch_attempts, [(127, 84), (64, 56)])
        self.assertEqual(error.evidence["touch_count"], 2)
        self.assertEqual(error.evidence["successful_touch_count"], 1)
        self.assertEqual(len(error.evidence["journal"]), 2)
        self.assertEqual(len(planner._journal.entries), 2)
        self.assertError("DUPLICATE_DECISION", planner.execute, plan)
        self.assertEqual(transport.reads, 2)
        self.assertEqual(transport.touch_attempts, [(127, 84), (64, 56)])

    def test_two_touches_accept_increasing_capture_sequences_and_hashes(self):
        def digest(value):
            return "%064x" % value

        planned = faced_snapshot(action_screen())
        preflight = faced_snapshot(action_screen(), capture_seq=18,
                                   ram_sha256=digest(0x18), frame_sha256=digest(0x118))
        transition = faced_snapshot(move_screen(), capture_seq=19,
                                    ram_sha256=digest(0x19), frame_sha256=digest(0x119))
        after = faced_snapshot(close_screen(), capture_seq=20,
                               ram_sha256=digest(0x20), frame_sha256=digest(0x120))
        transport = MockTransport([preflight, transition, after], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(planned, "move:0")
        result = planner.execute(plan)

        self.assertEqual(result.status, "confirmed")
        self.assertEqual(result.touch_count, 2)
        self.assertEqual(transport.touches, [(127, 84), (64, 56)])
        self.assertEqual(transport.reads, 3)
        self.assertEqual(transport.read_capture_seqs, [18, 19, 20])
        self.assertEqual([entry.capture_seq for entry in result.journal], [18, 19])
        self.assertEqual(tuple(entry.stable_decision_signature for entry in result.journal),
                         plan.stable_journal_signatures)
        self.assertNotEqual(result.decision_signatures, plan.journal_signatures)
        self.assertEqual(result.journal[0].decision_signature,
                         planner.plan(preflight, "move:0").fight_touch.decision_signature)
        self.assertEqual(result.journal[1].decision_signature,
                         planner.plan(transition, "move:0").move_touch.decision_signature)

        ram_hashes = [entry.arrival_facing["before_ram_sha256"]
                      for entry in result.journal] + [result.arrival_facing["before_ram_sha256"]]
        frame_hashes = [entry.arrival_facing["before_frame_sha256"]
                        for entry in result.journal] + [result.arrival_facing["before_frame_sha256"]]
        self.assertEqual(ram_hashes, [digest(0x18), digest(0x19), digest(0x20)])
        self.assertEqual(frame_hashes, [digest(0x118), digest(0x119), digest(0x120)])
        self.assertEqual(ram_hashes, sorted(ram_hashes))
        self.assertEqual(frame_hashes, sorted(frame_hashes))
        self.assertEqual(result.capture_seq, 20)
        self.assertEqual(result.facing_identity, plan.facing_identity)
        self.assertEqual(result.checkpoint_identity, plan.facing_evidence.checkpoint_identity)
        self.assertEqual(result.capture_digest, w5facing.capture_digest(after["arrival_facing"]))
        self.assertNotEqual(result.capture_digest, plan.capture_digest)

    def test_stale_capture_sequences_block_zero_further_touch(self):
        initial = faced_snapshot(move_screen())
        cases = ((17, RAM_HASH, FRAME_HASH),
                 (17, NEXT_RAM_HASH, NEXT_FRAME_HASH),
                 (16, NEXT_RAM_HASH, NEXT_FRAME_HASH))
        for sequence, ram_hash, frame_hash in cases:
            with self.subTest(sequence=sequence, ram_hash=ram_hash, frame_hash=frame_hash):
                fresh = faced_snapshot(move_screen(), capture_seq=sequence,
                                       ram_sha256=ram_hash, frame_sha256=frame_hash)
                transport = MockTransport([fresh], advance_captures=False)
                planner = self.planner(transport=transport, allow_input=True)
                plan = planner.plan(initial, "move:0")
                error = self.assertError("CAPTURE_SEQUENCE", planner.execute, plan)
                self.assertFalse(error.input_sent)
                self.assertEqual(transport.touch_attempts, [])
                self.assertEqual(error.evidence["actual_capture_seq"], sequence)

        mismatched = faced_snapshot(move_screen(), capture_seq=18)
        mismatched["arrival_facing"]["capture_seq"] = 17
        transport = MockTransport([mismatched], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        self.assertError("ARRIVAL_FACING_SEQUENCE", planner.execute, plan)
        self.assertEqual(transport.touch_attempts, [])

        planned_action = faced_snapshot(action_screen())
        preflight = faced_snapshot(action_screen(), capture_seq=18)
        transition = faced_snapshot(move_screen(), capture_seq=18)
        transport = MockTransport([preflight, transition], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(planned_action, "move:0")
        error = self.assertError("CAPTURE_SEQUENCE", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.touch_attempts, [(127, 84)])
        self.assertEqual(len(error.evidence["journal"]), 1)

        preflight_move = faced_snapshot(move_screen(), capture_seq=18)
        after = faced_snapshot(close_screen(), capture_seq=18)
        transport = MockTransport([preflight_move, after], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        error = self.assertError("CAPTURE_SEQUENCE", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.touch_attempts, [(64, 56)])
        self.assertEqual(len(error.evidence["journal"]), 1)

    def test_changed_stable_identity_blocks_despite_fresh_captures(self):
        initial = faced_snapshot(move_screen())
        changed = faced_snapshot(move_screen(), capture_seq=18,
                                 ram_sha256=NEXT_RAM_HASH, frame_sha256=NEXT_FRAME_HASH)
        changed["arrival_facing"]["stage"] = "final_return"
        transport = MockTransport([changed], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        error = self.assertError("ARRIVAL_FACING_CHANGED", planner.execute, plan)
        self.assertFalse(error.input_sent)
        self.assertEqual(transport.touch_attempts, [])
        self.assertEqual(error.evidence["actual_capture_seq"], 18)
        self.assertNotEqual(error.evidence["actual_facing_identity"], plan.facing_identity)

        planned_action = faced_snapshot(action_screen())
        preflight = faced_snapshot(action_screen(), capture_seq=18,
                                   ram_sha256=NEXT_RAM_HASH, frame_sha256=NEXT_FRAME_HASH)
        transition = faced_snapshot(move_screen(), capture_seq=19,
                                    ram_sha256="4" * 64, frame_sha256="5" * 64)
        transition["arrival_facing"]["stage"] = "final_return"
        transport = MockTransport([preflight, transition], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(planned_action, "move:0")
        error = self.assertError("ARRIVAL_FACING_CHANGED", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.touch_attempts, [(127, 84)])
        self.assertEqual(len(error.evidence["journal"]), 1)

    def test_list_tuple_same_order_is_accepted_with_capture_changes(self):
        planned = container_snapshot(action_screen(), 17, RAM_HASH, FRAME_HASH, tuple)
        preflight = container_snapshot(action_screen(), 18, NEXT_RAM_HASH,
                                       NEXT_FRAME_HASH, list)
        tuple_equivalent = container_snapshot(action_screen(), 18, NEXT_RAM_HASH,
                                              NEXT_FRAME_HASH, tuple)
        transition = container_snapshot(move_screen(), 19, "4" * 64, "5" * 64, tuple)
        after = container_snapshot(close_screen(), 20, "6" * 64, "7" * 64, list)

        list_identity = w5facing.facing_identity(preflight["arrival_facing"])
        tuple_identity = w5facing.facing_identity(tuple_equivalent["arrival_facing"])
        self.assertEqual(canonical_identity(preflight["arrival_facing"]),
                         canonical_identity(tuple_equivalent["arrival_facing"]))
        self.assertEqual(w5facing.identity_digest(preflight["arrival_facing"]),
                         w5facing.identity_digest(tuple_equivalent["arrival_facing"]))
        self.assertEqual(w5facing.capture_digest(preflight["arrival_facing"]),
                         w5facing.capture_digest(tuple_equivalent["arrival_facing"]))
        self.assertEqual(list_identity, tuple_identity)
        self.assertIsInstance(list_identity["crossing_key"], tuple)
        self.assertIsInstance(list_identity["script_timing"]["crossing_key"], tuple)
        self.assertIsNot(list_identity["script_timing"],
                         preflight["arrival_facing"]["script_timing"])
        self.assertEqual(w5facing.identity_digest(transition["arrival_facing"]),
                         w5facing.identity_digest(preflight["arrival_facing"]))
        self.assertNotEqual(w5facing.capture_digest(transition["arrival_facing"]),
                            w5facing.capture_digest(preflight["arrival_facing"]))

        transport = MockTransport([preflight, transition, after], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(planned, "move:0")
        result = planner.execute(plan)
        self.assertEqual(result.status, "confirmed")
        self.assertEqual(result.touch_count, 2)
        self.assertEqual(transport.touch_attempts, [(127, 84), (64, 56)])
        self.assertEqual(transport.read_capture_seqs, [18, 19, 20])
        self.assertEqual(tuple(entry.stable_decision_signature for entry in result.journal),
                         plan.stable_journal_signatures)
        self.assertNotEqual(result.decision_signatures, plan.journal_signatures)
        for entry in result.journal:
            self.assertEqual(entry.checkpoint_identity, plan.facing_evidence.checkpoint_identity)
        self.assertEqual(w5facing.identity_digest(result.arrival_facing),
                         plan.facing_evidence.checkpoint_identity)
        self.assertNotEqual(result.capture_digest, plan.capture_digest)
        self.assertIsInstance(preflight["arrival_facing"]["script_timing"]["crossing_key"], list)
        self.assertIsInstance(transition["arrival_facing"]["script_timing"]["crossing_key"], tuple)
        self.assertIsInstance(after["arrival_facing"]["script_timing"]["crossing_key"], list)
        self.assertIsInstance(result.journal[0].arrival_facing["crossing_key"], list)
        self.assertIsInstance(result.journal[1].arrival_facing["crossing_key"], tuple)
        self.assertIsInstance(result.arrival_facing["script_timing"]["crossing_key"], list)

    def test_container_order_rotations_reject_before_input(self):
        key = (319, 320, 320, 1)
        rotated = (1, 319, 320, 320)
        initial = container_snapshot(move_screen(), 17, RAM_HASH, FRAME_HASH, tuple, key)
        fresh = container_snapshot(move_screen(), 18, NEXT_RAM_HASH,
                                   NEXT_FRAME_HASH, tuple, rotated)
        self.assertEqual(initial["position"], fresh["position"])
        self.assertNotEqual(canonical_identity(initial["arrival_facing"]),
                            canonical_identity(fresh["arrival_facing"]))
        self.assertNotEqual(w5facing.identity_digest(initial["arrival_facing"]),
                            w5facing.identity_digest(fresh["arrival_facing"]))

        transport = MockTransport([fresh], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        self.assertEqual(planner.plan(fresh, "move:0").move_id, 33)
        error = self.assertError("ARRIVAL_FACING_CHANGED", planner.execute, plan)
        self.assertFalse(error.input_sent)
        self.assertEqual(transport.reads, 1)
        self.assertEqual(transport.touch_attempts, [])
        self.assertNotEqual(error.evidence["actual_facing_evidence"].checkpoint_identity,
                            plan.facing_evidence.checkpoint_identity)

        planned_action = container_snapshot(action_screen(), 17, RAM_HASH,
                                            FRAME_HASH, tuple, key)
        preflight = container_snapshot(action_screen(), 18, NEXT_RAM_HASH,
                                       NEXT_FRAME_HASH, list, key)
        transition = container_snapshot(move_screen(), 19, "4" * 64,
                                        "5" * 64, tuple, rotated)
        transport = MockTransport([preflight, transition], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(planned_action, "move:0")
        error = self.assertError("ARRIVAL_FACING_CHANGED", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.touch_attempts, [(127, 84)])
        self.assertEqual(len(error.evidence["journal"]), 1)
        self.assertError("DUPLICATE_DECISION", planner.execute, plan)
        self.assertEqual(transport.touch_attempts, [(127, 84)])

    def test_current_capture_hash_mismatches_block_zero_further_touch(self):
        initial = faced_snapshot(move_screen())
        bad_ram = faced_snapshot(move_screen(), capture_seq=18)
        bad_ram["ram"] = SimpleNamespace(sha256=NEXT_RAM_HASH)
        bad_frame = faced_snapshot(move_screen(), capture_seq=18)
        bad_frame["evidence"]["before"]["frame_sha256"] = NEXT_FRAME_HASH
        for fresh in (bad_ram, bad_frame):
            with self.subTest(kind="preflight"):
                transport = MockTransport([fresh], advance_captures=False)
                planner = self.planner(transport=transport, allow_input=True)
                plan = planner.plan(initial, "move:0")
                error = self.assertError("ARRIVAL_FACING_HASH_MISMATCH", planner.execute, plan)
                self.assertFalse(error.input_sent)
                self.assertEqual(transport.touch_attempts, [])

        planned_action = faced_snapshot(action_screen())
        preflight = faced_snapshot(action_screen(), capture_seq=18,
                                   ram_sha256=NEXT_RAM_HASH, frame_sha256=NEXT_FRAME_HASH)
        transition = faced_snapshot(move_screen(), capture_seq=19)
        transition["ram"] = SimpleNamespace(sha256=NEXT_RAM_HASH)
        transport = MockTransport([preflight, transition], advance_captures=False)
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(planned_action, "move:0")
        error = self.assertError("ARRIVAL_FACING_HASH_MISMATCH", planner.execute, plan)
        self.assertTrue(error.input_sent)
        self.assertEqual(transport.touch_attempts, [(127, 84)])
        self.assertEqual(len(error.evidence["journal"]), 1)

    def test_raw_initial_and_checkpoint_hash_attestations(self):
        initial = faced_snapshot(move_screen(), raw_initial_facing())
        after = faced_snapshot(close_screen(), raw_initial_facing())
        transport = MockTransport([initial, after])
        planner = self.planner(transport=transport, allow_input=True)
        plan = planner.plan(initial, "move:0")
        result = planner.execute(plan)
        self.assertEqual(result.status, "confirmed")
        self.assertEqual(result.checkpoint, "raw_initial")
        self.assertEqual(result.authorized_timing_digest, w5fight._hash(None))
        self.assertEqual(result.journal[0].authorized_timing_digest, w5fight._hash(None))
        post_script = self.planner().plan(faced_snapshot(move_screen()), "move:0")
        self.assertNotEqual(post_script.facing_evidence.authorized_timing_digest,
                            result.authorized_timing_digest)

        def hashed():
            raw = faced_snapshot(move_screen())
            raw["arrival_facing"].update({
                "before_ram_sha256": "0" * 64, "after_ram_sha256": "0" * 64,
                "before_frame_sha256": "1" * 64, "after_frame_sha256": "1" * 64,
            })
            return raw

        self.assertEqual(self.planner().plan(hashed(), "move:0").move_id, 33)
        incomplete = hashed()
        del incomplete["arrival_facing"]["after_frame_sha256"]
        self.assertError("ARRIVAL_FACING_UNPROVEN", self.planner().plan, incomplete, "move:0")
        mismatch = hashed()
        mismatch["arrival_facing"]["after_ram_sha256"] = "2" * 64
        self.assertError("ARRIVAL_FACING_HASH_MISMATCH", self.planner().plan, mismatch, "move:0")
        invalid = hashed()
        invalid["arrival_facing"]["before_ram_sha256"] = "A" * 64
        self.assertError("ARRIVAL_FACING_HASH_INVALID", self.planner().plan, invalid, "move:0")


if __name__ == "__main__":
    unittest.main()
