"""Offline tests for w5iteration; RouteAdapter planning uses ROM data, never live input."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "agent"))
import test_00_offline  # noqa: F401,E402  (must precede game modules)

import ast
import copy
from pathlib import Path
import struct
import unittest
from unittest import mock

import g5rom
import w5composition
import w5iteration as wi
import w5route


BATTLE_ID = (0x0220B000, 0x021C0000, 0x021D0000)
GRASS = wi._position({"zone": 319, "x": 748, "y": 642, "height": 0, "facing": "right"})
ARRIVAL = wi._position({"zone": 398, "x": 7, "y": 19, "height": 0, "facing": "up"})
APPROACH = wi._position({"zone": 398, "x": 7, "y": 12, "height": 0, "facing": "up"})
RETURN_GRASS = wi._position({"zone": 319, "x": 748, "y": 642, "height": 0, "facing": "left"})

# Independent mock inputs: raw source/destination bytes and both C-path results.
# The raw-ROM test below validates these records instead of deriving them from
# the planned end facing or from w5iteration's oracle.
RAW_RECORD_FIXTURES = {
    (319, 0, 320, 1): (3, 4, "right", "right"),
    (320, 0, 397, 5): (3, 4, "right", "right"),
    (397, 0, 398, 0): (2, 1, "up", "up"),
    (398, 0, 397, 0): (1, 2, "down", "down"),
    (397, 5, 320, 0): (4, 3, "left", "left"),
    (320, 1, 319, 0): (4, 3, "left", "left"),
}


def pos(zone, x, y, facing):
    return {"zone": zone, "x": x, "y": y, "height": 0, "facing": facing}


def location(value):
    return tuple(value[key] for key in ("zone", "x", "y", "height"))


def screen(kind, awaiting=None, **extra):
    result = {"kind": kind, "awaiting": awaiting, "entries": [], "outcome": 999}
    result.update(extra)
    return result


def make_move(move_id, slot, base_pp, pp, pp_up):
    return {
        "id": move_id, "slot": slot, "base_pp": base_pp, "pp": pp,
        "max_pp": wi.recompute_max_pp(base_pp, pp_up),
    }


def party(healed=False, ups=(3, 2, 1, 0), defect=None):
    def current(base, slot, starting):
        maximum = wi.recompute_max_pp(base, ups[slot])
        return maximum if healed else starting

    first = {
        "pid": "tepig", "species_id": 498,
        "hp": 20 if healed else 10, "max_hp": 20, "status_raw": 0,
        "pp_ups": list(ups),
        "moves": [
            make_move(33, 0, 35, current(35, 0, 8), ups[0]),
            make_move(52, 1, 25, current(25, 1, 8), ups[1]),
            make_move(39, 2, 30, current(30, 2, 30), ups[2]),
            make_move(316, 3, 40, current(40, 3, 40), ups[3]),
        ],
    }
    second = {
        "pid": "lillipup", "species_id": 506,
        "hp": 15 if healed else 5, "max_hp": 15, "status_raw": 0,
        "pp_ups": list(ups),
        "moves": [
            make_move(33, 0, 35, current(35, 0, 35), ups[0]),
            make_move(43, 1, 30, current(30, 1, 30), ups[1]),
        ],
    }
    result = [first, second]
    if defect == "hp":
        first["hp"] -= 1
    elif defect == "status":
        first["status_raw"] = 1
    elif defect == "pp":
        first["moves"][0]["pp"] -= 1
    elif defect == "max_pp":
        first["moves"][0]["max_pp"] += 1
    elif defect == "identity":
        first["pid"] = "changed"
    elif defect == "move_identity":
        first["moves"][0]["id"] = 34
    elif defect == "low_pp":
        for mon in result:
            for move in mon["moves"]:
                move["pp"] = min(move["pp"], 7)
    return result


def pending_result(battle_id=BATTLE_ID):
    effect, main, setup = battle_id
    handler = wi.g5battlekind.BTL_SERVER_STEP_SELECT_COMMANDS
    return {
        "supported": True, "result": "wild", "kind": "wild", "class": "wild",
        "competitor": 0, "rule": 0, "multi_mode": 0,
        "effect_address": effect, "main_address": main, "setup_address": setup,
        "outcome_status": "pending", "outcome": None, "final_outcome": None,
        "outcome_name": None, "final_outcome_name": None,
        "outcome_raw": None, "outcome_blocker": wi.PENDING_BLOCKER, "blocker": None,
        "setup_outcome": 1, "main_outcome": 7,
        "outcome_address": setup + wi.g5battlekind.SETUP_OUTCOME_OFFSET,
        "main_outcome_address": main + wi.g5battlekind.MAIN_OUTCOME_OFFSET,
        "evidence": {
            "server_handler": handler, "outcome_branch": "main",
            "outcome_finality_handler": None,
        },
    }


def final_result(outcome=1, battle_id=BATTLE_ID, handler=None):
    effect, main, setup = battle_id
    if handler is None:
        handler = (wi.g5battlekind.BTL_SERVER_STEP_SEND_WILD_WIN if outcome == 1
                   else wi.g5battlekind.BTL_SERVER_STEP_SEND_WILD_LOSE_OR_DRAW)
    return {
        "supported": True, "result": "wild", "kind": "wild", "class": "wild",
        "competitor": 0, "rule": 0, "multi_mode": 0,
        "effect_address": effect, "main_address": main, "setup_address": setup,
        "outcome_status": "final", "outcome": outcome, "final_outcome": outcome,
        "outcome_name": wi.g5battlekind.OUTCOME_NAMES[outcome],
        "final_outcome_name": wi.g5battlekind.OUTCOME_NAMES[outcome],
        "outcome_raw": wi.struct.pack("<I", outcome),
        "outcome_blocker": None, "blocker": None,
        "setup_outcome": outcome, "main_outcome": outcome,
        "outcome_address": setup + wi.g5battlekind.SETUP_OUTCOME_OFFSET,
        "main_outcome_address": main + wi.g5battlekind.MAIN_OUTCOME_OFFSET,
        "evidence": {
            "server_handler": handler, "outcome_branch": "main",
            "outcome_finality_handler": handler,
        },
    }


def route_step(start, direction, end, crossing_key=None, stage="arrival"):
    step = {
        "kind": "crossing" if crossing_key is not None else "local",
        "generation": 1, "plan_digest": "digest", "step_index": 0, "evidence": {},
        "start": copy.deepcopy(start), "direction": direction,
        "end": copy.deepcopy(end), "crossing": None,
    }
    if crossing_key is not None:
        source_raw, target_raw, approach_facing, raw_initial = \
            RAW_RECORD_FIXTURES[crossing_key]
        dx, dy = wi.DIRECTIONS[direction]
        checkpoint = {
            "attested": True, "crossing_key": crossing_key,
            "source_exit_dir": source_raw, "target_exit_dir": target_raw,
            "stage": stage, "checkpoint": "raw_initial",
            "expected_facing": raw_initial, "script_timing": None,
        }
        step["crossing"] = {
            "verified": True,
            "source_zone": crossing_key[0], "connect_index": crossing_key[1],
            "target_zone": crossing_key[2], "target_exit": crossing_key[3],
            "source_exit_dir": source_raw, "target_exit_dir": target_raw,
            "approach_tile": (start["x"], start["y"]),
            "step_tile": (start["x"] + dx, start["y"] + dy),
            "facing": approach_facing, "stage": stage,
            "arrival": {"kind": "grid", "zone_id": crossing_key[2],
                        "tile": (end["x"], end["y"]), "height": end["height"],
                        "facing": raw_initial, "facing_source": "raw_initial",
                        "script_timing": None, "checkpoint": checkpoint},
        }
    return step


def make_plans():
    zone320 = pos(320, 1, 4, "right")
    zone397 = pos(397, 768, 648, "right")
    outbound_steps = [
        route_step(GRASS, "right", zone320, (319, 0, 320, 1)),
        route_step(zone320, "right", zone397, (320, 0, 397, 5)),
        route_step(zone397, "up", ARRIVAL, (397, 0, 398, 0)),
    ]
    approach_steps = []
    current = copy.deepcopy(ARRIVAL)
    for y in range(18, 11, -1):
        end = pos(398, 7, y, "up")
        approach_steps.append(route_step(current, "up", end))
        current = end
    inbound_steps = []
    current = copy.deepcopy(APPROACH)
    for y in range(13, 20):
        end = pos(398, 7, y, "down")
        inbound_steps.append(route_step(current, "down", end))
        current = end
    back397 = pos(397, 768, 648, "down")
    back320 = pos(320, 1, 4, "left")
    inbound_steps.extend((
        route_step(current, "down", back397, (398, 0, 397, 0)),
        route_step(back397, "left", back320, (397, 5, 320, 0)),
        route_step(back320, "left", RETURN_GRASS, (320, 1, 319, 0),
                   stage="final_return"),
    ))
    plans = (
        {"verified": True, "final_return": False,
         "zone_path": list(wi.OUTBOUND_ZONES), "steps": outbound_steps},
        {"verified": True, "final_return": False,
         "zone_path": [398], "steps": approach_steps},
        {"verified": True, "final_return": True,
         "zone_path": list(wi.RETURN_ZONES), "steps": inbound_steps},
    )
    for plan_index, plan in enumerate(plans, 1):
        for step_index, step in enumerate(plan["steps"]):
            step["generation"] = plan_index
            step["plan_digest"] = "digest-%d" % plan_index
            step["step_index"] = step_index
    return plans


def make_final_local_plans():
    plans = list(make_plans())
    returned = plans[2]
    crossing = returned["steps"][-1]
    arrival = pos(319, 748, 641, "left")
    crossing["end"] = copy.deepcopy(arrival)
    crossing["crossing"]["arrival"]["tile"] = (arrival["x"], arrival["y"])
    final = pos(319, 748, 642, "down")
    local = route_step(arrival, "down", final)
    local["generation"] = crossing["generation"]
    local["plan_digest"] = crossing["plan_digest"]
    local["step_index"] = len(returned["steps"])
    returned["steps"].append(local)
    return plans


def crossing_key(step):
    crossing = step["crossing"]
    return (crossing["source_zone"], crossing["connect_index"],
            crossing["target_zone"], crossing["target_exit"])


def find_crossing(plan, key):
    return next(step for step in plan["steps"]
                if step["crossing"] is not None and crossing_key(step) == key)


def unpack_raw_connect(game, zone, index):
    """Independent literal ConnectData unpack; no g5graph/w5nav decoder calls."""
    event_data_id = struct.unpack_from("<H", game.headers, zone * 0x30 + 0x16)[0]
    event = game.zone_events[event_data_id]
    connect_offset = 8 + event[4] * 0x14 + event[5] * 0x24
    start = connect_offset + index * 0x14
    raw = event[start:start + 0x14]
    if len(raw) != 0x14:
        raise ValueError("truncated ConnectData")
    zone_id, exit_id, exit_dir, exit_type, pos_type = struct.unpack_from(
        "<HHBBH", raw, 0)
    x, y, z, size_x, size_z, spare = struct.unpack_from("<hhhHHH", raw, 8)
    return {
        "raw": raw, "zone_id": zone_id, "exit_id": exit_id,
        "exit_dir": exit_dir, "exit_type": exit_type, "pos_type": pos_type,
        "x": x, "y": y, "z": z, "size_x": size_x, "size_z": size_z,
        "spare": spare,
    }


def independent_raw_pair(source, destination):
    # Literal C paths from the research, deliberately separate from production
    # constants and from the mock plan fixture.
    approach_by_raw = {1: "down", 2: "up", 3: "right", 4: "left"}
    initial_by_raw = {1: "up", 2: "down", 3: "left", 4: "right"}
    source_raw = source["raw"][4]
    destination_raw = destination["raw"][4]
    if source_raw not in approach_by_raw or destination_raw not in initial_by_raw:
        raise ValueError("raw exitDir 0/other is not facing evidence")
    return approach_by_raw[source_raw], initial_by_raw[destination_raw]


def authorize_post_script(step, key, facing, script_id=9100):
    arrival = step["crossing"]["arrival"]
    timing = {
        "authorized": True, "script_id": script_id,
        "timing": "after_field_init", "crossing_key": key,
        "expected_facing": facing,
    }
    arrival["facing_source"] = "post_script"
    arrival["facing"] = facing
    arrival["script_timing"] = timing
    checkpoint = arrival["checkpoint"]
    checkpoint["checkpoint"] = "post_script"
    checkpoint["expected_facing"] = facing
    checkpoint["script_timing"] = copy.deepcopy(timing)
    step["end"]["facing"] = facing
    return timing


def flip_crossing_coherently(plan, key):
    """Flip every coupled field; only independent raw evidence can reject it."""
    opposite = {"up": "down", "down": "up", "left": "right", "right": "left"}
    approach_raw = {"down": 1, "up": 2, "right": 3, "left": 4}
    initial_raw = {"up": 1, "down": 2, "left": 3, "right": 4}
    step = find_crossing(plan, key)
    crossing = step["crossing"]
    arrival = crossing["arrival"]
    new_approach = opposite[crossing["facing"]]
    new_initial = opposite[arrival["facing"]]
    crossing["source_exit_dir"] = approach_raw[new_approach]
    crossing["target_exit_dir"] = initial_raw[new_initial]
    crossing["facing"] = new_approach
    step["direction"] = new_approach
    step["end"]["facing"] = new_initial
    arrival["facing"] = new_initial
    dx, dy = wi.DIRECTIONS[new_approach]
    crossing["step_tile"] = (step["start"]["x"] + dx, step["start"]["y"] + dy)
    index = plan["steps"].index(step)
    if index + 1 < len(plan["steps"]):
        plan["steps"][index + 1]["start"] = copy.deepcopy(step["end"])


def swap_zone_evidence(value, older, newer):
    """Swap zone evidence consistently while leaving the declared zone_path intact."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("zone", "zone_id", "source_zone") and item in (older, newer):
                value[key] = newer if item == older else older
            else:
                swap_zone_evidence(item, older, newer)
    elif isinstance(value, list):
        for item in value:
            swap_zone_evidence(item, older, newer)
    return value


def battle_action(party_rows, turn=0):
    return screen(
        "battle_action", "choice", turn=turn,
        entries=[
            {"id": "battle:fight", "label": "FIGHT", "enabled": True},
            {"id": "battle:run", "label": "RUN", "enabled": True},
        ],
        current_pokemon={"moves": copy.deepcopy(party_rows[0]["moves"])},
        busy=False, input_locked=False, input_enabled=True,
        pending=-1, choice_made=False,
    )


def yes_screen():
    return screen("yes_no", "choice", script_id=2100, cursor=0,
                  busy=False, input_locked=False, input_enabled=True,
                  pending=-1, choice_made=False, entries=[
        {"id": "option:yes", "label": "YES", "enabled": True},
        {"id": "option:no", "label": "NO", "enabled": True},
    ])


class FakeRam:
    def __init__(self, classification):
        self.classification = classification

    def bytes(self, _address, _size):
        raise AssertionError("mock classifier must not read RAM")


