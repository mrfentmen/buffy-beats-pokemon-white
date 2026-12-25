"""Read-only event-ID, EventWork-defeat, and battle-gate evidence mapping.

Constants are transcribed from ``g5events``, ``g5battlekind``, matched C via
``g5trainerdata``, or the offline ROM golden tests in ``test_g5encounters.py``.
BattleSetupParam.rule is distinct from the FIELD_ENCOUNT selector named
``field_rule``; local rule/multiMode/slot gates are shared with
``g5trainerdata``. No emulator, live RAM, input, OCR, network, or save write is
used. A trainer-defeat clear -> set
transition has never been observed live: it is always BLOCKED with
``observed=False`` and ``transition_proven=False``, never proven. Unknown event
IDs and unsupported battle layouts fail closed. Only caller-supplied local
evidence (event-work bytes and decoded battle fields) is read.
"""
from dataclasses import dataclass
from typing import Any, Dict, Optional

import g5battlekind
import g5events
import g5trainerdata

SUPPORTED = "supported"
UNSUPPORTED = "unsupported"
BLOCKED = "blocked"
UNKNOWN = "unknown"

NON_TRAINER_EVENT_ID = 0xFFFF
NULL_TRAINER_EVENT_IDS = (3000, 5000)
EVENT_ID_MAX = 0xFFFF

# Offline ROM golden evidence, not live observation.
KNOWN_EVENT_IDS = {
    3001: "Zone 319 Route 2 trainer-eye: range 4, facing down, defeatFlag 1421.",
    3015: "Zone 321 scripted trainer: range 0, trainerId 15.",
    3418: "Zone 153 non-eye scripted: normalized event type 10.",
    6: "Zone 33 non-trainer eventId; unsupported golden.",
}


@dataclass(frozen=True)
class EventIdInfo:
    """Typed, immutable classification of one event ID."""

    event_id: Optional[int]
    trainer_id: Optional[int]
    defeat_flag: Optional[int]
    status: str
    evidence: str
    blocker: Optional[str] = None
    note: Optional[str] = None


def event_id_info(event_id: Any) -> EventIdInfo:
    """Map a supported trainer-eye event ID; unknown IDs fail closed."""
    note = KNOWN_EVENT_IDS.get(event_id) if type(event_id) is int else None
    if type(event_id) is not int or not 0 <= event_id <= EVENT_ID_MAX:
        return EventIdInfo(None, None, None, UNSUPPORTED, "u16 eventId gate",
                           "eventId must be an int in 0..0xFFFF", note)
    if event_id == NON_TRAINER_EVENT_ID:
        return EventIdInfo(event_id, None, None, UNSUPPORTED,
                           "g5events.trainer_id_from_event sentinel",
                           "0xFFFF is the non-trainer sentinel", note)
    mapped = g5events.trainer_id_from_event(event_id)
    if not mapped["valid"]:
        return EventIdInfo(event_id, None, None, UNSUPPORTED,
                           "g5events.trainer_id_from_event",
                           "eventId is outside the proven trainer range", note)
    trainer_id = mapped["value"]
    defeat_flag = trainer_id + g5events.DEFEAT_FLAG_BASE
    if trainer_id < g5events.TRAINER_ID_MIN:
        return EventIdInfo(event_id, trainer_id, defeat_flag, UNSUPPORTED,
                           "g5events.TRAINER_ID_MIN",
                           "null trainer id 0 is not a trainer-eye defeat target", note)
    return EventIdInfo(event_id, trainer_id, defeat_flag, SUPPORTED,
                       "g5events.trainer_id_from_event + offline ROM goldens", None, note)


def defeat_evidence(event_work: Any, event_id: Any, event_flag: Any,
                    trainer_count: Any,
                    block_id: int = g5events.EVENT_WORK_BLOCK) -> Dict[str, Any]:
    """Read one EventWork defeat/spawn snapshot from caller-supplied bytes only."""
    out = {
        "status": UNSUPPORTED, "event_id": event_id, "event_flag": event_flag,
        "trainer_id": None, "defeat_flag": None, "defeated": None,
        "spawn_flag_valid": False, "spawn_flag_value": None,
        "defeat_valid": False, "read_valid": False, "blocker": None,
    }
    info = event_id_info(event_id)
    if info.status != SUPPORTED:
        out["blocker"] = info.blocker
        return out
    out.update(trainer_id=info.trainer_id, defeat_flag=info.defeat_flag)
    if (type(event_flag) is not int or
            not g5events.EVENT_FLAG_MIN <= event_flag <= g5events.EVENT_FLAG_MAX):
        out["blocker"] = "eventFlag outside the proven EventWork flag range"
        return out
    if (type(trainer_count) is not int or
            not g5events.TRAINER_ID_MIN <= info.trainer_id < trainer_count):
        out["blocker"] = "trainerId outside the caller-supplied trainerCount"
        return out
    defeat = g5events.read_event_flag(event_work, info.defeat_flag, block_id)
    spawn = g5events.read_event_flag(event_work, event_flag, block_id)
    out.update(defeat_valid=defeat["valid"], defeated=defeat["value"],
               spawn_flag_valid=spawn["valid"], spawn_flag_value=spawn["value"])
    if not (defeat["valid"] and spawn["valid"]):
        out["blocker"] = "EventWork block or flag reads are invalid"
        return out
    out.update(status=SUPPORTED, read_valid=True)
    return out


