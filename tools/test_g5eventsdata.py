import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: E402,F401

import g5battlekind  # noqa: E402
import g5events  # noqa: E402
import g5eventsdata as d  # noqa: E402
import g5trainerdata as td  # noqa: E402


def event_work(defeated=(), spawn=(), size=None):
    raw = bytearray(g5events.EVENT_WORK_SIZE if size is None else size)
    for flag in defeated:
        raw[g5events.EVENT_FLAG_OFFSET + (flag >> 3)] |= 1 << (flag % 8)
    for flag in spawn:
        raw[g5events.EVENT_FLAG_OFFSET + (flag >> 3)] |= 1 << (flag % 8)
    return bytes(raw)


def battle_evidence(competitor=0, rule=0, multi_mode=0, trainer_ids=None,
                    trainer_types=None, **overrides):
    evidence = {
        "competitor": competitor, "rule": rule, "multi_mode": multi_mode,
        "net_handle": 0, "comm_pos": 0, "net_id": 0, "owns_slots": 0,
        "own_client": 0, "trainer_ids": dict(trainer_ids or {}),
        "trainer_types": dict(trainer_types or {}),
    }
    evidence.update(overrides)
    return evidence


def evidence_from_layout(layout, competitor=g5battlekind.COMPETITOR_TRAINER):
    """Feed actual decoder output into classify_battle without rule remapping."""
    evidence = battle_evidence(competitor=competitor)
    evidence.update(layout)
    evidence["trainer_ids"] = dict(layout["trainer_slots"])
    evidence["trainer_types"] = {slot: 0 for slot in range(4)}
    return evidence


class EventIdMappingTests(unittest.TestCase):
    def test_known_event_ids(self):
        expected = {
            3001: (1, 1421, "Route 2"),
            3015: (15, 1435, "Zone 321"),
            3418: (418, 1838, "Zone 153"),
        }
        for event_id, (trainer_id, defeat_flag, note) in expected.items():
            with self.subTest(event_id=event_id):
                info = d.event_id_info(event_id)
                self.assertEqual(info.status, d.SUPPORTED)
                self.assertEqual((info.trainer_id, info.defeat_flag),
                                 (trainer_id, defeat_flag))
                self.assertIn(note, info.note)
                self.assertEqual(info.blocker, None)

    def test_known_non_trainer_and_null_event_ids(self):
        for event_id in (6, d.NON_TRAINER_EVENT_ID):
            with self.subTest(event_id=event_id):
                info = d.event_id_info(event_id)
                self.assertEqual(info.status, d.UNSUPPORTED)
                self.assertEqual(info.trainer_id, None)
                self.assertIsNotNone(info.blocker)
        for event_id in (3000, 5000):
            with self.subTest(event_id=event_id):
                info = d.event_id_info(event_id)
                self.assertEqual(info.status, d.UNSUPPORTED)
                self.assertEqual((info.trainer_id, info.defeat_flag), (0, 1420))
                self.assertIn("null trainer id 0", info.blocker)
        self.assertIn("non-trainer", d.event_id_info(6).note)

    def test_unknown_event_ids_fail_closed(self):
        for event_id in (-1, 0, 2999, 0x10000, True, 3000.0, "3001", None):
            with self.subTest(event_id=event_id):
                info = d.event_id_info(event_id)
                self.assertEqual(info.status, d.UNSUPPORTED)
                self.assertEqual(info.defeat_flag, None)
                self.assertIsNone(info.trainer_id)