class FakeWorld:
    def __init__(self, **behavior):
        self.behavior = behavior
        self.plans = copy.deepcopy(list(behavior.get("plans") or make_plans()))
        self.position = copy.deepcopy(GRASS)
        self.party = party(ups=behavior.get("ups", (3, 2, 1, 0)),
                           defect=behavior.get("initial_defect"))
        self.screen = screen("overworld")
        self.mode = "grass"
        self.battle_status = 0
        self.battle_id = None
        self.generation = 0
        self.teardown = None
        self.arrival_facing = None
        self.classification = pending_result()
        self.paused = True
        self.torn = False
        self.now = 0
        self.reads = 0
        self.actions = []
        self.route_calls = []
        self.route_calls_at_first_input = None
        self.active_rams = []
        self.grass_calls = 0
        self.fight_calls = 0
        self.nurse_up_calls = 0
        self.sample_edit = behavior.get("sample_edit")
        self.result_edit = behavior.get("result_edit")
        self.resolver_calls = []

    @property
    def adapters(self):
        result = {
            "atomic_read": self.atomic_read, "plan_route": self.plan_route,
            "step_once": self.step_once, "field_step": self.field_step,
            "fight": self.fight, "interact": self.interact, "advance": self.advance,
            "choose": self.choose, "wait": self.wait, "clock": self.clock,
        }
        if self.behavior.get("with_resolver"):
            result["resolve_pending"] = self.resolve_pending
        return result

    def clock(self):
        return self.now

    def _record(self, name, *args):
        if not self.actions:
            self.route_calls_at_first_input = len(self.route_calls)
        self.actions.append((name,) + args)

    def _nurse_fields(self, sample):
        if self.position["zone"] != 398:
            return
        sample["arrival"] = copy.deepcopy(ARRIVAL)
        sample["counter"] = {"zone": 398, "x": 7, "y": 11, "height": 0,
                             "terrain": 0xD4, "blocked": True}
        sample["nurse"] = {"zone": 398, "obj_id": 1, "event_id": 2100,
                           "event_flag": 0, "script_id": 2100,
                           "x": 7, "y": 10, "height": 0}
        defect = self.behavior.get("nurse_defect")
        if defect == "arrival":
            sample["arrival"]["x"] = 18
        elif defect == "counter":
            sample["counter"]["terrain"] = 0
        elif defect == "npc":
            sample["nurse"]["obj_id"] = 2
        elif defect == "event":
            sample["nurse"]["event_id"] = 2099
        elif defect == "script":
            sample["nurse"]["script_id"] = 2099
        elif defect == "zone":
            sample["nurse"]["zone"] = 397
        elif defect == "event_flag":
            sample["nurse"]["event_flag"] = 1

    def atomic_read(self):
        self.reads += 1
        classification = copy.deepcopy(self.classification)
        if self.result_edit is not None:
            classification = self.result_edit(classification) or classification
        ram = FakeRam(classification)
        sample = {
            "ram": ram, "screen": copy.deepcopy(self.screen),
            "position": copy.deepcopy(self.position), "party": copy.deepcopy(self.party),
            "battle_status": self.battle_status, "battle_id": self.battle_id,
            "generation": self.generation, "paused": self.paused,
            "teardown": copy.deepcopy(self.teardown), "torn": self.torn,
            "arrival_facing": copy.deepcopy(self.arrival_facing),
        }
        self._nurse_fields(sample)
        if self.sample_edit is not None:
            sample = self.sample_edit(sample) or sample
        if sample["battle_status"] in wi.BATTLE_STATUSES:
            self.active_rams.append(sample["ram"])
        return sample

    def plan_route(self, start, goal):
        self.route_calls.append((copy.deepcopy(start), copy.deepcopy(goal)))
        index = None
        if goal == ARRIVAL:
            index = 0
        elif start == ARRIVAL and goal == APPROACH:
            index = 1
        elif start == APPROACH and goal == GRASS:
            index = 2
        if index is None or self.behavior.get("missing_route") == index:
            return None
        plan = copy.deepcopy(self.plans[index])
        edit = self.behavior.get("plan_edit")
        if edit is not None:
            plan = edit(index, plan) or plan
        self.plans[index] = copy.deepcopy(plan)
        return plan

    def field_step(self, context):
        context = copy.deepcopy(context)
        self._record("field_step", context)
        if set(context) != {"kind", "position", "direction"}:
            raise AssertionError("field step context is not explicit")
        kind, direction, start = context["kind"], context["direction"], context["position"]
        if start != self.position:
            raise AssertionError("field step start contradicts fake position")
        if kind == "grass" and self.mode == "grass":
            self.grass_calls += 1
            encounter_at = self.behavior.get("encounter_at", 1)
            if self.behavior.get("encounter", True) and self.grass_calls == encounter_at:
                self.mode = "battle_action"
                self.battle_status = 0x2100
                self.battle_id = BATTLE_ID
                self.classification = pending_result()
                self.screen = battle_action(self.party)
                return {"ok": False, "input_sent": True, "status": "ENCOUNTER"}
            if self.behavior.get("fail_step"):
                return {"ok": False, "input_sent": True, "status": "BLOCKED_STEP"}
            self.position["x"] = 749 if self.position["x"] == 748 else 748
            self.position["facing"] = direction
            return {"ok": True, "input_sent": True, "status": "STEP_VERIFIED"}
        if kind == "nurse_counter" and self.mode == "nurse_ready" and direction == "up":
            self.nurse_up_calls += 1
            self.position["facing"] = "up"
            if "counter_result" in self.behavior:
                return copy.deepcopy(self.behavior["counter_result"])
            return {"ok": True, "input_sent": True, "status": "COUNTER_BLOCKED"}
        raise AssertionError("unexpected field step in mode %s" % self.mode)

    def step_once(self, direction, planned):
        planned = copy.deepcopy(planned)
        tamper = self.behavior.get("step_tamper")
        if tamper is not None:
            planned = tamper(planned) or planned
        self._record("step_once", direction, planned)
        start = planned["start"]
        if start != self.position:
            if self.behavior.get("strict_records"):
                return {"ok": False, "status": "STALE_STEP", "input_sent": False}
            raise AssertionError("step start contradicts fake position")
        phases = {"route_out": 0, "approach": 1, "route_back": 2}
        if self.mode in phases:
            self.teardown = None
            plan = self.plans[phases[self.mode]]
            match = next((step for step in plan["steps"]
                          if step["start"] == self.position and step["direction"] == direction), None)
            if match is None:
                if self.behavior.get("strict_records"):
                    return {"ok": False, "status": "STALE_STEP", "input_sent": False}
                raise AssertionError("no fake route step for %r %r" % (self.position, direction))
            if self.behavior.get("strict_records") and planned != match:
                return {"ok": False, "status": "STALE_STEP", "input_sent": False}
            self.position = copy.deepcopy(match["end"])
            self.screen = screen("overworld")
            crossing = match["crossing"]
            if crossing is None:
                self.arrival_facing = None
            else:
                arrival = crossing["arrival"]
                claim = arrival["facing_source"]
                self.arrival_facing = copy.deepcopy(arrival["checkpoint"])
                self.arrival_facing.update({
                    "attested": True,
                    "crossing_key": (crossing["source_zone"], crossing["connect_index"],
                                     crossing["target_zone"], crossing["target_exit"]),
                    "stage": crossing["stage"], "checkpoint": claim,
                    "expected_facing": arrival["facing"],
                    "script_timing": copy.deepcopy(arrival.get("script_timing")),
                })
            if self.mode == "route_out" and self.position == ARRIVAL:
                self.mode = "approach"
            elif self.mode == "approach" and self.position == APPROACH:
                self.mode = "nurse_ready"
            elif self.mode == "route_back" and location(self.position) == location(GRASS):
                self.mode = "done"
            result = {
                "ok": True, "input_sent": True,
                "status": "ARRIVAL_VERIFIED" if crossing is not None else "STEP_VERIFIED",
            }
            hook = self.behavior.get("step_result")
            if hook is not None:
                return hook(self, match, result) or result
            return result
        raise AssertionError("unexpected step in mode %s" % self.mode)

    def resolve_pending(self, sample):
        self.resolver_calls.append(sample)
        hook = self.behavior.get("resolve_result")
        if hook is not None:
            return hook(self, sample)
        return {"ok": True, "status": "ARRIVAL_VERIFIED", "input_sent": False}

    def fight(self, selector):
        self._record("fight", selector)
        self.fight_calls += 1
        if self.mode != "battle_action":
            raise AssertionError("fight outside battle_action")
        if self.behavior.get("repeat_decision") and self.fight_calls == 1:
            self.screen = battle_action(self.party, turn=1)
            self.classification = pending_result()
            return {"ok": True, "outcome": 0}
        if self.behavior.get("action_animation"):
            self.mode = "battle_animation"
            self.screen = battle_action(self.party)
            self.screen["awaiting"] = "animation"
            self.classification = pending_result()
            return {"ok": True, "outcome": 0}
        self.mode = "battle_message"
        self.screen = screen("battle_message", "printing", text=0)
        self.classification = pending_result()
        return {"ok": True, "outcome": 0}

    def advance(self):
        self._record("advance")
        if self.mode == "battle_message":
            self.mode = "battle_end"
            self.screen = screen("battle_end", "a", text=1)
            self.classification = (pending_result() if self.behavior.get("never_final")
                                   else final_result(self.behavior.get("final_outcome", 1)))
            return {"ok": True, "outcome": 999}
        if self.mode == "battle_end":
            old_generation = self.generation
            self.mode = "route_out"
            self.screen = screen("overworld")
            self.battle_status = 0
            self.battle_id = None
            if not self.behavior.get("same_generation_teardown"):
                self.generation += 1
            self.teardown = {"attested": True, "battle_id": BATTLE_ID,
                             "generation": old_generation}
            return {"ok": True, "outcome": 1}
        if self.mode == "nurse_first_dialogue":
            self.mode = "nurse_yes"
            self.screen = yes_screen()
            defect = self.behavior.get("yes_defect")
            if defect == "labels":
                self.screen["entries"][0]["label"] = "NO"
            elif defect == "cursor":
                self.screen["cursor"] = 1
            elif defect == "disabled":
                self.screen["entries"][0]["enabled"] = False
            elif defect == "ids":
                self.screen["entries"][0]["id"] = "option:no"
            return {"ok": True}
        if self.mode == "nurse_second_dialogue":
            self.mode = "nurse_third_dialogue"
            self.screen = screen("dialogue", "printing", script_id=2100, text=2)
            return {"ok": True}
        if self.mode == "nurse_third_dialogue":
            self.mode = "route_back"
            self.screen = screen("overworld")
            self.party = party(healed=True, ups=self.behavior.get("ups", (3, 2, 1, 0)),
                               defect=self.behavior.get("heal_defect"))
            return {"ok": True}
        raise AssertionError("unexpected advance in mode %s" % self.mode)

    def interact(self):
        self._record("interact")
        if self.mode != "nurse_ready":
            raise AssertionError("interact outside nurse_ready")
        self.mode = "nurse_first_dialogue"
        self.screen = screen("dialogue", "printing", script_id=2100, text=0)
        return {"ok": True, "outcome": 2}

    def choose(self, entry):
        self._record("choose", entry)
        if self.mode != "nurse_yes" or entry != "option:yes":
            raise AssertionError("unexpected choose")
        if self.behavior.get("second_yes"):
            self.screen = yes_screen()
            self.screen["text"] = 1
            self.behavior["second_yes"] = False
            return {"ok": True}
        self.mode = "nurse_event"
        if self.behavior.get("yes_animation"):
            self.screen = yes_screen()
            self.screen["awaiting"] = "animation"
            self.screen["text"] = 1
        else:
            self.screen = screen("event", "animation", script_id=2100)
        return {"ok": True, "outcome": 3}

    def wait(self, frames):
        self._record("wait", frames)
        if frames > 30:
            raise AssertionError("wait cap exceeded")
        if self.mode == "battle_animation":
            self.mode = "battle_message"
            self.screen = screen("battle_message", "printing", text=1)
            self.classification = pending_result()
            return None
        if self.mode == "nurse_event":
            self.mode = "nurse_second_dialogue"
            self.screen = screen("dialogue", "a", script_id=2100, text=1)
            return None
        raise AssertionError("unexpected wait in mode %s" % self.mode)


def run_machine(world, options=None, after_return_plan=None):
    def classify(ram):
        return copy.deepcopy(ram.classification)

    with mock.patch.object(wi.g5battlekind, "classify_battle_kind", side_effect=classify) as classifier:
        machine = wi._Machine(world.adapters, options)
        if after_return_plan is not None:
            original_execute = machine._execute_plan

            def execute(steps):
                result = original_execute(steps)
                if steps is machine.plans[2]:
                    after_return_plan(machine)
                return result

            machine._execute_plan = execute
        result = machine.run()
    return machine, result, classifier


def run_world(world, options=None):
    _machine, result, classifier = run_machine(world, options)
    return result, classifier


def pending_first_route_step(world, _match, result):
    if world.mode == "route_out" and not world.behavior.get("_pending_sent"):
        world.behavior["_pending_sent"] = True
        return {"ok": None, "status": "ARRIVAL_PENDING", "input_sent": True}
    return result


class ResultAssertions:
    def assertBlocked(self, result, code):
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["state"], wi.BLOCKED, result)
        self.assertEqual(result["history"][-1], wi.BLOCKED, result)
        self.assertEqual(result["blocker"], code, result)
        self.assertEqual(result["error"]["code"], code, result)

    def assertActions(self, world, *names):
        # Older count assertions call the initial grass movement "step_once".
        # Port-specific tests below assert field_step and its context directly.
        actual = ["step_once" if entry[0] == "field_step" else entry[0]
                  for entry in world.actions]
        self.assertEqual(actual, list(names))


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class RawFacingOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = g5rom.load()

    def test_raw_rom_unpack_oracle_covers_every_offset_of_all_six_records(self):
        expected = {
            (319, 0, 320, 1): (3, 4, "right", "right"),
            (320, 0, 397, 5): (3, 4, "right", "right"),
            (397, 0, 398, 0): (2, 1, "up", "up"),
            (398, 0, 397, 0): (1, 2, "down", "down"),
            (397, 5, 320, 0): (4, 3, "left", "left"),
            (320, 1, 319, 0): (4, 3, "left", "left"),
        }
        self.assertEqual(set(wi.RAW_FACING_ORACLE), set(expected))
        checks = 0
        for key, wanted in expected.items():
            with self.subTest(key=key):
                source_zone, source_connect, target_zone, target_connect = key
                source = unpack_raw_connect(self.game, source_zone, source_connect)
                destination = unpack_raw_connect(self.game, target_zone, target_connect)
                self.assertEqual((source["zone_id"], source["exit_id"]),
                                 (target_zone, target_connect))
                self.assertEqual((destination["zone_id"], destination["exit_id"]),
                                 (source_zone, source_connect))
                self.assertEqual(source["pos_type"], 0)
                self.assertEqual(destination["pos_type"], 0)
                self.assertEqual((source["exit_dir"], destination["exit_dir"]), wanted[:2])
                self.assertEqual(independent_raw_pair(source, destination), wanted[2:])
                self.assertEqual(wi.RAW_FACING_ORACLE[key], wanted[2:])
                self.assertEqual(RAW_RECORD_FIXTURES[key], wanted)
                for record in (source, destination):
                    self.assertEqual(len(record["raw"]), 0x14)
                    self.assertEqual(record["raw"][4], record["exit_dir"])
                    for offset in range(max(record["size_x"], record["size_z"])):
                        raw_x = record["x"] + (offset * 16 if record["size_x"] > 1 else 0)
                        raw_z = record["z"] + (offset * 16 if record["size_z"] > 1 else 0)
                        self.assertEqual((raw_x - 8) % 16, 0)
                        self.assertEqual((raw_z - 8) % 16, 0)
                        self.assertEqual(independent_raw_pair(source, destination), wanted[2:])
                        checks += 1
        self.assertEqual(checks, 32)
        raw_one = bytes(4) + b"\x01"
        self.assertEqual(independent_raw_pair(
            {"raw": raw_one}, {"raw": raw_one}), ("down", "up"))

    def test_raw_zero_and_other_exit_dir_values_are_rejected(self):
        for key in RAW_RECORD_FIXTURES:
            source_zone, source_connect, target_zone, target_connect = key
            original = (
                unpack_raw_connect(self.game, source_zone, source_connect),
                unpack_raw_connect(self.game, target_zone, target_connect),
            )
            for side in (0, 1):
                for bad in (0, 5, 255):
                    with self.subTest(key=key, side=side, bad=bad):
                        records = list(original)
                        raw = bytearray(records[side]["raw"])
                        raw[4] = bad
                        records[side] = dict(records[side], raw=bytes(raw))
                        with self.assertRaises(ValueError):
                            independent_raw_pair(records[0], records[1])


