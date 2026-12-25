import hashlib
import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import gen5ram as g
import g5capture as c
import g5battlekind as b
import g5rom
import test_g5battlekind as battle_fixtures

FIXTURE = os.path.join(ROOT, "evidence", "white-route2-level11-ram.bin")
FIXTURE_SHA256 = "7d4738c3b56cb2bd8f1b414d5a70960c9157901366f423b8169750756fa13b62"
ROM_SHA256 = "b288bb061fd646894f5059f55cd0a1efb13b4f0cfd3d9e06e9e42a5bd9431ac6"

POCKETS = (
    ("items", 0x000, 0x136),
    ("key_items", 0x4D8, 0x53),
    ("tmhm", 0x624, 0x6D),
    ("medicine", 0x7D8, 0x30),
    ("berries", 0x898, 0x40),
)
POCKET_BY_NAME = {p[0]: p for p in POCKETS}
SAVE = 0x02210000
MAIN = 0x02210100
TABLE = 0x02210200
LAYOUT = 0x02210300
SVWK = 0x02220000


def make_core(species=0, pid=0, tid=0, sid=0, size=c.CORE_SIZE,
              egg=False, party_decoded=False, box_decoded=False,
              checksum_failed=False):
    """Build a checksum-valid core in any independent b0/b1/b2 state."""
    if size not in (c.CORE_SIZE, c.PARTY_MON_SIZE):
        raise ValueError(size)
    blocks = {letter: bytearray(32) for letter in "ABCD"}
    struct.pack_into("<H", blocks["A"], 0, species)
    struct.pack_into("<HH", blocks["A"], 4, tid, sid)
    if egg:
        blocks["B"][19] |= 0x40
    order = g.BLOCK_ORDERS[((pid & 0x3E000) >> 13) % 24]
    plain = b"".join(bytes(blocks[letter]) for letter in order)
    checksum = sum(struct.unpack("<64H", plain)) & 0xFFFF
    raw = bytearray(size)
    struct.pack_into("<I", raw, 0, pid)
    flags = (int(party_decoded) | (int(box_decoded) << 1) |
             (int(checksum_failed) << 2))
    struct.pack_into("<H", raw, 4, flags)
    struct.pack_into("<H", raw, 6, checksum)
    encrypted = struct.pack("<64H", *g._decrypt_words(plain, checksum))
    raw[8:c.CORE_SIZE] = plain if box_decoded else encrypted
    if size == c.PARTY_MON_SIZE:
        stats = [0] * 42
        if species:
            stats[2:5] = [11, 35, 35]
            stats[5:10] = [20, 16, 17, 13, 15]
        plain_stats = struct.pack("<42H", *stats)
        encrypted_stats = struct.pack(
            "<42H", *g._decrypt_words(plain_stats, pid))
        raw[c.CORE_SIZE:size] = plain_stats if party_decoded else encrypted_stats
    return bytes(raw)


def with_party_stats(raw, stats):
    if len(raw) != c.PARTY_MON_SIZE or len(stats) != 42:
        raise ValueError("bad party stats vector")
    out = bytearray(raw)
    pid, flags = struct.unpack_from("<IH", out, 0)
    plain_stats = struct.pack("<42H", *stats)
    if flags & c.PARTY_DECODED_FLAG:
        out[c.CORE_SIZE:] = plain_stats
    else:
        out[c.CORE_SIZE:] = struct.pack(
            "<42H", *g._decrypt_words(plain_stats, pid))
    return bytes(out)


def mon(species, number=0, party=False, **kwargs):
    return make_core(
        species,
        pid=(0x9E3779B9 * (number + 1)) & 0xFFFFFFFF,
        tid=0x1000 + number,
        sid=0x2000 + number,
        size=c.PARTY_MON_SIZE if party else c.CORE_SIZE,
        **kwargs
    )


EMPTY_CORE = make_core()
EMPTY_PARTY = make_core(size=c.PARTY_MON_SIZE)


class SparseRam:
    def __init__(self):
        self.data = bytearray(g.RAM_SIZE)

    def bytes(self, address, size):
        offset = address - g.RAM_BASE
        if offset < 0 or size < 0 or offset + size > len(self.data):
            raise ValueError("bad synthetic read %x/%x" % (address, size))
        return bytes(self.data[offset:offset + size])

    def write(self, address, fmt, *values):
        struct.pack_into("<" + fmt, self.data, address - g.RAM_BASE, *values)

    def bytes_at(self, address, raw):
        offset = address - g.RAM_BASE
        if offset < 0 or offset + len(raw) > len(self.data):
            raise ValueError("bad synthetic write %x/%x" % (address, len(raw)))
        self.data[offset:offset + len(raw)] = raw


