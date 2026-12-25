import json
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["MCP_URL"] = "http://offline.invalid/mcp"
os.environ["MCP_SESSION_FILE"] = "/tmp/white-offline-tests-no-session"
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5capture
import g5encounters
import g5events
import g5shop
import gen5ram
import w5data

_DEFAULT = object()


def make_headers(event_data_ids, encounter_ids):
    raw = bytearray(len(event_data_ids) * g5events.ZONE_HEADER_SIZE)
    for zone, (event_data_id, encounter_id) in enumerate(zip(event_data_ids, encounter_ids)):
        offset = zone * g5events.ZONE_HEADER_SIZE
        struct.pack_into("<H", raw, offset + g5events.EVENT_DATA_ID_OFFSET, event_data_id)
        struct.pack_into("<H", raw, offset + g5encounters.ENCOUNT_ID_OFFSET, encounter_id)
    return raw


def npc_raw(obj_id, event_type=0, event_id=0, event_flag=0, dir_header=0, range_raw=0):
    raw = struct.pack(
        "<10HhhI", obj_id, 0, 0, event_type, event_flag, event_id, dir_header,
        range_raw, 0, 0, 0, 0, 0)
    return raw + struct.pack("<HHi", 10, 20, 0)


def make_zone_member(npcs_raw):
    """One a/1/2/5 member: no bg/connect/position sections, NPCs only."""
    end = 8 + len(npcs_raw) * g5events.NPC_SIZE
    raw = bytearray(end)
    struct.pack_into("<I", raw, 0, end - 4)
    raw[5] = len(npcs_raw)
    for index, npc in enumerate(npcs_raw):
        start = 8 + index * g5events.NPC_SIZE
        raw[start:start + g5events.NPC_SIZE] = npc
    return bytes(raw)


def make_event_work(flags=()):
    raw = bytearray(g5events.EVENT_WORK_BLOCK_SIZE)
    for flag in flags:
        raw[g5events.EVENT_FLAG_OFFSET + (flag >> 3)] |= 1 << (flag % 8)
    return bytes(raw)


def make_encounter_member():
    raw = bytearray(g5encounters.ENCOUNTER_BLOCK_SIZE)
    raw[:7] = bytes((8, 0, 1, 0, 0, 0, 0))
    raw[7] = 0x80
    struct.pack_into("<HBB", raw, 8, 504, 4, 4)
    return bytes(raw)


def model(object_id, event_id, event_flag=0):
    return {"object_id": object_id, "event_id": event_id, "event_flag": event_flag,
            "x": 1, "y": 2, "dir_disp": 0, "facing": "up"}


def run_trainers(npcs_raw, models, *, work_valid=True, work_raw=_DEFAULT,
                 trainer_count=616, field=_DEFAULT, headers=None, members=None):
    headers = headers if headers is not None else make_headers([0], [0xFFFF])
    members = members if members is not None else [make_zone_member(npcs_raw)]
    if work_raw is _DEFAULT:
        work_raw = make_event_work()
    if field is _DEFAULT:
        field = {"zone": 0}
    work = {"valid": work_valid, "address": 0x02200000 if work_valid else None,
            "block_size": g5events.EVENT_WORK_BLOCK_SIZE,
            "crosscheck_address": None, "raw": work_raw if work_valid else None}
    with mock.patch.object(w5data, "_rom_tables",
                           return_value=(headers, members, [], trainer_count)), \
            mock.patch.object(w5data.gen5ram, "game_system", return_value=field), \
            mock.patch.object(w5data.gen5ram, "field_models", return_value=models), \
            mock.patch.object(w5data.g5events, "read_event_work_block", return_value=work):
        return w5data.trainer_state(object())


class BagStateTests(unittest.TestCase):
    def test_bag_balls_and_money_reuse_g5capture(self):
        ram = object()
        table = mock.Mock()
        table.ball_ids = tuple(g5capture.BALL_IDS)
        table.battle_ball_ids = tuple(range(1, 17)) + (576,)
        with mock.patch.object(w5data, "_item_table", return_value=table), \
                mock.patch.object(w5data.g5capture, "read_bag", return_value={"items": []}) as read_bag, \
                mock.patch.object(w5data.g5capture, "ball_inventory",
                                  return_value={"counts": {}, "total": 0}) as balls, \
                mock.patch.object(w5data.g5capture, "read_money", return_value=4612) as money:
            result = w5data.bag_state(ram)
        read_bag.assert_called_once_with(ram)
        balls.assert_called_once_with(ram)
        money.assert_called_once_with(ram)
        self.assertEqual(result, {"bag": {"items": []}, "balls": {"counts": {}, "total": 0},
                                  "money": 4612,
                                  "ball_metadata": {
                                      "ball_ids": list(g5capture.BALL_IDS),
                                      "battle_ball_ids": list(range(1, 17)) + [576]}})


