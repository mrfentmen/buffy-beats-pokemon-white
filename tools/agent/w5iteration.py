"""Offline-only, injected-adapter farm/battle/heal/return state machine.

This module has no default adapter and imports no game driver or legacy
automation.  Its atomic-sample contract is a testable interface, not proof
that a live RAM source can provide atomic paused snapshots.

``atomic_read()`` returns a fresh mapping with ``ram``, ``screen``, ``position``,
``party``, ``battle_status``, ``battle_id``, ``generation``, ``paused`` and
``teardown``.  ``paused`` must be True.  Active-battle ``battle_id`` is
``(effect, main, setup)``; field samples use None.  ``teardown`` is None except
on an attested exit, where it is ``{attested: True, battle_id: ..., generation:
...}`` for the just-finished battle.  Optional ``torn`` must be False.
A zone-crossing confirmation also needs ``arrival_facing`` evidence binding the
crossing key and its ``raw_initial`` or authorized ``post_script`` checkpoint.
These attestations are interface contracts, not live timing proof.  Zone-398
samples also carry ``arrival``, ``counter`` and ``nurse`` mappings so the fixed
live-observed profile is revalidated from fresh evidence.

``plan_route(start, goal)`` is a pure offline router.  It must use
w5nav.zone_path, g5graph.resolve_arrival and w5nav.plan_approaches, or an
independent equivalent with the same fail-closed evidence.  It returns
``{verified: True, final_return: <bool>, zone_path: [...], steps: [...]}``;
the raw flag must exactly match the requested leg.  Every complete planned
record retains ``kind``, ``generation``, ``plan_digest``, ``step_index``,
``direction``, ``start``, ``end``, ``crossing``, ``crossing_evidence`` and
``evidence`` while positions/evidence are normalized.  Zone crossings carry
source and destination raw ``exitDir`` fields, their full connect key, and an explicit
``arrival.facing_source``.  Raw crossings, planned checkpoints, and fresh
checkpoints carry ``stage``: ``arrival`` except for the final crossing of a
``final_return`` leg, which requires ``final_return`` at execution and DONE.
``raw_initial`` proves only the ROM-derived initial
facing, never final controller facing.  A ``post_script`` claim additionally
needs authorized script/timing evidence.  The only accepted zone paths are
319->320->397->398 and its reverse; local Center paths stay in zone 398.

Input adapters are ``step_once(direction, full_step)``, ``fight(move_selector)``,
``interact()``, ``advance()``, ``choose(entry)`` and ``wait(frames)``.  Optional
``field_step(context)`` is required for explicit grass/nurse_counter contexts.
Optional read-only ``resolve_pending(sample)`` resolves ARRIVAL_PENDING and is
never added to the input log.  ``clock()`` returns monotonic seconds.  Input results never prove outcomes;
each action requires one fresh atomic read.  Raw screen/result outcome integers
are deliberately ignored.  The local final marker only checks identity against
a fresh attested teardown; it is not retained outcome proof.
"""
from collections.abc import Mapping
from copy import deepcopy
import json
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import g5battlekind  # noqa: E402  (read-only classifier; no driver import)

PREFLIGHT = "PREFLIGHT"
GRASS = "GRASS"
BATTLE = "BATTLE"
CENTER = "CENTER"
NURSE = "NURSE"
VERIFY = "VERIFY"
RETURN = "RETURN"
DONE = "DONE"
BLOCKED = "BLOCKED"
STATES = (PREFLIGHT, GRASS, BATTLE, CENTER, NURSE, VERIFY, RETURN, DONE)

ADAPTER_NAMES = (
    "atomic_read", "plan_route", "step_once", "fight", "interact",
    "advance", "choose", "wait", "clock",
)
OPTIONAL_ADAPTER_NAMES = ("resolve_pending", "field_step")
DIRECTIONS = {
    "up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0),
}
ARRIVAL_STAGES = frozenset(("arrival", "final_return"))
# These are separate C paths.  Source approach uses the opposite player-dir
# mapping; destination raw-initial uses the direct ExitDirToDir mapping.
# Raw zero/unknown values are rejected here rather than taking the C default.
SOURCE_APPROACH_BY_EXIT_DIR = {1: "down", 2: "up", 3: "right", 4: "left"}
RAW_INITIAL_BY_EXIT_DIR = {1: "up", 2: "down", 3: "left", 4: "right"}
RAW_FACING_ORACLE = {
    (319, 0, 320, 1): ("right", "right"),
    (320, 0, 397, 5): ("right", "right"),
    (397, 0, 398, 0): ("up", "up"),
    (398, 0, 397, 0): ("down", "down"),
    (397, 5, 320, 0): ("left", "left"),
    (320, 1, 319, 0): ("left", "left"),
}
GRASS_ZONE = 319
CENTER_ZONE = 398
GRASS_TILES = ((748, 642), (749, 642))
INACTIVE_BATTLE_STATUS = 0
BATTLE_STATUSES = frozenset((0x2100, 0x2101))
OUTBOUND_ZONES = (319, 320, 397, 398)
RETURN_ZONES = (398, 397, 320, 319)
PENDING_BLOCKER = "final outcome has not been written by BTL_MAIN_JudgeResult"


def _active_status(status):
    return status in BATTLE_STATUSES


def _inactive_status(status):
    return status == INACTIVE_BATTLE_STATUS


def _choice_ready(screen):
    return (screen.get("busy") is False
            and screen.get("input_locked") is False
            and screen.get("input_enabled") is True
            and screen.get("choice_made") is False
            and type(screen.get("pending")) is int
            and screen["pending"] == -1)


# max_advances is shared by battle-message and nurse advances: their sum is <= 16.
CAP_LIMITS = {
    "max_grass_steps": 32,
    "max_battle_turns": 16,
    "max_battle_polls": 240,
    "max_route_steps": 300,
    "max_encounters": 1,
    "max_nurse_interactions": 1,
    "max_blocked_up_steps": 1,
    "max_yes": 1,
    "max_advances": 16,
    "max_nurse_polls": 32,
    "wait_frames": 30,
    "timeout_seconds": 600,
}
DEFAULT_CAPS = dict(CAP_LIMITS, max_battle_turns=8)

NURSE_PROFILE = {
    "zone": CENTER_ZONE,
    "arrival": (7, 19),
    "approach": (7, 12),
    "facing": "up",
    "counter": {"x": 7, "y": 11, "terrain": 0xD4, "blocked": True},
    "npc": {"zone": 398, "obj_id": 1, "event_id": 2100, "event_flag": 0,
            "script_id": 2100, "x": 7, "y": 10},
    "script_id": 2100,
}

_TRANSITIONS = {
    PREFLIGHT: frozenset((GRASS, BLOCKED)),
    GRASS: frozenset((BATTLE, BLOCKED)),
    BATTLE: frozenset((CENTER, BLOCKED)),
    CENTER: frozenset((NURSE, BLOCKED)),
    NURSE: frozenset((VERIFY, BLOCKED)),
    VERIFY: frozenset((RETURN, BLOCKED)),
    RETURN: frozenset((DONE, BLOCKED)),
    DONE: frozenset(),
    BLOCKED: frozenset(),
}

_MOVE_CACHE = None