class SuccessTests(ResultAssertions, unittest.TestCase):
    def test_full_mocked_iteration_and_atomic_classifier_binding(self):
        world = FakeWorld()
        result, classifier = run_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)
        self.assertEqual(result["history"], [
            wi.PREFLIGHT, wi.GRASS, wi.BATTLE, wi.CENTER,
            wi.NURSE, wi.VERIFY, wi.RETURN, wi.DONE,
        ])
        self.assertEqual(result["position"], RETURN_GRASS)
        self.assertEqual(location(result["position"]), location(GRASS))
        self.assertNotEqual(result["position"]["facing"], GRASS["facing"])
        self.assertEqual(result["counts"]["grass_steps"], 1)
        self.assertEqual(result["counts"]["encounters"], 1)
        self.assertEqual(result["counts"]["battle_turns"], 1)
        self.assertEqual(result["counts"]["battle_polls"], 4)
        self.assertEqual(result["counts"]["route_steps"], 20)
        self.assertEqual(result["counts"]["blocked_up_steps"], 1)
        self.assertEqual(result["counts"]["nurse_interactions"], 1)
        self.assertEqual(result["counts"]["yes"], 1)
        self.assertEqual(result["counts"]["nurse_advances"], 3)
        self.assertEqual(result["counts"]["nurse_polls"], 6)
        self.assertEqual(world.route_calls_at_first_input, 3)
        self.assertEqual(classifier.call_count, len(world.active_rams))
        for call, ram in zip(classifier.call_args_list, world.active_rams):
            self.assertIs(call.args[0], ram)
        self.assertNotIn("run", [entry[0] for entry in world.actions])

    def test_pp_up_examples_tackle_and_ember_zero_through_three(self):
        for base, expected in ((35, (35, 42, 49, 56)), (25, (25, 30, 35, 40))):
            for up in range(4):
                with self.subTest(base=base, up=up):
                    self.assertEqual(wi.recompute_max_pp(base, up), expected[up])


class PreflightAndGrassTests(ResultAssertions, unittest.TestCase):
    def test_every_missing_adapter_blocks_before_read_route_or_input(self):
        for name in wi.ADAPTER_NAMES:
            with self.subTest(adapter=name):
                world = FakeWorld()
                adapters = world.adapters
                adapters[name] = None
                result = wi.run_iteration(adapters)
                self.assertBlocked(result, "ADAPTER_MISSING")
                self.assertEqual(world.reads, 0)
                self.assertEqual(world.route_calls, [])
                self.assertEqual(world.actions, [])

    def test_extra_input_adapter_is_rejected_before_reads(self):
        world = FakeWorld()
        adapters = world.adapters
        adapters["run"] = lambda: {"ok": True}
        result = wi.run_iteration(adapters)
        self.assertBlocked(result, "ADAPTER_UNSUPPORTED")
        self.assertEqual(world.reads, 0)
        self.assertEqual(world.actions, [])

    def test_explicit_field_contexts_and_optional_adapter_contract(self):
        self.assertEqual(len(wi.ADAPTER_NAMES), 9)
        self.assertEqual(wi.OPTIONAL_ADAPTER_NAMES, ("resolve_pending", "field_step"))
        world = FakeWorld(with_resolver=True)
        original_step = world.step_once
        planned_calls = []
        required = {"kind", "generation", "plan_digest", "step_index", "direction",
                    "start", "end", "crossing", "evidence"}

        def guarded_step(direction, planned):
            self.assertNotIn("position", planned)  # No bare-position grass ambiguity.
            self.assertTrue(required <= set(planned), planned)
            planned_calls.append(planned)
            return original_step(direction, planned)

        world.step_once = guarded_step
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)
        self.assertTrue(planned_calls)
        self.assertEqual(world.actions[0], (
            "field_step", {"kind": "grass", "position": GRASS, "direction": "right"},
        ))
        counter = next(entry for entry in world.actions
                       if entry[0] == "field_step" and entry[1]["kind"] == "nurse_counter")
        self.assertEqual(counter[1], {
            "kind": "nurse_counter", "position": APPROACH, "direction": "up",
        })
        self.assertNotIn("resolve_pending", result["input_log"])
        self.assertEqual(world.resolver_calls, [])

    def test_composition_accepts_optional_ports_with_production_still_disabled(self):
        world = FakeWorld(with_resolver=True)
        adapters = w5composition.offline_mock_adapters(world.adapters)
        exact = w5composition.validate_adapters(adapters)
        self.assertIs(exact["field_step"].__wrapped__, adapters["field_step"])
        self.assertIs(exact["resolve_pending"].__wrapped__, adapters["resolve_pending"])
        self.assertFalse(w5composition.PRODUCTION_INPUT_ENABLED)
        self.assertEqual(world.reads, 0)
        self.assertEqual(world.route_calls, [])
        self.assertEqual(world.actions, [])
        self.assertEqual(world.resolver_calls, [])

    def test_field_step_is_required_before_grass_input(self):
        world = FakeWorld()
        adapters = world.adapters
        adapters.pop("field_step")
        result = wi.run_iteration(adapters)
        self.assertBlocked(result, "INPUT_DISABLED")
        self.assertEqual(world.actions, [])
        self.assertEqual(len(world.route_calls), 3)

    def test_each_missing_route_blocks_before_input(self):
        for index in range(3):
            with self.subTest(route=index):
                world = FakeWorld(missing_route=index)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "NO_ROUTE")
                self.assertEqual(world.actions, [])
                self.assertEqual(len(world.route_calls), index + 1)

    def test_unverified_or_wrong_zone_route_blocks_before_input(self):
        def unverified(_index, plan):
            plan["verified"] = False
            return plan

        def wrong_zones(_index, plan):
            plan["zone_path"] = [319, 398]
            return plan

        for edit in (unverified, wrong_zones):
            with self.subTest(edit=edit.__name__):
                world = FakeWorld(plan_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "NO_ROUTE")
                self.assertEqual(world.actions, [])

    def test_pp_status_hp_and_start_preconditions_block_before_input(self):
        cases = (
            ({"initial_defect": "low_pp"}, "NO_DAMAGING_PP"),
            ({"initial_defect": "status"}, "STATUS_PRECONDITION"),
            ({"initial_defect": "max_pp"}, "PARTY_PP_MISMATCH"),
        )
        for behavior, code in cases:
            with self.subTest(code=code):
                world = FakeWorld(**behavior)
                result, _classifier = run_world(world)
                self.assertBlocked(result, code)
                self.assertEqual(world.actions, [])
        world = FakeWorld()
        world.party[0]["hp"] = 0
        result, _classifier = run_world(world)
        self.assertBlocked(result, "FAINT")
        self.assertEqual(world.actions, [])
        world = FakeWorld()
        world.position = pos(319, 747, 642, "right")
        result, _classifier = run_world(world)
        self.assertBlocked(result, "INVALID_START")
        self.assertEqual(world.actions, [])

    def test_failed_step_without_battle_ram_is_not_retried(self):
        world = FakeWorld(encounter=False, fail_step=True)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "STEP_NOT_CONFIRMED")
        self.assertEqual(result["counts"]["grass_steps"], 1)
        self.assertActions(world, "step_once")

    def test_no_encounter_cap_is_terminal_and_never_autoruns_another_test(self):
        world = FakeWorld(encounter=False)
        result, _classifier = run_world(world, {"max_grass_steps": 3})
        self.assertBlocked(result, "NO_ENCOUNTER")
        self.assertEqual(result["counts"]["grass_steps"], 3)
        self.assertEqual(len(world.actions), 3)
        self.assertNotIn("fight", [entry[0] for entry in world.actions])
        world = FakeWorld()
        result, _classifier = run_world(world, {"max_grass_steps": 0})
        self.assertBlocked(result, "NO_ENCOUNTER")
        self.assertEqual(world.actions, [])

    def test_failed_step_with_battle_ram_is_one_encounter_not_a_retry(self):
        world = FakeWorld()  # Its encounter receipt is failed, but battle RAM proves encounter.
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["counts"]["grass_steps"], 1)
        self.assertEqual(result["counts"]["encounters"], 1)
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual([entry[0] for entry in world.actions[:4]],
                         ["field_step", "fight", "advance", "advance"])
        self.assertEqual(len([entry for entry in world.actions
                              if entry[0] == "step_once"]), 20)
        self.assertEqual(len([entry for entry in world.actions
                              if entry[0] == "field_step"]), 2)



class EvidenceTests(ResultAssertions, unittest.TestCase):
    def test_trainer_double_and_unsupported_layouts_block_before_fight(self):
        def trainer(result):
            result.update(kind="trainer", result="trainer", competitor=1)
            return result

        def double(result):
            result["rule"] = 1
            return result

        def multi(result):
            result["multi_mode"] = 1
            return result

        def unsupported(result):
            result.update(kind="unsupported", result="unsupported", supported=False)
            return result

        for edit, code in ((trainer, "TRAINER_BATTLE_UNSUPPORTED"),
                           (double, "DOUBLE_BATTLE_UNSUPPORTED"),
                           (multi, "DOUBLE_BATTLE_UNSUPPORTED"),
                           (unsupported, "BATTLE_UNSUPPORTED")): 
            with self.subTest(code=code, edit=edit.__name__):
                world = FakeWorld(result_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, code)
                self.assertActions(world, "step_once")

    def test_torn_unpaused_and_incomplete_samples_block(self):
        def torn(sample):
            sample["torn"] = True
            return sample

        def unpaused(sample):
            sample["paused"] = False
            return sample

        def incomplete(sample):
            del sample["generation"]
            return sample

        for edit, code in ((torn, "TORN_SAMPLE"),
                           (unpaused, "PAUSED_ATTESTATION_REQUIRED"),
                           (incomplete, "ATOMIC_SAMPLE_INCOMPLETE")):
            with self.subTest(code=code):
                world = FakeWorld(sample_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, code)
                self.assertEqual(world.actions, [])

    def test_changed_chain_and_classifier_identity_mismatch_block(self):
        new_id = (0x0220C000, 0x021C1000, 0x021D1000)
        world = FakeWorld()

        def change_sample(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["battle_id"] = new_id
            return sample

        def change_result(result):
            if world.mode == "battle_message":
                result.update(effect_address=new_id[0], main_address=new_id[1],
                              setup_address=new_id[2])
            return result

        world.sample_edit = change_sample
        world.result_edit = change_result
        result, _classifier = run_world(world)
        self.assertBlocked(result, "CHANGED_CHAIN")
        self.assertActions(world, "step_once", "fight")

        world = FakeWorld(sample_edit=lambda sample: dict(sample, battle_id=new_id)
                          if sample["battle_status"] in wi.BATTLE_STATUSES else sample)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "BATTLE_ID_MISMATCH")
        self.assertActions(world, "step_once")

    def test_generation_change_before_teardown_blocks_after_fight(self):
        def change(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["generation"] += 1
            return sample

        world = FakeWorld(sample_edit=change)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "CHANGED_GENERATION")
        self.assertActions(world, "step_once", "fight")

    def test_ambiguous_pending_and_final_on_decision_block_before_fight(self):
        def ambiguous(result):
            result["outcome_blocker"] = "ambiguous pending evidence"
            return result

        def wrong_branch(result):
            result["evidence"]["outcome_branch"] = "capture"
            return result

        for edit in (ambiguous, wrong_branch):
            with self.subTest(edit=edit.__name__):
                world = FakeWorld(result_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "AMBIGUOUS_PENDING")
                self.assertActions(world, "step_once")
        world = FakeWorld(result_edit=lambda _result: final_result())
        result, _classifier = run_world(world)
        self.assertBlocked(result, "FINAL_ON_DECISION")
        self.assertActions(world, "step_once")

    def test_non_victory_faint_and_level_up_are_terminal(self):
        world = FakeWorld(final_outcome=0)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "NON_VICTORY")
        self.assertActions(world, "step_once", "fight", "advance")

        def faint(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["party"][0]["hp"] = 0
            return sample

        world = FakeWorld(sample_edit=faint)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "FAINT")
        self.assertActions(world, "step_once", "fight")

        def level_up(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["screen"] = screen("battle_level_up", "choice")
            return sample

        world = FakeWorld(sample_edit=level_up)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "LEVEL_UP_UNSUPPORTED")
        self.assertActions(world, "step_once", "fight")

    def test_missing_final_handler_and_raw_only_outcome_never_prove_victory(self):
        world = FakeWorld()

        def missing_handler(result):
            if world.mode == "battle_end":
                result["evidence"]["outcome_finality_handler"] = None
                result["evidence"]["server_handler"] = \
                    wi.g5battlekind.BTL_SERVER_STEP_SELECT_COMMANDS
            return result

        world.result_edit = missing_handler
        result, _classifier = run_world(world)
        self.assertBlocked(result, "AMBIGUOUS_FINAL")
        self.assertActions(world, "step_once", "fight", "advance")

        world = FakeWorld(never_final=True)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "CHANGED_GENERATION")
        self.assertFalse(result["ok"])
        self.assertEqual(result["counts"]["route_steps"], 0)
        self.assertNotIn("interact", [entry[0] for entry in world.actions])

    def test_teardown_attestation_is_mandatory_and_bound_to_final_chain(self):
        def missing(sample):
            if sample["screen"]["kind"] == "overworld" and sample["generation"] == 1:
                sample["generation"] = 0
                sample["teardown"] = None
            return sample

        world = FakeWorld(sample_edit=missing)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "TEARDOWN_ATTESTATION_REQUIRED")
        self.assertEqual(result["counts"]["route_steps"], 0)

        def wrong_chain(sample):
            if sample["screen"]["kind"] == "overworld" and sample["generation"] == 1:
                sample["generation"] = 0
                sample["teardown"]["battle_id"] = (1, 2, 3)
            return sample

        world = FakeWorld(sample_edit=wrong_chain)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "TEARDOWN_ATTESTATION_REQUIRED")
        self.assertEqual(result["counts"]["route_steps"], 0)

        world = FakeWorld(same_generation_teardown=True)
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)


