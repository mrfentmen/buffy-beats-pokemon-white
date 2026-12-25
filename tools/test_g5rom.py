import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import g5rom  # noqa: E402


def _permission_game(raw):
    game = object.__new__(g5rom.GameData)
    game.chunks = [raw]
    game._perm_cache = {}
    return game


def _permission_bytes(sig, tiles, tile_size):
    """Build one section; tiles are (terrain, flags), with distinct prefixes."""
    offset = 0x10
    raw = bytearray(offset + 4 + len(tiles) * tile_size)
    raw[:2] = sig
    struct.pack_into("<H", raw, 2, 3)
    struct.pack_into("<I", raw, 8, offset)
    struct.pack_into("<HH", raw, offset, len(tiles), 1)
    for i, (terrain, flags) in enumerate(tiles):
        tile = offset + 4 + i * tile_size
        if sig == b"RD":
            raw[tile:tile + 20] = bytes([0xA5]) * 20
            struct.pack_into("<H", raw, tile + 20, terrain)
            struct.pack_into("<H", raw, tile + 22, flags)
        else:
            struct.pack_into("<4H", raw, tile, i + 1, 0x100 + i, terrain, flags)
    return bytes(raw)


class GameDataHandleTests(unittest.TestCase):
    def fake_rom(self):
        rom = mock.Mock()
        rom.file.return_value = b""
        rom.path.return_value = "a/1/2/5"
        return rom

    def test_game_data_closes_rom_after_parsing(self):
        rom = self.fake_rom()
        with mock.patch.object(g5rom, "_Rom", return_value=rom), \
                mock.patch.object(g5rom, "narc", side_effect=[[b""], [], [], []]):
            game = g5rom.GameData("ignored")
        rom.f.close.assert_called_once_with()
        self.assertEqual(game.n_zones, 0)

    def test_game_data_closes_rom_after_parse_error(self):
        rom = self.fake_rom()
        with mock.patch.object(g5rom, "_Rom", return_value=rom), \
                mock.patch.object(g5rom, "narc", side_effect=ValueError("bad NARC")):
            with self.assertRaises(ValueError):
                g5rom.GameData("ignored")
        rom.f.close.assert_called_once_with()


class PermissionLayoutTests(unittest.TestCase):
    def test_wb_gc_terrain_offsets_and_blocked_bit(self):
        tiles = [(0x11, 0), (0x22, 1), (0x33, 2), (0x44, 3), (0xD4, 0x80), (0x55, 0x81)]
        for sig in (b"WB", b"GC"):
            with self.subTest(sig=sig):
                game = _permission_game(_permission_bytes(sig, tiles, 8))
                section = game.permissions(0)[0]
                self.assertEqual(section["w"], len(tiles))
                self.assertEqual(section["h"], 1)
                self.assertEqual(section["terrain"], [tile[0] for tile in tiles])
                self.assertEqual(section["blocked"], bytearray([0, 1, 0, 1, 0, 1]))

    def test_rd_terrain_at_20_and_flags_at_22(self):
        tiles = [(0x1234, 0), (0xD4, 1), (0xABCD, 2), (0x0001, 3),
                 (0x2222, 0x8000), (0x3333, 0x8001)]
        game = _permission_game(_permission_bytes(b"RD", tiles, 24))
        section = game.permissions(0)[0]
        self.assertEqual(section["terrain"], [tile[0] for tile in tiles])
        # Bit 31 is diagonalFlip; by itself it does not block the tile.
        self.assertEqual(section["blocked"], bytearray([0, 1, 0, 1, 0, 1]))

    def test_map_attr_blocked_sentinels_for_wb_gc_and_rd(self):
        tiles = (
            (0x11, 0),          # ordinary free tile
            (0x22, 1),          # flag bit zero blocks
            (0x33, 2),          # unrelated flag bit remains free
            (0xFF, 0),          # MAP_ATTR_TERRAIN_NONE blocks even with flags zero
            (0xFF, 0xFFFE),     # terrain sentinel is independent of flag bit zero
            (0xFFFF, 0xFFFF),   # all-ones attribute
            (0xFFFF, 0xFFFE),   # near-sentinel is not all ones and remains free
            (0xD4, 0),          # counter terrain alone remains free
            (0xD4, 1),          # counter with blocked flag remains blocked
        )
        expected = bytearray([0, 1, 0, 1, 1, 1, 0, 0, 1])
        for sig, tile_size in ((b"WB", 8), (b"GC", 8), (b"RD", 24)):
            with self.subTest(sig=sig):
                game = _permission_game(_permission_bytes(sig, tiles, tile_size))
                section = game.permissions(0)[0]
                self.assertEqual(section["terrain"], [tile[0] for tile in tiles])
                self.assertEqual(section["blocked"], expected)

    def test_unknown_or_missing_permission_section_returns_no_evidence(self):
        for raw in (b"NG\x03\x00" + bytes(20), b"ZZ\x03\x00" + bytes(20), b"WB\x02\x00" + bytes(20)):
            with self.subTest(sig=raw[:2], nsec=struct.unpack_from("<H", raw, 2)[0]):
                self.assertEqual(_permission_game(raw).permissions(0), [])


class PermissionRomGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = g5rom.load()

    def test_zone_398_wb_tiles_match_independent_raw_offsets(self):
        raw = self.game.chunks[489]
        self.assertEqual(raw[:2], b"WB")
        self.assertEqual(struct.unpack_from("<H", raw, 2)[0], 3)
        offset = struct.unpack_from("<I", raw, 8)[0]
        self.assertEqual(offset, 0x8E2C)
        self.assertEqual(struct.unpack_from("<HH", raw, offset), (32, 32))
        expected = {
            (7, 10): (0x0, 0x80),
            (7, 11): (0xD4, 0x01),
            (7, 12): (0x0, 0x80),
            (7, 19): (0x0, 0x80),
            (6, 10): (0x0, 0x80),
            (8, 10): (0x0, 0x80),
            (7, 9): (0x1, 0x81),
        }
        section = self.game.permissions(489)[0]
        for (x, z), (terrain, flags) in expected.items():
            with self.subTest(tile=(x, z)):
                tile = offset + 4 + (z * 32 + x) * 8
                rawterrain, rawflags = struct.unpack_from("<HH", raw, tile + 4)
                self.assertEqual((rawterrain, rawflags), (terrain, flags))
                self.assertEqual(section["terrain"][z * 32 + x], terrain)
                attr = terrain | (flags << 16)
                expected_blocked = int(attr == 0xFFFFFFFF or terrain == 0xFF or flags & 1)
                self.assertEqual(section["blocked"][z * 32 + x], expected_blocked)

    def test_rd_chunk_228_all_tiles_match_independent_raw_offsets(self):
        raw = self.game.chunks[228]
        self.assertEqual(raw[:2], b"RD")
        self.assertEqual(struct.unpack_from("<H", raw, 2)[0], 3)
        offset = struct.unpack_from("<I", raw, 8)[0]
        self.assertEqual(offset, 0x14A8)
        self.assertEqual(struct.unpack_from("<HH", raw, offset), (32, 32))
        expected_terrain = []
        expected_blocked = bytearray()
        for i in range(32 * 32):
            tile = offset + 4 + i * 24
            terrain = struct.unpack_from("<H", raw, tile + 20)[0]
            flags = struct.unpack_from("<H", raw, tile + 22)[0]
            attr = terrain | (flags << 16)
            expected_terrain.append(terrain)
            expected_blocked.append(int(attr == 0xFFFFFFFF or terrain == 0xFF or flags & 1))
        section = self.game.permissions(228)[0]
        self.assertEqual(section["terrain"], expected_terrain)
        self.assertEqual(section["blocked"], expected_blocked)
        self.assertEqual(expected_terrain[:2], [1, 1])
        self.assertEqual(expected_blocked[:2], bytearray([1, 1]))


if __name__ == "__main__":
    unittest.main()