class DefeatEvidenceTests(unittest.TestCase):
    def test_read_back_of_clear_and_set(self):
        clear = d.defeat_evidence(event_work(), 3001, 77, 616)
        self.assertEqual(clear["status"], d.SUPPORTED)
        self.assertTrue(clear["read_valid"])
        self.assertEqual((clear["trainer_id"], clear["defeat_flag"]), (1, 1421))
        self.assertEqual((clear["defeated"], clear["spawn_flag_value"]), (0, 0))
        self.assertTrue(clear["defeat_valid"])
        self.assertTrue(clear["spawn_flag_valid"])

        set_work = event_work(defeated=(1421,), spawn=(77,))
        set_ = d.defeat_evidence(set_work, 3001, 77, 616)
        self.assertEqual(set_["status"], d.SUPPORTED)
        self.assertEqual((set_["defeated"], set_["spawn_flag_value"]), (1, 1))

    def test_contradictory_records_fail_closed(self):
        for kwargs in (
            {"event_id": 3000}, {"event_id": d.NON_TRAINER_EVENT_ID},
            {"event_flag": 0}, {"event_flag": g5events.EVENT_FLAG_MAX + 1},
            {"event_flag": True}, {"trainer_count": 1}, {"trainer_count": 616.0},
        ):
            args = {"event_work": event_work(), "event_id": 3001,
                    "event_flag": 77, "trainer_count": 616}
            args.update(kwargs)
            with self.subTest(**kwargs):
                result = d.defeat_evidence(**args)
                self.assertEqual(result["status"], d.UNSUPPORTED)
                self.assertFalse(result["read_valid"])
                self.assertIsNone(result["defeated"])
                self.assertIsNotNone(result["blocker"])

    def test_missing_chain_evidence_fails_closed(self):
        for work in (None, b"", event_work(size=g5events.EVENT_WORK_SIZE - 1),
                     event_work(size=g5events.EVENT_WORK_BLOCK_SIZE + 1)):
            with self.subTest(work_len=len(work) if work else None):
                result = d.defeat_evidence(work, 3001, 77, 616)
                self.assertEqual(result["status"], d.UNSUPPORTED)
                self.assertFalse(result["defeat_valid"])
                self.assertFalse(result["spawn_flag_valid"])
                self.assertIsNone(result["defeated"])
        bad_block = d.defeat_evidence(event_work(), 3001, 77, 616, 0x2C)
        self.assertEqual(bad_block["status"], d.UNSUPPORTED)


class TransitionTests(unittest.TestCase):
    def test_clear_to_set_is_blocked_not_proven(self):
        before = d.defeat_evidence(event_work(), 3001, 77, 616)
        after = d.defeat_evidence(event_work(defeated=(1421,)), 3001, 77, 616)
        result = d.defeat_transition(before, after)
        self.assertEqual(result["status"], d.BLOCKED)
        self.assertEqual(result["transition"], "clear_to_set")
        self.assertEqual((result["from_defeated"], result["to_defeated"]), (0, 1))
        self.assertFalse(result["observed"])
        self.assertFalse(result["transition_proven"])
        self.assertIn("not observed live", result["blocker"])

    def test_unknown_and_reverse_transitions(self):
        def snap(value):
            return d.defeat_evidence(event_work(defeated=(1421,) if value else ()),
                                     3001, 77, 616)

        stable = d.defeat_transition(snap(0), snap(0))
        self.assertEqual(stable["status"], d.UNKNOWN)
        self.assertEqual(stable["transition"], "none")
        self.assertFalse(stable["observed"])
        self.assertFalse(stable["transition_proven"])

        reverse = d.defeat_transition(snap(1), snap(0))
        self.assertEqual(reverse["status"], d.BLOCKED)
        self.assertEqual(reverse["transition"], "set_to_clear")
        self.assertFalse(reverse["transition_proven"])

    def test_transition_with_missing_or_contradictory_snapshots(self):
        for before, after in ((None, None), ({}, {}),
                              ({"status": d.SUPPORTED}, {"status": d.UNSUPPORTED})):
            with self.subTest(before=before, after=after):
                result = d.defeat_transition(before, after)
                self.assertEqual(result["status"], d.UNSUPPORTED)
                self.assertFalse(result["observed"])
                self.assertFalse(result["transition_proven"])
        first = d.defeat_evidence(event_work(), 3001, 77, 616)
        second = d.defeat_evidence(event_work(), 3015, 77, 616)
        mismatch = d.defeat_transition(first, second)
        self.assertEqual(mismatch["status"], d.BLOCKED)
        self.assertEqual(mismatch["transition"], "different_trainer")
        invalid = d.defeat_transition(
            dict(first, defeated=2), dict(first, defeated=1))
        self.assertEqual(invalid["status"], d.UNSUPPORTED)