class EdgeCaseTests(ResultAssertions, unittest.TestCase):
    def test_generation_cannot_change_twice_around_teardown(self):
        world = FakeWorld()

        def second_change(sample):
            if world.mode == "route_out" and sample["teardown"] is None \
                    and sample["position"] != GRASS:
                sample["generation"] = 99
                sample["teardown"] = {"attested": True, "battle_id": BATTLE_ID,
                                      "generation": 0}
            return sample

        world.sample_edit = second_change
        result, _classifier = run_world(world)
        self.assertBlocked(result, "CHANGED_GENERATION")
        self.assertEqual(result["counts"]["route_steps"], 1)
        self.assertEqual(world.actions[-1][0], "step_once")

    def test_level_up_flag_on_move_screen_blocks_another_fight(self):
        def level_up(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["screen"] = screen(
                    "battle_move", "choice", level_up=True,
                    entries=[{"id": "move:0", "move_id": 33, "pp": 8, "enabled": True}])
            return sample

        world = FakeWorld(sample_edit=level_up)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "LEVEL_UP_UNSUPPORTED")
        self.assertEqual(world.fight_calls, 1)
        self.assertActions(world, "step_once", "fight")

    def test_decoded_action_and_yes_no_animation_waits_remain_bounded(self):
        for behavior, expected_waits in (("action_animation", 2), ("yes_animation", 1)):
            with self.subTest(behavior=behavior):
                world = FakeWorld(**{behavior: True})
                result, _classifier = run_world(world)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["counts"]["wait_calls"], expected_waits)
                for entry in world.actions:
                    if entry[0] == "wait":
                        self.assertLessEqual(entry[1], 30)


class ContinuousPartyTests(ResultAssertions, unittest.TestCase):
    def test_status_change_during_battle_blocks_before_more_input(self):
        def status(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["party"][0]["status_raw"] = 1
            return sample

        world = FakeWorld(sample_edit=status)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "STATUS_PRECONDITION")
        self.assertActions(world, "step_once", "fight")

    def test_faint_on_teardown_sample_blocks_before_center_route(self):
        def faint(sample):
            if sample["screen"]["kind"] == "overworld" and sample["generation"] == 1:
                sample["party"][0]["hp"] = 0
            return sample

        world = FakeWorld(sample_edit=faint)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "FAINT")
        self.assertEqual(result["counts"]["route_steps"], 0)
        self.assertActions(world, "step_once", "fight", "advance", "advance")


class NurseAndHealingTests(ResultAssertions, unittest.TestCase):
    def test_every_fixed_nurse_profile_mismatch_stops_before_interact(self):
        for defect in ("arrival", "counter", "npc", "event", "script", "zone", "event_flag"):
            with self.subTest(defect=defect):
                world = FakeWorld(nurse_defect=defect)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "NURSE_PROFILE_MISMATCH")
                self.assertEqual(result["history"][-2:], [wi.CENTER, wi.BLOCKED])
                self.assertEqual(result["counts"]["route_steps"], 3)
                self.assertEqual(result["counts"]["blocked_up_steps"], 0)
                self.assertEqual(result["counts"]["nurse_interactions"], 0)
                self.assertNotIn("interact", [entry[0] for entry in world.actions])
                self.assertNotIn("choose", [entry[0] for entry in world.actions])
                self.assertEqual(world.actions[-1][0], "step_once")
                self.assertEqual(world.actions[-1][1], "up")

    def test_wrong_nurse_script_and_shop_stop_after_one_interact(self):
        def wrong_script(sample):
            if sample["screen"].get("kind") == "dialogue":
                sample["screen"]["script_id"] = 2099
            return sample

        world = FakeWorld(sample_edit=wrong_script)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "WRONG_NURSE_SCREEN")
        self.assertEqual(world.actions[-1][0], "interact")
        self.assertEqual(result["counts"]["nurse_interactions"], 1)
        self.assertEqual(result["counts"]["nurse_advances"], 0)

        def shop(sample):
            if sample["screen"].get("kind") == "dialogue":
                sample["screen"] = screen("shop", "choice")
            return sample

        world = FakeWorld(sample_edit=shop)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "SHOP_INPUT_UNSUPPORTED")
        self.assertEqual(world.actions[-1][0], "interact")
        self.assertNotIn("advance", [entry[0] for entry in world.actions[4:]])

    def test_wrong_missing_and_second_yes_never_send_another_choice(self):
        for defect in ("labels", "cursor", "disabled", "ids"):
            with self.subTest(defect=defect):
                world = FakeWorld(yes_defect=defect)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "MISSING_YES_PROMPT")
                self.assertNotIn("choose", [entry[0] for entry in world.actions])
                self.assertEqual(result["counts"]["yes"], 0)

        def missing(sample):
            if sample["screen"].get("kind") == "yes_no":
                sample["screen"] = screen("overworld")
            return sample

        world = FakeWorld(sample_edit=missing)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "MISSING_YES_PROMPT")
        self.assertNotIn("choose", [entry[0] for entry in world.actions])

        world = FakeWorld(second_yes=True)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "YES_CAP")
        self.assertEqual(len([entry for entry in world.actions
                              if entry[0] == "choose"]), 1)
        self.assertNotIn("wait", [entry[0] for entry in world.actions])

    def test_unchanged_screen_after_any_action_is_not_retried(self):
        cases = []

        def fight_unchanged(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["screen"] = battle_action(sample["party"])
            return sample
        cases.append(("fight", fight_unchanged))

        def battle_advance_unchanged(sample):
            if sample["screen"]["kind"] == "battle_end":
                sample["screen"] = screen("battle_message", "printing", text=0)
            return sample
        cases.append(("advance", battle_advance_unchanged))

        def interact_unchanged(sample):
            if sample["screen"].get("script_id") == 2100 \
                    and sample["screen"]["kind"] == "dialogue":
                sample["screen"] = screen("overworld")
            return sample
        cases.append(("interact", interact_unchanged))

        def choose_unchanged(sample):
            if sample["screen"]["kind"] == "event":
                sample["screen"] = yes_screen()
            return sample
        cases.append(("choose", choose_unchanged))

        def nurse_advance_unchanged(sample):
            if sample["screen"]["kind"] == "yes_no":
                sample["screen"] = screen("dialogue", "printing", script_id=2100, text=0)
            return sample
        cases.append(("advance", nurse_advance_unchanged))

        for name, edit in cases:
            with self.subTest(action=name, edit=edit.__name__):
                world = FakeWorld(sample_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "INPUT_NOT_CONFIRMED")
                self.assertEqual(world.actions[-1][0], name)
                self.assertGreaterEqual(len(world.actions), 2)
                self.assertNotEqual(world.actions[-2][0], name)

    def test_raw_outcome_only_change_does_not_confirm_fight_or_advance(self):
        def fight_outcome_only(sample):
            if sample["screen"]["kind"] == "battle_message":
                sample["screen"] = battle_action(sample["party"])
                sample["screen"]["outcome"] = 1000
            return sample

        world = FakeWorld(sample_edit=fight_outcome_only)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "INPUT_NOT_CONFIRMED")
        self.assertEqual(result["input_log"], ["field_step", "fight"])
        self.assertEqual(len(world.actions), 2)
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual(result["counts"]["battle_turns"], 1)
        self.assertNotIn("advance", result["input_log"])

        def advance_outcome_only(sample):
            if sample["screen"]["kind"] == "battle_end":
                sample["screen"] = screen("battle_message", "printing", text=0)
                sample["screen"]["outcome"] = 1000
            return sample

        world = FakeWorld(sample_edit=advance_outcome_only)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "INPUT_NOT_CONFIRMED")
        self.assertEqual(result["input_log"], ["field_step", "fight", "advance"])
        self.assertEqual(len(world.actions), 3)
        self.assertEqual(result["counts"]["battle_advances"], 1)
        self.assertEqual(len([entry for entry in world.actions
                              if entry[0] == "advance"]), 1)
        self.assertEqual(result["counts"]["route_steps"], 0)

    def test_confirmation_screen_preserves_kind_awaiting_menu_and_text_changes(self):
        before = screen("dialogue", "printing", text=0, outcome=999, entries=[
            {"id": "continue", "label": "A", "enabled": True},
        ])
        raw_only = copy.deepcopy(before)
        raw_only["outcome"] = 1000
        normalized = wi._confirmation_screen(before)
        self.assertEqual(normalized, wi._confirmation_screen(raw_only))
        self.assertNotIn("outcome", normalized)
        self.assertEqual(before["outcome"], 999)
        normalized["entries"][0]["label"] = "MUTATED"
        self.assertEqual(before["entries"][0]["label"], "A")

        changes = {}
        changed = copy.deepcopy(raw_only)
        changed["kind"] = "battle_end"
        changes["kind"] = changed
        changed = copy.deepcopy(raw_only)
        changed["awaiting"] = "a"
        changes["awaiting"] = changed
        changed = copy.deepcopy(raw_only)
        changed["entries"][0]["label"] = "B"
        changes["menu"] = changed
        changed = copy.deepcopy(raw_only)
        changed["text"] = 1
        changes["text"] = changed
        for name, changed in changes.items():
            with self.subTest(change=name):
                self.assertNotEqual(wi._confirmation_screen(before),
                                    wi._confirmation_screen(changed))

        def legitimate_changes(sample):
            kind = sample["screen"]["kind"]
            if kind.startswith("battle_"):
                sample["screen"]["outcome"] = 1000
            if kind == "battle_message":
                sample["screen"]["text"] = 7
                sample["screen"]["entries"] = [
                    {"id": "continue", "label": "CONTINUE", "enabled": True},
                ]
            return sample

        world = FakeWorld(sample_edit=legitimate_changes)
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)

    def test_counter_requires_actual_receipt_before_interact(self):
        cases = (
            (None, "INPUT_NOT_CONFIRMED"),
            ({}, "INPUT_NOT_CONFIRMED"),
            ({"ok": True}, "INPUT_NOT_CONFIRMED"),
            ({"ok": True, "input_sent": False}, "INPUT_NOT_CONFIRMED"),
            ({"ok": False, "input_sent": True}, "STEP_NOT_CONFIRMED"),
            ({"ok": False, "status": "STALE_STEP", "input_sent": False}, "STALE_STEP"),
            ({"ok": False, "status": "INPUT_DISABLED", "input_sent": False}, "INPUT_DISABLED"),
        )
        for receipt, code in cases:
            with self.subTest(receipt=receipt, code=code):
                world = FakeWorld(counter_result=receipt)
                result, _classifier = run_world(world)
                self.assertBlocked(result, code)
                self.assertEqual(result["history"][-2:], [wi.NURSE, wi.BLOCKED])
                self.assertEqual(world.nurse_up_calls, 1)
                self.assertNotIn("interact", result["input_log"])
                self.assertNotIn("interact", [entry[0] for entry in world.actions])
                counter = [entry for entry in world.actions
                           if entry[0] == "field_step" and entry[1]["kind"] == "nurse_counter"]
                self.assertEqual(len(counter), 1)
                self.assertIs(world.actions[-1], counter[0])

    def test_healing_mismatches_block_before_return(self):
        expectations = {
            "hp": ("HEAL_VERIFICATION_FAILED", wi.VERIFY),
            "status": ("HEAL_VERIFICATION_FAILED", wi.VERIFY),
            "pp": ("HEAL_VERIFICATION_FAILED", wi.VERIFY),
            "max_pp": ("PARTY_PP_MISMATCH", wi.NURSE),
        }
        for defect, (code, state) in expectations.items():
            with self.subTest(defect=defect):
                world = FakeWorld(heal_defect=defect)
                result, _classifier = run_world(world)
                self.assertBlocked(result, code)
                self.assertEqual(result["history"][-2:], [state, wi.BLOCKED])
                self.assertEqual(result["counts"]["route_steps"], 10)
        for defect in ("identity", "move_identity"):
            with self.subTest(defect=defect):
                world = FakeWorld(heal_defect=defect)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "PARTY_IDENTITY_CHANGED")
                self.assertEqual(result["history"][-2:], [wi.NURSE, wi.BLOCKED])
                self.assertEqual(result["counts"]["route_steps"], 10)

    def test_healing_regression_on_return_blocks_done(self):
        def regress(sample):
            if location(sample["position"]) == location(GRASS) \
                    and sample["screen"]["kind"] == "overworld" \
                    and sample["generation"] == 1 and sample["party"][0]["hp"] == 20:
                sample["party"][0]["hp"] = 19
            return sample

        world = FakeWorld(sample_edit=regress)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "HEAL_VERIFICATION_FAILED")
        self.assertEqual(result["history"][-2:], [wi.RETURN, wi.BLOCKED])
        self.assertEqual(result["counts"]["route_steps"], 20)


