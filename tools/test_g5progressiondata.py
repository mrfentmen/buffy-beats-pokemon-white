"""Offline tests for the read-only progression catalog.

Every case uses local evidence only: synthetic observations, a temporary JSON
file, or the local ROM through g5items. No controller, live RAM, or network.
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402  (must precede project imports)
import g5capture  # noqa: E402
import g5items  # noqa: E402
import g5rom  # noqa: E402
import g5progressiondata as g5pd  # noqa: E402

ROM_PATH = os.path.join(ROOT, "rom", "white.nds")


class ObservationTests(unittest.TestCase):
    def test_valid_observations_decode_with_provenance(self):
        obs = g5pd.decode_observation(
            "item", {"key": 17, "name": "Potion", "price": 300,
                     "pocket": "medicine", "max_stack": 999,
                     "machine": False, "item_type": 0, "is_ball": False},
            "gen5data.json", "items[17]")
        self.assertEqual(obs.source, g5pd.Source("gen5data.json", "items[17]"))
        self.assertEqual(obs.fields["price"], 300)
        self.assertEqual(obs.fields["pocket"], "medicine")
        ball = g5pd.decode_observation(
            "ball", {"key": 1, "is_ball": True, "battle_ball": True, "price": 0},
            "g5capture.py", "BALL_IDS[1]")
        self.assertTrue(ball.fields["is_ball"])
        self.assertEqual(ball.fields["price"], 0)
        badge = g5pd.decode_observation(
            "badge", {"key": "trio", "order": 1, "leader": "Cress"},
            "GAME_INFO.md", "148")
        self.assertEqual(badge.fields["leader"], "Cress")
        shop = g5pd.decode_observation(
            "shop", {"key": "potion", "unlock_badges": 0, "items": ()},
            "GAME_INFO.md", "76")
        self.assertEqual(shop.fields["items"], ())

    def test_unknown_sentinel_is_an_allowed_field_value(self):
        obs = g5pd.decode_observation(
            "hm", {"key": 5, "move": g5pd.UNKNOWN}, "GAME_INFO.md", "57")
        self.assertIs(obs.fields["move"], g5pd.UNKNOWN)
        self.assertNotIn("name", obs.fields)

    def test_malformed_observations_raise(self):
        cases = (
            ("item", [], "not a mapping"),
            ("item", "Potion", "not a mapping"),
            ("item", 17, "not a mapping"),
            ("item", {"name": "Potion"}, "missing key"),
            ("item", {"key": 17, "bogus": 1}, "unexpected"),
            ("item", {"key": 17, "price": True}, "not an int"),
            ("item", {"key": 17, "price": -1}, "out of range"),
            ("item", {"key": 17, "name": ""}, "not a non-empty str"),
            ("item", {"key": 17, "name": 5}, "not a non-empty str"),
            ("item", {"key": 17, "is_ball": 1}, "not a bool"),
            ("item", {"key": 17, "item_type": 256}, "out of range"),
            ("item", {"key": True}, "invalid item key"),
            ("item", {"key": -1}, "invalid item key"),
            ("item", {"key": 627}, "invalid item key"),
            ("item", {"key": "17"}, "invalid item key"),
            ("ball", {"key": -1}, "invalid ball key"),
            ("hm", {"key": 0}, "invalid hm key"),
            ("badge", {"key": ""}, "invalid badge key"),
            ("shop", {"key": 1}, "invalid shop key"),
            ("shop", {"key": "potion", "items": ["x"]}, "not a tuple"),
            ("bogus", {"key": 1}, "unknown catalog kind"),
        )
        for kind, raw, pattern in cases:
            with self.subTest(kind=kind, raw=raw):
                with self.assertRaisesRegex(ValueError, pattern):
                    g5pd.decode_observation(kind, raw, "test", "locator")


class ResolveTests(unittest.TestCase):
    def test_single_observation_leaves_unproven_fields_unknown(self):
        obs = g5pd.decode_observation("item", {"key": 17, "name": "Potion"},
                                      "gen5data.json", "items[17]")
        entry = g5pd.resolve("item", 17, [obs])
        self.assertEqual(entry.status, g5pd.SUPPORTED)
        self.assertEqual(entry.get("name"), "Potion")
        for field in ("price", "pocket", "max_stack", "item_type"):
            self.assertIs(entry.get(field), g5pd.UNKNOWN)
        self.assertEqual(entry.blockers, ())
        self.assertEqual(entry.sources, (obs.source,))

    def test_agreeing_duplicates_merge(self):
        fields = {"key": 1, "name": "Master Ball", "price": 0}
        a = g5pd.decode_observation("ball", fields, "gen5data.json", "items[1]")
        b = g5pd.decode_observation("ball", fields, "g5items", "a/0/2/4:record 1")
        ball = g5pd.resolve("ball", 1, [a, b])
        self.assertEqual(ball.status, g5pd.SUPPORTED)
        self.assertEqual((ball.get("name"), ball.get("price")), ("Master Ball", 0))
        self.assertEqual(len(ball.sources), 2)

    def test_conflicting_duplicates_block(self):
        a = g5pd.decode_observation("item", {"key": 4, "name": "Poke Ball"},
                                    "gen5data.json", "items[4]")
        b = g5pd.decode_observation("item", {"key": 4, "name": "Poké Ball"},
                                    "g5items", "a/0/2/4:record 4")
        entry = g5pd.resolve("item", 4, [a, b])
        self.assertEqual(entry.status, g5pd.BLOCKED)
        self.assertIs(entry.get("name"), g5pd.UNKNOWN)
        self.assertTrue(any("conflicting name" in reason for reason in entry.blockers))
        flags = (
            g5pd.decode_observation("ball", {"key": 1, "is_ball": True}, "a", "a"),
            g5pd.decode_observation("ball", {"key": 1, "is_ball": False}, "b", "b"),
        )
        self.assertEqual(g5pd.resolve("ball", 1, flags).status, g5pd.BLOCKED)

    def test_blocks_and_no_evidence_fail_closed(self):
        block = g5pd.Block(g5pd.Source("g5items", "a/0/2/4:record 0"),
                           "empty sentinel record")
        obs = g5pd.decode_observation("item", {"key": 0}, "gen5data.json", "items[0]")
        entry = g5pd.resolve("item", 0, [obs, block])
        self.assertEqual(entry.status, g5pd.BLOCKED)
        self.assertIn("empty sentinel record", entry.blockers[0])
        empty = g5pd.resolve("badge", "nope", [])
        self.assertEqual(empty.status, g5pd.BLOCKED)
        self.assertIs(empty.get("name"), g5pd.UNKNOWN)
        mismatch = g5pd.decode_observation("item", {"key": 5}, "a", "a")
        self.assertEqual(g5pd.resolve("item", 4, [mismatch]).status, g5pd.BLOCKED)

    def test_entries_are_read_only(self):
        obs = g5pd.decode_observation("item", {"key": 17, "name": "Potion"},
                                      "gen5data.json", "items[17]")
        entry = g5pd.resolve("item", 17, [obs])
        with self.assertRaises(TypeError):
            entry.fields["name"] = "Other"
        with self.assertRaises(TypeError):
            entry.sources[0] = g5pd.Source("x", "y")
        with self.assertRaises(TypeError):
            entry.blockers[0] = "x"
        self.assertIsInstance(entry.sources, tuple)
        self.assertIsInstance(entry.blockers, tuple)


class JsonEvidenceTests(unittest.TestCase):
    def test_local_json_items_and_placeholders(self):
        names = g5pd._read_json_items(g5pd.DATA_PATH)
        self.assertEqual(names[1], "Master Ball")
        self.assertEqual(names[4], "Poke Ball")
        self.assertEqual(names[17], "Potion")
        self.assertNotIn(0, names)
        self.assertNotIn(626, names)

    def test_truncated_and_malformed_json_raise(self):
        payloads = (
            b'{"items": {"1": "Master',
            b'{"items": []}',
            b'{"items": {"x": "Master Ball"}}',
            b'{"items": {"999": "Bad"}}',
            b'{"items": {"1": 7}}',
        )
        for payload in payloads:
            with self.subTest(payload=payload):
                with tempfile.NamedTemporaryFile(suffix=".json") as handle:
                    handle.write(payload)
                    handle.flush()
                    with self.assertRaises(ValueError):
                        g5pd._read_json_items(handle.name)

    def test_truncated_json_builds_fail_closed(self):
        with tempfile.NamedTemporaryFile(suffix=".json") as handle:
            handle.write(b'{"items": {"1": "Master Ball"')
            handle.flush()
            catalog = g5pd.build_catalog(handle.name, rom_path=None)
        entry = catalog.lookup("item", 1)
        self.assertEqual(entry.status, g5pd.BLOCKED)
        self.assertTrue(any("item name table unavailable" in b for b in entry.blockers))
        self.assertIs(entry.get("name"), g5pd.UNKNOWN)
        self.assertTrue(any("no ROM evidence" in b for b in entry.blockers))
        self.assertEqual(catalog.lookup("badge", "trio").status, g5pd.SUPPORTED)

    def test_no_rom_fails_closed(self):
        catalog = g5pd.build_catalog(g5pd.DATA_PATH, rom_path=None)
        for kind, key in (("item", 1), ("ball", 1), ("hm", 1)):
            with self.subTest(kind=kind, key=key):
                entry = catalog.lookup(kind, key)
                self.assertEqual(entry.status, g5pd.BLOCKED)
                self.assertTrue(any("no ROM evidence" in b for b in entry.blockers))
                self.assertIs(entry.get("name"), g5pd.UNKNOWN)
                self.assertIs(entry.get("price"), g5pd.UNKNOWN)


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = g5pd.load()

    def test_catalog_shape_and_source_offsets(self):
        self.assertEqual(len(self.catalog), 627 + 26 + 6 + 8 + 8)
        self.assertEqual((len(self.catalog.by_kind("item")),
                          len(self.catalog.by_kind("ball")),
                          len(self.catalog.by_kind("hm")),
                          len(self.catalog.by_kind("badge")),
                          len(self.catalog.by_kind("shop"))), (627, 26, 6, 8, 8))
        self.assertEqual({entry.key for entry in self.catalog.by_kind("ball")},
                         set(g5capture.BALL_IDS))
        for entry in self.catalog.all():
            self.assertTrue(entry.sources)
            for source in entry.sources:
                self.assertTrue(source.id and source.locator)

    @unittest.skipUnless(os.path.exists(ROM_PATH), "local White ROM is required")
    def test_known_records_from_local_evidence(self):
        item = self.catalog.lookup("item", 17)
        self.assertEqual(item.status, g5pd.SUPPORTED)
        self.assertEqual((item.get("name"), item.get("price"),
                          item.get("pocket"), item.get("max_stack")),
                         ("Potion", 300, "medicine", 999))
        self.assertTrue(any("a/0/2/4:record 17" in s.locator for s in item.sources))
        ball = self.catalog.lookup("ball", 1)
        self.assertEqual(ball.status, g5pd.SUPPORTED)
        self.assertEqual((ball.get("name"), ball.get("price"),
                          ball.get("is_ball"), ball.get("battle_ball")),
                         ("Master Ball", 0, True, True))
        hm = self.catalog.lookup("hm", 1)
        self.assertEqual(hm.status, g5pd.SUPPORTED)
        self.assertEqual((hm.get("move"), hm.get("item_id"),
                          hm.get("field_move"), hm.get("story_required")),
                         ("Cut", 420, True, True))
        badge = self.catalog.lookup("badge", "trio")
        self.assertEqual((badge.get("order"), badge.get("name"),
                          badge.get("leader"), badge.get("city")),
                         (1, "Trio Badge", "Cress", "Striaton City"))
        shop = self.catalog.lookup("shop", "potion")
        self.assertEqual(shop.get("unlock_badges"), 0)
        self.assertIs(shop.get("inventory"), g5pd.UNKNOWN)

    def test_unknown_ids_and_bad_keys_block(self):
        cases = (
            ("item", 999), ("item", -1), ("ball", 999), ("ball", True),
            ("hm", 99), ("hm", 0), ("badge", "nope"), ("shop", "nope"),
            ("bogus", 1), ("item", "17"), ("item", None), ("shop", 1),
        )
        for kind, key in cases:
            with self.subTest(kind=kind, key=key):
                entry = self.catalog.lookup(kind, key)
                self.assertEqual(entry.status, g5pd.BLOCKED)
                self.assertTrue(entry.blockers)
                self.assertIs(entry.get("price"), g5pd.UNKNOWN)
                self.assertIs(entry.get("name"), g5pd.UNKNOWN)

    @unittest.skipUnless(os.path.exists(ROM_PATH), "local White ROM is required")
    def test_real_conflicts_and_unsupported_entries_block(self):
        for kind, key, fragment in (("item", 4, "conflicting name"),
                                    ("ball", 4, "conflicting name"),
                                    ("item", 0, "sentinel")):
            with self.subTest(kind=kind, key=key):
                entry = self.catalog.lookup(kind, key)
                self.assertEqual(entry.status, g5pd.BLOCKED)
                self.assertTrue(any(fragment in reason for reason in entry.blockers))
                self.assertIs(entry.get("price"), g5pd.UNKNOWN)

    def test_unproven_hm_mapping_and_shop_inventory(self):
        for number in (5, 6):
            with self.subTest(hm=number):
                hm = self.catalog.lookup("hm", number)
                self.assertEqual(hm.status, g5pd.BLOCKED)
                self.assertIs(hm.get("move"), g5pd.UNKNOWN)
                self.assertTrue(any("mapping is not proven" in b for b in hm.blockers))
        for slug in ("potion", "hyper_potion", "pokemart_nimbasa", "pokemart_icirrus"):
            with self.subTest(shop=slug):
                self.assertIs(self.catalog.lookup("shop", slug).get("inventory"),
                              g5pd.UNKNOWN)
        nimbasa = self.catalog.lookup("shop", "pokemart_nimbasa")
        self.assertEqual(nimbasa.get("items"), (("TM27 Return", 10000),))

    def test_module_lookup_matches_catalog(self):
        key = ("item", 17)
        self.assertEqual(g5pd.lookup(*key).fields, self.catalog.lookup(*key).fields)
        blocked = g5pd.lookup("item", 999)
        self.assertEqual(blocked.status, g5pd.BLOCKED)
        self.assertTrue(blocked.blockers)


if __name__ == "__main__":
    unittest.main()