class BattleClassificationTests(unittest.TestCase):
    def test_wild_and_trainer_local_modes(self):
        wild = d.classify_battle(battle_evidence())
        self.assertEqual((wild["status"], wild["kind"]), (d.SUPPORTED, "wild"))
        self.assertFalse(wild["live_verified"])
        trainer = d.classify_battle(battle_evidence(
            competitor=g5battlekind.COMPETITOR_TRAINER,
            trainer_ids={1: 7}, trainer_types={1: 0}))
        self.assertEqual((trainer["status"], trainer["kind"]), (d.SUPPORTED, "trainer"))
        subway = d.classify_battle(battle_evidence(
            competitor=g5battlekind.COMPETITOR_SUBWAY, rule=1,
            trainer_ids={1: 2}, trainer_types={1: 0}))
        self.assertEqual((subway["status"], subway["kind"]), (d.SUPPORTED, "trainer"))
        double = d.classify_battle(battle_evidence(
            competitor=g5battlekind.COMPETITOR_TRAINER, rule=1, multi_mode=3,
            trainer_ids={1: 2, 2: 3, 3: 4}, trainer_types={1: 0, 2: 0, 3: 0}))
        self.assertEqual(double["status"], d.SUPPORTED)
        self.assertEqual(double["kind"], "trainer")
        self.assertEqual(double["required_slots"], (1, 2, 3))
        tag = d.classify_battle(battle_evidence(
            competitor=g5battlekind.COMPETITOR_TRAINER, rule=1, multi_mode=4,
            trainer_ids={1: 2, 3: 4}, trainer_types={1: 0, 3: 0}))
        self.assertEqual(tag["status"], d.SUPPORTED)
        self.assertEqual(tag["layout"], "tag")
        self.assertEqual(tag["required_slots"], (1, 3))

    def test_unsupported_competitors_and_layouts(self):
        cases = (
            battle_evidence(competitor=g5battlekind.COMPETITOR_LINK),
            battle_evidence(competitor=g5battlekind.COMPETITOR_DEMO),
            battle_evidence(rule=2),
            battle_evidence(multi_mode=1),
            battle_evidence(net_handle=1),
            battle_evidence(comm_pos=1),
            battle_evidence(net_id=1),
            battle_evidence(own_client=1),
            battle_evidence(owns_slots=1),
            battle_evidence(trainer_ids={1: 7}),
            battle_evidence(competitor=g5battlekind.COMPETITOR_TRAINER,
                            rule=0, multi_mode=4, trainer_ids={1: 2, 3: 4},
                            trainer_types={1: 0, 3: 0}),
        )
        for evidence in cases:
            with self.subTest(evidence=evidence):
                result = d.classify_battle(evidence)
                self.assertEqual(result["status"], d.UNSUPPORTED)
                self.assertEqual(result["kind"], d.UNSUPPORTED)
                self.assertIsNotNone(result["blocker"])

    def test_unproven_local_multi_modes_are_blocked(self):
        for multi_mode in (1, 2):
            with self.subTest(multi_mode=multi_mode):
                result = d.classify_battle(battle_evidence(
                    competitor=g5battlekind.COMPETITOR_TRAINER,
                    rule=1, multi_mode=multi_mode,
                    trainer_ids={1: 2, 2: 3, 3: 4},
                    trainer_types={1: 0, 2: 0, 3: 0}))
                self.assertEqual(result["status"], d.BLOCKED)
                self.assertEqual(result["kind"], d.UNKNOWN)
                self.assertIn("UNKNOWN/BLOCKED", result["blocker"])

    def test_rule_and_slot_contradictions_fail_closed(self):
        cases = (
            (0, 4, {1: 2, 3: 4}, "rule/multiMode 0/4"),
            (1, 4, {1: 2}, "slot 3"),
            (1, 4, {1: 2, 2: 8, 3: 4}, "slot 2"),
            (1, 3, {1: 2, 3: 4}, "slot 2"),
            (0, 0, {1: 2, 2: 8}, "slot 2"),
        )
        for rule, multi_mode, trainer_ids, message in cases:
            with self.subTest(rule=rule, multi_mode=multi_mode, trainer_ids=trainer_ids):
                result = d.classify_battle(battle_evidence(
                    competitor=g5battlekind.COMPETITOR_TRAINER,
                    rule=rule, multi_mode=multi_mode,
                    trainer_ids=trainer_ids,
                    trainer_types={slot: 0 for slot in trainer_ids}))
                self.assertEqual(result["status"], d.UNSUPPORTED)
                self.assertIn(message, result["blocker"])

    def test_missing_and_contradictory_chain_evidence(self):
        evidence = battle_evidence()
        del evidence["competitor"]
        missing = d.classify_battle(evidence)
        self.assertEqual(missing["status"], d.UNSUPPORTED)
        self.assertIn("missing chain evidence", missing["blocker"])
        for bad in (None, [], "wild", {"competitor": 0}):
            with self.subTest(bad=bad):
                self.assertEqual(d.classify_battle(bad)["status"], d.UNSUPPORTED)
        bad_types = battle_evidence(trainer_ids={1: True})
        self.assertEqual(d.classify_battle(bad_types)["status"], d.UNSUPPORTED)
        sentinel = battle_evidence(competitor=g5battlekind.COMPETITOR_TRAINER,
                                   trainer_ids={1: 0xFFFF}, trainer_types={1: 0})
        self.assertEqual(d.classify_battle(sentinel)["status"], d.UNSUPPORTED)
        zero_id = battle_evidence(competitor=g5battlekind.COMPETITOR_TRAINER,
                                  trainer_ids={1: 0}, trainer_types={1: 0})
        self.assertEqual(d.classify_battle(zero_id)["status"], d.UNSUPPORTED)
        conflicting_type = battle_evidence(competitor=g5battlekind.COMPETITOR_TRAINER,
                                           trainer_ids={1: 7}, trainer_types={2: 1})
        self.assertEqual(d.classify_battle(conflicting_type)["status"], d.UNSUPPORTED)