class CapAndSafetyTests(ResultAssertions, unittest.TestCase):
    def test_every_upper_cap_and_unknown_option_blocks_before_reads(self):
        for name, limit in wi.CAP_LIMITS.items():
            with self.subTest(cap=name):
                world = FakeWorld()
                result = wi.run_iteration(world.adapters, {name: limit + 1})
                self.assertBlocked(result, "INVALID_CONFIG")
                self.assertEqual(world.reads, 0)
                self.assertEqual(world.actions, [])
                self.assertEqual(world.route_calls, [])
        for options in ({"unknown": 1}, {"max_grass_steps": -1}, []):
            with self.subTest(options=options):
                world = FakeWorld()
                result = wi.run_iteration(world.adapters, options)
                self.assertBlocked(result, "INVALID_CONFIG")
                self.assertEqual(world.reads, 0)
                self.assertEqual(world.actions, [])

    def test_grass_encounter_turn_and_poll_caps(self):
        world = FakeWorld(encounter=False)
        result, _classifier = run_world(world, {"max_grass_steps": 2})
        self.assertBlocked(result, "NO_ENCOUNTER")
        self.assertEqual(len(world.actions), 2)

        world = FakeWorld()
        result, _classifier = run_world(world, {"max_encounters": 0})
        self.assertBlocked(result, "ENCOUNTER_CAP")
        self.assertActions(world, "step_once")

        world = FakeWorld(repeat_decision=True)
        result, _classifier = run_world(world, {"max_battle_turns": 1})
        self.assertBlocked(result, "BATTLE_TURN_CAP")
        self.assertEqual(world.fight_calls, 1)
        self.assertActions(world, "step_once", "fight")

        world = FakeWorld()
        result, _classifier = run_world(world, {"max_battle_polls": 0})
        self.assertBlocked(result, "BATTLE_POLL_CAP")
        self.assertActions(world, "step_once")

        world = FakeWorld()
        result, _classifier = run_world(world, {"max_battle_polls": 1})
        self.assertBlocked(result, "BATTLE_POLL_CAP")
        self.assertActions(world, "step_once", "fight")

    def test_total_route_cap_is_checked_in_preflight_and_lower_value_works(self):
        world = FakeWorld()
        result, _classifier = run_world(world, {"max_route_steps": 19})
        self.assertBlocked(result, "ROUTE_STEP_CAP")
        self.assertEqual(world.actions, [])
        self.assertEqual(len(world.route_calls), 3)
        world = FakeWorld()
        result, _classifier = run_world(world, {"max_route_steps": 20})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["counts"]["route_steps"], 20)

    def test_every_nurse_action_cap_stops_before_the_next_input(self):
        cases = (
            ({"max_blocked_up_steps": 0}, "BLOCKED_UP_STEP_CAP", "interact"),
            ({"max_nurse_interactions": 0}, "NURSE_INTERACTION_CAP", "interact"),
            ({"max_yes": 0}, "YES_CAP", "choose"),
            ({"max_nurse_polls": 0}, "NURSE_POLL_CAP", "advance"),
        )
        for options, code, forbidden in cases:
            with self.subTest(code=code):
                world = FakeWorld()
                result, _classifier = run_world(world, options)
                self.assertBlocked(result, code)
                names = [entry[0] for entry in world.actions]
                if forbidden == "advance":
                    last_interact = len(names) - 1 - names[::-1].index("interact")
                    self.assertNotIn(forbidden, names[last_interact + 1:])
                else:
                    self.assertNotIn(forbidden, names)

    def test_wait_frames_are_capped_and_only_used_for_decoded_animation(self):
        for frames in (0, 7, 30):
            with self.subTest(frames=frames):
                world = FakeWorld()
                result, _classifier = run_world(world, {"wait_frames": frames})
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["counts"]["wait_frames"], frames)
                wait = next(entry for entry in world.actions if entry[0] == "wait")
                self.assertEqual(wait[1], frames)

        def not_animation(sample):
            if sample["screen"]["kind"] == "event":
                sample["screen"]["awaiting"] = "printing"
            return sample

        world = FakeWorld(sample_edit=not_animation)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "WRONG_NURSE_SCREEN")
        self.assertNotIn("wait", [entry[0] for entry in world.actions])

    def test_timeout_stops_after_read_and_never_allows_more_input(self):
        world = FakeWorld()
        world.clock = lambda: 601.0 if world.actions else 0.0
        result, _classifier = run_world(world)
        self.assertBlocked(result, "TIMEOUT")
        self.assertActions(world, "step_once")

        world = FakeWorld()
        world.clock = lambda: (601.0 if world.fight_calls else
                               (600.0 if world.actions else 0.0))
        result, _classifier = run_world(world)
        self.assertBlocked(result, "TIMEOUT")
        self.assertActions(world, "step_once", "fight")

    def test_slow_initial_read_and_every_route_call_timeout_with_no_input(self):
        world = FakeWorld()
        world.clock = lambda: 601.0 if world.reads else 0.0
        result, _classifier = run_world(world)
        self.assertBlocked(result, "TIMEOUT")
        self.assertEqual(result["input_log"], [])
        self.assertEqual(world.route_calls, [])

        for slow_call in (1, 2, 3):
            with self.subTest(route_call=slow_call):
                world = FakeWorld()
                world.clock = lambda: (601.0 if len(world.route_calls) >= slow_call else 0.0)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "TIMEOUT")
                self.assertEqual(result["input_log"], [])
                self.assertEqual(len(world.route_calls), slow_call)

    def test_failed_fight_result_is_terminal_even_with_raw_outcome_decoy(self):
        world = FakeWorld()
        original = world.fight

        def failed(selector):
            original(selector)
            return {"ok": False, "outcome": 1,
                    "error": {"code": "BATTLE_AUTOMATION_DISABLED"}}

        world.fight = failed
        result, _classifier = run_world(world)
        self.assertBlocked(result, "INPUT_FAILED")
        self.assertActions(world, "step_once", "fight")

    def test_missing_classifier_result_and_identity_block_before_fight(self):
        world = FakeWorld(result_edit=lambda _result: "missing")
        result, _classifier = run_world(world)
        self.assertBlocked(result, "BATTLE_EVIDENCE_ERROR")
        self.assertActions(world, "step_once")

        def no_identity(result):
            del result["effect_address"]
            return result

        world = FakeWorld(result_edit=no_identity)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "BATTLE_ID_MISMATCH")
        self.assertActions(world, "step_once")

    def test_no_live_rejected_or_center_profile_modules_are_imported(self):
        forbidden = {
            "mcp_client", "gen5ram", "w5ram", "w5loop", "w5loop_adapter",
            "w5battle", "w5outcome", "w5farm", "w5game", "w5bot",
            "w5dpad", "w5fast", "w5walk", "g5centers",
        }
        for path in (Path(wi.__file__), Path(__file__)):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".")[0])
            with self.subTest(path=path.name):
                self.assertTrue(imported.isdisjoint(forbidden), imported & forbidden)

    def test_default_cap_values_are_exact(self):
        world = FakeWorld()
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["caps"], wi.DEFAULT_CAPS)
        self.assertEqual(result["caps"]["max_battle_turns"], 8)
        self.assertEqual(result["caps"]["max_grass_steps"], 32)
        self.assertEqual(result["caps"]["max_battle_polls"], 240)
        self.assertEqual(result["caps"]["max_route_steps"], 300)
        self.assertEqual(result["caps"]["max_advances"], 16)
        self.assertEqual(result["caps"]["max_nurse_polls"], 32)
        self.assertEqual(result["caps"]["wait_frames"], 30)
        self.assertEqual(result["caps"]["timeout_seconds"], 600)


class BattleCorrectionTests(ResultAssertions, unittest.TestCase):
    def test_class_alias_is_required_and_conflicting_aliases_fail(self):
        cases = (
            ("kind", "trainer", False, "TRAINER_BATTLE_UNSUPPORTED"),
            ("result", "trainer", False, "TRAINER_BATTLE_UNSUPPORTED"),
            ("class", "trainer", False, "TRAINER_BATTLE_UNSUPPORTED"),
            ("kind", "unsupported", False, "BATTLE_UNSUPPORTED"),
            ("class", "unsupported", False, "BATTLE_UNSUPPORTED"),
            ("class", None, True, "BATTLE_UNSUPPORTED"),
        )
        for alias, value, delete, code in cases:
            with self.subTest(alias=alias, value=value, delete=delete):
                def edit(result, alias=alias, value=value, delete=delete):
                    if delete:
                        result.pop(alias, None)
                    else:
                        result[alias] = value
                    return result

                world = FakeWorld(result_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, code)
                self.assertActions(world, "step_once")

    def test_final_outcome_name_aliases_are_required_and_consistent(self):
        for field, value, delete in (("outcome_name", None, True),
                                     ("final_outcome_name", None, True),
                                     ("outcome_name", "DEFEAT", False),
                                     ("final_outcome_name", "DEFEAT", False)):
            with self.subTest(field=field, value=value, delete=delete):
                world = FakeWorld()

                def edit(result, field=field, value=value, delete=delete):
                    if world.mode == "battle_end":
                        if delete:
                            result.pop(field, None)
                        else:
                            result[field] = value
                    return result

                world.result_edit = edit
                result, _classifier = run_world(world)
                self.assertBlocked(result, "AMBIGUOUS_FINAL")
                self.assertActions(world, "step_once", "fight", "advance")

    def test_only_zero_or_active_statuses_pass_read_preflight_teardown_and_route(self):
        world = FakeWorld(sample_edit=lambda sample: dict(sample, battle_status=0xF841))
        result, _classifier = run_world(world)
        self.assertBlocked(result, "BATTLE_STATUS_UNSUPPORTED")
        self.assertEqual(world.actions, [])

        def bad_teardown(sample):
            if sample["teardown"] is not None:
                sample["battle_status"] = 0xF841
            return sample

        world = FakeWorld(sample_edit=bad_teardown)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "BATTLE_STATUS_UNSUPPORTED")
        self.assertActions(world, "step_once", "fight", "advance", "advance")

        def bad_route(sample):
            if sample["teardown"] is None and sample["position"] != GRASS:
                sample["battle_status"] = 1
            return sample

        world = FakeWorld(sample_edit=bad_route)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "BATTLE_STATUS_UNSUPPORTED")
        self.assertEqual(result["counts"]["route_steps"], 1)
        self.assertEqual(world.actions[-1][0], "step_once")

        world = FakeWorld(sample_edit=lambda sample: dict(
            sample, battle_status=0x2101) if sample["battle_status"] in wi.BATTLE_STATUSES else sample)
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)

    def test_fight_readiness_rejects_missing_wrong_type_and_locked_fields(self):
        mutations = (
            ("busy", None, True), ("busy", True, False),
            ("input_locked", None, True), ("input_locked", True, False),
            ("input_enabled", None, True), ("input_enabled", False, False),
            ("choice_made", None, True), ("choice_made", True, False),
            ("pending", None, True), ("pending", True, False),
            ("pending", -1.0, False), ("pending", 0, False),
        )
        for field, value, delete in mutations:
            with self.subTest(field=field, value=value, delete=delete):
                def edit(sample, field=field, value=value, delete=delete):
                    if sample["screen"]["kind"] == "battle_action":
                        if delete:
                            sample["screen"].pop(field, None)
                        else:
                            sample["screen"][field] = value
                    return sample

                world = FakeWorld(sample_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "BATTLE_INPUT_UNSUPPORTED")
                self.assertActions(world, "step_once")
                self.assertEqual(world.fight_calls, 0)

    def test_nurse_yes_uses_the_same_strict_readiness_guard(self):
        mutations = (
            ("busy", None, True), ("busy", True, False),
            ("input_locked", None, True), ("input_locked", True, False),
            ("input_enabled", None, True), ("input_enabled", False, False),
            ("choice_made", None, True), ("choice_made", True, False),
            ("pending", None, True), ("pending", True, False),
            ("pending", -1.0, False), ("pending", 0, False),
        )
        for field, value, delete in mutations:
            with self.subTest(field=field, value=value, delete=delete):
                def edit(sample, field=field, value=value, delete=delete):
                    if sample["screen"]["kind"] == "yes_no":
                        if delete:
                            sample["screen"].pop(field, None)
                        else:
                            sample["screen"][field] = value
                    return sample

                world = FakeWorld(sample_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "NURSE_INPUT_NOT_READY")
                self.assertNotIn("choose", [entry[0] for entry in world.actions])
                self.assertNotIn("wait", [entry[0] for entry in world.actions])
                self.assertEqual(world.actions[-1][0], "advance")
                self.assertEqual(result["counts"]["yes"], 0)

    def test_pending_decisions_reject_final_aliases_blockers_and_finality(self):
        cases = (
            ("outcome_name", "VICTORY", False),
            ("final_outcome", 1, False),
            ("final_outcome_name", "VICTORY", False),
            ("blocker", "decoy", False),
            ("outcome_finality_handler", wi.g5battlekind.BTL_SERVER_STEP_SEND_WILD_WIN, True),
        )
        for field, value, nested in cases:
            with self.subTest(field=field):
                def edit(result, field=field, value=value, nested=nested):
                    if nested:
                        result["evidence"][field] = value
                    else:
                        result[field] = value
                    return result

                world = FakeWorld(result_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "AMBIGUOUS_PENDING")
                self.assertActions(world, "step_once")
                self.assertEqual(world.fight_calls, 0)

    def test_outcome_addresses_are_bound_for_pending_and_final_evidence(self):
        for phase in ("pending", "final"):
            for field in ("outcome_address", "main_outcome_address"):
                for mutation in ("wrong", "missing"):
                    with self.subTest(phase=phase, field=field, mutation=mutation):
                        world = FakeWorld()

                        def edit(result, phase=phase, field=field, mutation=mutation):
                            if phase == "final" and world.mode != "battle_end":
                                return result
                            if mutation == "missing":
                                result.pop(field, None)
                            else:
                                result[field] = -1
                            return result

                        world.result_edit = edit
                        result, _classifier = run_world(world)
                        self.assertBlocked(result, "BATTLE_OUTCOME_ADDRESS_MISMATCH")
                        expected = (["step_once"] if phase == "pending" else
                                    ["step_once", "fight", "advance"])
                        self.assertActions(world, *expected)
                        self.assertEqual(world.fight_calls, 0 if phase == "pending" else 1)
                        self.assertEqual(result["counts"]["route_steps"], 0)

    def test_battle_action_requires_selected_move_id_and_slot(self):
        def missing_slot(sample):
            if sample["screen"]["kind"] == "battle_action":
                sample["screen"]["current_pokemon"]["moves"][0].pop("slot", None)
            return sample

        def wrong_slot(sample):
            if sample["screen"]["kind"] == "battle_action":
                sample["screen"]["current_pokemon"]["moves"][0]["slot"] = 1
            return sample

        def reordered_slots(sample):
            if sample["screen"]["kind"] == "battle_action":
                moves = sample["screen"]["current_pokemon"]["moves"]
                moves[0]["slot"], moves[1]["slot"] = moves[1]["slot"], moves[0]["slot"]
            return sample

        def wrong_id(sample):
            if sample["screen"]["kind"] == "battle_action":
                sample["screen"]["current_pokemon"]["moves"][0]["id"] = 52
            return sample

        for edit in (missing_slot, wrong_slot, reordered_slots, wrong_id):
            with self.subTest(edit=edit.__name__):
                world = FakeWorld(sample_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "BATTLE_MOVE_IDENTITY_MISMATCH")
                self.assertActions(world, "step_once")
                self.assertEqual(world.fight_calls, 0)


class RouteCorrectionTests(ResultAssertions, unittest.TestCase):
    def test_wrong_tile_zone_and_facing_block_outbound_and_return_in_preflight(self):
        def make_edit(target, defect):
            def edit(index, plan):
                if index != target:
                    return plan
                if defect == "zone":
                    return swap_zone_evidence(plan, 320, 397)
                step = next(step for step in plan["steps"] if step["crossing"] is not None)
                crossing = step["crossing"]
                if defect == "tile":
                    x, y = crossing["step_tile"]
                    crossing["step_tile"] = (x + 1, y)
                elif defect == "facing":
                    old = crossing["arrival"].get("facing")
                    crossing["arrival"]["facing"] = "left" if old != "left" else "right"
                elif defect == "missing_facing":
                    crossing["arrival"].pop("facing", None)
                return plan
            return edit

        for target in (0, 2):
            for defect in ("tile", "zone", "facing", "missing_facing"):
                with self.subTest(plan=target, defect=defect):
                    world = FakeWorld(plan_edit=make_edit(target, defect))
                    result, _classifier = run_world(world)
                    code = "ROUTE_ZONE_MISMATCH" if defect == "zone" else "ROUTE_EVIDENCE_INVALID"
                    self.assertBlocked(result, code)
                    self.assertEqual(result["input_log"], [])
                    self.assertEqual(world.actions, [])

    def test_runtime_zone_and_facing_mismatches_stop_the_next_input(self):
        world = FakeWorld()

        def wrong_outbound_facing(sample):
            if world.mode == "route_out" and sample["teardown"] is None \
                    and sample["position"] != GRASS:
                old = sample["position"]["facing"]
                sample["position"]["facing"] = "left" if old != "left" else "right"
            return sample

        world.sample_edit = wrong_outbound_facing
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ROUTE_FACING_MISMATCH")
        self.assertEqual(result["counts"]["route_steps"], 1)
        self.assertEqual(world.actions[-1][0], "step_once")

        world = FakeWorld()

        def wrong_return_zone(sample):
            if world.mode == "route_back" and sample["position"] != APPROACH:
                sample["position"]["zone"] = 399
            return sample

        world.sample_edit = wrong_return_zone
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ROUTE_ZONE_MISMATCH")
        self.assertEqual(result["counts"]["route_steps"], 11)
        self.assertEqual(world.actions[-1][0], "step_once")