def defeat_transition(before: Any, after: Any) -> Dict[str, Any]:
    """Compare two snapshots. Clear -> set is BLOCKED, never proven or live."""
    out = {
        "status": UNSUPPORTED, "transition": None, "observed": False,
        "transition_proven": False, "from_defeated": None, "to_defeated": None,
        "blocker": None,
    }
    if not isinstance(before, dict) or not isinstance(after, dict):
        out["blocker"] = "both defeat snapshots must be typed evidence dicts"
        return out
    if before.get("status") != SUPPORTED or after.get("status") != SUPPORTED:
        out["blocker"] = "missing or unsupported defeat evidence snapshot"
        return out
    if (before.get("trainer_id") != after.get("trainer_id") or
            before.get("defeat_flag") != after.get("defeat_flag")):
        out.update(status=BLOCKED, transition="different_trainer",
                   blocker="snapshots describe different trainers; no transition compared")
        return out
    old, new = before.get("defeated"), after.get("defeated")
    if old not in (0, 1) or new not in (0, 1):
        out["blocker"] = "defeat values must be valid 0/1 reads"
        return out
    out.update(from_defeated=old, to_defeated=new)
    if old == 0 and new == 1:
        out.update(status=BLOCKED, transition="clear_to_set",
                   blocker="trainer defeat clear->set transition is not observed live; never proven")
        return out
    if old == new:
        out.update(status=UNKNOWN, transition="none",
                   blocker="snapshots show no state change; no transition evidence")
        return out
    out.update(status=BLOCKED, transition="set_to_clear",
               blocker="set->clear is not a proven game transition")
    return out


_LOCAL_COMPETITORS = frozenset((
    g5battlekind.COMPETITOR_WILD, g5battlekind.COMPETITOR_TRAINER,
    g5battlekind.COMPETITOR_SUBWAY,
))
_BATTLE_FIELDS = ("competitor", "rule", "multi_mode", "net_handle", "comm_pos",
                  "net_id", "owns_slots", "own_client", "trainer_ids", "trainer_types")


def _trainer_slots(evidence: Dict[str, Any]) -> Optional[tuple]:
    ids = evidence["trainer_ids"]
    types = evidence["trainer_types"]
    if not isinstance(ids, dict) or not isinstance(types, dict):
        return None
    for slot in range(4):
        trainer_id = ids.get(slot, 0)
        trainer_type = types.get(slot, 0)
        if (type(trainer_id) is not int or type(trainer_type) is not int or
                not 0 <= trainer_id <= g5battlekind.TRAINER_ID_MAX or
                not 0 <= trainer_type <= 0xFFFF):
            return None
        if trainer_id and g5battlekind._trainer_id_error(trainer_id, slot):
            return None
        if not trainer_id and trainer_type:
            return None
    return tuple((ids.get(slot, 0), types.get(slot, 0)) for slot in range(4))


def classify_battle(evidence: Any) -> Dict[str, Any]:
    """Classify local evidence; ``rule`` is BattleSetupParam.rule, not field_rule."""
    out = {
        "status": UNSUPPORTED, "kind": UNSUPPORTED, "competitor": None,
        "rule": None, "multi_mode": None, "layout": UNKNOWN,
        "required_slots": UNKNOWN, "blocker": None,
        "classification_basis": "matched-C local gates shared with g5trainerdata; no live RAM or text",
        "live_verified": False,
    }
    if not isinstance(evidence, dict):
        out["blocker"] = "battle evidence must be a dict"
        return out
    missing = [key for key in _BATTLE_FIELDS if key not in evidence]
    if missing:
        out["blocker"] = "missing chain evidence: " + ", ".join(missing)
        return out
    fields = {key: evidence[key] for key in _BATTLE_FIELDS[:8]}
    if any(type(value) is not int for value in fields.values()):
        out["blocker"] = "battle gate fields must be ints"
        return out
    competitor, rule, multi_mode = fields["competitor"], fields["rule"], fields["multi_mode"]
    out.update(competitor=competitor, rule=rule, multi_mode=multi_mode)
    if competitor not in _LOCAL_COMPETITORS:
        out["blocker"] = "competitor %d is link/demo/undefined; only local modes supported" % competitor
        return out
    if fields["net_handle"] or fields["comm_pos"] or fields["net_id"] or fields["own_client"]:
        out["blocker"] = "non-local battle state in supplied evidence"
        return out
    if fields["owns_slots"]:
        out["blocker"] = "owned/replay BattleSetupParam slots are not proven"
        return out
    if competitor == g5battlekind.COMPETITOR_WILD:
        if multi_mode != 0 or rule not in (0, 1):
            out["blocker"] = "wild competitor with unsupported rule/multiMode %d/%d" % (rule, multi_mode)
            return out
    slots = _trainer_slots(evidence)
    if slots is None:
        out["blocker"] = "invalid or contradictory trainer slot evidence"
        return out
    if slots[0][0] or slots[0][1]:
        out["blocker"] = "player slot 0 has unexpected trainer state"
        return out
    if competitor == g5battlekind.COMPETITOR_WILD:
        if any(trainer_id for trainer_id, _kind in slots[1:]):
            out["blocker"] = "wild battle has a nonzero trainerId"
            return out
        out.update(status=SUPPORTED, kind="wild")
        return out
    layout = g5trainerdata.validate_setup_layout(
        rule, multi_mode,
        {slot: trainer_id for slot, (trainer_id, _kind) in enumerate(slots)})
    if layout["status"] != SUPPORTED:
        out["status"] = layout["status"]
        out["kind"] = UNKNOWN if layout["status"] == BLOCKED else UNSUPPORTED
        out["blocker"] = layout["blocker"]
        return out
    out.update(status=SUPPORTED, kind="trainer", layout=layout["layout"],
               required_slots=layout["required_slots"])
    return out