class CrossModuleLayoutTests(unittest.TestCase):
    def test_actual_decoder_layouts_feed_classify_battle(self):
        cases = (
            ((0, 0, 1, 0), "single", 0, 0),
            ((1, 0, 2, 0), "double", 1, 0),
            ((2, 0, 3, 0), "triple", 2, 0),
            ((3, 0, 4, 0), "rotation", 3, 0),
            ((0, 0, 1, 2), "tag", 1, 4),
            ((1, 9, 1, 2), "multi", 1, 3),
        )
        for args, label, setup_rule, multi_mode in cases:
            with self.subTest(args=args):
                layout = td.decode_trainer_layout(*args)
                self.assertTrue(layout["supported"])
                self.assertEqual(layout["field_rule"], args[0])
                result = d.classify_battle(evidence_from_layout(layout))
                self.assertEqual(result["status"], d.SUPPORTED, result["blocker"])
                self.assertEqual(result["kind"], "trainer")
                self.assertEqual(result["layout"], label)
                self.assertEqual(result["rule"], setup_rule)
                self.assertEqual(result["multi_mode"], multi_mode)

        tag = td.decode_trainer_layout(0, 0, 1, 2)
        self.assertEqual(
            (tag["field_rule"], tag["rule"], tag["setup_rule"], tag["multi_mode"]),
            (0, 1, 1, 4))
        self.assertEqual(tag["trainer_slots"], {1: 1, 3: 2})
        wrong_rule = evidence_from_layout(tag)
        wrong_rule["rule"] = wrong_rule["field_rule"]
        rejected = d.classify_battle(wrong_rule)
        self.assertEqual(rejected["status"], d.UNSUPPORTED)
        self.assertIn("rule/multiMode 0/4", rejected["blocker"])

    @unittest.skipUnless(os.path.exists(td.ROM_PATH), "local White ROM is required")
    def test_every_rom_backed_layout_cross_classifies(self):
        catalog = td.load_catalog()
        layouts = []
        for row in catalog.all():
            if row["role"] == "required_double":
                layouts.extend(variant["layout"] for variant in row["variants"])
            else:
                layouts.append(row["layout"])
        self.assertEqual(len(layouts), 21)
        for layout in layouts:
            with self.subTest(layout=layout["layout"], rule=layout["rule"],
                              multi_mode=layout["multi_mode"]):
                result = d.classify_battle(evidence_from_layout(layout))
                self.assertEqual(result["status"], d.SUPPORTED, result["blocker"])
                self.assertEqual(result["kind"], "trainer")


if __name__ == "__main__":
    unittest.main()
