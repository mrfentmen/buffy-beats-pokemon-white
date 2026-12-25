import os
import struct
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402
import g5graph as g
import g5rom
import w5nav
import w5ram


def grid_record(zone_id=1, exit_id=0, exit_dir=1, exit_type=0,
                area=(24, 0, 40, 1, 1, 0)):
    return struct.pack("<HHBBH", zone_id, exit_id, exit_dir, exit_type, 0) + \
        struct.pack("<hhhHHH", *area)


def rail_record(zone_id=1, exit_id=0, exit_dir=1, exit_type=0):
    return struct.pack("<HHBBH", zone_id, exit_id, exit_dir, exit_type, 1) + \
        struct.pack("<HHhHHH", 4, 10, -3, 1, 4, 0)


def event_member(*connects):
    return struct.pack("<I4B", 0, 0, 0, len(connects), 0) + b"".join(connects)


def headers_for(*event_data_ids):
    headers = bytearray(len(event_data_ids) * g.ZONE_HEADER_SIZE)
    for zone, event_data_id in enumerate(event_data_ids):
        struct.pack_into("<H", headers, zone * g.ZONE_HEADER_SIZE + g.EVENT_DATA_ID_OFFSET,
                         event_data_id)
    return bytes(headers)


def tile_area(x, z, height=0, size_x=1, size_z=1):
    return (x * 16 + 8, height, z * 16 + 8, size_x, size_z, 0)


def single_edge(exit_type=0, exit_dir=3, area=None, target_area=None,
                target_exit_type=1):
    area = area or tile_area(15, 4)
    target_area = target_area or tile_area(2, 2)
    headers = headers_for(0, 1)
    members = [
        event_member(grid_record(zone_id=1, exit_id=0, exit_dir=exit_dir,
                                 exit_type=exit_type, area=area)),
        event_member(grid_record(zone_id=0, exit_id=0, exit_dir=1,
                                 exit_type=target_exit_type, area=target_area)),
    ]
    return w5nav.build_graph(headers, members, 2)


class GraphTests(unittest.TestCase):
    def test_header_event_data_id_selects_routing_member(self):
        headers = headers_for(1, 0)
        members = [
            event_member(grid_record(zone_id=1, exit_id=0, exit_type=0,
                                     area=tile_area(9, 9))),
            event_member(grid_record(zone_id=1, exit_id=0, exit_type=0,
                                     area=tile_area(3, 3))),
        ]
        graph, _skipped = w5nav.build_graph(headers, members, 2)
        edge = graph[0][0]
        self.assertEqual(edge["event_data_id"], 1)
        self.assertEqual(edge["source_tile"], (3, 3))
        self.assertEqual(edge["target_zone"], 1)

    def test_valid_intra_zone_edge_is_retained_without_zone_loop(self):
        headers = headers_for(0)
        members = [event_member(
            grid_record(zone_id=0, exit_id=1, exit_type=0, area=tile_area(1, 1)),
            grid_record(zone_id=0, exit_id=0, exit_type=1, area=tile_area(3, 3)),
        )]
        graph, skipped = w5nav.build_graph(headers, members, 1)
        self.assertEqual(len(graph[0]), 2)
        edge = next(e for e in graph[0] if e["connect_index"] == 0)
        self.assertEqual(edge["target_zone"], 0)
        self.assertEqual(edge["crossings"][0]["arrival"]["tile"], (3, 3))
        self.assertEqual(w5nav.zone_path(graph, 0, 0), [])
        self.assertEqual(skipped, [])

    def test_disabled_special_rail_and_unknown_edges_are_skipped(self):
        cases = [
            (grid_record(zone_id=g.DISABLED_ID), "disabled"),
            (grid_record(exit_id=g.SPECIAL_EXIT_ID), "special"),
            (rail_record(), "rail"),
            (grid_record(exit_type=99), "fallback"),
        ]
        for raw, expected in cases:
            with self.subTest(expected=expected):
                headers = headers_for(0, 1)
                members = [event_member(raw), event_member(grid_record(zone_id=0))]
                graph, skipped = w5nav.build_graph(headers, members, 2)
                self.assertEqual(sum(len(edges) for edges in graph.values()), 0)
                self.assertEqual(skipped[0]["class"], expected)
                self.assertEqual(skipped[0]["source_zone"], 0)
                self.assertEqual(skipped[0]["connect_index"], 0)
                self.assertTrue(skipped[0]["reason"])

    def test_unproven_direction_height_and_multi_axis_geometry_fail_closed(self):
        cases = [
            ({"exit_dir": 0}, "unknown source exit_dir"),
            ({"area": tile_area(15, 4, height=8)}, "nonzero source height"),
            ({"area": tile_area(15, 4, size_x=2, size_z=2)}, "two-axis"),
            ({"area": tile_area(15, 4, size_x=16)}, "four-bit"),
        ]
        for kwargs, message in cases:
            with self.subTest(message=message):
                graph, skipped = single_edge(**kwargs)
                self.assertEqual(sum(len(edges) for edges in graph.values()), 0)
                self.assertIn(message, skipped[0]["reason"])


