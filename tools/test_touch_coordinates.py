"""Offline-only touch-coordinate calibration tests for the w5menu ov095 tables.

CALIBRATION GATES (explicit):
- OFFLINE-ONLY: every region bound below is parsed from rom/white.nds overlay
  file 95 (ov095) through read-only ("rb") file access.  This module uses no
  emulator, controller, live RAM, OCR, vision, screenshots, builds, ports, or
  external messages, and it emits no input.
- LIVE SCALING UNVERIFIED: coordinates are native bottom-screen 256x192 only.
  No on-device or emulator pointer scaling, rotation, or screen-layout mapping
  has been validated here; shared-edge ambiguity and the ROM's bottom=192
  bounds are recorded as findings, and resolution fails closed rather than
  guessing a coordinate.
- PRODUCTION INPUT DISABLED / FAIL CLOSED: ambiguous, out-of-range, dead-zone,
  or missing-table lookups return None or raise (KeyError/ValueError).  This
  module never produces a guessed touch coordinate and never sends input.

The region parser, center math, hit test, and resolver below are independent
re-implementations: they read the same ROM bytes as w5menu but share no parsing
code with it, so agreement between the two is evidence, not assumption.
"""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (bootstrap must precede project imports)
import g5rom  # noqa: E402
import w5menu  # noqa: E402

NATIVE_WIDTH = 256
NATIVE_HEIGHT = 192
CALIBRATION_SCOPE = ("offline-only: ROM ov095 tables via read-only file access; "
                     "no emulator/controller/live RAM/OCR/vision")
LIVE_SCALING_STATUS = ("UNVERIFIED: native 256x192 only; no live pointer "
                       "scaling/rotation/layout mapping validated")
PRODUCTION_INPUT_STATUS = ("disabled: module emits no input; ambiguous, "
                           "out-of-range, and missing lookups fail closed")

OV095_FILE_ID = 95
OV095_BASE = 0x06898020
MAX_REGIONS = 32
TERMINATOR = 0xFF
UNSUPPORTED_TOPS = (0xFE, 0xFD)

# Independent expectation copy of the ov095 table addresses under test.  They
# are deliberately NOT imported from w5menu.CONFIG so that drift in the
# production table is detected by this module.
TABLES = {
    "action": {"table": 0x0689D8D4, "rows": 0x0689DF64, "buttons": 0x0689D828},
    "move": {"table": 0x0689D91C, "rows": 0x0689E054},
    "choice": {"table": 0x0689D88C, "rows": 0x0689DC48},
}


class RegionError(ValueError):
    """Fail-closed parse/validation failure for a touch-region table."""


def _slice(data, address, size):
    off = address - OV095_BASE
    if off < 0 or off + size > len(data):
        raise RegionError("ov095 address outside file: %s" % hex(address))
    return data[off:off + size]


def parse_regions(data, key):
    """Independent ov095 region parser -> [(top, bottom, left, right), ...]."""
    regions = []
    for index in range(MAX_REGIONS):
        top, bottom, left, right = struct.unpack("<BBBB", _slice(data, key + index * 4, 4))
        if top == TERMINATOR:
            break
        if top in UNSUPPORTED_TOPS:
            raise RegionError("circle/skip touch region is not supported")
        if top > bottom or left > right:
            raise RegionError("inverted touch region")
        regions.append((top, bottom, left, right))
    else:
        raise RegionError("unterminated touch region table")
    if not regions:
        raise RegionError("empty touch region table")
    return regions


def parse_table(data, name):
    """Independent full-table parse; unknown names raise KeyError (fail closed)."""
    cfg = TABLES[name]
    key, _flags, values_ptr = struct.unpack("<III", _slice(data, cfg["table"], 12))
    regions = parse_regions(data, key)
    rows = [struct.unpack("<12b", _slice(data, cfg["rows"] + i * 12, 12))
            for i in range(len(regions))]
    values = list(struct.unpack("<%di" % len(regions),
                                _slice(data, values_ptr, 4 * len(regions))))
    buttons = None
    if cfg.get("buttons"):
        buttons = list(_slice(data, cfg["buttons"], len(regions)))
    return {"key": key, "regions": regions, "rows": rows,
            "values": values, "buttons": buttons}


