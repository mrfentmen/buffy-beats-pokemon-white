import hashlib
import json
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5battlekind as b
import g5rom

FIXTURE = os.path.join(ROOT, "evidence", "white-route2-level11-ram.bin")
FIXTURE_SHA256 = "7d4738c3b56cb2bd8f1b414d5a70960c9157901366f423b8169750756fa13b62"
ROM_SHA256 = "b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6"
MATCHED_WHITE = "/tmp/aletheia/layout/matched_white"

EFFECT = 0x02210000
MAIN = 0x02212000
SETUP = 0x02214000
CORE = 0x02216000
AUX = 0x02218000
INPUT = 0x0221A000
TRAINER_BASE = 0x0221C000
SERVER = 0x0221E000
PLAYER_HANDLE = 0x02220000


class SparseRam:
    def __init__(self):
        self.data = bytearray(b.RAM_SIZE)

    def bytes(self, address, size):
        offset = address - b.RAM_BASE
        if offset < 0 or size < 0 or offset + size > len(self.data):
            raise ValueError("bad synthetic read %x/%x" % (address, size))
        return bytes(self.data[offset:offset + size])

    def write(self, address, fmt, *values):
        struct.pack_into("<" + fmt, self.data, address - b.RAM_BASE, *values)

    def bytes_at(self, address, raw):
        offset = address - b.RAM_BASE
        if offset < 0 or offset + len(raw) > len(self.data):
            raise ValueError("bad synthetic write")
        self.data[offset:offset + len(raw)] = raw