class RouteFacingIntegrationTests(ResultAssertions, unittest.TestCase):
    def test_coordinated_and_reciprocal_both_wrong_flips_are_rejected(self):
        outbound = (319, 0, 320, 1)
        reciprocal = (320, 1, 319, 0)
        cases = (
            ("outbound", {0: (outbound,)}),
            ("return", {2: (reciprocal,)}),
            ("reciprocal_both_wrong", {0: (outbound,), 2: (reciprocal,)}),
        )
        for name, keys_by_plan in cases:
            with self.subTest(case=name):
                def edit(index, plan, keys_by_plan=keys_by_plan):
                    for key in keys_by_plan.get(index, ()):
                        flip_crossing_coherently(plan, key)
                    return plan

                world = FakeWorld(plan_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "FACING_ORACLE_MISMATCH")
                self.assertEqual(result["input_log"], [])
                self.assertEqual(world.actions, [])

    def test_raw_exit_dir_zero_other_and_unknown_oracle_keys_block_preflight(self):
        key = (319, 0, 320, 1)
        for field in ("source_exit_dir", "target_exit_dir"):
            for bad in (0, 5, None, True):
                with self.subTest(field=field, bad=bad):
                    def edit(index, plan, field=field, bad=bad):
                        if index == 0:
                            find_crossing(plan, key)["crossing"][field] = bad
                        return plan

                    world = FakeWorld(plan_edit=edit)
                    result, _classifier = run_world(world)
                    self.assertBlocked(result, "RAW_EXIT_DIR_UNSUPPORTED")
                    self.assertEqual(result["input_log"], [])
                    self.assertEqual(world.actions, [])

        def unknown_key(index, plan):
            if index == 0:
                find_crossing(plan, key)["crossing"]["target_exit"] = 99
            return plan

        world = FakeWorld(plan_edit=unknown_key)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "FACING_ORACLE_MISMATCH")
        self.assertEqual(result["input_log"], [])

    def test_arrival_dir_is_not_a_substitute_for_raw_destination_evidence(self):
        key = (319, 0, 320, 1)

        def dir_only(index, plan):
            if index == 0:
                crossing = find_crossing(plan, key)["crossing"]
                crossing["arrival"]["dir"] = crossing["target_exit_dir"]
                crossing.pop("target_exit_dir")
            return plan

        world = FakeWorld(plan_edit=dir_only)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "RAW_EXIT_DIR_UNSUPPORTED")
        self.assertEqual(result["input_log"], [])

        def contradictory_dir(index, plan):
            if index == 0:
                find_crossing(plan, key)["crossing"]["arrival"]["dir"] = 0
            return plan

        world = FakeWorld(plan_edit=contradictory_dir)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ROUTE_EVIDENCE_INVALID")
        self.assertEqual(result["input_log"], [])

    def test_local_walk_turn_only_facing_and_continuity_mutations_block_preflight(self):
        def middle_end_facing(index, plan):
            if index == 1:
                plan["steps"][3]["end"]["facing"] = "down"
            return plan

        def final_return_local_facing(index, plan):
            if index == 2:
                plan["steps"][2]["end"]["facing"] = "up"
            return plan

        def turn_only(index, plan):
            if index == 1:
                step = plan["steps"][3]
                step["end"] = copy.deepcopy(step["start"])
                step["end"]["facing"] = "down"
            return plan

        def discontinuity(index, plan):
            if index == 1:
                plan["steps"][4]["start"]["facing"] = "down"
            return plan

        for edit in (middle_end_facing, final_return_local_facing, turn_only, discontinuity):
            with self.subTest(edit=edit.__name__):
                world = FakeWorld(plan_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "ROUTE_EVIDENCE_INVALID")
                self.assertEqual(result["input_log"], [])
                self.assertEqual(world.actions, [])

    def test_controller_claim_without_script_timing_blocks_before_input(self):
        key = (319, 0, 320, 1)
        for claim in ("controller", "post_script", "unauthorized_post_script"):
            with self.subTest(claim=claim):
                def edit(index, plan, claim=claim):
                    if index == 0:
                        arrival = find_crossing(plan, key)["crossing"]["arrival"]
                        if claim == "unauthorized_post_script":
                            arrival["facing_source"] = "post_script"
                            arrival["script_timing"] = {
                                "authorized": False, "script_id": 9100,
                                "timing": "after_field_init", "crossing_key": key,
                                "expected_facing": arrival["facing"],
                            }
                        else:
                            arrival["facing_source"] = claim
                            arrival.pop("script_timing", None)
                    return plan

                world = FakeWorld(plan_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "ARRIVAL_FACING_UNPROVEN")
                self.assertEqual(result["input_log"], [])
                self.assertEqual(world.actions, [])

    def test_raw_initial_runtime_checkpoint_evidence_is_mandatory(self):
        def omit_evidence(sample):
            if sample.get("arrival_facing") is not None:
                sample["arrival_facing"] = None
            return sample

        world = FakeWorld(sample_edit=omit_evidence)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ARRIVAL_FACING_UNPROVEN")
        self.assertEqual(result["counts"]["route_steps"], 1)
        self.assertEqual(result["input_log"],
                         ["field_step", "fight", "advance", "advance", "step_once"])
        self.assertEqual(world.actions[-1][0], "step_once")

    def test_raw_initial_fresh_ram_mutations_block_outbound_and_final_checkpoints(self):
        cases = ((319, 0, 320, 1), (320, 1, 319, 0))
        for key in cases:
            with self.subTest(key=key):
                mutations = []

                def mutate(sample, key=key):
                    evidence = sample.get("arrival_facing")
                    if evidence and evidence.get("checkpoint") == "raw_initial" \
                            and tuple(evidence.get("crossing_key") or ()) == key:
                        mutations.append(key)
                        old = sample["position"]["facing"]
                        sample["position"]["facing"] = "right" if old != "right" else "left"
                    return sample

                world = FakeWorld(sample_edit=mutate)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "ROUTE_FACING_MISMATCH")
                self.assertEqual(mutations, [key])
                expected_steps = 1 if key[0] == 319 else 20
                self.assertEqual(result["counts"]["route_steps"], expected_steps)
                self.assertEqual(len(result["input_log"]), 5 if expected_steps == 1 else 31)
                self.assertEqual(world.actions[-1][0], "step_once")
                if expected_steps == 20:
                    # The mutation equals the initial GRASS facing; raw-initial is left.
                    self.assertEqual(result["position"]["facing"], "right")
                    self.assertEqual(result["history"][-2:], [wi.RETURN, wi.BLOCKED])

    def test_post_script_final_return_requires_matching_checkpoint_and_fresh_facing(self):
        key = (320, 1, 319, 0)

        def plan_edit(index, plan):
            if index == 2:
                authorize_post_script(find_crossing(plan, key), key, "up")
            return plan

        world = FakeWorld(plan_edit=plan_edit)
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["position"]["facing"], "up")
        self.assertEqual(location(result["position"]), location(GRASS))
        self.assertNotEqual(result["position"]["facing"], GRASS["facing"])
        self.assertNotEqual(result["position"]["facing"], RETURN_GRASS["facing"])
        self.assertEqual(result["counts"]["route_steps"], 20)

        def wrong_timing(sample):
            evidence = sample.get("arrival_facing")
            if evidence and evidence.get("checkpoint") == "post_script":
                evidence["script_timing"]["timing"] = "before_field_init"
            return sample

        world = FakeWorld(plan_edit=plan_edit, sample_edit=wrong_timing)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ARRIVAL_FACING_UNPROVEN")
        self.assertEqual(result["counts"]["route_steps"], 20)
        self.assertEqual(world.actions[-1][0], "step_once")

        def wrong_final_facing(sample):
            evidence = sample.get("arrival_facing")
            if evidence and evidence.get("checkpoint") == "post_script":
                sample["position"]["facing"] = "down"
            return sample

        world = FakeWorld(plan_edit=plan_edit, sample_edit=wrong_final_facing)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ROUTE_FACING_MISMATCH")
        self.assertEqual(result["counts"]["route_steps"], 20)
        self.assertEqual(result["history"][-2:], [wi.RETURN, wi.BLOCKED])
        self.assertEqual(world.actions[-1][0], "step_once")

    def test_pending_resolution_is_read_only_fresh_and_not_logged_as_input(self):
        world = FakeWorld(with_resolver=True, step_result=pending_first_route_step)
        events = []
        original_read = world.atomic_read
        original_resolve = world.resolve_pending

        def reading():
            events.append(("read", world.reads + 1))
            return original_read()

        def resolving(sample):
            events.append(("resolve", world.reads))
            return original_resolve(sample)

        world.atomic_read = reading
        world.resolve_pending = resolving
        machine, result, _classifier = run_machine(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(world.resolver_calls), 1)
        self.assertEqual(world.resolver_calls[0]["position"],
                         world.plans[0]["steps"][0]["end"])
        resolve_index = next(index for index, event in enumerate(events)
                             if event[0] == "resolve")
        self.assertEqual(events[resolve_index + 1],
                         ("read", events[resolve_index][1] + 1))
        self.assertNotIn("resolve_pending", result["input_log"])
        self.assertNotIn("resolve_pending", [entry[0] for entry in world.actions])
        self.assertEqual(result["input_log"].count("step_once"), 20)
        first_key = (319, 0, 320, 1)
        self.assertIn(first_key, machine.confirmed_arrival_samples)
        self.assertEqual(machine.confirmed_arrival_samples[first_key]["sample"]["position"],
                         world.plans[0]["steps"][0]["end"])

    def test_pending_resolution_missing_failure_and_wrong_end_block_without_retry(self):
        world = FakeWorld(step_result=pending_first_route_step)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ADAPTER_MISSING")
        self.assertEqual(world.resolver_calls, [])
        self.assertEqual(result["counts"]["route_steps"], 1)
        self.assertEqual(world.actions[-1][0], "step_once")

        def failed(_world, _sample):
            return {"ok": False, "status": "STALE_STEP", "input_sent": False}

        def still_pending(_world, _sample):
            return {"ok": None, "status": "ARRIVAL_PENDING", "input_sent": False}

        def sent_input(_world, _sample):
            return {"ok": True, "status": "ARRIVAL_VERIFIED", "input_sent": True}

        def resolved(_world, _sample):
            return {"ok": True, "status": "ARRIVAL_VERIFIED", "input_sent": False}

        def wrong_zone(world, sample):
            world.position["zone"] = 999
            return resolved(world, sample)

        def wrong_tile(world, sample):
            world.position["x"] += 1
            return resolved(world, sample)

        def wrong_height(world, sample):
            world.position["height"] = 1
            return resolved(world, sample)

        def wrong_facing(world, sample):
            old = world.position["facing"]
            world.position["facing"] = "left" if old != "left" else "right"
            return resolved(world, sample)

        cases = (
            ("failed", failed, "PENDING_RESOLUTION_FAILED", False),
            ("still_pending", still_pending, "PENDING_RESOLUTION_FAILED", False),
            ("sent_input", sent_input, "PENDING_RESOLUTION_FAILED", False),
            ("wrong_zone", wrong_zone, "ROUTE_ZONE_MISMATCH", True),
            ("wrong_tile", wrong_tile, "ROUTE_POSTCONDITION_FAILED", True),
            ("wrong_height", wrong_height, "INVALID_POSITION", True),
            ("wrong_facing", wrong_facing, "ROUTE_FACING_MISMATCH", True),
        )
        for name, hook, code, fresh_read in cases:
            with self.subTest(case=name):
                reads = []

                def resolution(world, sample, hook=hook):
                    reads.append(world.reads)
                    return hook(world, sample)

                world = FakeWorld(with_resolver=True, step_result=pending_first_route_step,
                                  resolve_result=resolution)
                machine, result, _classifier = run_machine(world)
                self.assertBlocked(result, code)
                self.assertEqual(len(world.resolver_calls), 1)
                self.assertEqual(len(reads), 1)
                self.assertEqual(world.reads, reads[0] + (1 if fresh_read else 0))
                self.assertEqual(result["counts"]["route_steps"], 1)
                self.assertEqual(world.actions[-1][0], "step_once")
                self.assertNotIn("resolve_pending", result["input_log"])
                self.assertNotIn("interact", result["input_log"])
                if fresh_read:
                    self.assertNotIn((319, 0, 320, 1), machine.confirmed_arrival_samples)


class FinalLocalLegTests(ResultAssertions, unittest.TestCase):
    def test_final_local_leg_uses_arrival_record_without_reconfirming_at_grass(self):
        world = FakeWorld(plans=make_final_local_plans())

        def after_return_plan(machine):
            def unexpected_reconfirmation(_step):
                raise AssertionError("arrival facing was rechecked at the final local tile")

            machine._confirm_arrival_facing = unexpected_reconfirmation

        machine, result, _classifier = run_machine(
            world, after_return_plan=after_return_plan)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["counts"]["route_steps"], 21)
        self.assertEqual(result["position"]["facing"], "down")
        self.assertNotEqual(result["position"]["facing"], GRASS["facing"])
        self.assertNotEqual(result["position"]["facing"], RETURN_GRASS["facing"])
        self.assertEqual(world.actions[-1][:2], ("step_once", "down"))
        final_crossing = next(step for step in reversed(machine.plans[2])
                              if step.get("crossing_evidence") is not None)
        key = final_crossing["crossing_evidence"]["key"]
        confirmation = machine.confirmed_arrival_samples[key]
        self.assertIs(confirmation["step"], final_crossing)
        self.assertEqual(confirmation["sample"]["position"], final_crossing["end"])
        self.assertIsNot(confirmation["sample"], machine.sample)

    def test_final_return_missing_crossing_blocks_preflight(self):
        goal = pos(319, 749, 642, "right")
        local_only = {
            "verified": True, "final_return": True, "zone_path": [319],
            "steps": [route_step(GRASS, "right", goal)],
        }
        with self.assertRaises(wi.IterationBlocked) as caught:
            wi._plan(local_only, GRASS, goal, (319,), final_return=True)
        self.assertEqual(caught.exception.code, "ARRIVAL_FACING_UNPROVEN")

    def test_unconfirmed_and_stale_arrival_records_block_before_further_input(self):
        for mode in ("unconfirmed", "stale"):
            with self.subTest(mode=mode):
                world = FakeWorld(plans=make_final_local_plans())
                action_counts = []

                def after_return_plan(machine, mode=mode):
                    action_counts.append(len(world.actions))
                    final_crossing = next(
                        step for step in reversed(machine.plans[2])
                        if step.get("crossing_evidence") is not None)
                    key = final_crossing["crossing_evidence"]["key"]
                    if mode == "unconfirmed":
                        machine.confirmed_arrival_samples.clear()
                    else:
                        confirmation = machine.confirmed_arrival_samples[key]
                        stale_evidence = copy.deepcopy(
                            confirmation["sample"].get("arrival_facing"))
                        confirmation["sample"] = dict(
                            machine.sample, arrival_facing=stale_evidence)

                _machine, result, _classifier = run_machine(
                    world, after_return_plan=after_return_plan)
                self.assertBlocked(result, "ARRIVAL_FACING_UNPROVEN")
                self.assertEqual(result["history"][-2:], [wi.RETURN, wi.BLOCKED])
                self.assertEqual(len(action_counts), 1)
                self.assertEqual(len(world.actions), action_counts[0])

    def test_wrong_final_local_facing_stops_without_further_input(self):
        action_counts = []

        def wrong_final_facing(sample):
            if world.mode in ("route_back", "done") \
                    and location(sample["position"]) == location(GRASS) \
                    and sample.get("arrival_facing") is None:
                action_counts.append(len(world.actions))
                sample["position"]["facing"] = "up"
            return sample

        world = FakeWorld(plans=make_final_local_plans(),
                          sample_edit=wrong_final_facing)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ROUTE_FACING_MISMATCH")
        self.assertEqual(result["history"][-2:], [wi.RETURN, wi.BLOCKED])
        self.assertEqual(len(action_counts), 1)
        self.assertEqual(len(world.actions), action_counts[0])
        self.assertEqual(world.actions[-1][:2], ("step_once", "down"))