def build_ram():
    """Build a valid 69-block table with independently computed addresses."""
    ram = SparseRam()
    sizes = {0: c.BOX_HEADER_SIZE, c.BAG_BLOCK: c.BAG_SIZE,
             c.PARTY_BLOCK: c.PARTY_SIZE, c.MISC_BLOCK: c.MISC_SIZE}
    for block_id in range(1, c.BOX_COUNT + 1):
        sizes[block_id] = c.BOX_PAGE_SIZE
    addresses = {}
    entries = []
    offset = 0
    for block_id in range(c.TABLE_BLOCKS):
        size = sizes.get(block_id, 0x10)
        addresses[block_id] = SVWK + offset
        entries.append((block_id, size, offset))
        offset = (offset + size + 4 + 0xFF) & ~0xFF
    data_size = offset

    ram.write(g.SAVE_CONTROL, "I", SAVE)
    ram.write(SAVE + 0x10, "I", MAIN)
    ram.write(MAIN + 0x2C, "III", TABLE, data_size, SVWK)
    ram.write(TABLE + 4, "IIII", c.TABLE_BLOCKS, 16, data_size, data_size)
    ram.write(TABLE + 0x14, "I", LAYOUT)
    for block_id, size, block_offset in entries:
        ram.write(LAYOUT + block_id * 12, "III", block_id, size, block_offset)

    ram.write(addresses[c.PARTY_BLOCK], "ii", c.PARTY_CAPACITY, 0)
    ram.bytes_at(addresses[c.PARTY_BLOCK] + 8, EMPTY_PARTY * c.PARTY_CAPACITY)
    ram.write(addresses[0] + c.BOX_USABLE_OFFSET, "B", 8)
    for box in range(c.BOX_COUNT):
        ram.bytes_at(addresses[box + 1], EMPTY_CORE * c.BOX_CAPACITY)
    return ram, addresses


def set_party(ram, addresses, mons):
    if len(mons) > c.PARTY_CAPACITY:
        raise ValueError("party full")
    base = addresses[c.PARTY_BLOCK]
    ram.write(base + 4, "i", len(mons))
    for index in range(c.PARTY_CAPACITY):
        raw = mons[index] if index < len(mons) else EMPTY_PARTY
        ram.bytes_at(base + 8 + index * c.PARTY_MON_SIZE, raw)


def set_box_mon(ram, addresses, box, slot, raw):
    ram.bytes_at(addresses[box + 1] + slot * c.CORE_SIZE,
                 EMPTY_CORE if raw is None else raw)


def write_slot(ram, addresses, pocket, index, item_id, quantity):
    _name, offset, _capacity = POCKET_BY_NAME[pocket]
    ram.write(addresses[c.BAG_BLOCK] + offset + index * 4, "HH", item_id, quantity)


def pocket_raw(name, entries=()):
    _name, _offset, capacity = POCKET_BY_NAME[name]
    raw = bytearray(capacity * 4)
    for index, item_id, quantity in entries:
        struct.pack_into("<HH", raw, index * 4, item_id, quantity)
    return bytes(raw)


def capture_pair(before_species, after_species):
    before, before_addresses = build_ram()
    after, after_addresses = build_ram()
    set_party(before, before_addresses,
              [mon(species, i, party=True) for i, species in enumerate(before_species)])
    set_party(after, after_addresses,
              [mon(species, i, party=True) for i, species in enumerate(after_species)])
    return (before, before_addresses), (after, after_addresses)


def final_capture_ram():
    ram, _ = battle_fixtures.build_ram(
        setup_outcome=5, main_outcome=0, result_value=0,
        server_handler=b.BTL_SERVER_STEP_WAIT_END)
    return ram


