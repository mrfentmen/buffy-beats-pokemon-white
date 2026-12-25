import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import gen5ram as g

FIXTURE = os.path.join(ROOT, "evidence", "white-route2-level11-ram.bin")
SHA256 = "7d4738c3b56cb2bd8f1b414d5a70960c9157901366f423b8169750756fa13b62"


class GoldenRamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(FIXTURE, "rb") as handle:
            cls.raw = handle.read()

    def ram(self):
        def read(address, size):
            offset = address - g.RAM_BASE
            return self.raw[offset:offset + size]
        return g.Ram(read=read)

    def test_fixture_hash(self):
        self.assertEqual(len(self.raw), g.RAM_SIZE)
        self.assertEqual(hashlib.sha256(self.raw).hexdigest(), SHA256)

    def test_real_pk5_party_vector(self):
        state = g.state(self.ram())
        self.assertEqual(state["player"]["money"], 4612)
        self.assertEqual(
            [(m["species"], m["level"], m["hp"], m["max_hp"]) for m in state["party"]],
            [("Tepig", 11, 35, 35), ("Lillipup", 3, 15, 15)],
        )
        self.assertEqual(
            [[(m["id"], m["pp"], m["max_pp"]) for m in mon["moves"]] for mon in state["party"]],
            [[(33, 33, 35), (39, 30, 30), (52, 23, 25), (316, 40, 40)],
             [(43, 30, 30), (33, 35, 35)]],
        )
        self.assertEqual([mon["pp_ups"] for mon in state["party"]], [[0, 0, 0, 0], [0, 0, 0, 0]])
        self.assertEqual([mon["status_raw"] for mon in state["party"]], [0, 0])

    def test_real_location_and_bag_vector(self):
        ram = self.ram()
        position = g.position(ram)
        self.assertEqual(
            {k: position[k] for k in ("zone", "parent_zone", "x", "y", "height", "facing")},
            {"zone": 319, "parent_zone": 319, "x": 748, "y": 642, "height": 0, "facing": "left"},
        )
        bag = g.bag(ram)
        self.assertEqual(
            [(item["id"], item["count"]) for item in bag["key_items"]],
            [(442, 1), (621, 1)],
        )
        for pocket in ("items", "tmhm", "medicine", "berries"):
            self.assertEqual(bag[pocket], [])

    def test_real_options_vector(self):
        ram = self.ram()
        expected = {
            "text_speed": 1, "sound_mode": 0, "battle_style": 0,
            "battle_scene": 0, "text_language": 0, "button_mode": 1,
            "battle_flag": 0, "window_frame": 0, "reserved": 0,
        }
        self.assertEqual(g.options(ram), expected)
        self.assertEqual(g.state(ram)["options"], expected)


if __name__ == "__main__":
    unittest.main()