class ApproachTests(unittest.TestCase):
    def setUp(self):
        self.matrix = {"fmt": 0, "w": 1, "h": 1}
        self.cells = [(0, 0, 0)]

    def plans(self, edge, blocked):
        return w5nav.plan_approaches(edge, (self.cells, set(blocked), ()), self.matrix)

    def test_walk_steps_from_free_neighbor_onto_area_tile(self):
        graph, _skipped = single_edge(exit_type=0)
        plans, blockers = self.plans(graph[0][0], set())
        self.assertEqual(blockers, [])
        self.assertEqual(len(plans), 4)
        for plan in plans:
            dx, dy = w5nav.DIRS[plan["facing"]]
            self.assertEqual(plan["class"], "walk")
            self.assertEqual(plan["step_tile"], (15, 4))
            self.assertEqual((plan["approach_tile"][0] + dx,
                              plan["approach_tile"][1] + dy), (15, 4))

    def test_door_uses_source_approach_and_decoded_outward_facing(self):
        graph, _skipped = single_edge(exit_type=1, exit_dir=3)
        plans, blockers = self.plans(graph[0][0], {(16, 4)})
        self.assertEqual(blockers, [])
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["approach_tile"], (15, 4))
        self.assertEqual(plans[0]["facing"], "right")
        self.assertEqual(plans[0]["step_tile"], (16, 4))

    def test_front_uses_tile_behind_blocked_source(self):
        graph, _skipped = single_edge(exit_type=3, exit_dir=2)
        plans, blockers = self.plans(graph[0][0], {(15, 4)})
        self.assertEqual(blockers, [])
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["approach_tile"], (15, 5))
        self.assertEqual(plans[0]["facing"], "up")
        self.assertEqual(plans[0]["step_tile"], (15, 4))

    def test_multi_cell_fmt_zero_and_unproven_collision_fail_closed(self):
        graph, _skipped = single_edge(exit_type=1)
        edge = graph[0][0]
        plans, blockers = w5nav.plan_approaches(
            edge, (self.cells, {(16, 4)}, ()), {"fmt": 0, "w": 2, "h": 1})
        self.assertEqual(plans, [])
        self.assertIn("multi-cell fmt-0", blockers[0]["reason"])
        plans, blockers = self.plans(edge, set())
        self.assertEqual(plans, [])
        self.assertIn("front tile", blockers[0]["reason"])

    def test_missing_or_invalid_permissions_are_not_treated_as_free(self):
        graph, _skipped = single_edge(exit_type=1)
        plans, blockers = w5nav.plan_approaches(
            graph[0][0], (self.cells, {(16, 4)}, ()),
            {"fmt": 0, "w": 1, "h": 1, "collision_complete": False})
        self.assertEqual(plans, [])
        self.assertIn("permissions", blockers[0]["reason"])

    def test_public_exit_view_keeps_legacy_shape(self):
        graph, _skipped = single_edge(exit_type=1)
        view = w5nav.exit_view(graph[0][0], 0)
        self.assertEqual(view, {"target_zone": 1, "target_warp": 0, "dir": 3,
                                "transition": 1, "x": 15, "y": 4, "w": 1, "h": 1,
                                "id": "warp:0"})
        rail = g.decode_connect(rail_record())
        rail_view = w5nav.source_exit_view(rail, 0)
        self.assertIsNone(rail_view["x"])
        self.assertIsNone(rail_view["y"])
        self.assertIsNone(rail_view["w"])
        self.assertIsNone(rail_view["h"])


def raw_grid_connect(game, zone, index):
    """Independently unpack one connect from ROM bytes using the matched layout."""
    event_data_id = struct.unpack_from("<H", game.headers, zone * 0x30 + 0x16)[0]
    raw = game.zone_events[event_data_id]
    bg_count, npc_count, connect_count, _position_count = raw[4:8]
    assert index < connect_count
    offset = 8 + bg_count * 0x14 + npc_count * 0x24 + index * 0x14
    values = struct.unpack_from("<HHBBHhhhHHH", raw, offset)
    keys = ("zone", "exit", "exit_dir", "exit_type", "pos_type",
            "x", "y", "z", "size_x", "size_z", "spare")
    record = dict(zip(keys, values))
    record["event_data_id"] = event_data_id
    return record


def raw_shape(record):
    return tuple(record[key] for key in (
        "exit_dir", "exit_type", "x", "y", "z", "size_x", "size_z"))


def directed(edge):
    return (edge["source_zone"], edge["connect_index"], edge["target_zone"],
            edge["target_exit"], edge["class"], edge["event_data_id"])