class BagTests(unittest.TestCase):
    def test_all_five_pockets_keep_physical_and_empty_slots(self):
        ram, addresses = build_ram()
        cases = (
            ("items", 309, 4, 999),
            ("key_items", 82, 442, 1),
            ("tmhm", 108, 328, 1),
            ("medicine", 47, 17, 999),
            ("berries", 63, 149, 999),
        )
        for pocket, index, item_id, quantity in cases:
            write_slot(ram, addresses, pocket, index, item_id, quantity)
        bag = c.read_bag(ram)
        self.assertEqual(tuple(bag), tuple(p[0] for p in POCKETS))
        for pocket, index, item_id, quantity in cases:
            with self.subTest(pocket=pocket):
                capacity = POCKET_BY_NAME[pocket][2]
                self.assertEqual(len(bag[pocket]), capacity)
                self.assertEqual(bag[pocket][0], {"id": 0, "qty": 0})
                self.assertEqual(bag[pocket][index], {"id": item_id, "qty": quantity})
                self.assertEqual(sum(slot["id"] != 0 for slot in bag[pocket]), 1)

    def test_quantity_item_and_length_boundaries(self):
        valid = (
            ("items", 4, 1),
            ("items", 4, 999),
            ("key_items", 626, 1),
            ("tmhm", 328, 1),
            ("medicine", 17, 999),
            ("berries", 149, 999),
        )
        for pocket, item_id, quantity in valid:
            with self.subTest(valid=pocket, item_id=item_id, quantity=quantity):
                decoded = c.decode_pocket(pocket_raw(pocket, ((0, item_id, quantity),)), pocket)
                self.assertEqual(decoded[0], {"id": item_id, "qty": quantity})
                self.assertEqual(decoded[1], {"id": 0, "qty": 0})
        invalid = (
            ("items", 4, 0),
            ("items", 4, 1000),
            ("items", 0, 1),
            ("key_items", 627, 1),
            ("tmhm", 328, 2),
            ("medicine", 17, 0xFFFF),
        )
        for pocket, item_id, quantity in invalid:
            with self.subTest(invalid=pocket, item_id=item_id, quantity=quantity):
                with self.assertRaises(c.EvidenceError):
                    c.decode_pocket(pocket_raw(pocket, ((0, item_id, quantity),)), pocket)
        with self.assertRaises(c.EvidenceError):
            c.decode_pocket(b"\0" * 4, "items")
        with self.assertRaises(ValueError):
            c.decode_pocket(b"", "unknown")

    def test_ball_counts_sum_duplicates_and_reject_wrong_pocket(self):
        ram, addresses = build_ram()
        write_slot(ram, addresses, "items", 0, 4, 5)
        write_slot(ram, addresses, "items", 1, 2, 999)
        write_slot(ram, addresses, "items", 2, 4, 7)
        write_slot(ram, addresses, "items", 3, 17, 50)
        inventory = c.ball_inventory(ram)
        self.assertEqual(len(inventory["counts"]), 26)
        self.assertEqual(inventory["counts"][4], 12)
        self.assertEqual(inventory["counts"][2], 999)
        self.assertEqual(inventory["counts"][1], 0)
        self.assertEqual(inventory["total"], 1011)
        write_slot(ram, addresses, "key_items", 0, 1, 1)
        with self.assertRaisesRegex(c.EvidenceError, "expected items"):
            c.ball_inventory(ram)

    def test_money_readback_boundaries(self):
        ram, addresses = build_ram()
        for value in (0, 4612, c.MAX_MONEY):
            with self.subTest(value=value):
                ram.write(addresses[c.MISC_BLOCK], "I", value)
                self.assertEqual(c.read_money(ram), value)
        for value in (c.MAX_MONEY + 1, 0xFFFFFFFF):
            with self.subTest(invalid=value):
                ram.write(addresses[c.MISC_BLOCK], "I", value)
                with self.assertRaisesRegex(c.EvidenceError, "money"):
                    c.read_money(ram)

    def test_layout_mismatch_and_short_read_fail_closed(self):
        ram, _addresses = build_ram()
        ram.write(LAYOUT + c.BAG_BLOCK * 12 + 4, "I", c.BAG_SIZE - 4)
        with self.assertRaisesRegex(c.EvidenceError, "save block 0x19.*size"):
            c.read_bag(ram)

        class ShortRam:
            def bytes(self, _address, _size):
                return b""

        with self.assertRaisesRegex(c.EvidenceError, "short RAM read"):
            c.read_bag(ShortRam())

    def test_save_table_total_mismatch_fails_closed(self):
        ram, _addresses = build_ram()
        data_size = struct.unpack("<I", ram.bytes(MAIN + 0x30, 4))[0]
        ram.write(TABLE + 0x0C, "I", data_size - 4)
        with self.assertRaisesRegex(c.EvidenceError, "data size/table total/limit"):
            c.read_bag(ram)