class IterationBlocked(RuntimeError):
    """Stable terminal blocker."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _block(code, message):
    raise IterationBlocked(code, message)


def recompute_max_pp(base_pp, pp_up):
    """Return base PP plus 20% per Up; reject values outside 0..3."""
    if type(base_pp) is not int or base_pp <= 0:
        raise ValueError("base_pp must be a positive integer")
    if type(pp_up) is not int or not 0 <= pp_up <= 3:
        raise ValueError("pp_up must be an integer in 0..3")
    return base_pp + pp_up * base_pp * 20 // 100


def _move_rows():
    global _MOVE_CACHE
    if _MOVE_CACHE is None:
        try:
            with open(os.path.join(TOOLS, "gen5data.json"), encoding="utf-8") as handle:
                _MOVE_CACHE = json.load(handle)["moves"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            _block("MOVE_METADATA_UNAVAILABLE", str(exc))
    return _MOVE_CACHE


def _position(value, code="INVALID_POSITION"):
    if not isinstance(value, Mapping):
        _block(code, "position is not a mapping")
    if any(type(value.get(key)) is not int for key in ("zone", "x", "y", "height")):
        _block(code, "position zone/x/y/height are not decoded integers")
    if value["height"] != 0 or value.get("facing") not in DIRECTIONS:
        _block(code, "position height/facing is unsupported")
    return {key: value[key] for key in ("zone", "x", "y", "height", "facing")}


def _location(value):
    return tuple(value[key] for key in ("zone", "x", "y", "height"))


def _battle_id(value, allow_none=True):
    if value is None and allow_none:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        _block("INVALID_BATTLE_ID", "battle_id must be (effect, main, setup)")
    if any(type(part) is not int or part <= 0 for part in value):
        _block("INVALID_BATTLE_ID", "battle_id addresses must be positive integers")
    return tuple(value)


def _screen(value):
    if not isinstance(value, Mapping):
        _block("INVALID_SCREEN", "typed screen is not a mapping")
    kind = value.get("kind")
    awaiting = value.get("awaiting")
    if not isinstance(kind, str) or not kind or not (awaiting is None or isinstance(awaiting, str)):
        _block("INVALID_SCREEN", "typed screen kind/awaiting is invalid")
    if "shop" in kind.casefold() or value.get("shop") is True:
        _block("SHOP_INPUT_UNSUPPORTED", "shop input is outside this iteration")
    if "entries" in value and not isinstance(value["entries"], (list, tuple)):
        _block("INVALID_SCREEN", "screen entries are not a sequence")
    return value


def _confirmation_screen(value):
    """Deep-copy a screen for confirmation, ignoring only its raw outcome decoy."""
    confirmed = deepcopy(dict(value))
    confirmed.pop("outcome", None)
    return confirmed


def _is_level_up(screen):
    if "level" in str(screen.get("kind", "")).casefold() \
            or "level" in str(screen.get("context", "")).casefold() \
            or screen.get("level_up") is True or screen.get("levelup") is True:
        return True
    for entry in screen.get("entries") or ():
        if isinstance(entry, Mapping) and (
                "level" in str(entry.get("id", "")).casefold()
                or entry.get("level_up") is True):
            return True
    return False


def _failed_result(result):
    if isinstance(result, Mapping) and "ok" in result and result["ok"] is not True:
        return True
    return isinstance(result, (list, tuple)) and len(result) == 2 and result[0] is False


def _arrival_pending(result):
    return isinstance(result, Mapping) and result.get("ok") is None \
        and result.get("status") == "ARRIVAL_PENDING"


def _block_movement_failure(result, default="STEP_NOT_CONFIRMED"):
    if not _failed_result(result):
        return
    if isinstance(result, Mapping):
        status = result.get("status")
        if status in ("STALE_STEP", "STALE_GENERATION", "INPUT_DISABLED"):
            _block(status, "movement adapter rejected the planned input")
    _block(default, "movement input was not confirmed")


def _party_identity(party):
    identity = []
    for mon in party:
        if not isinstance(mon, Mapping):
            _block("PARTY_UNAVAILABLE", "party member is not decoded")
        pid, species = mon.get("pid"), mon.get("species_id")
        if pid is None or type(species) is not int or species <= 0:
            _block("PARTY_UNAVAILABLE", "party identity is not decoded")
        moves = mon.get("moves")
        if not isinstance(moves, (list, tuple)):
            _block("PARTY_UNAVAILABLE", "party moves are not decoded")
        move_identity = []
        for move in moves:
            if not isinstance(move, Mapping) or type(move.get("id")) is not int or move["id"] <= 0:
                _block("PARTY_UNAVAILABLE", "move identity is not decoded")
            slot = move.get("slot")
            if type(slot) is not int or not 0 <= slot <= 3:
                _block("PARTY_UNAVAILABLE", "move slot is not decoded")
            move_identity.append((slot, move["id"]))
        identity.append((pid, species, tuple(move_identity)))
    return tuple(identity)


def _party_static(party):
    """Immutable identity/max evidence; current hp and pp are deliberately excluded."""
    rows = []
    for mon in party:
        moves = tuple((move["slot"], move["id"], move["base_pp"], move["max_pp"])
                      for move in mon["moves"])
        rows.append((mon["pid"], mon["species_id"], mon["max_hp"],
                     tuple(mon["pp_ups"]), moves))
    return tuple(rows)


def _validate_party(party, original_identity=None, healed=False, starting=False,
                    original_static=None):
    if not isinstance(party, (list, tuple)) or not party:
        _block("PARTY_UNAVAILABLE", "a nonempty decoded party is required")
    identity = _party_identity(party)
    if original_identity is not None and identity != original_identity:
        _block("PARTY_IDENTITY_CHANGED", "party or move identity changed")
    for mon in party:
        hp, max_hp, status = mon.get("hp"), mon.get("max_hp"), mon.get("status_raw")
        if type(hp) is not int or type(max_hp) is not int or max_hp <= 0 or not 0 <= hp <= max_hp:
            _block("HEAL_VERIFICATION_FAILED" if healed else "PARTY_UNAVAILABLE",
                   "party HP is not decoded")
        if starting and hp == 0:
            _block("FAINT", "a party member starts fainted")
        if type(status) is not int:
            _block("PARTY_UNAVAILABLE", "raw status is not decoded")
        if (starting or healed) and status != 0:
            _block("STATUS_PRECONDITION" if starting else "HEAL_VERIFICATION_FAILED",
                   "raw status is not zero")
        if healed and hp != max_hp:
            _block("HEAL_VERIFICATION_FAILED", "party HP is not full")
        pp_ups = mon.get("pp_ups")
        if not isinstance(pp_ups, (list, tuple)) or len(pp_ups) != 4:
            _block("PARTY_UNAVAILABLE", "pp_ups are not decoded")
        if any(type(value) is not int or not 0 <= value <= 3 for value in pp_ups):
            _block("HEAL_VERIFICATION_FAILED" if healed else "PARTY_PP_MISMATCH",
                   "pp_ups must contain only integers in 0..3")
        for move in mon["moves"]:
            base_pp, pp, decoded_max = (move.get(key) for key in ("base_pp", "pp", "max_pp"))
            if type(base_pp) is not int or base_pp <= 0 or type(pp) is not int or pp < 0 \
                    or type(decoded_max) is not int:
                _block("HEAL_VERIFICATION_FAILED" if healed else "PARTY_UNAVAILABLE",
                       "move PP is not fully decoded")
            slot = move["slot"]
            expected = recompute_max_pp(base_pp, pp_ups[slot])
            if decoded_max != expected or pp > expected:
                _block("HEAL_VERIFICATION_FAILED" if healed else "PARTY_PP_MISMATCH",
                       "decoded max PP contradicts base_pp/pp_ups")
            if healed and pp != expected:
                _block("HEAL_VERIFICATION_FAILED", "move PP was not restored")
    if original_static is not None and _party_static(party) != original_static:
        _block("PARTY_IMMUTABLE_CHANGED",
               "max_hp or move base_pp/pp_ups/max_pp changed across healing")
    return identity


def _select_move(party):
    candidates = []
    moves = _move_rows()
    for index, move in enumerate(party[0].get("moves") or ()):
        move_id, pp = move.get("id"), move.get("pp")
        slot = move.get("slot", index)
        info = moves.get(str(move_id))
        if not isinstance(info, Mapping) or type(pp) is not int:
            continue
        power = info.get("power")
        if info.get("category") not in ("Physical", "Special") \
                or type(power) not in (int, float) or power <= 0 or pp < 8:
            continue
        if info.get("pp") != move.get("base_pp"):
            continue
        candidates.append((power, -slot, "move:%d" % slot, move_id, slot))
    if not candidates:
        _block("NO_DAMAGING_PP", "no damaging move with at least 8 PP is decoded")
    _power, _negative_slot, selector, move_id, selected_slot = max(candidates)
    return selector, move_id, selected_slot


def _crossing(value, step):
    if not isinstance(value, Mapping) or value.get("verified") is not True:
        _block("ROUTE_EVIDENCE_INVALID", "crossing is not verified")
    start, end = step["start"], step["end"]
    if value.get("source_zone") != start["zone"] \
            or type(value.get("connect_index")) is not int or value["connect_index"] < 0 \
            or value.get("target_zone") != end["zone"] \
            or type(value.get("target_exit")) is not int or value["target_exit"] < 0:
        _block("ROUTE_EVIDENCE_INVALID", "crossing source/target connect identity is invalid")
    key = (value["source_zone"], value["connect_index"],
           value["target_zone"], value["target_exit"])
    source_exit_dir = value.get("source_exit_dir")
    target_exit_dir = value.get("target_exit_dir")
    if type(source_exit_dir) is not int or source_exit_dir not in SOURCE_APPROACH_BY_EXIT_DIR \
            or type(target_exit_dir) is not int or target_exit_dir not in RAW_INITIAL_BY_EXIT_DIR:
        _block("RAW_EXIT_DIR_UNSUPPORTED", "raw source/destination exitDir must be in 1..4")
    approach_facing = SOURCE_APPROACH_BY_EXIT_DIR[source_exit_dir]
    raw_initial_facing = RAW_INITIAL_BY_EXIT_DIR[target_exit_dir]
    if RAW_FACING_ORACLE.get(key) != (approach_facing, raw_initial_facing):
        _block("FACING_ORACLE_MISMATCH",
               "raw source/destination facing paths contradict the six-record oracle")
    if value.get("approach_tile") != (start["x"], start["y"]) \
            or value.get("facing") != approach_facing \
            or step["direction"] != approach_facing:
        _block("ROUTE_EVIDENCE_INVALID", "crossing approach/facing contradicts the step")
    tile = value.get("step_tile")
    if not isinstance(tile, (list, tuple)) or len(tile) != 2 \
            or any(type(part) is not int for part in tile):
        _block("ROUTE_EVIDENCE_INVALID", "crossing step tile is not decoded")
    dx, dy = DIRECTIONS[step["direction"]]
    if tuple(tile) != (start["x"] + dx, start["y"] + dy):
        _block("ROUTE_EVIDENCE_INVALID", "crossing step_tile contradicts the direction delta")
    arrival = value.get("arrival")
    if not isinstance(arrival, Mapping) or arrival.get("kind") != "grid" \
            or arrival.get("height") != 0 or arrival.get("zone_id") != end["zone"] \
            or arrival.get("tile") != (end["x"], end["y"]):
        _block("ROUTE_EVIDENCE_INVALID", "crossing arrival tile/zone contradicts the step")
    # arrival.dir is only an optional duplicate of the raw destination byte;
    # it is never converted into, or used as, facing evidence.
    if "dir" in arrival and arrival["dir"] != target_exit_dir:
        _block("ROUTE_EVIDENCE_INVALID", "arrival.dir contradicts the raw destination record")
    stage = value.get("stage")
    if type(stage) is not str or stage not in ARRIVAL_STAGES:
        _block("ARRIVAL_FACING_UNPROVEN", "crossing stage must be arrival or final_return")
    facing_source = arrival.get("facing_source")
    script_timing = None
    if facing_source == "raw_initial":
        if arrival.get("facing") != raw_initial_facing \
                or end["facing"] != raw_initial_facing:
            _block("ROUTE_EVIDENCE_INVALID",
                   "raw-initial arrival/end facing contradicts the destination record")
    elif facing_source == "post_script":
        script_timing = arrival.get("script_timing")
        timing_key = (script_timing.get("crossing_key")
                      if isinstance(script_timing, Mapping) else None)
        if not isinstance(script_timing, Mapping) \
                or script_timing.get("authorized") is not True \
                or type(script_timing.get("script_id")) is not int \
                or script_timing["script_id"] < 0 \
                or script_timing.get("timing") != "after_field_init" \
                or not isinstance(timing_key, (list, tuple)) or tuple(timing_key) != key \
                or script_timing.get("expected_facing") not in DIRECTIONS:
            _block("ARRIVAL_FACING_UNPROVEN",
                   "post-script controller facing lacks authorized script/timing evidence")
        if arrival.get("facing") != script_timing["expected_facing"] \
                or end["facing"] != script_timing["expected_facing"]:
            _block("ROUTE_EVIDENCE_INVALID",
                   "post-script arrival/end facing contradicts its authorized evidence")
        script_timing = deepcopy(script_timing)
    else:
        _block("ARRIVAL_FACING_UNPROVEN",
               "arrival facing must be labelled raw_initial or authorized post_script")
    checkpoint = arrival.get("checkpoint")
    checkpoint_key = (checkpoint.get("crossing_key")
                      if isinstance(checkpoint, Mapping) else None)
    if not isinstance(checkpoint, Mapping) \
            or checkpoint.get("attested") is not True \
            or not isinstance(checkpoint_key, (list, tuple)) or tuple(checkpoint_key) != key \
            or checkpoint.get("source_exit_dir") != source_exit_dir \
            or checkpoint.get("target_exit_dir") != target_exit_dir \
            or checkpoint.get("stage") != stage \
            or checkpoint.get("checkpoint") != facing_source \
            or checkpoint.get("expected_facing") != arrival.get("facing") \
            or checkpoint.get("script_timing") != script_timing:
        _block("ARRIVAL_FACING_UNPROVEN",
               "planned checkpoint does not match crossing/stage/facing evidence")
    return {
        "key": key, "source_exit_dir": source_exit_dir,
        "target_exit_dir": target_exit_dir, "approach_facing": approach_facing,
        "raw_initial_facing": raw_initial_facing, "facing_source": facing_source,
        "script_timing": script_timing, "stage": stage,
    }


def _plan(value, start, goal, zones, final_return=False):
    if not isinstance(value, Mapping) or value.get("verified") is not True:
        _block("NO_ROUTE", "route is missing or not verified")
    if value.get("final_return") is not final_return:
        _block("FINAL_RETURN_MISMATCH", "raw plan final_return contradicts the requested leg")
    if tuple(value.get("zone_path") or ()) != zones:
        _block("NO_ROUTE", "route does not use the proven bidirectional zone path")
    raw_steps = value.get("steps")
    if not isinstance(raw_steps, (list, tuple)):
        _block("NO_ROUTE", "route has no decoded steps")
    steps = []
    zone_leg = 0
    for raw in raw_steps:
        if not isinstance(raw, Mapping) or raw.get("direction") not in DIRECTIONS:
            _block("ROUTE_EVIDENCE_INVALID", "route step direction is invalid")
        step = deepcopy(dict(raw))
        step["direction"] = raw["direction"]
        step["start"] = _position(raw.get("start"), "ROUTE_EVIDENCE_INVALID")
        step["end"] = _position(raw.get("end"), "ROUTE_EVIDENCE_INVALID")
        step["crossing"] = deepcopy(raw.get("crossing"))
        if step["start"]["zone"] != zones[zone_leg]:
            _block("ROUTE_ZONE_MISMATCH", "step starts outside the declared adjacent zone leg")
        if step["start"]["zone"] != step["end"]["zone"]:
            if zone_leg + 1 >= len(zones) or step["end"]["zone"] != zones[zone_leg + 1]:
                _block("ROUTE_ZONE_MISMATCH", "step skips or reverses the declared adjacent zone path")
            zone_leg += 1
        if step["start"]["zone"] == step["end"]["zone"]:
            if step["crossing"] is not None or step.get("crossing_evidence") is not None:
                _block("ROUTE_EVIDENCE_INVALID", "local step has unsupported crossing evidence")
            dx = step["end"]["x"] - step["start"]["x"]
            dy = step["end"]["y"] - step["start"]["y"]
            if (dx, dy) != DIRECTIONS[step["direction"]] \
                    or step["end"]["facing"] != step["direction"]:
                _block("ROUTE_EVIDENCE_INVALID",
                       "local completed walk must move one tile and face the request direction")
        else:
            step["crossing_evidence"] = _crossing(step["crossing"], step)
            step["crossing"] = deepcopy(step["crossing"])
        steps.append(step)
    if not steps or steps[0]["start"] != start:
        _block("NO_ROUTE", "route start does not match the decoded position")
    crossings = [step for step in steps if step.get("crossing_evidence") is not None]
    final_crossing = crossings[-1] if crossings else None
    if final_return:
        if _location(steps[-1]["end"]) != _location(goal):
            _block("NO_ROUTE", "final return location does not match the initial grass tile")
        if final_crossing is None:
            _block("ARRIVAL_FACING_UNPROVEN",
                   "final return needs a validated zone-crossing arrival record")
    elif steps[-1]["end"] != goal:
        _block("NO_ROUTE", "route endpoints do not match the decoded positions")
    for older, newer in zip(steps, steps[1:]):
        if older["end"] != newer["start"]:
            _block("ROUTE_EVIDENCE_INVALID", "route steps are not continuous")
    if zone_leg != len(zones) - 1:
        _block("ROUTE_ZONE_MISMATCH", "route does not traverse every declared adjacent zone leg")
    for step in crossings:
        expected_stage = "final_return" if step is final_crossing and final_return else "arrival"
        arrival = step["crossing"].get("arrival") or {}
        checkpoint = arrival.get("checkpoint")
        if step["crossing"].get("stage") != expected_stage \
                or step["crossing_evidence"].get("stage") != expected_stage \
                or not isinstance(checkpoint, Mapping) \
                or checkpoint.get("stage") != expected_stage:
            _block("ARRIVAL_FACING_UNPROVEN",
                   "crossing/checkpoint stage contradicts the requested route leg")
    return steps


class _Machine:
    def __init__(self, adapters, options):
        self.adapters = adapters
        self.options = options
        self.state = PREFLIGHT
        self.history = [PREFLIGHT]
        self.caps = None
        self.sample = None
        self.generation = None
        self.battle_id = None
        self.final = None
        self.teardown_complete = False
        self.original_identity = None
        self.original_static = None
        self.initial_position = None
        self.selector = None
        self.selected_move_id = None
        self.selected_slot = None
        self.plans = None
        self.confirmed_arrival_samples = {}
        self.started_at = None
        self.counts = {
            "grass_steps": 0, "battle_turns": 0, "battle_polls": 0,
            "battle_advances": 0, "advances": 0, "route_steps": 0, "encounters": 0,
            "nurse_interactions": 0, "blocked_up_steps": 0, "yes": 0,
            "nurse_advances": 0, "nurse_polls": 0, "wait_calls": 0,
            "wait_frames": 0,
        }
        self.input_log = []

    def _transition(self, new):
        if new not in _TRANSITIONS[self.state]:
            _block("INVALID_STATE_TRANSITION", "%s -> %s" % (self.state, new))
        self.state = new
        self.history.append(new)

    def _validate_adapters(self):
        if not isinstance(self.adapters, Mapping):
            _block("ADAPTER_MISSING", "adapters must be a mapping")
        missing = [name for name in ADAPTER_NAMES if not callable(self.adapters.get(name))]
        if missing:
            _block("ADAPTER_MISSING", "missing adapters: %s" % ", ".join(missing))
        allowed = set(ADAPTER_NAMES) | set(OPTIONAL_ADAPTER_NAMES)
        extra = set(self.adapters) - allowed
        if extra:
            _block("ADAPTER_UNSUPPORTED", "unsupported adapters: %s" % sorted(extra))

    def _validate_caps(self):
        if self.options is None:
            self.options = {}
        if not isinstance(self.options, Mapping):
            _block("INVALID_CONFIG", "options must be a mapping")
        unknown = set(self.options) - set(CAP_LIMITS)
        if unknown:
            _block("INVALID_CONFIG", "unknown options: %s" % sorted(unknown))
        caps = dict(DEFAULT_CAPS)
        caps.update(self.options)
        for name, limit in CAP_LIMITS.items():
            value = caps[name]
            minimum = 1 if name == "timeout_seconds" else 0
            if type(value) is not int or not minimum <= value <= limit:
                _block("INVALID_CONFIG", "%s must be in %d..%d" % (name, minimum, limit))
        self.caps = caps

    def _time(self):
        try:
            value = self.adapters["clock"]()
        except Exception as exc:
            _block("ADAPTER_ERROR", "clock: %s" % exc)
        if type(value) not in (int, float) or not math.isfinite(value):
            _block("CLOCK_INVALID", "clock did not return finite monotonic seconds")
        return float(value)

    def _start_timeout(self):
        if self.started_at is None:
            self.started_at = self._time()

    def _check_timeout(self):
        if self.started_at is None:
            self._start_timeout()
            return
        now = self._time()
        if now < self.started_at:
            _block("CLOCK_INVALID", "clock moved backwards")
        if now - self.started_at > self.caps["timeout_seconds"]:
            _block("TIMEOUT", "hard iteration timeout exceeded")

    def _before_input(self):
        self._check_timeout()

    def _teardown_matches(self, sample):
        attestation = sample.get("teardown")
        return bool(
            self.final is not None
            and _inactive_status(sample["battle_status"])
            and sample["battle_id"] is None
            and sample["screen"].get("kind") == "overworld"
            and isinstance(attestation, Mapping)
            and attestation.get("attested") is True
            and attestation.get("battle_id") == self.final["battle_id"]
            and attestation.get("generation") == self.final["generation"]
        )

    def _accept_identity(self, sample):
        generation = sample["generation"]
        if self.generation is None:
            self.generation = generation
        elif generation != self.generation:
            if self.state != BATTLE or self.teardown_complete \
                    or not self._teardown_matches(sample):
                _block("CHANGED_GENERATION", "generation changed outside the single attested teardown")
            self.generation = generation
        battle_id = sample["battle_id"]
        active = _active_status(sample["battle_status"])
        if active:
            if battle_id is None:
                _block("BATTLE_ID_MISSING", "active battle has no chain identity")
            if self.teardown_complete:
                _block("ENCOUNTER_CAP", "another battle appeared after attested teardown")
            if self.battle_id is None:
                if self.counts["encounters"] >= self.caps["max_encounters"]:
                    _block("ENCOUNTER_CAP", "only one wild encounter is allowed")
                if self.state not in (GRASS, BATTLE) or self.counts["encounters"] != 0:
                    _block("UNEXPECTED_ENCOUNTER", "battle RAM appeared outside grass")
                self.battle_id = battle_id
                self.counts["encounters"] += 1
            elif battle_id != self.battle_id:
                _block("CHANGED_CHAIN", "battle effect/main/setup identity changed")
        elif battle_id is not None:
            _block("TORN_SAMPLE", "inactive sample retains an active battle_id")
        elif self.battle_id is not None and not self.teardown_complete:
            if not self._teardown_matches(sample):
                _block("TEARDOWN_ATTESTATION_REQUIRED", "battle exit lacks matching attested teardown")
            self.teardown_complete = True

    def _read(self):
        try:
            raw = self.adapters["atomic_read"]()
        except Exception as exc:
            _block("ADAPTER_ERROR", "atomic_read: %s" % exc)
        self._check_timeout()
        required = ("ram", "screen", "position", "party", "battle_status", "battle_id",
                    "generation", "paused", "teardown")
        if not isinstance(raw, Mapping) or any(key not in raw for key in required):
            _block("ATOMIC_SAMPLE_INCOMPLETE", "atomic sample is missing required fields")
        if raw["paused"] is not True:
            _block("PAUSED_ATTESTATION_REQUIRED", "atomic sample is not attested paused")
        if raw.get("torn", False) is not False:
            _block("TORN_SAMPLE", "atomic sample is marked torn")
        if raw["ram"] is None or type(raw["battle_status"]) is not int \
                or type(raw["generation"]) is not int or raw["generation"] < 0:
            _block("ATOMIC_SAMPLE_INCOMPLETE", "ram/status/generation is invalid")
        if not _inactive_status(raw["battle_status"]) \
                and not _active_status(raw["battle_status"]):
            _block("BATTLE_STATUS_UNSUPPORTED",
                   "battle_status must be inactive 0, 0x2100, or 0x2101")
        sample = dict(raw)
        sample["screen"] = _screen(raw["screen"])
        sample["position"] = _position(raw["position"])
        sample["battle_id"] = _battle_id(raw["battle_id"])
        teardown = raw["teardown"]
        if teardown is not None:
            if not isinstance(teardown, Mapping) or teardown.get("attested") is not True:
                _block("TEARDOWN_ATTESTATION_REQUIRED", "teardown attestation is invalid")
            teardown = dict(teardown)
            teardown["battle_id"] = _battle_id(teardown.get("battle_id"), allow_none=False)
            if type(teardown.get("generation")) is not int or teardown["generation"] < 0:
                _block("TEARDOWN_ATTESTATION_REQUIRED", "teardown generation is invalid")
            sample["teardown"] = teardown
        self._accept_identity(sample)
        if self.original_identity is not None:
            _validate_party(sample["party"], self.original_identity,
                            healed=self.state in (VERIFY, RETURN),
                            original_static=self.original_static)
        return sample

    def _action(self, name, *args, screen_change=False, increments=None):
        self._before_input()
        before = _confirmation_screen(self.sample["screen"])
        self.input_log.append(name)
        try:
            result = self.adapters[name](*args)
        except Exception as exc:
            _block("ADAPTER_ERROR", "%s: %s" % (name, exc))
        finally:
            # Failed or uncertain attempts still consume caps; pre-input timeouts do not.
            for counter, amount in (increments or {}).items():
                self.counts[counter] += amount
        sample = self._read()
        if name not in ("step_once", "field_step") and isinstance(result, Mapping) \
                and "ok" in result and result["ok"] is not True:
            _block("INPUT_FAILED", "%s returned a failed result" % name)
        if screen_change and _confirmation_screen(sample["screen"]) == before:
            _block("INPUT_NOT_CONFIRMED", "%s left the screen unchanged" % name)
        self.sample = sample
        return result

    def _field_sample(self, sample):
        if not _inactive_status(sample["battle_status"]) or sample["battle_id"] is not None:
            _block("UNEXPECTED_ENCOUNTER", "field state requires inactive status 0 and no battle_id")
        if sample["screen"].get("kind") != "overworld":
            _block("EXPECTED_OVERWORLD", "expected overworld, got %s" % sample["screen"].get("kind"))
        if sample.get("teardown") is not None and not self._teardown_matches(sample):
            _block("TEARDOWN_ATTESTATION_REQUIRED", "unexpected teardown attestation")

    def _preflight(self):
        self.sample = self._read()
        self._field_sample(self.sample)
        start = self.sample["position"]
        if start["zone"] != GRASS_ZONE or (start["x"], start["y"]) not in GRASS_TILES:
            _block("INVALID_START", "iteration must start on a verified zone-319 grass tile")
        self.initial_position = start
        self.original_identity = _validate_party(
            self.sample["party"], starting=True)
        self.original_static = _party_static(self.sample["party"])
        self.selector, self.selected_move_id, self.selected_slot = _select_move(self.sample["party"])
        arrival = _position({"zone": 398, "x": 7, "y": 19, "height": 0, "facing": "up"})
        approach = _position({"zone": 398, "x": 7, "y": 12, "height": 0, "facing": "up"})
        requests = (
            (start, arrival, OUTBOUND_ZONES),
            (arrival, approach, (398,)),
            (approach, start, RETURN_ZONES),
        )
        plans = []
        for request_index, (start_point, goal, zones) in enumerate(requests):
            self._check_timeout()
            try:
                raw = self.adapters["plan_route"](deepcopy(start_point), deepcopy(goal))
            except Exception as exc:
                self._check_timeout()
                _block("ADAPTER_ERROR", "plan_route: %s" % exc)
            self._check_timeout()
            plans.append(_plan(raw, start_point, goal, zones,
                               final_return=request_index == 2))
        total = sum(len(plan) for plan in plans)
        if total > self.caps["max_route_steps"]:
            _block("ROUTE_STEP_CAP", "preflight route exceeds total route-step cap")
        self.plans = plans
        self._transition(GRASS)

    def _confirm_arrival_facing(self, step):
        evidence = step["crossing_evidence"]
        fresh = self.sample.get("arrival_facing")
        fresh_key = fresh.get("crossing_key") if isinstance(fresh, Mapping) else None
        if not isinstance(fresh, Mapping) or fresh.get("attested") is not True \
                or not isinstance(fresh_key, (list, tuple)) \
                or tuple(fresh_key) != evidence["key"] \
                or fresh.get("checkpoint") != evidence["facing_source"]:
            _block("ARRIVAL_FACING_UNPROVEN",
                   "fresh RAM lacks matching arrival checkpoint/timing evidence")
        if fresh.get("stage") != evidence.get("stage"):
            _block("ARRIVAL_FACING_UNPROVEN",
                   "fresh checkpoint stage contradicts the planned route leg")
        if evidence["facing_source"] == "raw_initial":
            if fresh.get("script_timing") is not None:
                _block("ARRIVAL_FACING_UNPROVEN",
                       "raw-initial checkpoint unexpectedly carries post-script evidence")
            expected = evidence["raw_initial_facing"]
        else:
            if fresh.get("script_timing") != evidence["script_timing"]:
                _block("ARRIVAL_FACING_UNPROVEN",
                       "post-script checkpoint evidence does not match the authorized plan")
            expected = evidence["script_timing"]["expected_facing"]
        if self.sample["position"]["facing"] != expected:
            _block("ROUTE_FACING_MISMATCH",
                   "fresh RAM facing contradicts the attested arrival checkpoint")

    def _validate_step_end(self, step):
        self._field_sample(self.sample)
        actual = self.sample["position"]
        if actual["zone"] != step["end"]["zone"]:
            _block("ROUTE_ZONE_MISMATCH", "fresh RAM zone contradicts the declared adjacent leg")
        if (actual["x"], actual["y"], actual["height"]) != \
                (step["end"]["x"], step["end"]["y"], step["end"]["height"]):
            _block("ROUTE_POSTCONDITION_FAILED", "fresh RAM tile did not confirm route step")
        if step.get("crossing_evidence") is None:
            if actual["facing"] != step["direction"] \
                    or actual["facing"] != step["end"]["facing"]:
                _block("ROUTE_FACING_MISMATCH",
                       "fresh RAM facing contradicts the completed local walk")
        else:
            self._confirm_arrival_facing(step)
            key = step["crossing_evidence"]["key"]
            self.confirmed_arrival_samples[key] = {
                "step": step, "sample": self.sample,
            }

    def _resolve_pending(self, step):
        if step.get("crossing_evidence") is None:
            _block("ARRIVAL_FACING_UNPROVEN", "local step returned an arrival-pending result")
        resolver = self.adapters.get("resolve_pending")
        if not callable(resolver):
            _block("ADAPTER_MISSING", "resolve_pending is required for ARRIVAL_PENDING")
        self._check_timeout()
        try:
            result = resolver(self.sample)
        except Exception as exc:
            _block("PENDING_RESOLUTION_FAILED", "resolve_pending: %s" % exc)
        self._check_timeout()
        if not isinstance(result, Mapping) or result.get("ok") is not True \
                or result.get("status") != "ARRIVAL_VERIFIED" \
                or result.get("input_sent") is not False:
            _block("PENDING_RESOLUTION_FAILED", "pending arrival was not resolved read-only")
        self.sample = self._read()
        self._validate_step_end(step)

    def _execute_plan(self, steps):
        for step in steps:
            self._field_sample(self.sample)
            if self.sample["position"] != step["start"]:
                _block("ROUTE_PRECONDITION_FAILED", "current position contradicts route step")
            if self.counts["route_steps"] >= self.caps["max_route_steps"]:
                _block("ROUTE_STEP_CAP", "total route-step cap exhausted")
            result = self._action("step_once", step["direction"], deepcopy(step),
                                  increments={"route_steps": 1})
            if _arrival_pending(result):
                self._resolve_pending(step)
                continue
            if _active_status(self.sample["battle_status"]):
                _block("UNEXPECTED_ENCOUNTER", "route step produced a battle")
            _block_movement_failure(result)
            self._validate_step_end(step)

    def _field_step(self, kind, position, direction, increments):
        adapter = self.adapters.get("field_step")
        if not callable(adapter):
            _block("INPUT_DISABLED", "field_step is required for grass/nurse_counter input")
        context = {"kind": kind, "position": deepcopy(position), "direction": direction}
        return self._action("field_step", context, increments=increments)

    def _counter_receipt(self, result):
        if isinstance(result, Mapping) and result.get("status") in ("STALE_STEP", "INPUT_DISABLED"):
            _block(result["status"], "nurse counter input was rejected")
        if not isinstance(result, Mapping) or result.get("input_sent") is not True:
            _block("INPUT_NOT_CONFIRMED", "nurse counter lacks an actual input receipt")
        if result.get("ok") is not True:
            _block("STEP_NOT_CONFIRMED", "nurse counter input failed")

    def _grass(self):
        while True:
            if _active_status(self.sample["battle_status"]):
                self._transition(BATTLE)
                return
            self._field_sample(self.sample)
            if self.counts["grass_steps"] >= self.caps["max_grass_steps"]:
                _block("NO_ENCOUNTER", "grass-step cap produced no encounter; do not retry")
            pos = self.sample["position"]
            if pos["zone"] != GRASS_ZONE or (pos["x"], pos["y"]) not in GRASS_TILES:
                _block("LEFT_GRASS", "grass step started outside verified tiles")
            direction = "right" if (pos["x"], pos["y"]) == GRASS_TILES[0] else "left"
            expected = dict(pos)
            expected["x"] = GRASS_TILES[1][0] if direction == "right" else GRASS_TILES[0][0]
            expected["facing"] = direction
            result = self._field_step("grass", pos, direction, {"grass_steps": 1})
            if _active_status(self.sample["battle_status"]):
                self._transition(BATTLE)
                return
            _block_movement_failure(result)
            self._field_sample(self.sample)
            if self.sample["position"] != expected:
                _block("STEP_NOT_CONFIRMED", "fresh RAM did not confirm grass movement")

    def _classify(self, sample):
        if not _active_status(sample["battle_status"]):
            _block("BATTLE_RAM_MISMATCH", "classifier requested without active battle RAM")
        if not str(sample["screen"].get("kind", "")).startswith("battle_"):
            _block("BATTLE_RAM_CONFLICT", "active battle RAM conflicts with typed screen")
        ram = sample["ram"]
        if not callable(getattr(ram, "bytes", None)):
            _block("BATTLE_EVIDENCE_ERROR", "battle ram has no bytes(address, size) reader")
        try:
            result = g5battlekind.classify_battle_kind(ram)
        except Exception as exc:
            _block("BATTLE_EVIDENCE_ERROR", "classifier: %s" % exc)
        if not isinstance(result, Mapping):
            _block("BATTLE_EVIDENCE_ERROR", "classifier result is not a mapping")
        identity = (result.get("effect_address"), result.get("main_address"),
                    result.get("setup_address"))
        if identity != sample["battle_id"]:
            _block("BATTLE_ID_MISMATCH", "classifier and atomic sample chain identities differ")
        expected_outcome_address = (sample["battle_id"][2]
                                    + g5battlekind.SETUP_OUTCOME_OFFSET)
        expected_main_address = (sample["battle_id"][1]
                                 + g5battlekind.MAIN_OUTCOME_OFFSET)
        if result.get("outcome_address") != expected_outcome_address \
                or result.get("main_outcome_address") != expected_main_address:
            _block("BATTLE_OUTCOME_ADDRESS_MISMATCH",
                   "outcome evidence addresses contradict the atomic battle_id")
        aliases = (result.get("kind"), result.get("result"), result.get("class"))
        if "trainer" in aliases:
            _block("TRAINER_BATTLE_UNSUPPORTED", "trainer battle is outside this iteration")
        if result.get("supported") is not True or any(alias != "wild" for alias in aliases):
            _block("BATTLE_UNSUPPORTED", "wild classifier aliases are missing or contradictory")
        if result.get("competitor") != 0 or result.get("rule") != 0 \
                or result.get("multi_mode") != 0:
            _block("DOUBLE_BATTLE_UNSUPPORTED", "only single local wild layout is supported")
        return result

    def _pending(self, result):
        if result.get("outcome_status") != "pending" or result.get("outcome") is not None \
                or result.get("outcome_name") is not None \
                or result.get("final_outcome") is not None \
                or result.get("final_outcome_name") is not None \
                or result.get("outcome_raw") is not None or result.get("blocker") is not None \
                or result.get("outcome_blocker") != PENDING_BLOCKER:
            _block("AMBIGUOUS_PENDING", "pending outcome evidence is missing or ambiguous")
        evidence = result.get("evidence")
        if not isinstance(evidence, Mapping) or evidence.get("outcome_branch") != "main" \
                or evidence.get("outcome_finality_handler") is not None:
            _block("AMBIGUOUS_PENDING", "pending outcome branch/finality evidence is ambiguous")

    def _final_outcome(self, result):
        if result.get("outcome_status") != "final":
            _block("AMBIGUOUS_FINAL", "final outcome status is missing")
        outcome = result.get("outcome")
        if type(outcome) is not int or not 0 <= outcome <= 6 \
                or result.get("final_outcome") != outcome \
                or result.get("setup_outcome") != outcome \
                or result.get("main_outcome") != outcome \
                or result.get("outcome_raw") != struct.pack("<I", outcome) \
                or result.get("outcome_blocker") is not None or result.get("blocker") is not None:
            _block("AMBIGUOUS_FINAL", "independent final outcome fields contradict each other")
        outcome_name = g5battlekind.OUTCOME_NAMES[outcome]
        if result.get("outcome_name") != outcome_name \
                or result.get("final_outcome_name") != outcome_name:
            _block("AMBIGUOUS_FINAL", "final outcome name aliases contradict the independent outcome")
        evidence = result.get("evidence")
        if not isinstance(evidence, Mapping) or evidence.get("outcome_branch") != "main":
            _block("AMBIGUOUS_FINAL", "final outcome is not on the normal main branch")
        handler = evidence.get("outcome_finality_handler")
        if handler not in g5battlekind.POST_JUDGE_RESULT_HANDLERS \
                or evidence.get("server_handler") != handler:
            _block("AMBIGUOUS_FINAL", "post-JudgeResult handler evidence is missing")
        if outcome == 1 and handler not in (
                g5battlekind.BTL_SERVER_STEP_SEND_WILD_WIN,
                g5battlekind.BTL_SERVER_STEP_WAIT_END):
            _block("AMBIGUOUS_FINAL", "victory lacks a wild-win post-JudgeResult handler")
        return outcome

    def _capture_final(self, result):
        outcome = self._final_outcome(result)
        if outcome != 1:
            _block("NON_VICTORY", "wild battle did not end in victory")
        if self.sample["screen"].get("awaiting") == "choice":
            _block("FINAL_ON_DECISION", "final outcome appeared on an active decision")
        if self.counts["battle_turns"] < 1:
            _block("FIGHT_REQUIRED", "wild victory requires at least one confirmed Fight")
        self.final = {
            "battle_id": self.sample["battle_id"],
            "generation": self.sample["generation"],
            "outcome": 1,
        }

    def _battle_move_pp(self):
        screen = self.sample["screen"]
        kind = screen.get("kind")
        if kind == "battle_move":
            matches = [entry for entry in screen.get("entries") or ()
                       if isinstance(entry, Mapping) and entry.get("id") == self.selector]
            if len(matches) != 1 or matches[0].get("enabled") is not True \
                    or matches[0].get("move_id") != self.selected_move_id:
                _block("BATTLE_INPUT_UNSUPPORTED", "selected move is not decoded and enabled")
            pp = matches[0].get("pp")
        else:
            mon = screen.get("current_pokemon")
            moves = mon.get("moves") if isinstance(mon, Mapping) else None
            if not isinstance(moves, (list, tuple)):
                _block("NO_DAMAGING_PP", "battle party moves are not decoded")
            matches = [move for move in moves if isinstance(move, Mapping)
                       and move.get("id") == self.selected_move_id
                       and move.get("slot") == self.selected_slot]
            if len(matches) != 1:
                _block("BATTLE_MOVE_IDENTITY_MISMATCH",
                       "selected battle move ID and slot are missing or reordered")
            pp = matches[0].get("pp")
        if type(pp) is not int or pp <= 0:
            _block("NO_DAMAGING_PP", "selected battle move has no usable PP")

    def _advance(self, phase):
        total = self.counts["battle_advances"] + self.counts["nurse_advances"]
        if total >= self.caps["max_advances"]:
            _block("ADVANCE_CAP", "shared battle/nurse advance cap exhausted")
        phase_counter = "battle_advances" if phase == "battle" else "nurse_advances"
        self._action("advance", screen_change=True,
                     increments={phase_counter: 1, "advances": 1})

    def _battle_decision(self, result):
        screen = self.sample["screen"]
        kind = screen.get("kind")
        if self.final is not None:
            _block("FINAL_ON_DECISION", "no fight input is allowed after final evidence")
        if self.counts["battle_turns"] >= self.caps["max_battle_turns"]:
            _block("BATTLE_TURN_CAP", "battle-turn cap exhausted")
        self._pending(result)
        evidence = result.get("evidence")
        if evidence.get("server_handler") != g5battlekind.BTL_SERVER_STEP_SELECT_COMMANDS:
            _block("BATTLE_INPUT_UNSUPPORTED", "battle decision lacks select-command handler evidence")
        if not _choice_ready(screen):
            _block("BATTLE_INPUT_UNSUPPORTED", "battle decision readiness fields are missing or not ready")
        if kind == "battle_action":
            matches = [entry for entry in screen.get("entries") or ()
                       if isinstance(entry, Mapping) and entry.get("id") == "battle:fight"]
            if len(matches) != 1 or matches[0].get("enabled") is not True:
                _block("BATTLE_INPUT_UNSUPPORTED", "Fight is not decoded and enabled")
        elif kind != "battle_move":
            _block("UNSUPPORTED_BATTLE_DECISION", "unsupported battle decision %s" % kind)
        self._battle_move_pp()
        self._action("fight", self.selector, screen_change=True,
                     increments={"battle_turns": 1})

    def _battle(self):
        while True:
            self.counts["battle_polls"] += 1
            if self.counts["battle_polls"] > self.caps["max_battle_polls"]:
                _block("BATTLE_POLL_CAP", "battle-poll cap exhausted")
            sample = self.sample
            for mon in sample["party"]:
                if not isinstance(mon, Mapping) or type(mon.get("hp")) is not int \
                        or type(mon.get("status_raw")) is not int:
                    _block("PARTY_UNAVAILABLE", "battle party HP/status is not decoded")
                if mon["hp"] == 0:
                    _block("FAINT", "a party member fainted")
                if mon["hp"] < 0:
                    _block("PARTY_UNAVAILABLE", "battle party HP is invalid")
                if mon["status_raw"] != 0:
                    _block("STATUS_PRECONDITION",
                           "status changed; affected-status healing is outside this narrow test")
            if _inactive_status(sample["battle_status"]):
                if not self._teardown_matches(sample) or not self.teardown_complete:
                    _block("BATTLE_EXIT_WITHOUT_FINAL", "battle exit lacks final attested teardown")
                return
            result = self._classify(sample)
            status = result.get("outcome_status")
            if self.final is not None:
                if status != "final" or self._final_outcome(result) != 1 \
                        or sample["battle_id"] != self.final["battle_id"] \
                        or sample["generation"] != self.final["generation"]:
                    _block("EVIDENCE_REGRESSION", "final evidence regressed or changed chain")
            elif status == "pending":
                self._pending(result)
            elif status == "final":
                self._capture_final(result)
            else:
                _block("AMBIGUOUS_FINAL", "outcome status is missing or unsupported")
            screen = sample["screen"]
            kind, awaiting = screen.get("kind"), screen.get("awaiting")
            if _is_level_up(screen):
                _block("LEVEL_UP_UNSUPPORTED", "level-up choices are outside this iteration")
            if kind not in ("battle_action", "battle_move", "battle_message", "battle_end"):
                _block("UNEXPECTED_BATTLE_SCREEN", "unexpected battle screen %s/%s" % (kind, awaiting))
            if awaiting == "animation":
                self._action("wait", self.caps["wait_frames"],
                             increments={"wait_calls": 1,
                                         "wait_frames": self.caps["wait_frames"]})
                continue
            if kind in ("battle_action", "battle_move") and awaiting == "choice":
                self._battle_decision(result)
                continue
            if kind in ("battle_message", "battle_end") and awaiting in ("printing", "a"):
                self._advance("battle")
                continue
            _block("UNEXPECTED_BATTLE_SCREEN", "unexpected battle wait state %s/%s" % (kind, awaiting))

    def _nurse_context(self, sample):
        expected_arrival = {"zone": 398, "x": 7, "y": 19, "height": 0, "facing": "up"}
        arrival = _position(sample.get("arrival"), "NURSE_PROFILE_MISMATCH")
        if arrival != expected_arrival:
            _block("NURSE_PROFILE_MISMATCH", "Center arrival is not (7,19)")
        counter = sample.get("counter")
        if not isinstance(counter, Mapping) or any((
                counter.get("zone") != 398, counter.get("x") != 7, counter.get("y") != 11,
                counter.get("height") != 0, counter.get("terrain") != 0xD4,
                counter.get("blocked") is not True)):
            _block("NURSE_PROFILE_MISMATCH", "blocked 0xD4 counter (7,11) was not revalidated")
        npc = sample.get("nurse")
        expected_npc = {"zone": 398, "obj_id": 1, "event_id": 2100, "event_flag": 0,
                        "script_id": 2100, "x": 7, "y": 10, "height": 0}
        if not isinstance(npc, Mapping) or any(npc.get(key) != value for key, value in expected_npc.items()):
            _block("NURSE_PROFILE_MISMATCH", "NPC obj_id/event/script/position changed")

    def _yes_entries(self, screen):
        entries = screen.get("entries")
        if not isinstance(entries, (list, tuple)) or len(entries) != 2 or screen.get("cursor") != 0:
            _block("MISSING_YES_PROMPT", "exact decoded YES/NO entries and cursor are required")
        expected = (("option:yes", "yes"), ("option:no", "no"))
        for entry, (entry_id, label) in zip(entries, expected):
            if not isinstance(entry, Mapping) or entry.get("id") != entry_id \
                    or str(entry.get("label", "")).casefold() != label \
                    or entry.get("enabled") is not True:
                _block("MISSING_YES_PROMPT", "exact decoded YES/NO entries are required")

    def _nurse(self):
        self._execute_plan(self.plans[1])
        self._field_sample(self.sample)
        approach = {"zone": 398, "x": 7, "y": 12, "height": 0, "facing": "up"}
        if self.sample["position"] != approach:
            _block("NURSE_PROFILE_MISMATCH", "nurse approach (7,12) facing up was not reached")
        self._nurse_context(self.sample)
        if self.counts["blocked_up_steps"] >= self.caps["max_blocked_up_steps"]:
            _block("BLOCKED_UP_STEP_CAP", "blocked counter-step cap exhausted")
        result = self._field_step("nurse_counter", self.sample["position"], "up",
                                  {"blocked_up_steps": 1})
        self._counter_receipt(result)
        self._field_sample(self.sample)
        if self.sample["position"] != approach:
            _block("COUNTER_NOT_BLOCKED", "counter step moved or changed facing")
        self._nurse_context(self.sample)
        if self.counts["nurse_interactions"] >= self.caps["max_nurse_interactions"]:
            _block("NURSE_INTERACTION_CAP", "nurse-interaction cap exhausted")
        self._action("interact", screen_change=True,
                     increments={"nurse_interactions": 1})
        while True:
            self.counts["nurse_polls"] += 1
            if self.counts["nurse_polls"] > self.caps["max_nurse_polls"]:
                _block("NURSE_POLL_CAP", "nurse-poll cap exhausted")
            sample = self.sample
            if sample["screen"].get("kind") == "overworld":
                self._field_sample(sample)
            if not _inactive_status(sample["battle_status"]) or sample["battle_id"] is not None:
                _block("UNEXPECTED_ENCOUNTER", "nurse interaction requires inactive status 0")
            if sample["position"] != approach:
                _block("NURSE_PROFILE_MISMATCH", "player left the nurse approach")
            self._nurse_context(sample)
            screen = sample["screen"]
            kind, awaiting = screen.get("kind"), screen.get("awaiting")
            if kind == "overworld":
                if self.counts["yes"] != 1:
                    _block("MISSING_YES_PROMPT", "nurse returned without exactly one YES")
                self._transition(VERIFY)
                return
            if screen.get("script_id") != 2100:
                _block("WRONG_NURSE_SCREEN", "nurse script 2100 was not decoded")
            if kind == "yes_no" and awaiting == "choice":
                if not _choice_ready(screen):
                    _block("NURSE_INPUT_NOT_READY", "YES readiness fields are missing or locked")
                if self.counts["yes"] >= self.caps["max_yes"]:
                    _block("YES_CAP", "only one YES is allowed")
                self._yes_entries(screen)
                self._action("choose", "option:yes", screen_change=True,
                             increments={"yes": 1})
                continue
            if kind == "dialogue" and awaiting in ("printing", "a"):
                self._advance("nurse")
                continue
            if kind in ("dialogue", "event", "yes_no") and awaiting == "animation":
                self._action("wait", self.caps["wait_frames"],
                             increments={"wait_calls": 1,
                                         "wait_frames": self.caps["wait_frames"]})
                continue
            _block("WRONG_NURSE_SCREEN", "unexpected nurse screen %s/%s" % (kind, awaiting))

    def _verify(self):
        self._field_sample(self.sample)
        if self.sample["position"] != {"zone": 398, "x": 7, "y": 12, "height": 0, "facing": "up"}:
            _block("NURSE_PROFILE_MISMATCH", "healing did not finish at the proven approach")
        _validate_party(self.sample["party"], self.original_identity, healed=True,
                        original_static=self.original_static)
        self._transition(RETURN)

    def _return(self):
        self._execute_plan(self.plans[2])
        self._field_sample(self.sample)
        if _location(self.sample["position"]) != _location(self.initial_position):
            _block("RETURN_POSTCONDITION_FAILED", "did not return to the initial grass tile/height")
        final_crossing = next((step for step in reversed(self.plans[2])
                               if step.get("crossing_evidence") is not None), None)
        if final_crossing is None:
            _block("ARRIVAL_FACING_UNPROVEN", "final return has no zone-crossing record")
        crossing = final_crossing["crossing"]
        arrival = crossing.get("arrival") or {}
        checkpoint = arrival.get("checkpoint")
        if crossing.get("stage") != "final_return" \
                or final_crossing["crossing_evidence"].get("stage") != "final_return" \
                or not isinstance(checkpoint, Mapping) \
                or checkpoint.get("stage") != "final_return":
            _block("ARRIVAL_FACING_UNPROVEN",
                   "final return crossing/checkpoint lost final_return stage")
        key = final_crossing["crossing_evidence"]["key"]
        confirmation = self.confirmed_arrival_samples.get(key)
        if confirmation is None or confirmation["step"] is not final_crossing:
            _block("ARRIVAL_FACING_UNPROVEN",
                   "final zone crossing was not confirmed during execution")
        arrival_sample = confirmation["sample"]
        if arrival_sample["position"] != final_crossing["end"]:
            _block("ARRIVAL_FACING_UNPROVEN",
                   "final crossing confirmation is not bound to its actual arrival sample")
        fresh = arrival_sample.get("arrival_facing")
        if not isinstance(fresh, Mapping) or fresh.get("stage") != "final_return":
            _block("ARRIVAL_FACING_UNPROVEN",
                   "final crossing fresh evidence lost final_return stage")
        _validate_party(self.sample["party"], self.original_identity, healed=True,
                        original_static=self.original_static)
        self._transition(DONE)

    def _result(self, ok, code=None, message=None):
        result = {
            "ok": ok,
            "state": self.state,
            "history": list(self.history),
            "counts": dict(self.counts),
            "caps": dict(self.caps or {}),
            "input_log": list(self.input_log),
        }
        if self.sample is not None:
            result["position"] = dict(self.sample["position"])
        if ok:
            return result
        result["blocker"] = code
        result["error"] = {"code": code, "message": message}
        return result

    def run(self):
        try:
            self._validate_adapters()
            self._validate_caps()
            self._start_timeout()
            self._preflight()
            self._grass()
            self._battle()
            self._transition(CENTER)
            self._execute_plan(self.plans[0])
            self._field_sample(self.sample)
            if self.sample["position"] != {"zone": 398, "x": 7, "y": 19, "height": 0, "facing": "up"}:
                _block("CENTER_POSTCONDITION_FAILED", "did not reach Center arrival (7,19)")
            self._nurse_context(self.sample)
            self._transition(NURSE)
            self._nurse()
            self._verify()
            self._return()
            return self._result(True)
        except IterationBlocked as exc:
            if self.state != BLOCKED:
                self.state = BLOCKED
                self.history.append(BLOCKED)
            return self._result(False, exc.code, str(exc))
        except Exception as exc:
            if self.state != BLOCKED:
                self.state = BLOCKED
                self.history.append(BLOCKED)
            return self._result(False, "ADAPTER_ERROR", "%s: %s" % (type(exc).__name__, exc))


def run_iteration(adapters, options=None):
    """Run one offline-contract iteration; missing adapters block before input."""
    return _Machine(adapters, options).run()