@unittest.skipUnless(os.path.exists(g5rom.ROM_PATH), "local White ROM is required")
class DirectRouteAdapterFinalLocalTests(ResultAssertions, unittest.TestCase):
    def test_three_plans_coexist_and_return_final_local_leg_executes(self):
        press = mock.Mock()
        capture = mock.Mock()
        adapter = w5route.RouteAdapter(
            press=press, capture=capture, models=lambda zone: [],
        )
        adapter._plan_facing = None  # Derive raw_initial offline; no capture provider.
        outbound = adapter.plan_route(GRASS, ARRIVAL)
        outbound_copy = copy.deepcopy(outbound)
        center = adapter.plan_route(ARRIVAL, APPROACH)
        returned = adapter.plan_route(APPROACH, GRASS)
        for plan in (outbound, center, returned):
            self.assertTrue(plan["ok"], plan.get("error"))
        self.assertEqual(outbound, outbound_copy)
        self.assertEqual(outbound["zone_path"], [319, 320, 397, 398])
        self.assertEqual(center["zone_path"], [398])
        self.assertEqual(returned["zone_path"], [398, 397, 320, 319])
        self.assertEqual(returned["steps"][-1]["kind"], "local")
        self.assertEqual(len(adapter._plans), 3)
        self.assertTrue(all(record["valid"] and record["next_index"] == 0
                            for record in adapter._plans.values()))
        press.assert_not_called()
        capture.assert_not_called()

        wi._plan(outbound, GRASS, ARRIVAL, wi.OUTBOUND_ZONES)
        wi._plan(center, ARRIVAL, APPROACH, (398,))
        normalized_return = wi._plan(
            returned, APPROACH, GRASS, wi.RETURN_ZONES, final_return=True)
        self.assertIsNone(normalized_return[-1].get("crossing_evidence"))
        self.assertTrue(any(step.get("crossing_evidence") is not None
                            for step in normalized_return))

        world = FakeWorld(plans=(outbound, center, returned), strict_records=True)
        machine, result, _classifier = run_machine(world)
        self.assertTrue(result["ok"], result)
        expected_steps = sum(len(plan["steps"]) for plan in (outbound, center, returned))
        self.assertEqual(result["counts"]["route_steps"], expected_steps)
        last_crossing_index = max(index for index, step in enumerate(returned["steps"])
                                  if step["kind"] == "crossing")
        trailing = returned["steps"][last_crossing_index + 1:]
        self.assertTrue(trailing)
        self.assertTrue(all(step["kind"] == "local" for step in trailing))
        self.assertEqual([entry[1] for entry in world.actions[-len(trailing):]],
                         [step["direction"] for step in trailing])

        final_crossing = next(step for step in reversed(machine.plans[2])
                              if step.get("crossing_evidence") is not None)
        key = final_crossing["crossing_evidence"]["key"]
        confirmation = machine.confirmed_arrival_samples[key]
        self.assertIs(confirmation["step"], final_crossing)
        self.assertEqual(confirmation["sample"]["position"], final_crossing["end"])
        self.assertIsNot(confirmation["sample"], machine.sample)
        self.assertEqual(machine.sample["position"], returned["steps"][-1]["end"])
        press.assert_not_called()
        capture.assert_not_called()

    def test_full_record_fields_survive_and_tampering_blocks(self):
        adapter = w5route.RouteAdapter(
            press=mock.Mock(), capture=mock.Mock(), models=lambda zone: [],
        )
        adapter._plan_facing = None
        outbound = adapter.plan_route(GRASS, ARRIVAL)
        center = adapter.plan_route(ARRIVAL, APPROACH)
        returned = adapter.plan_route(APPROACH, GRASS)
        for plan in (outbound, center, returned):
            self.assertTrue(plan["ok"], plan.get("error"))
        normalized = wi._plan(
            returned, APPROACH, GRASS, wi.RETURN_ZONES, final_return=True)
        required = ("kind", "generation", "plan_digest", "step_index", "direction",
                    "start", "end", "crossing", "evidence")
        for raw, step in zip(returned["steps"], normalized):
            for field in required:
                self.assertIn(field, step)
                self.assertEqual(step[field], raw[field])
            if "crossing_evidence" in raw:
                self.assertEqual(step["crossing_evidence"], raw["crossing_evidence"])
            else:
                self.assertNotIn("crossing_evidence", step)

        cases = ("generation", "plan_digest", "step_index", "direction", "start", "end",
                 "crossing", "crossing_evidence", "evidence", "kind")
        for field in cases:
            with self.subTest(field=field):
                def tamper(planned, field=field):
                    planned = copy.deepcopy(planned)
                    if field == "generation":
                        planned[field] = 999
                    elif field == "plan_digest":
                        planned[field] = "0" * 64
                    elif field == "step_index":
                        planned[field] = 999
                    elif field == "direction":
                        planned[field] = "up" if planned[field] != "up" else "down"
                    elif field in ("start", "end"):
                        planned[field] = dict(planned[field], x=planned[field]["x"] + 1)
                    elif field == "kind":
                        planned[field] = "tampered"
                    else:
                        planned[field] = {"tampered": True}
                    return planned

                world = FakeWorld(plans=(outbound, center, returned), strict_records=True,
                                  step_tamper=tamper)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "STALE_STEP")
                self.assertEqual([entry[0] for entry in world.actions],
                                 ["field_step", "fight", "advance", "advance", "step_once"])
                self.assertEqual(result["counts"]["route_steps"], 1)
                self.assertEqual(result["input_log"][-1], "step_once")


class NursePartyCorrectionTests(ResultAssertions, unittest.TestCase):
    def test_nurse_context_is_checked_before_and_after_the_counter_step(self):
        world = FakeWorld()

        def before_counter(sample):
            if world.mode == "nurse_ready" and world.nurse_up_calls == 0:
                sample["counter"]["terrain"] = 0
            return sample

        world.sample_edit = before_counter
        result, _classifier = run_world(world)
        self.assertBlocked(result, "NURSE_PROFILE_MISMATCH")
        self.assertEqual(result["counts"]["route_steps"], 10)
        self.assertEqual(result["counts"]["blocked_up_steps"], 0)
        self.assertNotIn("interact", [entry[0] for entry in world.actions])

        world = FakeWorld()

        def after_counter(sample):
            if world.mode == "nurse_ready" and world.nurse_up_calls > 0:
                sample["counter"]["terrain"] = 0
            return sample

        world.sample_edit = after_counter
        result, _classifier = run_world(world)
        self.assertBlocked(result, "NURSE_PROFILE_MISMATCH")
        self.assertEqual(result["counts"]["route_steps"], 10)
        self.assertEqual(result["counts"]["blocked_up_steps"], 1)
        self.assertEqual(result["counts"]["nurse_interactions"], 0)
        self.assertNotIn("interact", [entry[0] for entry in world.actions])

    def test_literal_pp_expectations_and_pp_up_above_three_are_rejected(self):
        self.assertEqual([wi.recompute_max_pp(35, up) for up in range(4)],
                         [35, 42, 49, 56])
        self.assertEqual([wi.recompute_max_pp(25, up) for up in range(4)],
                         [25, 30, 35, 40])
        for base in (35, 25):
            for up in (-1, 4, True):
                with self.subTest(base=base, up=up):
                    with self.assertRaises(ValueError):
                        wi.recompute_max_pp(base, up)

        def initial_over_three(sample):
            sample["party"][0]["pp_ups"][0] = 4
            return sample

        world = FakeWorld(sample_edit=initial_over_three)
        result, _classifier = run_world(world)
        self.assertBlocked(result, "PARTY_PP_MISMATCH")
        self.assertEqual(world.actions, [])

        world = FakeWorld()

        def healed_over_three(sample):
            if world.mode == "route_back" and sample["position"] == APPROACH:
                sample["party"][0]["pp_ups"][0] = 4
            return sample

        world.sample_edit = healed_over_three
        result, _classifier = run_world(world)
        self.assertBlocked(result, "PARTY_PP_MISMATCH")
        self.assertEqual(result["history"][-2:], [wi.NURSE, wi.BLOCKED])
        self.assertEqual(result["counts"]["route_steps"], 10)

    def test_coordinated_immutable_mutations_fail_even_when_internally_consistent(self):
        control = FakeWorld()
        result, _classifier = run_world(control)
        self.assertTrue(result["ok"], result)  # Current hp/pp may change; static evidence may not.

        for mutation in ("max_hp", "base_pp", "pp_ups"):
            with self.subTest(mutation=mutation):
                world = FakeWorld(ups=(0, 0, 0, 0))

                def coordinated(sample, mutation=mutation):
                    if world.mode == "route_back" and sample["position"] == APPROACH:
                        mon = sample["party"][0]
                        move = mon["moves"][0]
                        if mutation == "max_hp":
                            mon["max_hp"] += 1
                            mon["hp"] = mon["max_hp"]
                        elif mutation == "base_pp":
                            move["base_pp"] += 1
                            move["max_pp"] = wi.recompute_max_pp(
                                move["base_pp"], mon["pp_ups"][move["slot"]])
                            move["pp"] = move["max_pp"]
                        else:
                            mon["pp_ups"][move["slot"]] = 1
                            move["max_pp"] = wi.recompute_max_pp(
                                move["base_pp"], mon["pp_ups"][move["slot"]])
                            move["pp"] = move["max_pp"]
                    return sample

                world.sample_edit = coordinated
                result, _classifier = run_world(world)
                self.assertBlocked(result, "PARTY_IMMUTABLE_CHANGED")
                self.assertEqual(result["history"][-2:], [wi.NURSE, wi.BLOCKED])
                self.assertEqual(result["counts"]["route_steps"], 10)
                self.assertEqual(world.actions[-1][0], "advance")

    def test_every_battle_read_allows_current_hp_pp_but_not_identity_or_static_changes(self):
        world = FakeWorld()

        def current_only(sample):
            if world.mode == "battle_message":
                sample["party"][0]["hp"] -= 1
                sample["party"][0]["moves"][0]["pp"] -= 1
            return sample

        world.sample_edit = current_only
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)

        for mutation, code in (("identity", "PARTY_IDENTITY_CHANGED"),
                               ("static", "PARTY_IMMUTABLE_CHANGED")):
            with self.subTest(mutation=mutation):
                world = FakeWorld()

                def immutable(sample, mutation=mutation):
                    if world.mode == "battle_message":
                        mon = sample["party"][0]
                        if mutation == "identity":
                            mon["pid"] = "changed"
                        else:
                            move = mon["moves"][0]
                            move["base_pp"] += 1
                            move["max_pp"] = wi.recompute_max_pp(
                                move["base_pp"], mon["pp_ups"][move["slot"]])
                            move["pp"] = move["max_pp"]
                    return sample

                world.sample_edit = immutable
                result, _classifier = run_world(world)
                self.assertBlocked(result, code)
                self.assertActions(world, "step_once", "fight")
                self.assertEqual(world.fight_calls, 1)
                self.assertEqual(result["counts"]["route_steps"], 0)

    def test_one_shot_return_immutable_mutation_stops_before_more_route_input(self):
        world = FakeWorld()
        mutations = []

        def coordinated_return(sample):
            if world.mode in ("route_back", "done") and sample["position"] != APPROACH \
                    and not mutations:
                mutations.append(copy.deepcopy(sample["position"]))
                mon = sample["party"][0]
                mon["max_hp"] += 1
                mon["hp"] = mon["max_hp"]
            return sample

        world.sample_edit = coordinated_return
        result, _classifier = run_world(world)
        self.assertBlocked(result, "PARTY_IMMUTABLE_CHANGED")
        self.assertEqual(result["history"][-3:], [wi.VERIFY, wi.RETURN, wi.BLOCKED])
        self.assertEqual(result["counts"]["route_steps"], 11)
        self.assertEqual(len(mutations), 1)
        expected = (
            ["field_step", "fight", "advance", "advance"]
            + ["step_once"] * 10  # 3 outbound + 7 approach planned steps.
            + ["field_step"]  # One blocked nurse-counter input.
            + ["interact", "advance", "choose", "wait", "advance", "advance"]
            + ["step_once"]  # First return step; its confirming read detects the mutation.
        )
        self.assertEqual(result["input_log"], expected)
        self.assertEqual([entry[0] for entry in world.actions], expected)
        self.assertEqual(world.actions[-1][:2], ("step_once", "down"))
        self.assertEqual(world.actions[-1][2]["start"], APPROACH)


class SharedAdvanceCorrectionTests(ResultAssertions, unittest.TestCase):
    def test_zero_and_one_shared_cap_have_exact_battle_input_counts(self):
        world = FakeWorld()
        result, _classifier = run_world(world, {"max_advances": 0})
        self.assertBlocked(result, "ADVANCE_CAP")
        self.assertActions(world, "step_once", "fight")
        self.assertEqual(result["counts"]["advances"], 0)
        self.assertEqual(result["counts"]["battle_advances"], 0)
        self.assertEqual(result["counts"]["nurse_advances"], 0)

        world = FakeWorld()
        result, _classifier = run_world(world, {"max_advances": 1})
        self.assertBlocked(result, "ADVANCE_CAP")
        self.assertActions(world, "step_once", "fight", "advance")
        self.assertEqual(result["counts"]["advances"], 1)
        self.assertEqual(result["counts"]["battle_advances"], 1)
        self.assertEqual(result["counts"]["nurse_advances"], 0)
        self.assertEqual(result["counts"]["route_steps"], 0)

    def test_shared_cap_also_stops_nurse_at_the_exact_total(self):
        world = FakeWorld()
        result, _classifier = run_world(world, {"max_advances": 3})
        self.assertBlocked(result, "ADVANCE_CAP")
        self.assertEqual(result["counts"]["advances"], 3)
        self.assertEqual(result["counts"]["battle_advances"], 2)
        self.assertEqual(result["counts"]["nurse_advances"], 1)
        self.assertEqual(result["counts"]["yes"], 1)
        self.assertEqual(result["counts"]["route_steps"], 10)
        self.assertEqual(len([entry for entry in world.actions
                              if entry[0] == "advance"]), 3)
        self.assertEqual(world.actions[-1][0], "wait")