class CoreAndStorageTests(unittest.TestCase):
    def test_core_empty_occupied_and_corrupt_vectors(self):
        empty = c.decode_core(EMPTY_CORE)
        self.assertFalse(empty["exists"])
        self.assertFalse(c.mon_data_exists(empty))
        self.assertEqual(empty["species_id"], 0)
        raw = make_core(498, pid=0xC5BB00FD, tid=0x1234, sid=0x5678)
        decoded = c.decode_core(raw)
        self.assertTrue(decoded["exists"])
        self.assertTrue(c.mon_data_exists(decoded))
        self.assertEqual(
            (decoded["species_id"], decoded["pid"], decoded["tid"], decoded["sid"]),
            (498, 0xC5BB00FD, 0x1234, 0x5678))
        self.assertEqual(decoded["raw"], raw)
        corrupt = bytearray(raw)
        corrupt[6] ^= 1
        for bad in (bytes(corrupt), bytes(c.CORE_SIZE), raw[:-1], make_core(650)):
            with self.subTest(length=len(bad), checksum=struct.unpack_from("<H", bad, 6)[0]):
                with self.assertRaises(c.EvidenceError):
                    c.decode_core(bad)
        with self.assertRaises(c.EvidenceError):
            c.decode_core(c.CORE_SIZE)

    def test_full_party_stats_and_species_exists_contradictions(self):
        raw = mon(498, 0, party=True)
        decoded = c.decode_core(raw)
        self.assertTrue(decoded["exists"])
        self.assertEqual(
            (decoded["species_id"], decoded["pid"], decoded["tid"], decoded["sid"]),
            (498, struct.unpack_from("<I", raw, 0)[0], 0x1000, 0x2000))
        self.assertEqual(decoded["party_stats"]["level"], 11)
        self.assertEqual(decoded["party_stats"]["hp"], 35)
        self.assertEqual(decoded["party_stats"]["max_hp"], 35)
        self.assertEqual(decoded["party_stats"]["atk"], 20)

        empty = make_core(0, pid=0x1234, size=c.PARTY_MON_SIZE)
        self.assertFalse(c.decode_core(empty)["exists"])
        stats = [0] * 42
        stats[2:5] = [11, 35, 35]
        with self.assertRaisesRegex(c.EvidenceError, "empty PK5 party record.*stats"):
            c.decode_core(with_party_stats(empty, stats))
        for species, exists in ((0, True), (498, False)):
            with self.subTest(species=species, exists=exists):
                with self.assertRaisesRegex(c.EvidenceError, "contradictory MON_DATA_EXISTS"):
                    c.mon_data_exists({"species_id": species, "exists": exists})

    def test_independent_decode_flags_and_checksum(self):
        for party_decoded in (False, True):
            for box_decoded in (False, True):
                with self.subTest(party_decoded=party_decoded, box_decoded=box_decoded):
                    raw = make_core(498, pid=0x12345678, size=c.PARTY_MON_SIZE,
                                    party_decoded=party_decoded, box_decoded=box_decoded)
                    decoded = c.decode_core(raw)
                    self.assertEqual(decoded["party_decoded"], party_decoded)
                    self.assertEqual(decoded["box_decoded"], box_decoded)
                    self.assertTrue(decoded["checksum_valid"])
                    self.assertEqual(decoded["species_id"], 498)
                    self.assertEqual(decoded["party_stats"]["level"], 11)
                    self.assertEqual(decoded["party_stats"]["hp"], 35)
        for sticky in (False, True):
            with self.subTest(checksum_failed=sticky):
                raw = bytearray(make_core(498, box_decoded=True,
                                          checksum_failed=sticky))
                raw[8] ^= 1
                with self.assertRaisesRegex(c.EvidenceError, "checksum mismatch"):
                    c.decode_core(bytes(raw))
        with self.assertRaisesRegex(c.EvidenceError, "contradictory empty PK5"):
            c.decode_core(make_core(0, checksum_failed=True))

    def test_egg_and_bad_egg_parameters(self):
        egg = c.decode_core(make_core(498, egg=True))
        self.assertTrue(egg["exists"])
        self.assertTrue(egg["egg"])
        self.assertTrue(egg["egg_bit"])
        self.assertFalse(egg["bad_egg"])
        self.assertTrue(egg["checksum_valid"])
        self.assertEqual(egg["species_param"], 498)
        self.assertEqual(egg["species_or_egg"], 650)
        bad_egg = c.decode_core(make_core(498, box_decoded=True, checksum_failed=True))
        self.assertTrue(bad_egg["exists"])
        self.assertTrue(bad_egg["egg"])
        self.assertTrue(bad_egg["bad_egg"])
        self.assertTrue(bad_egg["checksum_valid"])
        self.assertEqual(bad_egg["species_param"], 650)
        self.assertEqual(bad_egg["species_or_egg"], 650)

    def test_egg_containing_party_and_box_snapshot(self):
        ram, addresses = build_ram()
        party_egg = mon(499, 1, party=True, egg=True, party_decoded=True)
        box_egg = mon(500, 2, egg=True, box_decoded=True)
        set_party(ram, addresses, [mon(498, 0, party=True), party_egg])
        set_box_mon(ram, addresses, 0, 0, box_egg)
        storage = c.read_storage(ram)
        self.assertEqual(storage["party"]["count"], 2)
        self.assertTrue(storage["party"]["slots"][1]["egg"])
        self.assertEqual(storage["party"]["slots"][1]["species_or_egg"], 650)
        self.assertTrue(storage["boxes"]["slots"][0][0]["egg"])
        self.assertTrue(storage["boxes"]["slots"][0][0]["exists"])

    def test_every_pk5_block_order(self):
        for order in range(24):
            with self.subTest(order=order):
                raw = make_core(498, pid=order << 13, tid=1, sid=2)
                self.assertEqual(c.decode_core(raw)["species_id"], 498)

    def test_party_count_and_occupied_slot_validation(self):
        ram, addresses = build_ram()
        mons = [mon(498, 0, party=True), mon(506, 1, party=True)]
        set_party(ram, addresses, mons)
        self.assertEqual(c.read_storage(ram)["party"]["count"], 2)
        ram.write(addresses[c.PARTY_BLOCK] + 4, "i", 7)
        with self.assertRaisesRegex(c.EvidenceError, "capacity/count"):
            c.read_storage(ram)
        set_party(ram, addresses, mons)
        ram.bytes_at(addresses[c.PARTY_BLOCK] + 8, EMPTY_PARTY)
        with self.assertRaisesRegex(c.EvidenceError, "exists=0 below count"):
            c.read_storage(ram)
        set_party(ram, addresses, mons)
        ram.bytes_at(addresses[c.PARTY_BLOCK] + 8 + 2 * c.PARTY_MON_SIZE,
                     mon(499, 2, party=True))
        with self.assertRaisesRegex(c.EvidenceError, "exists=1 beyond count"):
            c.read_storage(ram)

    def test_box_header_and_page_layout_fail_closed(self):
        ram, addresses = build_ram()
        ram.write(addresses[0] + c.BOX_USABLE_OFFSET, "B", 7)
        with self.assertRaisesRegex(c.EvidenceError, "current/usable"):
            c.read_storage(ram)
        ram.write(addresses[0] + c.BOX_USABLE_OFFSET, "B", 8)
        ram.write(addresses[0], "I", 8)
        with self.assertRaisesRegex(c.EvidenceError, "current/usable"):
            c.read_storage(ram)
        ram.write(addresses[0], "I", 0)
        ram.write(LAYOUT + 12 + 4, "I", c.BOX_PAGE_SIZE - 4)
        with self.assertRaisesRegex(c.EvidenceError, "save block 0x1.*size"):
            c.read_storage(ram)