class StorageStateTests(unittest.TestCase):
    def test_storage_shapes_typed_evidence_without_raw_bytes(self):
        mon = {"exists": True, "species_id": 498, "pid": 1, "tid": 2, "sid": 3,
               "party_decoded": False, "box_decoded": True, "checksum_failed": False,
               "checksum_valid": True, "egg": False, "bad_egg": False,
               "species_param": 498, "species_or_egg": 498, "raw": b"\x00" * 0x88,
               "party_stats": {"level": 11, "hp": 35, "max_hp": 35}}
        empty = dict(mon, exists=False, species_id=0, raw=b"\x00" * 0x88)
        empty.pop("party_stats")
        storage = {"party": {"capacity": 6, "count": 1, "slots": [mon] + [empty] * 5},
                   "boxes": {"current": 0, "usable": 8, "header": b"\x00" * 0x3E0,
                             "slots": [[empty] * 30 for _ in range(24)]}}
        with mock.patch.object(w5data.g5capture, "read_storage", return_value=storage) as read:
            result = w5data.storage_state(object())
        read.assert_called_once()
        self.assertEqual(result["party"]["count"], 1)
        self.assertEqual(result["party"]["slots"][0]["party_stats"]["level"], 11)
        self.assertEqual(result["boxes"]["current"], 0)
        self.assertEqual(result["boxes"]["usable"], 8)
        self.assertEqual(len(result["boxes"]["slots"]), 24)
        self.assertEqual(len(result["boxes"]["slots"][0]), 30)
        for slot in result["party"]["slots"] + result["boxes"]["slots"][0]:
            self.assertNotIn("raw", slot)
        json.dumps(result)


class EncounterStateTests(unittest.TestCase):
    def run_encounters(self, ram, zone=None, field=_DEFAULT, headers=None, members=None):
        headers = headers if headers is not None else make_headers([0, 0], [0, 0xFFFF])
        members = members if members is not None else [make_encounter_member()]
        if field is _DEFAULT:
            field = {"zone": 0}
        with mock.patch.object(w5data, "_rom_tables",
                               return_value=(headers, [], members, 616)), \
                mock.patch.object(w5data.gen5ram, "game_system", return_value=field) as gs:
            result = w5data.encounter_state(ram, zone)
        return result, gs

    def test_explicit_zone_skips_field_read(self):
        result, gs = self.run_encounters(object(), zone=0)
        gs.assert_not_called()
        self.assertEqual(result["status"], "supported")
        self.assertTrue(result["supported"])
        self.assertEqual(result["zone"], 0)
        self.assertEqual(result["encounter_id"], 0)
        self.assertEqual(result["value"]["rates"]["grass"], 8)
        self.assertEqual(result["value"]["methods"]["grass"][0]["species"], 504)

    def test_zone_resolved_from_live_field(self):
        result, _gs = self.run_encounters(object())
        self.assertEqual(result["status"], "supported")

    def test_no_encounter_table_is_typed_no_table(self):
        result, _gs = self.run_encounters(object(), zone=1)
        self.assertEqual(result["status"], "no_table")
        self.assertFalse(result["supported"])
        self.assertIn("0xFFFF", result["blocker"])

    def test_missing_zone_fails_closed_without_raising(self):
        result, _gs = self.run_encounters(object(), field=None)
        self.assertEqual(result["status"], "unsupported")
        self.assertFalse(result["supported"])
        self.assertIsNone(result["zone"])

    def test_invalid_zone_id_is_unsupported(self):
        result, _gs = self.run_encounters(object(), zone=9)
        self.assertEqual(result["status"], "unsupported")
        self.assertIn("invalid zone id", result["blocker"])