def build_ram(competitor=0, rule=0, multi_mode=0, trainer_ids=None,
              setup_outcome=1, main_outcome=7, result_value=6, escaped=(),
              flags=0, own_client=0, net_handle=0, comm_pos=0, net_id=0,
              owns_slots=0, screen=1, mirror=True,
              server_handler=b.BTL_SERVER_STEP_SELECT_COMMANDS):
    """Build a complete typed chain; trainer_ids maps slot to (id, kind)."""
    trainer_ids = trainer_ids or {}
    if len(escaped) > 4:
        raise ValueError("too many escaped clients")
    ram = SparseRam()
    trainers = [TRAINER_BASE + slot * 0x100 for slot in range(4)]
    ram.write(b.BATTLE_EFFECT_GLOBAL, "I", EFFECT)
    ram.write(EFFECT + b.EFFECT_MODE_OFFSET, "I", rule)
    ram.write(EFFECT + b.EFFECT_COMPETITOR_OFFSET, "I", competitor)
    ram.write(EFFECT + b.EFFECT_MULTI_OFFSET, "I", int(bool(multi_mode)))
    ram.write(EFFECT + b.EFFECT_BATTLE_OFFSET, "I", MAIN)

    ram.write(MAIN + b.MAIN_SETUP_OFFSET, "I", SETUP)
    ram.write(MAIN + b.MAIN_CORE_OFFSET, "I", CORE)
    ram.write(MAIN + b.MAIN_SERVER_OFFSET, "I", SERVER)
    ram.write(MAIN + b.MAIN_OUTCOME_OFFSET, "I", main_outcome)
    ram.write(MAIN + b.MAIN_ESCAPED_COUNT_OFFSET, "I", len(escaped))
    ram.bytes_at(MAIN + b.MAIN_ESCAPED_IDS_OFFSET,
                 bytes(tuple(escaped) + (b.CLIENT_ID_NONE,) * (4 - len(escaped))))
    ram.write(MAIN + b.MAIN_OWN_CLIENT_OFFSET, "B", own_client)
    ram.write(MAIN + b.MAIN_FLAGS_OFFSET, "B", flags)
    ram.write(MAIN + b.MAIN_TRAINERS_OFFSET, "I", PLAYER_HANDLE)

    ram.write(SETUP + b.SETUP_COMPETITOR_OFFSET, "I", competitor)
    ram.write(SETUP + b.SETUP_RULE_OFFSET, "I", rule)
    ram.write(SETUP + b.SETUP_NET_HANDLE_OFFSET, "I", net_handle)
    ram.write(SETUP + b.SETUP_COMM_POS_OFFSET, "B", comm_pos)
    ram.write(SETUP + b.SETUP_NET_ID_OFFSET, "B", net_id)
    ram.write(SETUP + b.SETUP_MULTI_MODE_OFFSET, "B", multi_mode)
    ram.write(SETUP + b.SETUP_OWNS_SLOTS_OFFSET, "B", owns_slots)
    ram.write(SETUP + b.SETUP_OUTCOME_OFFSET, "I", setup_outcome)
    ram.write(SETUP + b.SETUP_RESULT_VALUE_OFFSET, "B", result_value)

    ram.write(CORE + b.CORE_CONTEXT_OFFSET, "I", MAIN)
    ram.write(CORE + b.CORE_AUX_OFFSET, "I", AUX)
    ram.write(AUX + b.AUX_CORE_OFFSET, "I", CORE)
    ram.write(AUX + b.AUX_MAIN_OFFSET, "I", MAIN)
    ram.write(AUX + b.AUX_INPUT_OFFSET, "I", INPUT)
    ram.write(INPUT + b.INPUT_SCREEN_OFFSET, "i", screen)
    ram.write(SERVER + b.SERVER_HANDLER_OFFSET, "I", server_handler | 1)
    ram.write(SERVER + b.SERVER_MAIN_OFFSET, "I", MAIN)

    for slot, (trainer_id, trainer_kind) in trainer_ids.items():
        address = trainers[slot]
        ram.write(SETUP + b.SETUP_TRAINER_DATA_OFFSET + slot * 4, "I", address)
        ram.write(address + b.TRAINER_ID_OFFSET, "I", trainer_id)
        ram.write(address + b.TRAINER_TYPE_OFFSET, "I", trainer_kind)
        if mirror:
            main_slot = MAIN + b.MAIN_TRAINERS_OFFSET + slot * b.MAIN_TRAINER_SLOT_SIZE
            ram.write(main_slot, "I", 0)
            ram.write(main_slot + b.MAIN_TRAINER_TYPE_OFFSET, "H", trainer_kind & 0xFFFF)
            ram.write(main_slot + b.MAIN_TRAINER_ID_OFFSET, "H", trainer_id & 0xFFFF)
    return ram, {"effect": EFFECT, "main": MAIN, "setup": SETUP, "core": CORE,
                 "aux": AUX, "input": INPUT, "server": SERVER, "trainers": trainers}