class CaptureTests(unittest.TestCase):
    def test_party_insertion_is_typed_capture_evidence(self):
        before, after = capture_pair([498], [498, 506])
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["storage"], "party")
        self.assertEqual(result["party_change"], "added")
        self.assertEqual(result["box_change"], "unchanged")
        self.assertEqual(result["location"]["slot"], 1)
        self.assertEqual(result["location"]["species_id"], 506)
        self.assertIs(result["location"]["exists"], True)
        self.assertIsNone(result["blocker"])

    def test_classification_rejects_contradictory_exists_evidence(self):
        for slot_index, species, exists in ((1, 0, True), (0, 498, False)):
            with self.subTest(species=species, exists=exists):
                before, after = capture_pair([498], [498])
                before_storage = c.read_storage(before[0])
                after_storage = c.read_storage(after[0])
                contradictory = after_storage["party"]["slots"][slot_index]
                contradictory["species_id"] = species
                contradictory["exists"] = exists
                with mock.patch.object(
                        c, "read_storage", side_effect=(before_storage, after_storage)):
                    with self.assertRaisesRegex(c.EvidenceError, "contradictory MON_DATA_EXISTS"):
                        c.classify_capture(object(), object())

    def test_egg_candidates_are_not_normal_capture(self):
        for kwargs, kind in (({"egg": True}, "egg"),
                             ({"checksum_failed": True}, "bad_egg")):
            with self.subTest(kind=kind):
                before, before_addresses = build_ram()
                after, after_addresses = build_ram()
                normal = mon(498, 0, party=True)
                set_party(before, before_addresses, [normal])
                set_party(after, after_addresses,
                          [normal, mon(499, 1, party=True, **kwargs)])
                result = c.classify_capture(before, after)
                self.assertEqual(result["result"], "ambiguous")
                self.assertEqual(result["candidate_kind"], kind)
                self.assertEqual(result["storage"], "party")
                self.assertEqual(result["location"]["species_or_egg"], 650)
        species = [498, 506, 504, 519, 527, 532]
        before, after = capture_pair(species, species)
        set_box_mon(after[0], after[1], 0, 0, mon(499, 99, egg=True))
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "ambiguous")
        self.assertEqual(result["candidate_kind"], "egg")
        self.assertEqual(result["storage"], "box")

    def test_existing_eggs_do_not_block_normal_capture(self):
        before, before_addresses = build_ram()
        after, after_addresses = build_ram()
        normal = mon(498, 0, party=True)
        egg = mon(499, 1, party=True, egg=True)
        set_party(before, before_addresses, [normal, egg])
        set_party(after, after_addresses,
                  [normal, egg, mon(506, 2, party=True)])
        box_egg = mon(500, 3, egg=True)
        set_box_mon(before, before_addresses, 0, 0, box_egg)
        set_box_mon(after, after_addresses, 0, 0, box_egg)
        result = c.classify_capture(before, after)
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["candidate_kind"], "pokemon")
        self.assertEqual(result["location"]["species_id"], 506)

    def test_message_text_is_not_capture_evidence(self):
        before, after = capture_pair([498], [498])
        after[0].bytes_at(g.MESSAGE_TEXT, "Captured!".encode("utf-16le"))
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "unknown")
        self.assertIsNone(result["location"])

    def test_final_outcomes_and_invalid_outcomes(self):
        self.assertEqual(c.OUTCOME_OFFSET, 0x8C)
        self.assertEqual(c.decode_battle_outcome(struct.pack("<I", 5)), 5)
        before, after = capture_pair([498], [498])
        for outcome in (0, 1, 2, 3, 4, 6):
            with self.subTest(outcome=outcome):
                result = c.classify_capture(
                    before[0], after[0], struct.pack("<I", outcome))
                self.assertEqual(result["result"], "not_captured")
                self.assertEqual(result["storage"], "none")
                self.assertIsNone(result["blocker"])
        captured = c.classify_capture(before[0], after[0], struct.pack("<I", 5))
        self.assertEqual(captured["result"], "captured")
        self.assertEqual(captured["storage"], "unknown")
        self.assertIsNone(captured["location"])
        self.assertIn("storage", captured["blocker"])
        for outcome in (-1, 7, 8, 0x7FFFFFFF):
            with self.subTest(invalid=outcome):
                raw = struct.pack("<I", outcome & 0xFFFFFFFF)
                with self.assertRaisesRegex(ValueError, "invalid final battle outcome"):
                    c.classify_capture(before[0], after[0], raw)
        for raw in (5, True, 1.0, "5", b"", b"\x05", b"\x05\0\0\0\0"):
            with self.subTest(malformed=raw):
                with self.assertRaisesRegex(ValueError, "four RAM bytes"):
                    c.classify_capture(before[0], after[0], raw)

    def test_outcome_conflicts_with_insertion(self):
        before, after = capture_pair([498], [498, 506])
        result = c.classify_capture(before[0], after[0], struct.pack("<I", 1))
        self.assertEqual(result["result"], "ambiguous")
        self.assertIn("VICTORY", result["blocker"])
        self.assertIn("party", result["blocker"])

    def test_full_party_without_box_change_is_ambiguous(self):
        species = [498, 506, 504, 519, 527, 532]
        before, after = capture_pair(species, species)
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "unknown")
        self.assertEqual(result["storage"], "unknown")
        self.assertEqual(result["party_change"], "unchanged")
        self.assertEqual(result["box_change"], "unchanged")
        self.assertIn("full party", result["blocker"])

    def test_full_party_box_insertion_proves_destination(self):
        species = [498, 506, 504, 519, 527, 532]
        before, after = capture_pair(species, species)
        set_box_mon(after[0], after[1], 2, 3, mon(499, 99))
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["storage"], "box")
        self.assertEqual(result["location"]["box"], 2)
        self.assertEqual(result["location"]["slot"], 3)
        self.assertEqual(result["location"]["species_id"], 499)
        self.assertIs(result["location"]["exists"], True)

    def test_full_party_capture_outcome_does_not_prove_storage(self):
        species = [498, 506, 504, 519, 527, 532]
        before, after = capture_pair(species, species)
        result = c.classify_capture(before[0], after[0], struct.pack("<I", 5))
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["storage"], "unknown")
        self.assertIsNone(result["location"])
        self.assertIn("storage", result["blocker"])

    def test_multiple_or_wrong_destination_insertions_are_ambiguous(self):
        before, after = capture_pair([498, 506, 504, 519, 527],
                                     [498, 506, 504, 519, 527, 532])
        set_box_mon(after[0], after[1], 0, 0, mon(499, 99))
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "ambiguous")
        self.assertEqual(result["storage"], "ambiguous")

        before, after = capture_pair([498], [498])
        set_box_mon(after[0], after[1], 0, 0, mon(499, 99))
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "ambiguous")
        self.assertEqual(result["storage"], "ambiguous")

    def test_box_unlock_requires_insertion_in_new_box(self):
        species = [498, 506, 504, 519, 527, 532]
        before, after = capture_pair(species, species)
        after[0].write(after[1][0] + c.BOX_USABLE_OFFSET, "B", 16)
        set_box_mon(after[0], after[1], 8, 0, mon(499, 99))
        result = c.classify_capture(before[0], after[0])
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["location"]["box"], 8)

        _before, unlocked_without_mon = capture_pair(species, species)
        unlocked_without_mon[0].write(
            unlocked_without_mon[1][0] + c.BOX_USABLE_OFFSET, "B", 16)
        result = c.classify_capture(before[0], unlocked_without_mon[0])
        self.assertEqual(result["result"], "ambiguous")

    def test_capture_command_returns_exact_blocker(self):
        state = c.capture_command_state()
        self.assertFalse(state["available"])
        self.assertEqual(state["blocker"], c.CAPTURE_COMMAND_BLOCKER)
        self.assertIn("touches", state["blocker"])
        self.assertIn("outcome", state["blocker"])
        self.assertIn("battle-bag", state["blocker"])
        self.assertIn("live vectors and snapshot binding remain unverified", state["blocker"])
        self.assertNotIn("final BattleSetupParam.outcome RAM chains are unproven",
                         state["blocker"])