class TrainerStateTests(unittest.TestCase):
    def test_join_success_keeps_spawn_defeat_and_presence_distinct(self):
        npcs = [
            npc_raw(3, event_type=1, event_id=3001, dir_header=0, range_raw=4),
            npc_raw(4, event_type=1, event_id=3002, dir_header=1, range_raw=4),
            npc_raw(5, event_type=0, event_id=10000),
            npc_raw(6, event_type=1, event_id=3003, event_flag=50, dir_header=0, range_raw=4),
        ]
        models = [model(3, 3001), model(4, 3002), model(5, 10000)]
        work = make_event_work(flags=(1421, 50))  # trainer 1 defeated; npc 6 spawn flag set
        result = run_trainers(npcs, models, work_raw=work)
        self.assertEqual(result["zone"], 0)
        self.assertEqual(result["trainer_count"], 616)
        self.assertEqual(result["event_work"], {"valid": True, "address": 0x02200000})
        self.assertEqual([t["object_id"] for t in result["trainers"]], [3, 4, 5])
        self.assertTrue(all(t["present"] for t in result["trainers"]))
        defeated, active, other = (t["classification"] for t in result["trainers"])
        self.assertEqual(defeated["class"], "trainer_eye")
        self.assertTrue(defeated["eye_candidate"])
        self.assertEqual(defeated["defeated"], 1)
        self.assertFalse(defeated["eye_active"])
        self.assertTrue(defeated["spawn_eligible"])
        self.assertEqual(active["defeated"], 0)
        self.assertTrue(active["eye_active"])
        self.assertEqual(other["class"], "other")
        self.assertFalse(other["eye_candidate"])
        self.assertEqual(len(result["absent_npcs"]), 1)
        absent = result["absent_npcs"][0]
        self.assertEqual(absent["object_id"], 6)
        self.assertFalse(absent["present"])
        self.assertIsNone(absent["live"])
        self.assertEqual(absent["classification"]["class"], "trainer_eye")
        self.assertFalse(absent["classification"]["spawn_eligible"])
        self.assertFalse(absent["classification"]["eye_active"])
        json.dumps(result)

    def test_missing_join_is_rejected(self):
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers([npc_raw(3, event_id=3001)], [model(9, 3001)])
        self.assertEqual(ctx.exception.code, "MISSING_JOIN")

    def test_event_id_mismatch_is_a_missing_join(self):
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers([npc_raw(3, event_id=3001)], [model(3, 9999)])
        self.assertEqual(ctx.exception.code, "MISSING_JOIN")

    def test_event_flag_mismatch_is_a_missing_join(self):
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers([npc_raw(3, event_id=3001, event_flag=7)],
                         [model(3, 3001, event_flag=8)])
        self.assertEqual(ctx.exception.code, "MISSING_JOIN")

    def test_duplicate_confirmed_join_is_rejected(self):
        npcs = [npc_raw(3, event_id=3001), npc_raw(3, event_id=3001)]
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers(npcs, [model(3, 3001)])
        self.assertEqual(ctx.exception.code, "DUPLICATE_JOIN")

    def test_object_id_collision_is_resolved_by_event_confirmation(self):
        npcs = [npc_raw(3, event_id=3001), npc_raw(3, event_id=3002)]
        result = run_trainers(npcs, [model(3, 3002)])
        self.assertEqual(len(result["trainers"]), 1)
        self.assertEqual(result["trainers"][0]["npc"]["event_id"], 3002)
        self.assertEqual([n["npc"]["event_id"] for n in result["absent_npcs"]], [3001])

    def test_two_live_models_joining_one_npc_are_rejected(self):
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers([npc_raw(3, event_id=3001)],
                         [model(3, 3001), model(3, 3001)])
        self.assertEqual(ctx.exception.code, "DUPLICATE_JOIN")

    def test_invalid_event_work_fails_closed_per_npc(self):
        npcs = [npc_raw(3, event_type=1, event_id=3001, event_flag=50, range_raw=4),
                npc_raw(5, event_type=0, event_id=10000)]
        result = run_trainers(npcs, [model(3, 3001, event_flag=50), model(5, 10000)],
                              work_valid=False)
        self.assertEqual(result["event_work"], {"valid": False, "address": None})
        flagged, plain = (t["classification"] for t in result["trainers"])
        self.assertEqual(flagged["status"], "unsupported")
        self.assertEqual(flagged["class"], "unsupported")
        self.assertIn("spawn flag", flagged["blocker"])
        self.assertEqual(plain["class"], "other")

    def test_missing_field_system_is_rejected(self):
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers([], [], field=None)
        self.assertEqual(ctx.exception.code, "NO_FIELD")

    def test_missing_zone_is_rejected(self):
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers([], [], field={"zone": None})
        self.assertEqual(ctx.exception.code, "NO_ZONE")

    def test_bad_zone_event_member_is_rejected(self):
        headers = make_headers([7], [0xFFFF])
        with self.assertRaises(w5data.DataError) as ctx:
            run_trainers([], [], headers=headers, members=[make_zone_member([])])
        self.assertEqual(ctx.exception.code, "BAD_ZONE_EVENTS")