class FinalReturnEvidenceTests(ResultAssertions, unittest.TestCase):
    FINAL_KEY = (320, 1, 319, 0)

    def test_raw_final_return_flag_must_match_requested_leg(self):
        for index in range(3):
            expected = index == 2
            for mutation in ("missing", "wrong", "integer"):
                with self.subTest(index=index, mutation=mutation):
                    def edit(plan_index, plan, index=index, expected=expected,
                             mutation=mutation):
                        if plan_index == index:
                            if mutation == "missing":
                                plan.pop("final_return", None)
                            elif mutation == "wrong":
                                plan["final_return"] = not expected
                            else:
                                plan["final_return"] = int(expected)
                        return plan

                    world = FakeWorld(plan_edit=edit)
                    result, _classifier = run_world(world)
                    self.assertBlocked(result, "FINAL_RETURN_MISMATCH")
                    self.assertEqual(result["input_log"], [])
                    self.assertEqual(world.actions, [])
                    self.assertEqual(len(world.route_calls), index + 1)

    def test_raw_and_checkpoint_stage_downgrades_block_preflight(self):
        outbound_key = (319, 0, 320, 1)
        mutations = (
            "raw_missing", "raw_wrong", "consistent_downgrade",
            "checkpoint_missing", "checkpoint_wrong", "earlier_final", "outbound_final",
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                def edit(index, plan, mutation=mutation):
                    if mutation == "outbound_final":
                        if index == 0:
                            step = find_crossing(plan, outbound_key)
                            step["crossing"]["stage"] = "final_return"
                            step["crossing"]["arrival"]["checkpoint"]["stage"] = "final_return"
                        return plan
                    if index != 2:
                        return plan
                    if mutation == "earlier_final":
                        step = next(step for step in plan["steps"]
                                    if step["crossing"] is not None)
                        step["crossing"]["stage"] = "final_return"
                        step["crossing"]["arrival"]["checkpoint"]["stage"] = "final_return"
                        return plan
                    step = find_crossing(plan, self.FINAL_KEY)
                    crossing = step["crossing"]
                    checkpoint = crossing["arrival"]["checkpoint"]
                    if mutation == "raw_missing":
                        crossing.pop("stage", None)
                    elif mutation == "raw_wrong":
                        crossing["stage"] = "arrival"
                    elif mutation == "consistent_downgrade":
                        crossing["stage"] = "arrival"
                        checkpoint["stage"] = "arrival"
                    elif mutation == "checkpoint_missing":
                        checkpoint.pop("stage", None)
                    elif mutation == "checkpoint_wrong":
                        checkpoint["stage"] = "arrival"
                    return plan

                world = FakeWorld(plan_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "ARRIVAL_FACING_UNPROVEN")
                self.assertEqual(result["input_log"], [])
                self.assertEqual(world.actions, [])

    def test_fresh_final_stage_loss_blocks_before_trailing_local_input(self):
        baseline_world = FakeWorld(plans=make_final_local_plans())
        baseline, _classifier = run_world(baseline_world)
        self.assertTrue(baseline["ok"], baseline)
        expected_log = baseline["input_log"][:-1]
        self.assertEqual(len(expected_log), 31)

        for mutation in ("wrong", "missing"):
            with self.subTest(mutation=mutation):
                def edit(sample, mutation=mutation):
                    evidence = sample.get("arrival_facing")
                    if evidence and tuple(evidence.get("crossing_key") or ()) == self.FINAL_KEY:
                        if mutation == "wrong":
                            evidence["stage"] = "arrival"
                        else:
                            evidence.pop("stage", None)
                    return sample

                world = FakeWorld(plans=make_final_local_plans(), sample_edit=edit)
                result, _classifier = run_world(world)
                self.assertBlocked(result, "ARRIVAL_FACING_UNPROVEN")
                self.assertEqual(result["history"][-2:], [wi.RETURN, wi.BLOCKED])
                self.assertEqual(result["counts"]["route_steps"], 20)
                self.assertEqual(result["input_log"], expected_log)
                self.assertEqual([entry[0] for entry in world.actions], expected_log)
                self.assertEqual(world.actions[-1][2]["kind"], "crossing")

    def test_return_rechecks_raw_normalized_checkpoint_and_fresh_stage(self):
        for target in ("raw", "normalized", "checkpoint", "fresh"):
            with self.subTest(target=target):
                world = FakeWorld()
                action_counts = []

                def after_return_plan(machine, target=target):
                    action_counts.append(len(world.actions))
                    final = next(step for step in reversed(machine.plans[2])
                                 if step.get("crossing_evidence") is not None)
                    if target == "raw":
                        final["crossing"]["stage"] = "arrival"
                    elif target == "normalized":
                        final["crossing_evidence"]["stage"] = "arrival"
                    elif target == "checkpoint":
                        final["crossing"]["arrival"]["checkpoint"]["stage"] = "arrival"
                    else:
                        key = final["crossing_evidence"]["key"]
                        confirmation = machine.confirmed_arrival_samples[key]
                        confirmation["sample"]["arrival_facing"]["stage"] = "arrival"

                _machine, result, _classifier = run_machine(
                    world, after_return_plan=after_return_plan)
                self.assertBlocked(result, "ARRIVAL_FACING_UNPROVEN")
                self.assertEqual(result["history"][-2:], [wi.RETURN, wi.BLOCKED])
                self.assertEqual(len(action_counts), 1)
                self.assertEqual(len(world.actions), action_counts[0])

    def test_reused_adapter_a_to_b_downgrade_blocks_b_before_input(self):
        class ReusedPlans:
            def __init__(self, plans_a, plans_b):
                self.plans_a = plans_a
                self.plans_b = plans_b
                self.calls = 0

            def plan_route(self, _start, _goal):
                index = self.calls % 3
                plans = self.plans_a if self.calls < 3 else self.plans_b
                self.calls += 1
                return copy.deepcopy(plans[index])

        for mode in ("flag", "stage"):
            with self.subTest(mode=mode):
                plans_b = make_plans()
                start_b = pos(319, 749, 642, "right")
                return_b = pos(319, 749, 642, "left")
                first_b = plans_b[0]["steps"][0]
                first_b["start"] = copy.deepcopy(start_b)
                first_b["crossing"]["approach_tile"] = (749, 642)
                first_b["crossing"]["step_tile"] = (750, 642)
                final_b = find_crossing(plans_b[2], self.FINAL_KEY)
                final_b["end"] = copy.deepcopy(return_b)
                final_b["crossing"]["arrival"]["tile"] = (749, 642)
                if mode == "flag":
                    plans_b[2]["final_return"] = False
                else:
                    final_b["crossing"]["stage"] = "arrival"
                    final_b["crossing"]["arrival"]["checkpoint"]["stage"] = "arrival"

                world_a = FakeWorld()
                world_b = FakeWorld(plans=plans_b)
                world_b.position = copy.deepcopy(start_b)
                reused = ReusedPlans(world_a.plans, world_b.plans)
                world_a.plan_route = reused.plan_route
                world_b.plan_route = reused.plan_route

                result_a, _classifier = run_world(world_a)
                self.assertTrue(result_a["ok"], result_a)
                self.assertEqual(result_a["state"], wi.DONE)
                result_b, _classifier = run_world(world_b)
                expected = "FINAL_RETURN_MISMATCH" if mode == "flag" \
                    else "ARRIVAL_FACING_UNPROVEN"
                self.assertBlocked(result_b, expected)
                self.assertEqual(result_b["input_log"], [])
                self.assertEqual(world_b.actions, [])
                self.assertEqual(reused.calls, 6)


class IterationSafetyRegressionTests(ResultAssertions, unittest.TestCase):
    def test_verify_and_return_reads_require_healed_party(self):
        for state in (wi.VERIFY, wi.RETURN):
            for defect in ("hp", "pp", "status"):
                with self.subTest(state=state, defect=defect):
                    world = FakeWorld()
                    healthy = party(healed=True)
                    world.position = copy.deepcopy(APPROACH)
                    world.party = party(healed=True, defect=defect)
                    machine = wi._Machine(world.adapters, None)
                    machine.state = state
                    machine.original_identity = wi._validate_party(healthy, healed=True)
                    machine.original_static = wi._party_static(healthy)
                    with self.assertRaises(wi.IterationBlocked) as caught:
                        machine._read()
                    self.assertEqual(caught.exception.code, "HEAL_VERIFICATION_FAILED")
                    self.assertEqual(world.actions, [])

    def test_transient_return_regression_blocks_before_later_recovery(self):
        expectations = {
            "hp": (19, 56, 0),
            "pp": (20, 55, 0),
            "hp_pp": (19, 55, 0),
            "status": (20, 56, 1),
        }
        for defect, expected_sample in expectations.items():
            with self.subTest(defect=defect):
                world = FakeWorld()
                original_step = world.step_once
                original_read = world.atomic_read
                state = {"return_inputs": 0, "restored": False}
                seen = []

                def step_once(direction, planned):
                    result = original_step(direction, planned)
                    if world.mode == "route_back" or state["return_inputs"]:
                        state["return_inputs"] += 1
                        if state["return_inputs"] == 1:
                            mon = world.party[0]
                            if defect in ("hp", "hp_pp"):
                                mon["hp"] -= 1
                            if defect in ("pp", "hp_pp"):
                                mon["moves"][0]["pp"] -= 1
                            if defect == "status":
                                mon["status_raw"] = 1
                        elif state["return_inputs"] == 2:
                            world.party = party(healed=True)
                            state["restored"] = True
                    return result

                def atomic_read():
                    sample = original_read()
                    if state["return_inputs"] == 1:
                        mon = sample["party"][0]
                        seen.append((mon["hp"], mon["moves"][0]["pp"], mon["status_raw"]))
                    return sample

                world.step_once = step_once
                world.atomic_read = atomic_read
                result, _classifier = run_world(world)
                self.assertBlocked(result, "HEAL_VERIFICATION_FAILED")
                self.assertEqual(result["history"][-3:], [wi.VERIFY, wi.RETURN, wi.BLOCKED])
                self.assertEqual(seen, [expected_sample])
                self.assertEqual(state, {"return_inputs": 1, "restored": False})
                self.assertEqual(result["counts"]["route_steps"], 11)
                self.assertEqual(len(result["input_log"]), 22)
                self.assertEqual(result["input_log"][-1], "step_once")
                self.assertEqual(len(world.actions), 22)
                self.assertEqual(world.actions[-1][2]["start"], APPROACH)

    def test_immediate_final_without_fight_blocks_before_advance(self):
        world = FakeWorld()
        original_field = world.field_step

        def immediate_final(context):
            result = original_field(context)
            if context["kind"] == "grass" and world.battle_status in wi.BATTLE_STATUSES:
                world.mode = "battle_end"
                world.screen = screen("battle_end", "a", text=99)
                world.classification = final_result(1)
            return result

        world.field_step = immediate_final
        result, _classifier = run_world(world)
        self.assertBlocked(result, "FIGHT_REQUIRED")
        self.assertEqual(result["history"][-2:], [wi.BATTLE, wi.BLOCKED])
        self.assertEqual(result["counts"]["battle_turns"], 0)
        self.assertEqual(result["counts"]["advances"], 0)
        self.assertEqual(world.fight_calls, 0)
        self.assertEqual(result["input_log"], ["field_step"])
        self.assertEqual([entry[0] for entry in world.actions], ["field_step"])

    def test_pre_fight_message_advance_then_one_fight_can_finish(self):
        world = FakeWorld()
        original_field = world.field_step
        original_advance = world.advance

        def intro_encounter(context):
            result = original_field(context)
            if context["kind"] == "grass" and world.battle_status in wi.BATTLE_STATUSES:
                world.mode = "battle_intro"
                world.screen = screen("battle_message", "printing", text=-1)
                world.classification = pending_result()
            return result

        def advance():
            if world.mode == "battle_intro":
                world._record("advance")
                world.mode = "battle_action"
                world.screen = battle_action(world.party)
                world.classification = pending_result()
                return {"ok": True}
            return original_advance()

        world.field_step = intro_encounter
        world.advance = advance
        result, _classifier = run_world(world)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["state"], wi.DONE)
        self.assertEqual(result["counts"]["battle_turns"], 1)
        self.assertEqual(result["counts"]["battle_advances"], 3)
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual(result["input_log"][:5],
                         ["field_step", "advance", "fight", "advance", "advance"])

    def test_original_grass_timeout_repro_has_zero_count_and_log(self):
        world = FakeWorld()
        calls = {"count": 0}

        def clock():
            calls["count"] += 1
            return 601.0 if calls["count"] >= 9 else 0.0

        world.clock = clock
        result, _classifier = run_world(world)
        self.assertBlocked(result, "TIMEOUT")
        self.assertEqual(calls["count"], 9)
        self.assertEqual(result["counts"]["grass_steps"], 0)
        self.assertEqual(result["input_log"], [])
        self.assertEqual(world.actions, [])

    def run_timeout_before(self, world, input_index):
        machine = wi._Machine(world.adapters, None)
        original_before = machine._before_input

        def before_input():
            if len(machine.input_log) == input_index:
                world.now = 601.0
            original_before()

        machine._before_input = before_input
        with mock.patch.object(
                wi.g5battlekind, "classify_battle_kind",
                side_effect=lambda ram: copy.deepcopy(ram.classification)):
            return machine.run()

    def test_timeout_before_adapter_does_not_consume_action_counters(self):
        baseline, _classifier = run_world(FakeWorld())
        self.assertTrue(baseline["ok"], baseline)
        log = baseline["input_log"]
        self.assertEqual(len(log), 31)
        cases = (
            ("grass", 0, {"grass_steps": 0}),
            ("fight", 1, {"grass_steps": 1, "battle_turns": 0}),
            ("battle_advance", 2,
             {"battle_turns": 1, "advances": 0, "battle_advances": 0}),
            ("first_route", 4, {"advances": 2, "route_steps": 0}),
            ("second_route", 5, {"route_steps": 1}),
            ("nurse_counter", 14, {"route_steps": 10, "blocked_up_steps": 0}),
            ("interact", 15, {"blocked_up_steps": 1, "nurse_interactions": 0}),
            ("nurse_advance", 16, {"advances": 2, "nurse_advances": 0}),
            ("yes", 17, {"nurse_advances": 1, "yes": 0}),
            ("wait", 18, {"yes": 1, "wait_calls": 0, "wait_frames": 0}),
            ("return_route", 21,
             {"route_steps": 10, "advances": 5, "nurse_advances": 3}),
        )
        for name, input_index, expected_counts in cases:
            with self.subTest(action=name):
                world = FakeWorld()
                result = self.run_timeout_before(world, input_index)
                self.assertBlocked(result, "TIMEOUT")
                self.assertEqual(result["input_log"], log[:input_index])
                self.assertEqual([entry[0] for entry in world.actions], log[:input_index])
                self.assertEqual(len(world.actions), input_index)
                for counter, expected in expected_counts.items():
                    self.assertEqual(result["counts"][counter], expected, counter)

    def test_missing_field_adapter_does_not_consume_grass_attempt(self):
        world = FakeWorld()
        adapters = world.adapters
        adapters.pop("field_step")
        result = wi.run_iteration(adapters)
        self.assertBlocked(result, "INPUT_DISABLED")
        self.assertEqual(result["counts"]["grass_steps"], 0)
        self.assertEqual(result["input_log"], [])
        self.assertEqual(world.actions, [])

    def test_uncertain_adapter_exception_still_counts_one_attempt(self):
        world = FakeWorld()
        original_fight = world.fight

        def uncertain_fight(selector):
            original_fight(selector)
            raise RuntimeError("uncertain")

        world.fight = uncertain_fight
        result, _classifier = run_world(world)
        self.assertBlocked(result, "ADAPTER_ERROR")
        self.assertEqual(result["counts"]["battle_turns"], 1)
        self.assertEqual(result["input_log"], ["field_step", "fight"])
        self.assertEqual(world.fight_calls, 1)
        self.assertEqual(len(world.actions), 2)


if __name__ == "__main__":
    unittest.main()