class CaptureOutcomeWrapperTests(unittest.TestCase):
    def test_final_capture_outcome_integrates_with_party_storage(self):
        before, after = capture_pair([498], [498, 506])
        result = c.classify_capture_with_outcome(before[0], after[0], final_capture_ram())
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["storage"], "party")
        self.assertEqual(result["outcome"], 5)
        self.assertEqual(result["outcome_name"], "CAPTURE")
        self.assertEqual(result["location"]["species_id"], 506)
        self.assertIsNone(result["blocker"])

    def test_pending_outcome_blocks_before_storage_classification(self):
        outcome_ram, _ = battle_fixtures.build_ram()
        before, after = capture_pair([498], [498, 506])
        with mock.patch.object(c, "classify_capture",
                               side_effect=AssertionError("storage must not be read")) as classify:
            with self.assertRaisesRegex(c.EvidenceError, "outcome_status 'final'"):
                c.classify_capture_with_outcome(before[0], after[0], outcome_ram)
        classify.assert_not_called()

    def test_pending_wrong_or_missing_outcome_addresses_block_before_storage(self):
        outcome_ram, _ = battle_fixtures.build_ram()
        pending = b.classify_battle_kind(outcome_ram)
        self.assertEqual(pending["outcome_status"], "pending")
        before, after = capture_pair([498], [498, 506])
        cases = (
            ({"outcome_address": None}, "outcome_address"),
            ({"main_outcome_address": None}, "main_outcome_address"),
            ({"outcome_address": pending["outcome_address"] + 4}, "outcome_address"),
            ({"main_outcome_address": pending["main_outcome_address"] + 4},
             "main_outcome_address"),
        )
        for changes, message in cases:
            with self.subTest(changes=changes):
                broken = dict(pending)
                broken.update(changes)
                with mock.patch.object(c._battlekind, "classify_battle_kind",
                                       return_value=broken), mock.patch.object(
                        c, "classify_capture",
                        side_effect=AssertionError("storage must not be read")) as classify:
                    with self.assertRaisesRegex(c.EvidenceError, message):
                        c.classify_capture_with_outcome(before[0], after[0], outcome_ram)
                    classify.assert_not_called()

    def test_final_trainer_battle_is_not_capture_evidence(self):
        outcome_ram, _ = battle_fixtures.build_ram(
            competitor=1, trainer_ids={1: (123, 45)},
            setup_outcome=1, main_outcome=1,
            server_handler=b.BTL_SERVER_STEP_SEND_TRAINER_RESULT)
        before, after = capture_pair([498], [498, 506])
        with self.assertRaisesRegex(c.EvidenceError, "supported WILD battle"):
            c.classify_capture_with_outcome(before[0], after[0], outcome_ram)

    def test_unsupported_battle_chain_preserves_precise_blocker(self):
        before, after = capture_pair([498], [498, 506])
        with self.assertRaisesRegex(c.EvidenceError, "gBtlvEff"):
            c.classify_capture_with_outcome(before[0], after[0], SparseRam())

    def test_malformed_and_contradictory_outcome_evidence_blocks(self):
        valid = b.classify_battle_kind(final_capture_ram())
        self.assertEqual(valid["outcome_status"], "final")
        cases = (
            ({"outcome_raw": b"\x05"}, "four RAM bytes"),
            ({"outcome_raw": bytearray(struct.pack("<I", 5))}, "immutable four RAM bytes"),
            ({"outcome": 1}, "contradictory final outcome fields"),
            ({"evidence": {}}, "post-JudgeResult handler evidence"),
            ({"kind": "trainer"}, "contradictory battle classifier result/kind"),
            ({"outcome_address": None}, "outcome_address"),
            ({"main_outcome_address": None}, "main_outcome_address"),
            ({"outcome_address": valid["outcome_address"] + 4}, "outcome_address"),
            ({"main_outcome_address": valid["main_outcome_address"] + 4},
             "main_outcome_address"),
        )
        for changes, message in cases:
            with self.subTest(changes=changes):
                broken = dict(valid)
                broken.update(changes)
                with mock.patch.object(c._battlekind, "classify_battle_kind",
                                       return_value=broken):
                    with self.assertRaisesRegex(c.EvidenceError, message):
                        c.classify_capture_with_outcome(object(), object(), object())

    def test_final_non_capture_outcome_conflicts_with_insertion(self):
        outcome_ram, _ = battle_fixtures.build_ram(
            setup_outcome=1, main_outcome=1,
            server_handler=b.BTL_SERVER_STEP_SEND_WILD_WIN)
        before, after = capture_pair([498], [498, 506])
        result = c.classify_capture_with_outcome(before[0], after[0], outcome_ram)
        self.assertEqual(result["result"], "ambiguous")
        self.assertEqual(result["outcome"], 1)
        self.assertIn("VICTORY", result["blocker"])

    def test_storage_conflict_remains_ambiguous_with_final_capture(self):
        before, after = capture_pair([498], [498, 506])
        set_box_mon(after[0], after[1], 0, 0, mon(499, 99))
        result = c.classify_capture_with_outcome(before[0], after[0], final_capture_ram())
        self.assertEqual(result["result"], "ambiguous")
        self.assertEqual(result["storage"], "ambiguous")
        self.assertEqual(result["outcome"], 5)
        self.assertIn("conflicting", result["blocker"])

    def test_full_party_final_capture_routes_to_box(self):
        species = [498, 506, 504, 519, 527, 532]
        before, after = capture_pair(species, species)
        set_box_mon(after[0], after[1], 2, 3, mon(499, 99))
        result = c.classify_capture_with_outcome(before[0], after[0], final_capture_ram())
        self.assertEqual(result["result"], "captured")
        self.assertEqual(result["storage"], "box")
        self.assertEqual(result["outcome"], 5)
        self.assertEqual(result["location"]["box"], 2)
        self.assertEqual(result["location"]["slot"], 3)
        self.assertEqual(result["location"]["species_id"], 499)
        self.assertIsNone(result["blocker"])


