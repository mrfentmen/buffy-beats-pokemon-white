"""One bounded, data-driven White farm -> wild battle -> Accumula heal iteration.

This module has no live driver and constructs no input adapter.  The caller
injects the following mapping; every input method must obey the cited public
contract and every RAM read must be fresh:

``current_state`` / ``fresh_ram``
    Callables returning ``{screen, position, team, battle_status}``.  ``screen``
    is a gen5ram typed screen, ``position`` a gen5ram position, ``team`` the
    gen5ram party list (including ``pp_ups``), and ``battle_status`` a fresh
    integer read of ``gen5ram.BATTLE_STATUS``.  Optional ``outcome``, ``storage``
    (w5data.storage_state shape), and ``event_work`` (g5events shape) are
    validated when supplied.  ``current_state`` may be the initial w5ram.state
    view without battle_status; every ``fresh_ram`` view must add the
    independent fresh battle-status read.
``routing.plan(start, goal)``
    Pure route preflight.  Return ``None`` for no route, or a list of verified
    w5ram.go_to targets.  A mapping may instead be ``{verified: True,
    targets: [...]}``.  Implement with w5nav.zone_path/connect evidence; never
    return a blind button script.  ``start`` and ``goal`` are position mappings;
    a goal with x/y also requires that tile.
``movement.go_to(target, max_steps)`` / ``movement.step(direction, ...)``
    w5ram.go_to and w5ram.step contracts.  Steps are always requested with
    ``attempts=1`` and a decoded ``start`` position.
``battle``
    ``{supported: True, is_wild: callable, fight: callable, run: callable}``.
    ``is_wild(snapshot)`` must return True only for a verified wild battle;
    missing/false classification stops before Fight/Run.  Fight receives a
    w5battle/w5ram move selector (``move:N``), and both return w5ram result
    mappings.  No target, bag, switch, capture, or retry is implied.
``nurse.interact(profile)``
    The only field interaction used for healing.  It receives NURSE_PROFILE,
    whose zone-398 counter approach, facing, and script are fixed here.
``dialogue.advance()`` / ``dialogue.choose(entry)``
    w5ram.advance_dialogue and w5ram.choose contracts.  The loop calls them
    only after the fresh typed screen permits that exact operation.
``wait(frames)`` (optional)
    Non-input delay used while a decoded animation is in progress.

The return value is a w5ram-shaped ``ok``/``error`` mapping.  Expected blockers
are terminal; no input method is called after one.  Bag, purchase, capture,
RAM writes, saves, and save states are deliberately outside this iteration.
"""
from collections.abc import Mapping
from copy import deepcopy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import gen5ram  # noqa: E402  (static move metadata only; no RAM read here)

GRASS_ZONE = 319
CENTER_ZONE = 398
GRASS_TILES = ((748, 642), (749, 642))
NURSE_PROFILE = {
    "zone": CENTER_ZONE,
    "approach": (7, 12),
    "facing": "up",
    "script_id": 2100,
}
BATTLE_STATUSES = frozenset((0x2100, 0x2101))
VICTORY_OUTCOME = 1
FLEE_OUTCOME = 3
FARM_AUTOMATION_DISABLED = "FARM_AUTOMATION_DISABLED"
_DISABLED_MESSAGE = "farm loop automation is disabled"
SHOP_INPUT_UNSUPPORTED = "SHOP_INPUT_UNSUPPORTED"
DIRECTIONS = frozenset(("up", "down", "left", "right"))

_DEFAULTS = {
    "grass_tiles": GRASS_TILES,
    "grass_directions": ("right", "left"),
    "max_grass_steps": 8,
    "max_battle_turns": 8,
    "max_battle_polls": 100,
    "max_dialogue_polls": 100,
    "max_route_steps": 150,
    "battle_command": "fight",
    "wait_frames": 1,
}