def center(region):
    """Project-convention inclusive center ((left+right)//2, (top+bottom)//2)."""
    top, bottom, left, right = region
    return ((left + right) // 2, (top + bottom) // 2)


def hits(regions, x, y):
    """Inclusive hit test -> list of matching region indices (ascending)."""
    return [i for i, (top, bottom, left, right) in enumerate(regions)
            if left <= x <= right and top <= y <= bottom]


def resolve(regions, x, y):
    """Fail-closed resolver -> region index or None.

    Returns None for points outside the native 256x192 screen, for dead zones
    (no inclusive hit), and for ambiguous points (more than one inclusive hit).
    """
    if not (0 <= x < NATIVE_WIDTH and 0 <= y < NATIVE_HEIGHT):
        return None
    found = hits(regions, x, y)
    return found[0] if len(found) == 1 else None


def native_range_findings(regions):
    """[(index, message)] for bounds outside the inclusive native domain.

    Native rows are 0..191 and columns 0..255.  The ROM encodes lower-screen
    regions with bottom=192 (an exclusive-style bound one past the last row);
    that is reported here instead of being silently accepted.
    """
    out = []
    for i, (top, bottom, left, right) in enumerate(regions):
        if not 0 <= top <= NATIVE_HEIGHT - 1:
            out.append((i, "top=%d outside native rows 0..%d" % (top, NATIVE_HEIGHT - 1)))
        if bottom > NATIVE_HEIGHT - 1:
            out.append((i, "bottom=%d exceeds native last row %d"
                            % (bottom, NATIVE_HEIGHT - 1)))
        if not 0 <= left <= NATIVE_WIDTH - 1:
            out.append((i, "left=%d outside native columns 0..%d" % (left, NATIVE_WIDTH - 1)))
        if right > NATIVE_WIDTH - 1:
            out.append((i, "right=%d exceeds native last column %d"
                            % (right, NATIVE_WIDTH - 1)))
    return out


def read_ov095():
    """Read overlay 95 from the ROM read-only; returns (data, file mode)."""
    rom = g5rom._Rom()
    try:
        mode = rom.f.mode
        data = rom.file(OV095_FILE_ID)
    finally:
        rom.f.close()
    return data, mode


class _FakeRom:
    """Stub ROM returning a crafted ov095 image (no real ROM file needed)."""

    def __init__(self, data):
        self.data = data

    def file(self, fid):
        if fid != OV095_FILE_ID:
            raise AssertionError("unexpected file id %r" % (fid,))
        return self.data


def craft_ov095(regions, terminator=True, first_top=None):
    """Craft a minimal ov095 image with an action table at the real addresses."""
    buf = bytearray(0x8000)
    cfg = TABLES["action"]
    key = OV095_BASE + 0x1000
    values_ptr = OV095_BASE + 0x2000
    struct.pack_into("<III", buf, cfg["table"] - OV095_BASE, key, 0, values_ptr)
    for i, (top, bottom, left, right) in enumerate(regions):
        if i == 0 and first_top is not None:
            top = first_top
        struct.pack_into("<BBBB", buf, key - OV095_BASE + i * 4, top, bottom, left, right)
    if terminator:
        struct.pack_into("<BBBB", buf, key - OV095_BASE + len(regions) * 4,
                         TERMINATOR, 0, 0, 0)
    for i in range(len(regions)):
        struct.pack_into("<12b", buf, cfg["rows"] - OV095_BASE + i * 12, *([0] * 12))
        buf[cfg["buttons"] - OV095_BASE + i] = i + 1
    if regions:
        struct.pack_into("<%di" % len(regions), buf, values_ptr - OV095_BASE,
                         *([0] * len(regions)))
    return bytes(buf)


class BootstrapAndCalibrationGateTests(unittest.TestCase):
    """Offline / fail-closed gates that need no ROM."""

    def test_offline_bootstrap_is_active(self):
        import socket
        self.assertIn("test_00_offline", sys.modules)
        with self.assertRaisesRegex(RuntimeError, "OFFLINE_TEST_BOOTSTRAP"):
            socket.create_connection(("offline.invalid", 80))

    def test_calibration_is_marked_offline_only_and_live_unverified(self):
        self.assertIn("offline-only", CALIBRATION_SCOPE)
        self.assertIn("UNVERIFIED", LIVE_SCALING_STATUS)
        self.assertIn("disabled", PRODUCTION_INPUT_STATUS)
        doc = __doc__ or ""
        self.assertIn("OFFLINE-ONLY", doc)
        self.assertIn("LIVE SCALING UNVERIFIED", doc)
        self.assertIn("FAIL CLOSED", doc)

    def test_missing_target_table_fails_closed_without_rom(self):
        self.assertEqual(set(w5menu.CONFIG), {"action", "move", "choice"})
        self.assertEqual(set(TABLES), {"action", "move", "choice"})
        self.assertNotIn("target", w5menu.CONFIG)
        with self.assertRaises(KeyError):
            w5menu.CONFIG["target"]
        with self.assertRaises(KeyError):
            TABLES["target"]
        with self.assertRaises(KeyError):
            parse_table(b"", "target")


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class RomTouchRegionTests(unittest.TestCase):
    """Independent ROM parse cross-checked against the production w5menu tables."""

    @classmethod
    def setUpClass(cls):
        cls.data, cls.rom_mode = read_ov095()
        cls.parsed = {name: parse_table(cls.data, name) for name in TABLES}
        cls.menus = w5menu.RomMenus()

    def test_rom_access_is_read_only(self):
        self.assertEqual(self.rom_mode, "rb")
        self.assertGreater(len(self.data), 0)

    def test_independent_parse_matches_w5menu_tables(self):
        for name in TABLES:
            with self.subTest(menu=name):
                mine = self.parsed[name]
                prod = self.menus.menu(name)
                self.assertEqual(mine["regions"], list(prod.regions))
                self.assertEqual([center(r) for r in mine["regions"]],
                                 [prod.touch(i) for i in range(len(prod.regions))])
                self.assertEqual([tuple(r) for r in mine["rows"]], list(prod.rows))
                self.assertEqual(mine["values"], list(prod.values))
                self.assertEqual(mine["buttons"], prod.buttons)

    def test_fight_region0_center_is_127_84(self):
        regions = self.parsed["action"]["regions"]
        self.assertEqual(regions[0], (24, 144, 0, 255))
        self.assertEqual(center(regions[0]), (127, 84))
        self.assertEqual(self.menus.menu("action").touch(0), (127, 84))
        top, bottom, left, right = regions[0]
        self.assertTrue(left <= 127 <= right and top <= 84 <= bottom)
        self.assertEqual(resolve(regions, 127, 84), 0)

    def test_action_y144_boundary_shared_and_fail_closed(self):
        regions = self.parsed["action"]["regions"]
        self.assertEqual(regions[0][1], 144)  # Fight region bottom edge
        self.assertEqual(regions[1][0], 144)  # lower-left region top edge
        self.assertEqual(regions[2][0], 144)  # lower-right region top edge
        self.assertEqual(hits(regions, 40, 144), [0, 1])   # inclusive: ambiguous
        self.assertIsNone(resolve(regions, 40, 144))
        self.assertEqual(hits(regions, 200, 144), [0, 2])
        self.assertIsNone(resolve(regions, 200, 144))
        self.assertEqual(resolve(regions, 127, 143), 0)    # one row above
        self.assertEqual(resolve(regions, 40, 145), 1)     # one row below
        self.assertEqual(resolve(regions, 200, 145), 2)

    def test_action_dead_zones_and_gaps_fail_closed(self):
        regions = self.parsed["action"]["regions"]
        self.assertIsNone(resolve(regions, 127, 10))    # rows 0..23 have no region
        self.assertIsNone(resolve(regions, 84, 170))    # column gap 81..87
        self.assertIsNone(resolve(regions, 172, 170))   # column gap 169..175
        self.assertIsNone(resolve(regions, 127, 192))   # past the native screen

    def test_move_slot_ordering(self):
        move = self.parsed["move"]
        regions = move["regions"]
        self.assertEqual(regions, [
            (32, 80, 0, 128), (32, 80, 128, 255),
            (80, 128, 0, 128), (80, 128, 128, 255),
            (144, 192, 176, 255),
        ])
        centers = [center(r) for r in regions]
        self.assertEqual(centers, [(64, 56), (191, 56), (64, 104), (191, 104), (215, 168)])
        # slots 0..3 form a row-major 2x2 grid (shared bands prove the order)
        self.assertEqual(regions[0][:2], regions[1][:2])
        self.assertEqual(regions[2][:2], regions[3][:2])
        self.assertEqual(regions[0][2:], regions[2][2:])
        self.assertEqual(regions[1][2:], regions[3][2:])
        self.assertEqual(centers[0][1], centers[1][1])
        self.assertLess(centers[0][1], centers[2][1])
        self.assertEqual(centers[2][1], centers[3][1])
        self.assertLess(centers[0][0], centers[1][0])
        self.assertLess(centers[2][0], centers[3][0])
        # cursor ids and values follow slot order; slot 4 is the cancel region
        for i in range(len(regions)):
            self.assertEqual(tuple(move["rows"][i][:4]), (i, i, i, i))
        self.assertEqual(move["values"][:4], [512 << i for i in range(4)])
        self.assertEqual(move["values"][4], 16)
        for i, (cx, cy) in enumerate(centers):
            self.assertEqual(resolve(regions, cx, cy), i)

    def test_move_shared_edges_are_ambiguous_inclusive(self):
        regions = self.parsed["move"]["regions"]
        self.assertEqual(hits(regions, 128, 56), [0, 1])   # shared column x=128
        self.assertIsNone(resolve(regions, 128, 56))
        self.assertEqual(hits(regions, 64, 80), [0, 2])    # shared row y=80
        self.assertIsNone(resolve(regions, 64, 80))
        self.assertEqual(resolve(regions, 127, 56), 0)
        self.assertEqual(resolve(regions, 129, 56), 1)

    def test_choice_table_boundaries_and_centers(self):
        choice = self.parsed["choice"]
        self.assertEqual(choice["regions"], [(32, 80, 0, 255), (80, 128, 0, 255)])
        self.assertEqual([center(r) for r in choice["regions"]], [(127, 56), (127, 104)])
        self.assertEqual(choice["values"], [4, 8])
        self.assertEqual(hits(choice["regions"], 127, 80), [0, 1])  # shared row y=80
        self.assertIsNone(resolve(choice["regions"], 127, 80))
        self.assertEqual(resolve(choice["regions"], 127, 79), 0)
        self.assertEqual(resolve(choice["regions"], 127, 81), 1)

    def test_native_range_findings_document_bottom_192(self):
        action_f = native_range_findings(self.parsed["action"]["regions"])
        move_f = native_range_findings(self.parsed["move"]["regions"])
        choice_f = native_range_findings(self.parsed["choice"]["regions"])
        self.assertEqual([i for i, _ in action_f], [1, 2, 3])
        self.assertEqual([i for i, _ in move_f], [4])
        self.assertEqual(choice_f, [])
        for _i, msg in action_f + move_f:
            self.assertIn("bottom=192", msg)
        for name in TABLES:
            for region in self.parsed[name]["regions"]:
                self.assertLessEqual(region[3], NATIVE_WIDTH - 1)  # right in 0..255
                cx, cy = center(region)
                self.assertTrue(0 <= cx < NATIVE_WIDTH)
                self.assertTrue(0 <= cy < NATIVE_HEIGHT)
        regions = self.parsed["action"]["regions"]
        self.assertIsNone(resolve(regions, 200, 192))   # row 192 does not exist
        self.assertEqual(resolve(regions, 200, 191), 2)  # last native row still hits

    def test_missing_target_table_fails_closed_with_rom(self):
        with self.assertRaises(KeyError):
            self.menus.menu("target")
        with self.assertRaises(KeyError):
            parse_table(self.data, "target")
        for name in TABLES:
            self.assertGreaterEqual(len(self.parsed[name]["regions"]), 1)


class ProductionValidatorFailClosedTests(unittest.TestCase):
    """w5menu's own parser must reject invalid/out-of-range tables (fail closed)."""

    def test_valid_crafted_table_parses(self):
        menu = w5menu.RomMenus(_FakeRom(craft_ov095([(10, 20, 30, 40)]))).menu("action")
        self.assertEqual(menu.regions, [(10, 20, 30, 40)])
        self.assertEqual(menu.touch(0), (35, 15))

    def test_bottom_past_rom_limit_rejected(self):
        with self.assertRaises(ValueError):
            w5menu.RomMenus(_FakeRom(craft_ov095([(10, 193, 0, 255)]))).menu("action")

    def test_inverted_rows_rejected(self):
        with self.assertRaises(ValueError):
            w5menu.RomMenus(_FakeRom(craft_ov095([(20, 10, 0, 255)]))).menu("action")

    def test_inverted_columns_rejected(self):
        with self.assertRaises(ValueError):
            w5menu.RomMenus(_FakeRom(craft_ov095([(10, 20, 200, 100)]))).menu("action")

    def test_circle_skip_region_rejected(self):
        with self.assertRaises(ValueError):
            w5menu.RomMenus(
                _FakeRom(craft_ov095([(10, 20, 0, 255)], first_top=0xFE))
            ).menu("action")

    def test_unterminated_table_rejected(self):
        with self.assertRaises(ValueError):
            w5menu.RomMenus(
                _FakeRom(craft_ov095([(10, 20, 0, 255)] * 32, terminator=False))
            ).menu("action")

    def test_empty_table_rejected(self):
        with self.assertRaises(ValueError):
            w5menu.RomMenus(_FakeRom(craft_ov095([]))).menu("action")


class SyntheticRegionCaseTests(unittest.TestCase):
    """Overlapping / out-of-range / ambiguous cases for the independent math."""

    def test_overlapping_regions_fail_closed(self):
        regions = [(0, 100, 0, 100), (50, 150, 50, 150)]
        self.assertEqual(hits(regions, 75, 75), [0, 1])
        self.assertIsNone(resolve(regions, 75, 75))       # ambiguous overlap
        self.assertEqual(resolve(regions, 10, 10), 0)     # only region 0
        self.assertEqual(resolve(regions, 140, 140), 1)   # only region 1

    def test_out_of_range_points_fail_closed(self):
        regions = [(0, 191, 0, 255)]
        for point in [(-1, 0), (0, -1), (256, 0), (0, 192), (300, 300)]:
            with self.subTest(point=point):
                self.assertIsNone(resolve(regions, *point))
        self.assertEqual(resolve(regions, 0, 0), 0)
        self.assertEqual(resolve(regions, 255, 191), 0)

    def test_shared_edge_is_ambiguous_inclusive(self):
        regions = [(0, 50, 0, 255), (50, 100, 0, 255)]
        self.assertEqual(hits(regions, 127, 50), [0, 1])
        self.assertIsNone(resolve(regions, 127, 50))
        self.assertEqual(resolve(regions, 127, 49), 0)
        self.assertEqual(resolve(regions, 127, 51), 1)

    def test_dead_zone_returns_none(self):
        regions = [(0, 50, 0, 100), (0, 50, 200, 255)]
        self.assertIsNone(resolve(regions, 150, 25))   # column gap
        self.assertIsNone(resolve(regions, 50, 75))    # below both regions

    def test_independent_parser_rejects_invalid_tables(self):
        def buf_with(entries, terminator=True):
            buf = bytearray(0x100)
            key = OV095_BASE + 0x10
            for i, entry in enumerate(entries):
                struct.pack_into("<BBBB", buf, 0x10 + i * 4, *entry)
            if terminator:
                struct.pack_into("<BBBB", buf, 0x10 + len(entries) * 4,
                                 TERMINATOR, 0, 0, 0)
            return bytes(buf), key

        data, key = buf_with([(1, 2, 3, 4)])
        self.assertEqual(parse_regions(data, key), [(1, 2, 3, 4)])
        cases = [
            ([(20, 10, 0, 255)], True),        # inverted rows
            ([(10, 20, 200, 100)], True),      # inverted columns
            ([(0xFD, 20, 0, 255)], True),      # unsupported skip top
            ([(10, 20, 0, 255)] * 32, False),  # unterminated
            ([], True),                        # empty
        ]
        for entries, terminator in cases:
            with self.subTest(entries=entries[:1], terminator=terminator):
                data, key = buf_with(entries, terminator)
                with self.assertRaises(RegionError):
                    parse_regions(data, key)
        with self.assertRaises(RegionError):
            parse_regions(b"\x00" * 8, OV095_BASE + 0x10)  # table outside file

    def test_native_range_findings_synthetic(self):
        findings = native_range_findings([(0, 192, 0, 255), (200, 255, 0, 255)])
        self.assertEqual([i for i, _ in findings], [0, 1, 1])
        self.assertIn("bottom=192", findings[0][1])
        self.assertIn("top=200", findings[1][1])
        self.assertIn("bottom=255", findings[2][1])
        self.assertEqual(native_range_findings([(0, 191, 0, 255)]), [])


if __name__ == "__main__":
    unittest.main()