@unittest.skipUnless(os.path.exists(FIXTURE), "golden White RAM is required")
class GoldenRamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIXTURE, "rb") as handle:
            cls.raw = handle.read()

    def ram(self):
        def read(address, size):
            offset = address - g.RAM_BASE
            if offset < 0 or offset + size > len(self.raw):
                raise ValueError("bad golden read")
            return self.raw[offset:offset + size]
        return g.Ram(read=read)

    def test_fixture_hash_and_dynamic_save_layout(self):
        self.assertEqual(len(self.raw), g.RAM_SIZE)
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), FIXTURE_SHA256)
        blocks = c.SaveBlocks(self.ram())
        self.assertEqual(len(blocks.entries), 69)
        self.assertEqual(blocks.data_size, 0x23F9C)
        expected_offset = 0
        for block_id, (offset, _size) in enumerate(blocks.entries):
            self.assertEqual(offset, expected_offset, block_id)
            expected_offset = (offset + blocks.entries[block_id][1] + 4 + 0xFF) & ~0xFF
        self.assertEqual(expected_offset, 0x23F00)
        required = {
            0: (0x0, 0x3E0), 1: (0x400, 0xFF0), 24: (0x17400, 0xFF0),
            25: (0x18400, 0x9C0), 26: (0x18E00, 0x534),
            52: (0x21200, 0xEC), 68: (0x23E00, 0xFC),
        }
        for block_id, entry in required.items():
            self.assertEqual(blocks.entries[block_id], entry)
        self.assertEqual(blocks.address(c.BAG_BLOCK, c.BAG_SIZE), g.BAG_ITEMS)
        self.assertEqual(blocks.address(c.PARTY_BLOCK, c.PARTY_SIZE) + 4, g.PARTY_COUNT)
        self.assertEqual(blocks.address(c.PARTY_BLOCK, c.PARTY_SIZE) + 8, g.PARTY_MONS)
        self.assertEqual(blocks.address(c.MISC_BLOCK, c.MISC_SIZE), g.MONEY)
        box0 = blocks.address(0, c.BOX_HEADER_SIZE)
        self.assertEqual(blocks.address(1, c.BOX_PAGE_SIZE) - box0, 0x400)
        for block_id in range(1, c.BOX_COUNT):
            self.assertEqual(
                blocks.address(block_id + 1, c.BOX_PAGE_SIZE) -
                blocks.address(block_id, c.BOX_PAGE_SIZE), 0x1000)

    def test_golden_bag_money_and_ball_inventory(self):
        ram = self.ram()
        bag = c.read_bag(ram)
        self.assertEqual(bag["key_items"][:2], [
            {"id": 442, "qty": 1}, {"id": 621, "qty": 1}])
        self.assertTrue(all(slot == {"id": 0, "qty": 0}
                            for slot in bag["key_items"][2:]))
        for pocket in ("items", "tmhm", "medicine", "berries"):
            self.assertTrue(all(slot == {"id": 0, "qty": 0} for slot in bag[pocket]))
        self.assertEqual(c.read_money(ram), 4612)
        inventory = c.ball_inventory(ram)
        self.assertEqual(inventory["total"], 0)
        self.assertTrue(all(value == 0 for value in inventory["counts"].values()))

    def test_golden_party_and_encrypted_empty_box_templates(self):
        ram = self.ram()
        storage = c.read_storage(ram)
        self.assertEqual(storage["party"]["count"], 2)
        self.assertEqual(
            [slot["species_id"] for slot in storage["party"]["slots"][:2]],
            [498, 506])
        self.assertEqual(
            [slot["party_stats"]["level"] for slot in storage["party"]["slots"][:2]],
            [11, 3])
        self.assertEqual(
            [slot["party_stats"]["hp"] for slot in storage["party"]["slots"][:2]],
            [35, 15])
        self.assertTrue(all(slot["exists"] for slot in storage["party"]["slots"][:2]))
        self.assertTrue(all(not slot["exists"] for slot in storage["party"]["slots"][2:]))
        self.assertEqual(storage["boxes"]["current"], 0)
        self.assertEqual(storage["boxes"]["usable"], 8)
        self.assertTrue(all(not c.mon_data_exists(slot)
                            for box in storage["boxes"]["slots"] for slot in box))
        blocks = c.SaveBlocks(ram)
        first = ram.bytes(blocks.address(1, c.BOX_PAGE_SIZE), c.CORE_SIZE)
        self.assertNotEqual(first, bytes(c.CORE_SIZE))
        first_evidence = c.decode_core(first)
        self.assertFalse(first_evidence["exists"])
        self.assertEqual(first_evidence["species_id"], 0)


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class OfflineRomTests(unittest.TestCase):
    def test_white_rom_item_records_prove_ids_and_balls(self):
        digest = hashlib.sha256()
        with open(g5rom.ROM_PATH, "rb") as handle:
            self.assertEqual(handle.read(0x10)[0x0C:0x10], b"IRAO")
            handle.seek(0)
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        self.assertEqual(digest.hexdigest(), ROM_SHA256)

        rom = g5rom._Rom(g5rom.ROM_PATH)
        try:
            records = g5rom.narc(rom.file(rom.path("a/0/2/4")))
        finally:
            rom.f.close()
        self.assertEqual(len(records), c.ITEM_LAST + 1)
        self.assertTrue(all(len(record) == 36 for record in records))
        ball_ids = []
        battle_ball_ids = []
        for item_id, record in enumerate(records):
            flags = struct.unpack_from("<H", record, 8)[0]
            pocket = (flags >> 7) & 0xF
            battle_pockets = (flags >> 11) & 0x1F
            if record[13] == 4:
                ball_ids.append(item_id)
                self.assertEqual(pocket, 0)
            if battle_pockets & 1:
                battle_ball_ids.append(item_id)
        self.assertEqual(tuple(ball_ids), c.BALL_IDS)
        self.assertEqual(tuple(battle_ball_ids), tuple(range(1, 17)) + (576,))
        self.assertEqual(g.ITEMS["4"], "Poke Ball")
        self.assertEqual(g.ITEMS["576"], "Dream Ball")
        self.assertTrue(all(str(item_id) in g.ITEMS for item_id in c.BALL_IDS))


if __name__ == "__main__":
    unittest.main()