class LoopBlocked(RuntimeError):
    """A stable, terminal blocker with no implicit recovery action."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _block(code, message):
    raise LoopBlocked(code, message)


def _disabled_result():
    return {"ok": False, "blocker": FARM_AUTOMATION_DISABLED,
            "error": {"code": FARM_AUTOMATION_DISABLED,
                      "message": _DISABLED_MESSAGE}}


def _invoke(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except LoopBlocked:
        raise
    except Exception as exc:
        raise LoopBlocked("ADAPTER_ERROR", "%s: %s" % (type(exc).__name__, exc)) from exc


def _method(group, name, code="ADAPTER_MISSING"):
    fn = group.get(name) if isinstance(group, Mapping) else None
    if not callable(fn):
        _block(code, "missing adapter method %s" % name)
    return fn


def _options(overrides):
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, Mapping):
        _block("INVALID_CONFIG", "options must be a mapping")
    unknown = set(overrides) - set(_DEFAULTS)
    if unknown:
        _block("INVALID_CONFIG", "unknown options: %s" % sorted(unknown))
    cfg = dict(_DEFAULTS)
    cfg.update(overrides)
    for name in ("max_grass_steps", "max_battle_turns", "max_battle_polls",
                 "max_dialogue_polls", "max_route_steps"):
        if type(cfg[name]) is not int or cfg[name] < 1:
            _block("INVALID_CONFIG", "%s must be a positive integer" % name)
    if type(cfg["wait_frames"]) is not int or cfg["wait_frames"] < 0:
        _block("INVALID_CONFIG", "wait_frames must be a non-negative integer")
    if cfg["battle_command"] not in ("fight", "run"):
        _block("INVALID_CONFIG", "battle_command must be fight or run")
    directions = cfg["grass_directions"]
    if (not isinstance(directions, (list, tuple)) or not directions
            or any(direction not in DIRECTIONS for direction in directions)):
        _block("INVALID_CONFIG", "grass_directions must contain known directions")
    try:
        tiles = tuple((int(tile[0]), int(tile[1])) for tile in cfg["grass_tiles"])
    except (TypeError, ValueError, IndexError) as exc:
        raise LoopBlocked("INVALID_CONFIG", "grass_tiles must contain x/y pairs") from exc
    if not tiles or any(len(tile) != 2 for tile in cfg["grass_tiles"]):
        _block("INVALID_CONFIG", "grass_tiles must contain x/y pairs")
    cfg["grass_tiles"] = tiles
    cfg["grass_directions"] = tuple(directions)
    return cfg


def _validate_adapters(adapters):
    if not isinstance(adapters, Mapping):
        _block("ADAPTER_MISSING", "adapters must be a mapping")
    for name in ("current_state", "fresh_ram"):
        _method(adapters, name)
    routing = adapters.get("routing")
    movement = adapters.get("movement")
    battle = adapters.get("battle")
    nurse = adapters.get("nurse")
    dialogue = adapters.get("dialogue")
    _method(routing, "plan")
    _method(movement, "go_to")
    _method(movement, "step")
    if not isinstance(battle, Mapping) or battle.get("supported") is not True:
        _block("BATTLE_INPUT_UNSUPPORTED", "battle input is not explicitly supported")
    _method(battle, "is_wild", "BATTLE_INPUT_UNSUPPORTED")
    _method(battle, "fight", "BATTLE_INPUT_UNSUPPORTED")
    _method(battle, "run", "BATTLE_INPUT_UNSUPPORTED")
    _method(nurse, "interact", "NURSE_INPUT_UNSUPPORTED")
    if isinstance(nurse, Mapping) and "profile" in nurse and nurse["profile"] != NURSE_PROFILE:
        _block("NURSE_PROFILE_UNSUPPORTED", "only the proven zone-398 nurse profile is allowed")
    _method(dialogue, "advance", "DIALOGUE_INPUT_UNSUPPORTED")
    _method(dialogue, "choose", "DIALOGUE_INPUT_UNSUPPORTED")
    if "wait" in adapters and not callable(adapters["wait"]):
        _block("ADAPTER_MISSING", "wait must be callable")


def _is_shop(screen):
    kind = str(screen.get("kind", "")).lower()
    if "shop" in kind or screen.get("shop") is True:
        return True
    entries = screen.get("entries") or ()
    if not isinstance(entries, (list, tuple)):
        return False
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        if "shop" in str(entry.get("id", "")).lower():
            return True
        if str(entry.get("label", "")).strip().casefold() == "shop":
            return True
    return False


def _read(adapters, name, require_status=True):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before adapter reads.
    raw = _invoke(_method(adapters, name))
    if not isinstance(raw, Mapping):
        _block("INVALID_RAM_STATE", "%s did not return a mapping" % name)
    screen = raw.get("screen")
    if not isinstance(screen, Mapping):
        _block("INVALID_RAM_STATE", "%s has no typed screen" % name)
    status = raw.get("battle_status")
    if (require_status or status is not None) and type(status) is not int:
        _block("BATTLE_RAM_UNAVAILABLE", "%s has no fresh integer battle_status" % name)
    if _is_shop(screen):
        _block(SHOP_INPUT_UNSUPPORTED, "shop input is not implemented; no purchase was attempted")
    if "event_work" in raw:
        work = raw["event_work"]
        if not isinstance(work, Mapping) or work.get("valid") is not True:
            _block("EVENT_WORK_INVALID", "supplied EventWork evidence did not validate")
    return raw


def _fresh(adapters):
    return _read(adapters, "fresh_ram")


def _kind(snapshot):
    return snapshot["screen"].get("kind")


def _in_battle(snapshot):
    if snapshot.get("battle_status") in BATTLE_STATUSES:
        return True
    if str(_kind(snapshot) or "").startswith("battle_"):
        _block("BATTLE_RAM_MISMATCH", "battle screen lacks active battle RAM status")
    return False


def _position(snapshot):
    pos = snapshot.get("position")
    if pos is None:
        pos = snapshot.get("location")
    if not isinstance(pos, Mapping):
        _block("NO_POSITION", "decoded field position is required")
    if any(type(pos.get(key)) is not int for key in ("zone", "x", "y")):
        _block("NO_POSITION", "position zone/x/y are not decoded integers")
    if type(pos.get("height")) is not int:
        _block("NO_POSITION", "position height is not decoded")
    if pos["height"] != 0:
        _block("UNSUPPORTED_HEIGHT", "nonzero-height movement is not verified")
    return pos


def _overworld(snapshot):
    if _kind(snapshot) != "overworld":
        _block("EXPECTED_OVERWORLD", "expected overworld, got %s/%s" % (
            _kind(snapshot), snapshot["screen"].get("awaiting")))
    if snapshot.get("battle_status") in BATTLE_STATUSES:
        _block("BATTLE_RAM_CONFLICT", "overworld screen conflicts with active battle RAM")
    return _position(snapshot)


def _team(snapshot):
    team = snapshot.get("team", snapshot.get("party"))
    if not isinstance(team, (list, tuple)) or not team:
        _block("PARTY_UNAVAILABLE", "a nonempty decoded party is required")
    if any(not isinstance(mon, Mapping) for mon in team):
        _block("PARTY_UNAVAILABLE", "party contains an undecoded member")
    return team


def _outcome(snapshot):
    value = snapshot.get("outcome", snapshot["screen"].get("outcome"))
    if value is not None and type(value) is not int:
        _block("INVALID_OUTCOME", "battle outcome is not a raw integer")
    return value


def _checked_result(result):
    if not isinstance(result, Mapping) or result.get("ok") is not True:
        error = result.get("error") if isinstance(result, Mapping) else None
        if not isinstance(error, Mapping):
            error = {}
        code = error.get("code") or "INPUT_FAILED"
        message = error.get("message") or "adapter rejected the input"
        _block(str(code), str(message))
    return result


def _pause(adapters, cfg):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before reads, routing, or input.
    wait = adapters.get("wait")
    if wait is not None and cfg["wait_frames"]:
        _invoke(wait, cfg["wait_frames"])


def _step(adapters, direction, pos):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before reads, routing, or input.
    result = _invoke(_method(adapters["movement"], "step"), direction,
                     attempts=1, start=dict(pos))
    if not isinstance(result, (list, tuple)) or len(result) != 2 \
            or type(result[0]) is not bool:
        _block("INVALID_MOVEMENT_RESULT", "step must return (bool, position)")
    return result


def _at_goal(pos, goal):
    if pos.get("zone") != goal.get("zone"):
        return False
    return "x" not in goal or (pos.get("x"), pos.get("y")) == (goal["x"], goal["y"])


def _plan(adapters, start, goal):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before routing adapters.
    plan = _invoke(_method(adapters["routing"], "plan"), dict(start), dict(goal))
    if plan is None or plan is False:
        _block("NO_ROUTE", "no verified route from zone %s to zone %s" % (
            start.get("zone"), goal.get("zone")))
    if isinstance(plan, Mapping):
        if plan.get("verified") is not True:
            _block("NO_ROUTE", "route plan is not marked verified")
        targets = plan.get("targets")
    else:
        targets = plan
    if not isinstance(targets, (list, tuple)):
        _block("NO_ROUTE", "route plan has no target list")
    if not targets and not _at_goal(start, goal):
        _block("NO_ROUTE", "empty route does not reach its goal")
    if any(target is None or isinstance(target, bool) for target in targets):
        _block("NO_ROUTE", "route plan contains an invalid target")
    return tuple(targets)


def _follow(adapters, cfg, targets, goal):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before reads, routing, or input.
    snapshot = None
    for target in targets:
        result = _invoke(_method(adapters["movement"], "go_to"), target,
                         max_steps=cfg["max_route_steps"])
        _checked_result(result)
        snapshot = _fresh(adapters)
        _overworld(snapshot)
    if snapshot is None:
        snapshot = _fresh(adapters)
    pos = _overworld(snapshot)
    if not _at_goal(pos, goal):
        _block("ROUTE_POSTCONDITION_FAILED", "verified route did not reach %r" % (goal,))
    return snapshot


def _follow_goal(adapters, cfg, goal):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before reads, routing, or input.
    snapshot = _fresh(adapters)
    pos = _overworld(snapshot)
    targets = _plan(adapters, pos, goal)
    return _follow(adapters, cfg, targets, goal)


def _move_entries(snapshot):
    """Return typed move entries for overworld, action, or move screens."""
    screen = snapshot["screen"]
    kind = _kind(snapshot)
    if kind == "battle_move":
        entries = screen.get("entries")
        if not isinstance(entries, (list, tuple)):
            _block("BATTLE_INPUT_UNSUPPORTED", "move menu has no typed entries")
        return [entry for entry in entries if isinstance(entry, Mapping)
                and str(entry.get("id", "")).startswith("move:")]
    if kind == "battle_action":
        mon = screen.get("current_pokemon")
        if not isinstance(mon, Mapping):
            _block("BATTLE_INPUT_UNSUPPORTED", "action menu has no decoded current Pokémon")
        moves = mon.get("moves")
    elif kind == "overworld":
        moves = _team(snapshot)[0].get("moves")
    else:
        _block("UNSUPPORTED_BATTLE_DECISION", "unsupported battle decision: %s" % kind)
    if not isinstance(moves, (list, tuple)):
        _block("NO_DAMAGING_PP", "current Pokémon has no decoded moves")
    return [dict(move, id="move:%d" % index, move_id=move.get("id"), enabled=True)
            for index, move in enumerate(moves) if isinstance(move, Mapping)]


def _damaging_selector(snapshot):
    """Choose one enabled Physical/Special move with positive decoded PP."""
    candidates = []
    for entry in _move_entries(snapshot):
        move_id = entry.get("move_id")
        pp = entry.get("pp")
        if type(move_id) is not int or move_id <= 0 or type(pp) is not int or pp <= 0:
            continue
        if entry.get("enabled") is not True:
            continue
        info = gen5ram.MOVES.get(str(move_id))
        if not isinstance(info, Mapping) or info.get("category") not in ("Physical", "Special"):
            continue
        power = info.get("power")
        if type(power) not in (int, float):
            power = 0  # Fixed/variable-damage moves can have zero listed power.
        selector = entry.get("id")
        if not isinstance(selector, str) or not selector.startswith("move:"):
            _block("BATTLE_INPUT_UNSUPPORTED", "damaging move has no stable selector")
        candidates.append((power, selector))
    if not candidates:
        _block("NO_DAMAGING_PP", "no enabled damaging move with positive PP is available")
    return max(candidates, key=lambda candidate: candidate[0])[1]


def _require_action(screen, entry_id):
    entries = screen.get("entries")
    matches = [entry for entry in entries or () if isinstance(entry, Mapping)
               and entry.get("id") == entry_id]
    if len(matches) != 1 or matches[0].get("enabled") is not True:
        _block("BATTLE_INPUT_UNSUPPORTED", "battle action is not decoded and enabled: %s" % entry_id)


def _battle(adapters, cfg, initial):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before reads, routing, or input.
    if _invoke(_method(adapters["battle"], "is_wild"), initial) is not True:
        _block("NON_WILD_BATTLE_UNSUPPORTED", "wild battle classification was not verified")
    turns = 0
    last_command = None
    pending_screen = None
    snapshot = initial
    final_outcome = None
    for _poll in range(cfg["max_battle_polls"]):
        if snapshot is None:
            snapshot = _fresh(adapters)
        screen = snapshot["screen"]
        kind, awaiting = _kind(snapshot), screen.get("awaiting")
        active = _in_battle(snapshot)
        outcome = _outcome(snapshot)
        if pending_screen is not None:
            if screen == pending_screen:
                _block("BATTLE_INPUT_NOT_CONFIRMED", "battle screen did not change after one input")
            pending_screen = None
        if not active:
            if kind != "overworld":
                _block("UNEXPECTED_BATTLE_SCREEN", "battle RAM ended on %s/%s" % (kind, awaiting))
            if final_outcome is None:
                final_outcome = outcome
            if final_outcome is None:
                _block("BATTLE_OUTCOME_MISSING", "battle RAM ended without an outcome")
            won = (turns and last_command == "fight" and final_outcome == VICTORY_OUTCOME) or \
                  (turns and last_command == "run" and final_outcome == FLEE_OUTCOME)
            if not won:
                _block("UNEXPECTED_BATTLE_OUTCOME", "battle ended with outcome %r after %s" % (
                    final_outcome, last_command))
            return snapshot, final_outcome, turns
        if kind == "overworld":
            _block("BATTLE_RAM_CONFLICT", "active battle RAM conflicts with overworld screen")
        if not str(kind or "").startswith("battle_"):
            _block("UNEXPECTED_BATTLE_SCREEN", "unexpected battle screen %s/%s" % (kind, awaiting))
        if outcome is not None and final_outcome is None:
            final_outcome = outcome
        if awaiting == "choice":
            if final_outcome is not None:
                _block("BATTLE_OUTCOME_CONFLICT", "final outcome appeared on an active decision")
            if kind not in ("battle_action", "battle_move"):
                _block("UNSUPPORTED_BATTLE_DECISION", "unsupported battle decision: %s" % kind)
            if screen.get("busy") is True or screen.get("input_locked") is True \
                    or screen.get("input_enabled") is False \
                    or screen.get("pending", -1) != -1 or screen.get("choice_made") is True:
                _block("BATTLE_INPUT_UNSUPPORTED", "battle decision is not ready for input")
            if turns >= cfg["max_battle_turns"]:
                _block("BATTLE_TURN_BUDGET_EXHAUSTED", "battle turn budget exhausted")
            command = cfg["battle_command"]
            if command == "run":
                if kind != "battle_action":
                    _block("UNSUPPORTED_BATTLE_DECISION", "Run requires battle_action")
                _require_action(screen, "battle:run")
                result = _invoke(_method(adapters["battle"], "run"))
            else:
                if kind == "battle_action":
                    _require_action(screen, "battle:fight")
                selector = _damaging_selector(snapshot)
                result = _invoke(_method(adapters["battle"], "fight"), selector)
            _checked_result(result)
            result_outcome = _outcome(result)
            if result_outcome is not None:
                if final_outcome is not None and result_outcome != final_outcome:
                    _block("BATTLE_OUTCOME_CONFLICT", "conflicting final battle outcomes")
                final_outcome = result_outcome
            turns += 1
            last_command = command
            pending_screen = deepcopy(screen)
            snapshot = None
            continue
        if kind in ("battle_message", "battle_end", "battle_level_up") \
                and awaiting in ("printing", "a"):
            result = _invoke(_method(adapters["dialogue"], "advance"))
            _checked_result(result)
            pending_screen = deepcopy(screen)
            snapshot = None
            continue
        if awaiting != "animation":
            _block("UNEXPECTED_BATTLE_SCREEN", "unexpected battle wait state %s/%s" % (kind, awaiting))
        _pause(adapters, cfg)
        snapshot = None
    _block("BATTLE_POLL_BUDGET_EXHAUSTED", "battle polling budget exhausted")

def _grass(adapters, cfg):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before reads, routing, or input.
    directions = cfg["grass_directions"]
    tiles = cfg["grass_tiles"]
    for index in range(cfg["max_grass_steps"]):
        pos = _overworld(_fresh(adapters))
        if pos["zone"] != GRASS_ZONE or (pos["x"], pos["y"]) not in tiles:
            _block("LEFT_GRASS", "grass step started outside the verified grass tiles")
        direction = directions[index % len(directions)]
        moved, _reported = _step(adapters, direction, pos)
        after = _fresh(adapters)
        # RAM, not moved=False or a missing position, is the encounter signal.
        if _in_battle(after):
            return after, index + 1
        pos_after = _overworld(after)
        if not moved:
            _block("GRASS_STEP_FAILED", "grass step failed without battle RAM; no retry")
        if (pos_after["zone"], pos_after["x"], pos_after["y"]) == \
                (pos["zone"], pos["x"], pos["y"]):
            _block("STEP_NOT_VERIFIED", "movement adapter claimed a step without RAM movement")
        if pos_after["zone"] != GRASS_ZONE or (pos_after["x"], pos_after["y"]) not in tiles:
            _block("LEFT_GRASS", "grass step left the verified grass tiles")
    _block("NO_ENCOUNTER", "bounded grass steps produced no battle-RAM encounter")


def _script_id(snapshot):
    value = snapshot.get("script_id", snapshot["screen"].get("script_id"))
    if type(value) is not int or value != NURSE_PROFILE["script_id"]:
        _block("WRONG_NURSE_SCREEN", "nurse script 2100 was not decoded")
    return value


def _yes_no(screen):
    entries = screen.get("entries")
    if not isinstance(entries, (list, tuple)) or len(entries) != 2:
        return False
    if any(not isinstance(entry, Mapping) or not isinstance(entry.get("id"), str)
           for entry in entries):
        return False
    by_id = {entry.get("id"): entry for entry in entries}
    yes, no = by_id.get("option:yes"), by_id.get("option:no")
    return (yes is not None and no is not None
            and str(yes.get("label", "")).casefold() == "yes"
            and str(no.get("label", "")).casefold() == "no"
            and yes.get("enabled", True) is True and no.get("enabled", True) is True)


def _same_party(before, after):
    if len(before) != len(after):
        _block("HEAL_VERIFICATION_FAILED", "party count changed during healing")
    for index, (old, new) in enumerate(zip(before, after)):
        for key in ("pid", "species_id"):
            if old.get(key) is not None or new.get(key) is not None:
                if old.get(key) != new.get(key):
                    _block("HEAL_VERIFICATION_FAILED", "party identity changed at slot %d" % index)


def _verify_healed(snapshot, original_team, center=True):
    pos = _overworld(snapshot)
    if center and pos["zone"] != CENTER_ZONE:
        _block("HEAL_VERIFICATION_FAILED", "healing was not verified in zone 398")
    team = _team(snapshot)
    _same_party(original_team, team)
    for index, mon in enumerate(team):
        hp, max_hp = mon.get("hp"), mon.get("max_hp")
        if type(hp) is not int or type(max_hp) is not int or max_hp <= 0 or hp != max_hp:
            _block("HEAL_VERIFICATION_FAILED", "party member %d HP is not full" % index)
        if type(mon.get("status_raw")) is not int or mon["status_raw"] != 0:
            _block("HEAL_VERIFICATION_FAILED", "party member %d raw status is not zero" % index)
        moves = mon.get("moves")
        pp_ups = mon.get("pp_ups")
        if not isinstance(moves, (list, tuple)) or not moves:
            _block("HEAL_VERIFICATION_FAILED", "party member %d has no decoded moves" % index)
        if not isinstance(pp_ups, (list, tuple)):
            _block("HEAL_VERIFICATION_FAILED", "party member %d has no PP-Up bytes" % index)
        for move_index, move in enumerate(moves):
            if not isinstance(move, Mapping):
                _block("HEAL_VERIFICATION_FAILED", "party member %d has an undecoded move" % index)
            move_id = move.get("id")
            pp, max_pp = move.get("pp"), move.get("max_pp")
            slot = move.get("slot", move_index)
            if type(move_id) is not int or move_id <= 0 or type(slot) is not int \
                    or not 0 <= slot < len(pp_ups):
                _block("HEAL_VERIFICATION_FAILED", "move PP-Up slot is not decoded")
            info = gen5ram.MOVES.get(str(move_id))
            base_pp = move.get("base_pp", info.get("pp") if isinstance(info, Mapping) else None)
            if type(base_pp) is not int or base_pp <= 0 or type(pp_ups[slot]) is not int \
                    or not 0 <= pp_ups[slot] <= 255:
                _block("HEAL_VERIFICATION_FAILED", "move base PP/PP-Up data is unavailable")
            expected = base_pp + min(pp_ups[slot], 3) * base_pp * 20 // 100
            if type(pp) is not int or type(max_pp) is not int \
                    or max_pp != expected or pp != expected:
                _block("HEAL_VERIFICATION_FAILED",
                       "party member %d move %d is not at PP-Up-aware max PP" % (index, move_index))
    storage = snapshot.get("storage")
    if storage is not None:
        party = storage.get("party") if isinstance(storage, Mapping) else None
        slots = party.get("slots") if isinstance(party, Mapping) else None
        if not isinstance(party, Mapping) or party.get("count") != len(team) \
                or not isinstance(slots, (list, tuple)) or len(slots) < len(team):
            _block("HEAL_VERIFICATION_FAILED", "storage party count does not match decoded team")
        for index, mon in enumerate(team):
            stats = slots[index].get("party_stats") if isinstance(slots[index], Mapping) else None
            if not isinstance(stats, Mapping) or any(stats.get(key) != mon.get(key)
                    for key in ("hp", "max_hp", "status_raw")):
                _block("HEAL_VERIFICATION_FAILED", "storage and team healing evidence disagree")
    return team


def _nurse_heal(adapters, cfg, original_team):
    _block(FARM_AUTOMATION_DISABLED, _DISABLED_MESSAGE)  # Before reads, routing, or input.
    # The counter is blocked, so a non-moving facing step is expected.  Fresh
    # RAM must nevertheless prove the exact tile and facing before A.
    start = _overworld(_fresh(adapters))
    if (start["zone"], start["x"], start["y"]) != \
            (CENTER_ZONE, *NURSE_PROFILE["approach"]):
        _block("NURSE_COUNTER_NOT_VERIFIED", "not at the proven zone-398 counter approach")
    _step(adapters, NURSE_PROFILE["facing"], start)
    snapshot = _fresh(adapters)
    if _in_battle(snapshot) or _kind(snapshot) != "overworld":
        _block("WRONG_NURSE_SCREEN", "counter facing produced an unexpected screen")
    pos = _position(snapshot)
    if (pos["zone"], pos["x"], pos["y"], pos.get("facing")) != \
            (CENTER_ZONE, *NURSE_PROFILE["approach"], NURSE_PROFILE["facing"]):
        _block("NURSE_COUNTER_NOT_VERIFIED", "counter tile/facing was not preserved")
    result = _invoke(_method(adapters["nurse"], "interact"), dict(NURSE_PROFILE))
    _checked_result(result)
    answered = False
    pending_screen = None
    snapshot = None
    for _poll in range(cfg["max_dialogue_polls"]):
        if snapshot is None:
            snapshot = _fresh(adapters)
        screen = snapshot["screen"]
        kind, awaiting = _kind(snapshot), screen.get("awaiting")
        if pending_screen is not None:
            if screen == pending_screen:
                _block("NURSE_INPUT_NOT_CONFIRMED", "nurse screen did not change after one input")
            pending_screen = None
        if kind == "overworld":
            if not answered:
                _block("MISSING_YES_PROMPT", "nurse returned to overworld without a decoded YES prompt")
            _verify_healed(snapshot, original_team)
            return snapshot
        _script_id(snapshot)
        if kind == "yes_no":
            if answered:
                _block("WRONG_NURSE_SCREEN", "nurse offered a second YES/NO prompt")
            if awaiting == "animation":
                _pause(adapters, cfg)
                snapshot = None
                continue
            if awaiting != "choice":
                _block("WRONG_NURSE_SCREEN", "unexpected YES/NO wait state %s" % awaiting)
            if not _yes_no(screen):
                _block("MISSING_YES_PROMPT", "YES/NO entries were not fully decoded")
            result = _invoke(_method(adapters["dialogue"], "choose"), "option:yes")
            _checked_result(result)
            answered = True
            pending_screen = deepcopy(screen)
            snapshot = None
            continue
        if kind == "dialogue" and awaiting in ("printing", "a"):
            result = _invoke(_method(adapters["dialogue"], "advance"))
            _checked_result(result)
            pending_screen = deepcopy(screen)
            snapshot = None
            continue
        if kind in ("dialogue", "event") and awaiting == "animation":
            _pause(adapters, cfg)
            snapshot = None
            continue
        _block("WRONG_NURSE_SCREEN", "unexpected nurse screen %s/%s" % (kind, awaiting))
    _block("NURSE_DIALOGUE_BUDGET_EXHAUSTED", "nurse dialogue polling budget exhausted")


def run_iteration(adapters, options=None):
    """Return the stable disabled blocker without inspecting the adapters."""
    return _disabled_result()
