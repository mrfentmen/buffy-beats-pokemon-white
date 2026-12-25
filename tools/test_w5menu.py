import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import w5menu


def synthetic_menu(rows, list_values=None):
    return w5menu.Menu("synthetic", [(0, 1, 0, 1)] * len(rows), rows, list_values=list_values)


def row(**controls):
    out = [-128] * 12
    out[10] = 0
    out[11] = 0
    for name, value in controls.items():
        out[{"up": 6, "down": 7, "left": 8, "right": 9, "a": 10, "b": 11}[name]] = value
    return tuple(out)


def follow(menu, current, previous, route):
    for direction in route:
        nxt = menu.control(current, previous, direction)
        if nxt is None:
            raise AssertionError("route uses a missing edge")
        current, previous = nxt, current
    return current


@unittest.skipUnless(os.path.exists(w5menu.g5rom.ROM_PATH), "local White ROM is required")
class RomMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.menus = w5menu.RomMenus()

    def test_action_regions_buttons_and_touch_centers(self):
        menu = self.menus.menu("action")
        self.assertEqual(menu.regions, [
            (24, 144, 0, 255), (144, 192, 0, 80),
            (144, 192, 176, 255), (152, 192, 88, 168),
        ])
        self.assertEqual(menu.buttons, [1, 2, 3, 4])
        self.assertEqual([menu.touch(i) for i in range(4)],
                         [(127, 84), (40, 168), (215, 168), (128, 172)])

    def test_move_and_choice_touch_centers(self):
        move = self.menus.menu("move")
        choice = self.menus.menu("choice")
        self.assertEqual([move.touch(i) for i in range(5)],
                         [(64, 56), (191, 56), (64, 104), (191, 104), (215, 168)])
        self.assertEqual([choice.touch(i) for i in range(2)], [(127, 56), (127, 104)])

    def test_action_routes_follow_signed_rows(self):
        menu = self.menus.menu("action")
        self.assertEqual(menu.route(3, 15, 1), ["left"])
        self.assertEqual(menu.route(2, 15, 3), ["left"])
        self.assertEqual(menu.route(1, 15, 3), ["right"])
        route = menu.route(2, 15, 1)
        self.assertEqual(len(route), 2)
        self.assertEqual(follow(menu, 2, 15, route), 1)


class CursorRuleTests(unittest.TestCase):
    def test_negative_direction_uses_previous_cursor(self):
        menu = synthetic_menu([row(down=-1)])
        self.assertEqual(menu.control(0, 15, "down"), 1)
        self.assertEqual(menu.control(0, 1, "down"), 1)
        self.assertEqual(menu.control(0, 2, "down"), 2)
        self.assertIsNone(menu.control(0, 15, "up"))

    def test_b_button_has_separate_restricted_rule(self):
        menu = synthetic_menu([row(b=-3), row(b=4)])
        self.assertIsNone(menu.control(0, 15, "b"))
        self.assertEqual(menu.control(0, 15, "b", restricted_choice=True), 3)
        self.assertEqual(menu.control(1, 15, "b"), 4)
        self.assertIsNone(synthetic_menu([row(b=-128)]).control(0, 15, "b", restricted_choice=True))
        listed = synthetic_menu([row(b=0x41)], list_values=[2, 0xFF])
        self.assertEqual(listed.control(0, 2, "b"), 2)
        self.assertEqual(listed.control(0, 15, "b"), 1)

    def test_bfs_tracks_previous_through_self_loop_and_list_edge(self):
        menu = synthetic_menu([
            row(down=0x42, right=0), row(), row(),
        ], list_values=[15, 0xFF])
        route = menu.route(0, 15, 2)
        self.assertEqual(route, ["right", "down"])
        self.assertEqual(follow(menu, 0, 15, route), 2)

    def test_missing_route_returns_none(self):
        menu = synthetic_menu([row(), row()])
        self.assertIsNone(menu.route(0, 15, 1))


if __name__ == "__main__":
    unittest.main()