class SyntheticBattleTests(unittest.TestCase):
    def test_wild_pending_and_evidence_pointers(self):
        ram, addresses = build_ram()
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "wild")
        self.assertTrue(result["supported"])
        self.assertIsNone(result["trainer_id"])
        self.assertEqual(result["outcome_status"], "pending")
        self.assertIsNone(result["outcome"])
        self.assertIsNone(result["outcome_raw"])
        self.assertEqual(result["setup_outcome"], 1)
        self.assertEqual(result["main_outcome"], 7)
        self.assertEqual(result["setup_address"], SETUP)
        self.assertEqual(result["outcome_address"], SETUP + 0x8C)
        self.assertEqual(result["main_outcome_address"], MAIN + 0x444)
        self.assertEqual(result["evidence"]["pointers"]["BtlMain"], MAIN)
        self.assertEqual(result["evidence"]["unproven_derived_offsets"], {})
        resolved = b.resolve_battle_setup(ram)
        self.assertTrue(resolved["valid"])
        self.assertEqual(resolved["setup_address"], SETUP)
        self.assertEqual(resolved["server"], SERVER)
        self.assertEqual(resolved["server_handler"], b.BTL_SERVER_STEP_SELECT_COMMANDS)
        self.assertEqual(result["evidence"]["server_handler_address"], SERVER)

    def test_local_trainer_and_facility_trainer(self):
        for competitor in (1, 2):
            with self.subTest(competitor=competitor):
                ram, _ = build_ram(competitor=competitor, trainer_ids={1: (123, 45)})
                result = b.classify_battle(ram)
                self.assertEqual(result["result"], "trainer")
                self.assertEqual(result["trainer_id"], 123)
                self.assertEqual(result["trainer_kind"], 45)
                self.assertEqual(result["trainer_type"], 45)
                self.assertTrue(result["trainer_id_valid"])
                self.assertEqual(result["trainer_ids"], {1: 123})
                self.assertEqual(result["trainer_id_address"], TRAINER_BASE + 0x100)
                self.assertEqual(result["trainer_kind_address"], TRAINER_BASE + 0x100 + 4)

    def test_multi_trainer_slots_and_unexpected_slot(self):
        for multi, ids in ((1, {1: (11, 21), 2: (12, 22), 3: (13, 23)}),
                           (2, {1: (11, 21), 2: (12, 22), 3: (13, 23)}),
                           (3, {1: (11, 21), 2: (12, 22), 3: (13, 23)}),
                           (4, {1: (11, 21), 3: (13, 23)})):
            with self.subTest(multi=multi):
                ram, _ = build_ram(competitor=1, rule=1, multi_mode=multi, trainer_ids=ids)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "trainer")
                self.assertEqual(result["trainer_ids"], ids and {k: v[0] for k, v in ids.items()})
        for multi in (1, 2):
            ram, _ = build_ram(competitor=1, rule=1, multi_mode=multi,
                               trainer_ids={1: (11, 21)})
            result = b.classify_battle_kind(ram)
            self.assertEqual(result["result"], "unsupported")
            self.assertIn("required slot", result["blocker"])
        ram, _ = build_ram(competitor=1, multi_mode=0,
                           trainer_ids={1: (11, 21), 3: (13, 23)})
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("unexpected trainerId", result["blocker"])

    def test_scripted_wild_is_classified_by_setup_not_species_or_event(self):
        wild, _ = build_ram(competitor=0)
        trainer, _ = build_ram(competitor=1, trainer_ids={1: (123, 45)})
        with mock.patch("gen5ram.battle_state", side_effect=AssertionError("must not be called")):
            wild_result = b.classify_battle_kind(wild)
            trainer_result = b.classify_battle_kind(trainer)
        self.assertEqual(wild_result["result"], "wild")
        self.assertEqual(trainer_result["result"], "trainer")
        self.assertFalse(wild_result["scripted_event_used"])
        self.assertFalse(trainer_result["scripted_event_used"])

    def test_link_demo_nonlocal_and_owned_states_fail_closed(self):
        cases = (
            {"competitor": 3}, {"competitor": 4}, {"competitor": 1, "net_handle": 0x02220000},
            {"competitor": 1, "comm_pos": 1}, {"competitor": 1, "net_id": 1},
            {"competitor": 1, "own_client": 1}, {"competitor": 1, "owns_slots": 1},
            {"competitor": 0, "multi_mode": 1}, {"competitor": 0, "rule": 2},
            {"competitor": 1, "multi_mode": 5},
            {"competitor": 1, "multi_mode": 3, "rule": 0},
        )
        for kwargs in cases:
            with self.subTest(kwargs=kwargs):
                ram, _ = build_ram(trainer_ids={1: (123, 45)} if kwargs.get("competitor", 0) else None,
                                   **kwargs)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertTrue(result["blocker"])

    def test_invalid_pointer_chain_and_boundaries(self):
        mutations = (
            (b.BATTLE_EFFECT_GLOBAL, "I", 0),
            (b.BATTLE_EFFECT_GLOBAL, "I", EFFECT | 1),
            (b.BATTLE_EFFECT_GLOBAL, "I", b.RAM_BASE + b.RAM_SIZE),
            (EFFECT + b.EFFECT_BATTLE_OFFSET, "I", 0),
            (MAIN + b.MAIN_SETUP_OFFSET, "I", 0),
            (MAIN + b.MAIN_CORE_OFFSET, "I", 0),
            (MAIN + b.MAIN_SERVER_OFFSET, "I", 0),
            (CORE + b.CORE_AUX_OFFSET, "I", 0),
            (AUX + b.AUX_INPUT_OFFSET, "I", 0),
        )
        for address, fmt, value in mutations:
            with self.subTest(address=hex(address), value=hex(value)):
                ram, _ = build_ram()
                ram.write(address, fmt, value)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertIn("pointer", result["blocker"])

        ram, _ = build_ram()
        result = b.classify_battle_kind(ram, b.BATTLE_EFFECT_GLOBAL | 1)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("gBtlvEff root pointer", result["blocker"])

    def test_short_reads_fail_closed(self):
        class ShortRam:
            def __init__(self, wrapped):
                self.wrapped = wrapped

            def bytes(self, address, size):
                return self.wrapped.bytes(address, size)[:-1]

        ram, _ = build_ram()
        result = b.classify_battle_kind(ShortRam(ram))
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("short", result["blocker"])

    def test_sentinel_missing_and_wild_trainer_ids(self):
        for trainer_id in (0, 0xFFFF, 0xFFFFFFFF, 0x10000):
            with self.subTest(trainer_id=trainer_id):
                ram, _ = build_ram(competitor=1, trainer_ids={1: (trainer_id, 45)})
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertIn("trainerId", result["blocker"])
        ram, _ = build_ram(competitor=1)
        self.assertEqual(b.classify_battle_kind(ram)["result"], "unsupported")
        ram, _ = build_ram(competitor=0, trainer_ids={1: (123, 45)})
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("wild", result["blocker"])

    def test_setup_main_trainer_mismatch_and_handle(self):
        ram, addresses = build_ram(competitor=1, trainer_ids={1: (123, 45)})
        ram.write(MAIN + b.MAIN_TRAINERS_OFFSET + b.MAIN_TRAINER_SLOT_SIZE +
                  b.MAIN_TRAINER_ID_OFFSET, "H", 124)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("mismatch", result["blocker"])

        ram, _ = build_ram(competitor=1, trainer_ids={1: (123, 45)})
        ram.write(MAIN + b.MAIN_TRAINERS_OFFSET + b.MAIN_TRAINER_SLOT_SIZE, "I", 0x02220000)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("handle", result["blocker"])

        ram, _ = build_ram(competitor=1, trainer_ids={1: (123, 45)})
        ram.write(TRAINER_BASE + 0x100 + b.TRAINER_TYPE_OFFSET, "I", 46)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("mismatch", result["blocker"])

    def test_player_slot_requires_valid_handle_and_gender_kind(self):
        for handle in (0, PLAYER_HANDLE | 1, b.RAM_BASE + b.RAM_SIZE):
            with self.subTest(handle=hex(handle)):
                ram, _ = build_ram()
                ram.write(MAIN + b.MAIN_TRAINERS_OFFSET, "I", handle)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertIn("player handle", result["blocker"])

        ram, _ = build_ram()
        ram.write(MAIN + b.MAIN_TRAINERS_OFFSET + b.MAIN_TRAINER_TYPE_OFFSET, "H", 2)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("gender flag", result["blocker"])

    def test_effect_backlink_and_screen_contradictions(self):
        mutations = (
            (EFFECT + b.EFFECT_MODE_OFFSET, "I", 1),
            (EFFECT + b.EFFECT_COMPETITOR_OFFSET, "I", 1),
            (EFFECT + b.EFFECT_MULTI_OFFSET, "I", 1),
            (CORE + b.CORE_CONTEXT_OFFSET, "I", MAIN + 4),
            (AUX + b.AUX_CORE_OFFSET, "I", CORE + 4),
            (AUX + b.AUX_MAIN_OFFSET, "I", MAIN + 4),
            (INPUT + b.INPUT_SCREEN_OFFSET, "i", 7),
        )
        for address, fmt, value in mutations:
            with self.subTest(address=hex(address)):
                ram, _ = build_ram()
                ram.write(address, fmt, value)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertTrue(result["blocker"])

    def test_normal_final_outcome_requires_post_judge_handler(self):
        # InitCommon also initializes setup outcome to 1.  Matching main/setup
        # victory bytes alone therefore remain pending, not a guessed final.
        ram, _ = build_ram(setup_outcome=1, main_outcome=1)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "wild")
        self.assertEqual(result["outcome_status"], "pending")
        self.assertIsNone(result["outcome"])
        self.assertIn("post-JudgeResult", result["outcome_blocker"])

        for handler in (b.BTL_SERVER_STEP_SEND_WILD_WIN, b.BTL_SERVER_STEP_WAIT_END):
            with self.subTest(handler=hex(handler)):
                ram, _ = build_ram(setup_outcome=1, main_outcome=1, server_handler=handler)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "wild")
                self.assertEqual(result["outcome_status"], "final")
                self.assertEqual(result["outcome"], 1)
                self.assertEqual(result["outcome_name"], "VICTORY")
                self.assertEqual(result["outcome_raw"], struct.pack("<I", 1))
                self.assertEqual(result["evidence"]["outcome_finality_handler"], handler)

        ram, _ = build_ram(setup_outcome=0, main_outcome=1)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("mismatch", result["blocker"])

    def test_server_backlink_thumb_and_wrong_final_handler_fail_closed(self):
        ram, _ = build_ram()
        ram.write(SERVER + b.SERVER_MAIN_OFFSET, "I", MAIN + 4)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("point back", result["blocker"])

        for raw_handler in (b.BTL_SERVER_STEP_WAIT_END, 0x03000001):
            with self.subTest(raw_handler=hex(raw_handler)):
                ram, _ = build_ram()
                ram.write(SERVER + b.SERVER_HANDLER_OFFSET, "I", raw_handler)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertIn("handler", result["blocker"])

        for competitor, outcome, handler, trainer_ids in (
                (0, 1, b.BTL_SERVER_STEP_SEND_TRAINER_RESULT, None),
                (0, 0, b.BTL_SERVER_STEP_SEND_WILD_WIN, None),
                (1, 1, b.BTL_SERVER_STEP_SEND_WILD_WIN, {1: (123, 45)})):
            with self.subTest(competitor=competitor, outcome=outcome):
                ram, _ = build_ram(competitor=competitor, trainer_ids=trainer_ids,
                                   setup_outcome=outcome, main_outcome=outcome,
                                   server_handler=handler)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertIn("contradictory post-JudgeResult", result["blocker"])
                if competitor == 1:
                    self.assertEqual(result["trainer_id"], 123)
                    self.assertTrue(result["trainer_id_valid"])
                    self.assertEqual(result["trainer_id_address"], TRAINER_BASE + 0x100)

    def test_capture_escape_and_comm_error_branch_order(self):
        # Capture overrides main+0x444; this is not gen5ram's outcome field.
        ram, _ = build_ram(setup_outcome=5, main_outcome=0, result_value=0,
                           server_handler=b.BTL_SERVER_STEP_WAIT_END)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "wild")
        self.assertEqual(result["outcome"], 5)
        self.assertEqual(result["outcome_name"], "CAPTURE")
        self.assertEqual(result["evidence"]["outcome_branch"], "capture")

        # Main can be set before JudgeResult; default setup=1 is still pending.
        ram, _ = build_ram(setup_outcome=1, main_outcome=1, result_value=0)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "wild")
        self.assertEqual(result["outcome_status"], "pending")
        self.assertIsNone(result["outcome"])
        self.assertEqual(result["evidence"]["outcome_branch"], "capture")

        ram, _ = build_ram(setup_outcome=3, main_outcome=7, escaped=(0,),
                           server_handler=b.BTL_SERVER_STEP_WAIT_END)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["outcome"], 3)
        self.assertEqual(result["evidence"]["outcome_branch"], "escape")

        ram, _ = build_ram(setup_outcome=4, main_outcome=7, escaped=(1,),
                           server_handler=b.BTL_SERVER_STEP_WAIT_END)
        self.assertEqual(b.classify_battle_kind(ram)["outcome"], 4)

        ram, _ = build_ram(competitor=2, trainer_ids={1: (123, 45)},
                           setup_outcome=2, main_outcome=7, escaped=(0, 1),
                           server_handler=b.BTL_SERVER_STEP_SEND_SUBWAY_RESULT)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "trainer")
        self.assertEqual(result["outcome"], 2)

        ram, _ = build_ram(setup_outcome=6, main_outcome=7, flags=1,
                           server_handler=b.BTL_SERVER_STEP_WAIT_END)
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["outcome"], 6)
        self.assertEqual(result["evidence"]["outcome_branch"], "comm_error")

    def test_invalid_outcome_result_value_and_escape_states(self):
        for kwargs in ({"setup_outcome": 7}, {"main_outcome": 8},
                       {"result_value": 7}, {"setup_outcome": 0, "main_outcome": 7}):
            with self.subTest(kwargs=kwargs):
                ram, _ = build_ram(**kwargs)
                result = b.classify_battle_kind(ram)
                self.assertEqual(result["result"], "unsupported")
                self.assertTrue(result["blocker"])
        ram, _ = build_ram(escaped=(0, 0))
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("duplicate", result["blocker"])
        ram, _ = build_ram(setup_outcome=3, main_outcome=7, escaped=(1,))
        result = b.classify_battle_kind(ram)
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("escape", result["blocker"])

    def test_decode_outcome_rejects_non_bytes_and_bad_values(self):
        for raw in (b"", b"\0" * 3, b"\0" * 5, 1, None):
            with self.subTest(raw=raw):
                with self.assertRaises(b.EvidenceError):
                    b.decode_battle_outcome(raw)
        with self.assertRaises(b.EvidenceError):
            b.decode_battle_outcome(struct.pack("<I", 7))
        self.assertEqual(b.decode_battle_outcome(struct.pack("<I", 6)), 6)