class ShopStateTests(unittest.TestCase):
    def run_shop(self, ram, field, chain, script, read_result=None, read_error=None):
        with mock.patch.object(w5data.gen5ram, "game_system", return_value=field), \
                mock.patch.object(w5data.gen5ram, "event_chain", return_value=chain), \
                mock.patch.object(w5data.gen5ram, "script_from_event", return_value=script), \
                mock.patch.object(w5data, "_item_table"), \
                mock.patch.object(w5data.g5shop, "read_bag"), \
                mock.patch.object(w5data.g5shop, "read_shop",
                                  return_value=read_result, side_effect=read_error) as read:
            try:
                result = w5data.shop_state(ram)
            except w5data.DataError as exc:
                result = exc
        return result, read

    def test_no_field_system_is_not_shop(self):
        result, read = self.run_shop(object(), None, [], None)
        self.assertIsInstance(result, w5data.DataError)
        self.assertEqual(result.code, "NOT_SHOP")
        read.assert_not_called()

    def test_empty_event_chain_is_not_shop(self):
        result, read = self.run_shop(object(), {"zone": 1}, [], None)
        self.assertEqual(result.code, "NOT_SHOP")
        read.assert_not_called()

    def test_non_script_event_is_not_shop(self):
        result, read = self.run_shop(object(), {"zone": 1},
                                     [{"func": gen5ram.EVENT_REPORT}], None)
        self.assertEqual(result.code, "NOT_SHOP")
        read.assert_not_called()

    def test_other_wait_is_not_shop_and_never_reads_shop(self):
        script = {"wait": gen5ram.WAIT_PLAIN, "script_work": 0x02100280}
        result, read = self.run_shop(object(), {"zone": 1},
                                     [{"func": gen5ram.EVENT_SCRIPT}], script)
        self.assertEqual(result.code, "NOT_SHOP")
        self.assertIn("StepShopTask", str(result))
        read.assert_not_called()

    def test_later_shop_event_is_not_hidden_by_another_script_wait(self):
        scripts = [
            {"wait": gen5ram.WAIT_PLAIN, "script_work": 0x02100200},
            {"wait": g5shop.SHOP_WAIT, "script_work": 0x02100280},
        ]
        shop = {"task_state": 4, "shop_state": 0, "items": []}
        with mock.patch.object(w5data.gen5ram, "game_system", return_value={"zone": 1}), \
                mock.patch.object(w5data.gen5ram, "event_chain", return_value=[
                    {"func": gen5ram.EVENT_SCRIPT}, {"func": gen5ram.EVENT_SCRIPT}]), \
                mock.patch.object(w5data.gen5ram, "script_from_event", side_effect=scripts), \
                mock.patch.object(w5data, "_item_table"), \
                mock.patch.object(w5data.g5shop, "read_bag") as read_bag, \
                mock.patch.object(w5data.g5shop, "read_shop", return_value=shop) as read:
            result = w5data.shop_state(object())
        self.assertEqual(result, shop)
        read.assert_called_once_with(mock.ANY, 0x02100280, g5shop.SHOP_WAIT)
        read_bag.assert_not_called()

    def test_step_shop_wait_reads_shop_with_script_work(self):
        ram = object()
        script = {"wait": g5shop.SHOP_WAIT, "script_work": 0x02100280}
        shop = {"task_state": 4, "shop_state": 0, "items": []}
        result, read = self.run_shop(ram, {"zone": 1},
                                     [{"func": gen5ram.EVENT_SCRIPT}], script,
                                     read_result=shop)
        read.assert_called_once_with(ram, 0x02100280, g5shop.SHOP_WAIT)
        self.assertEqual(result, shop)

    def test_invalid_shop_task_is_bad_shop(self):
        script = {"wait": g5shop.SHOP_WAIT, "script_work": 0x02100280}
        result, _read = self.run_shop(object(), {"zone": 1},
                                      [{"func": gen5ram.EVENT_SCRIPT}], script,
                                      read_error=ValueError("invalid ScriptWork magic"))
        self.assertEqual(result.code, "BAD_SHOP")
        self.assertIn("magic", str(result))


class BattleKindStateTests(unittest.TestCase):
    def test_wild_and_trainer_results_are_preserved(self):
        for kind in ("wild", "trainer"):
            with self.subTest(kind=kind):
                ram = object()
                payload = {"result": kind, "kind": kind, "class": kind,
                           "supported": True, "blocker": None, "trainer_id": 123}
                with mock.patch.object(w5data.g5battlekind, "classify_battle_kind",
                                       return_value=payload) as classify:
                    result = w5data.battle_kind_state(ram)
                classify.assert_called_once_with(ram)
                self.assertIs(result, payload)
                self.assertNotIn("status", result)

    def test_unsupported_result_is_marked_for_public_error_mapping(self):
        payload = {"result": "unsupported", "supported": False,
                   "blocker": "contradictory trainer slots"}
        with mock.patch.object(w5data.g5battlekind, "classify_battle_kind",
                               return_value=payload):
            result = w5data.battle_kind_state(object())
        self.assertEqual(result["status"], "unsupported")
        self.assertEqual(result["result"], "unsupported")
        self.assertEqual(result["blocker"], "contradictory trainer slots")
        self.assertNotIn("status", payload)


class CaptureStateTests(unittest.TestCase):
    def test_capture_state_is_the_fail_closed_blocker(self):
        result = w5data.capture_state()
        self.assertFalse(result["available"])
        self.assertEqual(result["blocker"], g5capture.CAPTURE_COMMAND_BLOCKER)


if __name__ == "__main__":
    unittest.main()