# Crossing tuples: source, exit_info, arrival, approach, facing, step.
# Raw shapes: exit_dir, exit_type, x, y, z, size_x, size_z.
ROUTE_EVIDENCE = [
    {
        "key": (319, 0, 320, 1, "front", 319),
        "source_raw": (3, 4, 12184, 0, 10360, 1, 3),
        "target_raw": (4, 1, 24, 0, 72, 1, 3),
        "crossings": [
            ((761, 647), 0x230, (1, 4), (760, 647), "right", (761, 647)),
            ((761, 648), 0x231, (1, 5), (760, 648), "right", (761, 648)),
            ((761, 649), 0x232, (1, 6), (760, 649), "right", (761, 649)),
        ],
    },
    {
        "key": (320, 0, 397, 5, "door", 320),
        "source_raw": (3, 1, 248, 0, 72, 1, 3),
        "target_raw": (4, 4, 12296, 0, 10360, 1, 3),
        "crossings": [
            ((15, 4), 0x230, (768, 647), (15, 4), "right", (16, 4)),
            ((15, 5), 0x231, (768, 648), (15, 5), "right", (16, 5)),
            ((15, 6), 0x232, (768, 649), (15, 6), "right", (16, 6)),
        ],
    },
    {
        "key": (397, 0, 398, 0, "front", 397),
        "source_raw": (2, 3, 12744, 0, 10520, 1, 1),
        "target_raw": (1, 1, 104, 0, 312, 3, 1),
        "crossings": [
            ((796, 657), 0x110, (7, 19), (796, 658), "up", (796, 657)),
        ],
    },
    {
        "key": (398, 0, 397, 0, "door", 398),
        "source_raw": (1, 1, 104, 0, 312, 3, 1),
        "target_raw": (2, 3, 12744, 0, 10520, 1, 1),
        "crossings": [
            ((6, 19), 0x30, (796, 657), (6, 19), "down", (6, 20)),
            ((7, 19), 0x31, (796, 657), (7, 19), "down", (7, 20)),
            ((8, 19), 0x32, (796, 657), (8, 19), "down", (8, 20)),
        ],
    },
    {
        "key": (397, 5, 320, 0, "front", 397),
        "source_raw": (4, 4, 12296, 0, 10360, 1, 3),
        "target_raw": (3, 1, 248, 0, 72, 1, 3),
        "crossings": [
            ((768, 647), 0x330, (15, 4), (769, 647), "left", (768, 647)),
            ((768, 648), 0x331, (15, 5), (769, 648), "left", (768, 648)),
            ((768, 649), 0x332, (15, 6), (769, 649), "left", (768, 649)),
        ],
    },
    {
        "key": (320, 1, 319, 0, "door", 320),
        "source_raw": (4, 1, 24, 0, 72, 1, 3),
        "target_raw": (3, 4, 12184, 0, 10360, 1, 3),
        "crossings": [
            ((1, 4), 0x330, (761, 647), (1, 4), "left", (0, 4)),
            ((1, 5), 0x331, (761, 648), (1, 5), "left", (0, 5)),
            ((1, 6), 0x332, (761, 649), (1, 6), "left", (0, 6)),
        ],
    },
]


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class RomRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = g5rom.load()
        cls.graph, cls.skipped = w5nav.build_graph(
            cls.game.headers, cls.game.zone_events, cls.game.n_zones)

    def plans(self, edge):
        zone = edge["source_zone"]
        cells = g5rom.zone_cells(zone)
        matrix, blocked = w5ram._collision_info(self.game, zone, cells)
        self.assertIs(matrix["collision_complete"], True)
        plans, blockers = w5nav.plan_approaches(edge, (cells, blocked, ()), matrix)
        self.assertEqual(blockers, [])
        return plans, blocked

    def test_golden_route_and_crossing_vectors(self):
        route = w5nav.zone_path(self.graph, 319, 398)
        self.assertIsNotNone(route)
        self.assertEqual([(e["source_zone"], e["target_zone"], e["class"]) for e in route], [
            (319, 320, "front"), (320, 397, "door"), (397, 398, "front"),
        ])
        gate = route[1]
        self.assertEqual([c["source_tile"] for c in gate["crossings"]],
                         [(15, 4), (15, 5), (15, 6)])
        self.assertEqual([c["exit_info"] for c in gate["crossings"]],
                         [0x230, 0x231, 0x232])
        self.assertEqual([c["arrival"]["tile"] for c in gate["crossings"]],
                         [(768, 647), (768, 648), (768, 649)])
        center = route[2]
        self.assertEqual(center["crossings"][0]["exit_info"], 0x110)
        self.assertEqual(center["crossings"][0]["arrival"]["tile"], (7, 19))

        approaches = []
        for edge in route:
            plans, _blocked = self.plans(edge)
            self.assertTrue(plans)
            approaches.append([(p["approach_tile"], p["facing"], p["step_tile"])
                               for p in plans])
        self.assertEqual(approaches[0], [
            ((760, 647), "right", (761, 647)),
            ((760, 648), "right", (761, 648)),
            ((760, 649), "right", (761, 649)),
        ])
        self.assertEqual(approaches[1], [
            ((15, 4), "right", (16, 4)),
            ((15, 5), "right", (16, 5)),
            ((15, 6), "right", (16, 6)),
        ])
        self.assertEqual(approaches[2], [((796, 658), "up", (796, 657))])

    def test_bidirectional_zone_path_order_and_classes(self):
        forward = w5nav.zone_path(self.graph, 319, 398)
        reverse = w5nav.zone_path(self.graph, 398, 319)
        self.assertIsNotNone(forward)
        self.assertIsNotNone(reverse)
        self.assertEqual([directed(edge) for edge in forward], [
            (319, 0, 320, 1, "front", 319),
            (320, 0, 397, 5, "door", 320),
            (397, 0, 398, 0, "front", 397),
        ])
        self.assertEqual([directed(edge) for edge in reverse], [
            (398, 0, 397, 0, "door", 398),
            (397, 5, 320, 0, "front", 397),
            (320, 1, 319, 0, "door", 320),
        ])

    def test_bidirectional_raw_rom_approaches_and_arrivals(self):
        forward = w5nav.zone_path(self.graph, 319, 398)
        reverse = w5nav.zone_path(self.graph, 398, 319)
        edges = forward + reverse
        self.assertEqual(len(edges), len(ROUTE_EVIDENCE))
        for edge, evidence in zip(edges, ROUTE_EVIDENCE):
            with self.subTest(edge=evidence["key"]):
                self.assertEqual(directed(edge), evidence["key"])
                source_zone, source_index, target_zone, target_index = evidence["key"][:4]
                source = raw_grid_connect(self.game, source_zone, source_index)
                target = raw_grid_connect(self.game, target_zone, target_index)
                self.assertEqual(source["event_data_id"], source_zone)
                self.assertEqual(target["event_data_id"], target_zone)
                self.assertEqual((source["zone"], source["exit"]),
                                 (target_zone, target_index))
                self.assertEqual((target["zone"], target["exit"]),
                                 (source_zone, source_index))
                self.assertEqual(raw_shape(source), evidence["source_raw"])
                self.assertEqual(raw_shape(target), evidence["target_raw"])
                self.assertEqual((source["pos_type"], source["spare"]), (0, 0))
                self.assertEqual((target["pos_type"], target["spare"]), (0, 0))

                cells = g5rom.zone_cells(source_zone)
                matrix, blocked = w5ram._collision_info(self.game, source_zone, cells)
                self.assertIs(matrix["collision_complete"], True)
                plans, blockers = w5nav.plan_approaches(
                    edge, (cells, blocked, ()), matrix)
                self.assertEqual(blockers, [])
                expected = evidence["crossings"]
                self.assertEqual(len(plans), len(expected))
                self.assertEqual(
                    [(p["approach_tile"], p["facing"], p["step_tile"]) for p in plans],
                    [(c[3], c[4], c[5]) for c in expected])
                self.assertEqual(
                    [(c["source_tile"], c["exit_info"], c["arrival"]["tile"],
                      c["arrival"]["height"]) for c in edge["crossings"]],
                    [(c[0], c[1], c[2], 0) for c in expected])
                for _source, _info, _arrival, approach, _facing, step in expected:
                    self.assertNotIn(approach, blocked)
                    self.assertIn(step, blocked)

    def test_incomplete_real_decoder_collision_still_fails_closed(self):
        edge = next(edge for edge in self.graph[320]
                    if edge["connect_index"] == 0 and edge["target_zone"] == 397)
        cells = g5rom.zone_cells(320)
        with mock.patch.object(self.game, "permissions", return_value=[]):
            matrix, blocked = w5ram._collision_info(self.game, 320, cells)
        self.assertIs(matrix["collision_complete"], False)
        plans, blockers = w5nav.plan_approaches(edge, (cells, blocked, ()), matrix)
        self.assertEqual(plans, [])
        self.assertEqual(blockers, [{
            "source_zone": 320, "connect_index": 0,
            "reason": "map permissions are missing or invalid",
        }])

    def test_zone_398_reverse_vector_matches_golden(self):
        edge = next(e for e in self.graph[398] if e["target_zone"] == 397)
        crossing = next(c for c in edge["crossings"] if c["source_tile"] == (7, 19))
        self.assertEqual(crossing["exit_info"], 0x31)
        self.assertEqual(crossing["arrival"]["tile"], (796, 657))


if __name__ == "__main__":
    unittest.main()