@unittest.skipUnless(os.path.exists(FIXTURE), "golden White RAM is required")
class OfflineFixtureTests(unittest.TestCase):
    def test_fixture_is_not_a_battle_and_fails_closed(self):
        with open(FIXTURE, "rb") as handle:
            raw = handle.read()
        self.assertEqual(len(raw), b.RAM_SIZE)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), FIXTURE_SHA256)

        class FixtureRam:
            def bytes(self, address, size):
                offset = address - b.RAM_BASE
                if offset < 0 or offset + size > len(raw):
                    raise ValueError("bad fixture read")
                return raw[offset:offset + size]

        result = b.classify_battle_kind(FixtureRam())
        self.assertEqual(result["result"], "unsupported")
        self.assertIn("gBtlvEff", result["blocker"])
        self.assertIsNone(result["trainer_id"])
        self.assertIsNone(result["outcome"])


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class OfflineRomTests(unittest.TestCase):
    def test_rom_identity_overlay_root_and_trainer_records(self):
        digest = hashlib.sha256()
        with open(g5rom.ROM_PATH, "rb") as handle:
            header = handle.read(0x400)
            self.assertEqual(header[0x0C:0x10], b"IRAO")
            handle.seek(0)
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        self.assertEqual(digest.hexdigest(), ROM_SHA256)

        overlay_offset, overlay_size = struct.unpack_from("<II", header, 0x50)
        with open(g5rom.ROM_PATH, "rb") as handle:
            handle.seek(overlay_offset)
            overlays = handle.read(overlay_size)
        self.assertEqual(len(overlays), 237 * 0x20)
        ov93 = struct.unpack_from("<8I", overlays, 93 * 0x20)
        ov94 = struct.unpack_from("<8I", overlays, 94 * 0x20)
        self.assertEqual(ov93[1], b.WHITE_MATCHED_ADDRESSES["BTL_MAIN_ProcInit"])
        self.assertEqual(ov94[1] + ov94[2], b.BATTLE_EFFECT_GLOBAL)
        self.assertLessEqual(b.WHITE_MATCHED_ADDRESSES["BTL_MAIN_JudgeResult"],
                             ov93[1] + ov93[2])
        self.assertLessEqual(b.WHITE_MATCHED_ADDRESSES["BTL_SERVER_StepWaitEnd"],
                             ov93[1] + ov93[2])
        self.assertLessEqual(b.WHITE_MATCHED_ADDRESSES["BTLV_EFFECT_GetBattleMain"],
                             ov94[1] + ov94[2])

        rom = g5rom._Rom(g5rom.ROM_PATH)
        try:
            records = g5rom.narc(rom.file(rom.path("a/0/9/2")))
        finally:
            rom.f.close()
        self.assertEqual(len(records), 616)
        self.assertEqual(records[0], bytes(16))
        self.assertTrue(all(len(record) == 20 for record in records[1:]))

    @unittest.skipUnless(os.path.isdir(MATCHED_WHITE), "aletheia matched_white evidence is required")
    def test_matched_white_addresses_are_exact(self):
        expected = {
            ("arm9", "BTL_SETUP_Create"): 0x02013090,
            ("arm9", "BTL_SETUP_SetupWild"): 0x0201347C,
            ("arm9", "BTL_SETUP_SetupTrainerBase"): 0x020134F4,
            ("ov093", "BTL_MAIN_ProcInit"): 0x021B6120,
            ("ov093", "BTL_MAIN_JudgeResult"): 0x021BA56C,
            ("ov093", "BTL_MAIN_IsSameTeamClient"): 0x021B904C,
            ("ov093", "BTL_TRAINER_SLOT_InitPlayer"): 0x021B9E58,
            ("ov093", "BTL_TRAINER_SLOT_InitFromData"): 0x021B9E9C,
            ("ov093", "BTL_MAIN_GetTrainerId"): 0x021BA024,
            ("ov093", "BTL_MAIN_GetTrainerType"): 0x021BA040,
            ("ov093", "BTL_CLIENT_SET_Clear"): 0x021D8250,
            ("ov093", "BTL_CLIENT_SET_JudgeResult"): 0x021D8290,
            ("ov093", "BTL_SERVER_Create"): 0x021BA9E8,
            ("ov093", "BTL_SERVER_StepSelectCommands"): 0x021BACCC,
            ("ov093", "BTL_SERVER_StepSelectEnding"): 0x021BB2A0,
            ("ov093", "BTL_SERVER_StepWaitEnd"): 0x021BB340,
            ("ov093", "BTL_SERVER_StepSendWildWin"): 0x021BB388,
            ("ov093", "BTL_SERVER_StepSendWildLoseOrDraw"): 0x021BB3D0,
            ("ov093", "BTL_SERVER_StepSendCommResult"): 0x021BB418,
            ("ov093", "BTL_SERVER_StepSendTrainerResult"): 0x021BB45C,
            ("ov093", "BTL_SERVER_StepSendSubwayResult"): 0x021BB4A4,
            ("ov094", "BTLV_EFFECT_GetBattleMain"): 0x021F8774,
            ("ov021", "FIELD_ENCOUNT_SetupTrainerBattle"): 0x021AA5EC,
            ("ov010", "FLD_BTL_INST_TOOL_CreateBtlSetup"): 0x021681E8,
        }
        for (region, name), address in expected.items():
            with self.subTest(region=region, name=name):
                with open(os.path.join(MATCHED_WHITE, region + ".json"), encoding="utf-8") as handle:
                    records = json.load(handle)["functions"]
                record = next(row for row in records if row.get("name") == name)
                self.assertEqual(record["status"], "EXACT")
                self.assertEqual(int(record["white_address"], 16), address)
                self.assertEqual(b.WHITE_MATCHED_ADDRESSES[name], address)


if __name__ == "__main__":
    unittest.main()
