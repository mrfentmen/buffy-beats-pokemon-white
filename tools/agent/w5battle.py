"""Disabled offline Pokémon White battle planning controller.

``choose``, ``fight``, ``run``, ``select``, and touch execution raise
``BATTLE_AUTOMATION_DISABLED`` before any reader or touch call.  The
constructor keeps its injectable shape for compatibility but does not retain
the supplied touch callable.  Pure menu, region, and planning helpers remain
read-only; no public method emits input.

Only the action, move, and choice ov095 tables are known to w5menu.  A target
menu needs an explicitly injected, single-region ``target`` menu for planning;
otherwise it is rejected.  This module does not advance text or drive a turn.
"""
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Tuple, Union


Selector = Union[int, str]
Point = Tuple[int, int]
Screen = Mapping[str, Any]


class BattleInputError(RuntimeError):
    """A fail-closed battle input error with a stable machine-readable code."""

    def __init__(self, code: str, message: str, screen: Optional[Screen] = None):
        super().__init__(message)
        self.code = code
        self.screen = screen


@dataclass(frozen=True)
class Fight:
    """Request one Fight move, optionally naming its sole target."""

    move: Selector = 0
    target: Optional[Selector] = None


@dataclass(frozen=True)
class Run:
    """Request the Run action; the result still requires outcome handling."""


@dataclass(frozen=True)
class Decision:
    """The ROM-backed touch used for one verified decision."""

    kind: str
    entry_id: str
    index: int
    point: Point


@dataclass(frozen=True)
class BattleResult:
    """The last fresh RAM screen and the decisions leading to it."""

    command: Union[Fight, Run]
    screen: Screen
    decisions: Tuple[Decision, ...]
    move_id: Optional[int] = None
    target_id: Optional[str] = None


@dataclass(frozen=True)
class BattleSelection:
    """One touched entry and its immediate fresh RAM readback.

    The caller owns subsequent screen polling and action/target confirmation.
    """

    screen: Screen
    decision: Decision
    move_id: Optional[int] = None
    view_pos: Optional[int] = None
    label: Any = None


@dataclass(frozen=True)
class _Plan:
    role: str
    selector: Optional[Selector]
    menu_name: str
    entry_id: str
    index: int
    point: Point
    signature: Tuple[Any, ...]
    move_id: Optional[int] = None
    view_pos: Optional[int] = None
    label: Any = None


_SCREEN = {
    "action": ("battle_action", 1),
    "move": ("battle_move", 2),
    "target": ("battle_target", 3),
    "choice": ("battle_choice", 4),
}
_CLOSE_KINDS = {"battle_animation", "battle_message", "battle_end", "battle_level_up", "battle_reply_wait"}
_FIELD_KINDS = {"overworld", "event", "loading"}


class BattleInput:
    """Disabled input controller with read-only menu and planning helpers.

    ``read`` and ``touch`` remain constructor arguments for compatibility.
    Public methods call neither.  ``menus`` may be a w5menu module/RomMenus
    object, a mapping, or a callable.
    """

    def __init__(self, menus: Any, read: Callable[[], Screen], touch: Callable[[int, int], Any]):
        self._menus = menus
        self._reader = read
        # Keep the injectable signature without retaining an input-emitting callable.
        self._touch = self._disabled

    def _disabled(self, *_args: Any, **_kwargs: Any) -> None:
        raise BattleInputError("BATTLE_AUTOMATION_DISABLED", "battle input automation is disabled")

    def choose(self, command: Union[Fight, Run]) -> BattleResult:
        """Raise BATTLE_AUTOMATION_DISABLED before any reader or touch call."""
        self._disabled()
        if isinstance(command, Fight):
            return self.fight(command.move, command.target)
        if isinstance(command, Run):
            return self.run()
        raise TypeError("command must be Fight or Run")

    def select(self, screen: Screen, role: str, selector: Optional[Selector],
               menu_name: str) -> BattleSelection:
        """Raise BATTLE_AUTOMATION_DISABLED before validation, reads, or touches."""
        self._disabled()
        if not isinstance(screen, Mapping):
            raise BattleInputError("INVALID_SCREEN", "battle screen is not a typed mapping")
        if str(screen.get("kind", "")).startswith("battle_"):
            self._require_ready(screen)
        plan = self._plan(screen, role, selector, menu_name)
        after, decision = self._touch_plan(plan)
        return BattleSelection(after, decision, plan.move_id, plan.view_pos, plan.label)

    def fight(self, move: Selector = 0, target: Optional[Selector] = None) -> BattleResult:
        """Raise BATTLE_AUTOMATION_DISABLED before any reader or touch call."""
        self._disabled()
        command = Fight(move, target)
        screen = self._read_initial_screen()
        decisions = []
        if screen.get("kind") == "battle_action":
            plan = self._plan(screen, "fight", "battle:fight", "action")
            screen, decision = self._touch_plan(plan)
            decisions.append(decision)
            self._require_menu(screen, "move")
        elif screen.get("kind") != "battle_move":
            raise BattleInputError("NOT_BATTLE", "Fight requires battle_action or battle_move", screen)

        move_plan = self._plan(screen, "move", move, "move")
        move_id = move_plan.move_id
        if move_id is None:
            raise BattleInputError("BAD_CHOICE", "move ID is unavailable", screen)
        screen, decision = self._touch_plan(move_plan)
        decisions.append(decision)
        target_id = None

        if self._is_menu(screen, "target"):
            self._require_ready(screen)
            target_plan = self._plan(screen, "target", target, "target")
            self._require_move_action(screen, move_id)
            screen, decision = self._touch_plan(target_plan)
            decisions.append(decision)
            target_id = target_plan.entry_id
            self._require_close(screen, "target")
            self._require_move_action(screen, move_id)
            self._require_target_action(screen, target_plan.view_pos)
        else:
            self._require_close_after_move(screen)
            self._require_move_action(screen, move_id)
            if target is not None:
                raise BattleInputError(
                    "TARGET_NOT_CONFIRMED", "a target was requested but no target menu appeared", screen
                )

        return BattleResult(command, screen, tuple(decisions), move_id, target_id)

    def run(self) -> BattleResult:
        """Raise BATTLE_AUTOMATION_DISABLED before any reader or touch call."""
        self._disabled()
        command = Run()
        screen = self._read_initial_screen()
        if screen.get("kind") != "battle_action":
            raise BattleInputError("NOT_ACTION_MENU", "Run requires battle_action", screen)
        plan = self._plan(screen, "run", "battle:run", "action")
        screen, decision = self._touch_plan(plan)
        if self._is_menu(screen, "action"):
            raise BattleInputError("SELECTION_NOT_CONFIRMED", "Run left the action menu unchanged", screen)
        self._require_close(screen, "Run")
        return BattleResult(command, screen, (decision,))

    def _read_screen(self) -> Screen:
        screen = self._reader()
        if not isinstance(screen, Mapping):
            raise BattleInputError("INVALID_SCREEN", "RAM reader did not return a typed screen mapping")
        return screen

    def _read_initial_screen(self) -> Screen:
        screen = self._read_screen()
        if str(screen.get("kind", "")).startswith("battle_"):
            self._require_ready(screen)
        return screen

    def _require_menu(self, screen: Screen, name: str) -> None:
        kind, number = _SCREEN[name]
        if not self._is_menu(screen, name):
            previous = "action" if name == "move" else name
            code = ("SELECTION_NOT_CONFIRMED" if self._is_menu(screen, previous)
                    else "SCREEN_CHANGED")
            raise BattleInputError(code, "expected %s (screen %d)" % (kind, number), screen)
        self._require_ready(screen)

    def _require_ready(self, screen: Screen) -> None:
        if (screen.get("awaiting") != "choice" or bool(screen.get("busy", False))
                or bool(screen.get("input_locked", False))
                or not screen.get("input_enabled", True)
                or screen.get("pending", -1) != -1
                or bool(screen.get("choice_made", False))):
            raise BattleInputError("BATTLE_BUSY", "battle menu is not ready for input", screen)

    def _plan(self, screen: Screen, role: str, selector: Optional[Selector], menu_name: str) -> _Plan:
        kind, number = _SCREEN[menu_name]
        if not self._is_menu(screen, menu_name):
            raise BattleInputError("SCREEN_CHANGED", "expected %s (screen %d)" % (kind, number), screen)
        self._require_ready(screen)
        entry = self._entry(screen, role, selector)
        index = entry.get("index")
        if type(index) is not int or index < 0:
            raise BattleInputError("AMBIGUOUS_LAYOUT", "entry has no valid ROM index", screen)
        point = self._menu_point(menu_name, index, screen)
        return _Plan(
            role=role,
            selector=selector,
            menu_name=menu_name,
            entry_id=str(entry.get("id")),
            index=index,
            point=point,
            signature=self._signature(screen),
            move_id=entry.get("move_id") if role == "move" else None,
            view_pos=entry.get("view_pos") if role == "target" else None,
            label=entry.get("label"),
        )

    def _entry(self, screen: Screen, role: str, selector: Optional[Selector]) -> Mapping[str, Any]:
        entries = screen.get("entries")
        if not isinstance(entries, (list, tuple)) or not entries:
            raise BattleInputError("AMBIGUOUS_LAYOUT", "battle menu has no typed entries", screen)
        if any(not isinstance(entry, Mapping) for entry in entries):
            raise BattleInputError("AMBIGUOUS_LAYOUT", "battle menu contains an untyped entry", screen)
        indices = [entry.get("index") for entry in entries]
        if any(type(index) is not int for index in indices) or len(set(indices)) != len(indices):
            raise BattleInputError("AMBIGUOUS_LAYOUT", "battle menu entry indices are ambiguous", screen)

        if role == "target" and len(entries) != 1:
            code = "MULTI_TARGET_UNSUPPORTED" if len(entries) > 1 else "AMBIGUOUS_LAYOUT"
            raise BattleInputError(code, "only one explicitly mapped target is supported", screen)

        if role in ("fight", "run"):
            matches = [entry for entry in entries if entry.get("id") == selector]
        elif selector is None:
            matches = list(entries)
        elif type(selector) is int:
            matches = [entry for entry in entries if entry.get("index") == selector]
        else:
            text = str(selector).casefold()
            # Numeric CLI selectors name a ROM slot before considering move IDs.
            matches = ([entry for entry in entries if str(entry.get("index")) == text]
                       if text.isdigit() else [])
            if not matches:
                for entry in entries:
                    values = (entry.get("id"), entry.get("label"), entry.get("index"), entry.get("value"),
                              entry.get("button_id"), entry.get("slot"), entry.get("move_id"), entry.get("view_pos"))
                    if any(value is not None and str(value).casefold() == text for value in values):
                        matches.append(entry)
        if not matches:
            raise BattleInputError("BAD_CHOICE", "battle choice is not present: %s" % selector, screen)
        if len(matches) != 1:
            raise BattleInputError("AMBIGUOUS_LAYOUT", "battle choice matches multiple entries", screen)
        entry = matches[0]
        if entry.get("enabled") is not True:
            raise BattleInputError("CHOICE_DISABLED", "battle choice is disabled: %s" % selector, screen)

        entry_id = entry.get("id")
        if role == "move":
            if not isinstance(entry_id, str) or not entry_id.startswith("move:"):
                raise BattleInputError("BAD_CHOICE", "Fight requires a move entry", screen)
            if type(entry.get("move_id")) is not int or entry["move_id"] <= 0:
                raise BattleInputError("BAD_CHOICE", "move entry has no valid move ID", screen)
            pp = entry.get("pp")
            if pp == 0:
                raise BattleInputError("NO_PP", "selected move has no PP", screen)
            if type(pp) is not int or pp < 0:
                raise BattleInputError("BAD_CHOICE", "move PP is unavailable", screen)
        elif role == "target":
            if (not isinstance(entry_id, str) or not entry_id.startswith("target:")
                    or type(entry.get("view_pos")) is not int or entry["view_pos"] < 0):
                raise BattleInputError("AMBIGUOUS_LAYOUT", "target entry has no unique view position", screen)
        return entry

    def _signature(self, screen: Screen) -> Tuple[Any, ...]:
        entries = screen.get("entries") or ()
        action = screen.get("action")
        if not isinstance(action, Mapping):
            action = {}
        return (
            screen.get("kind"), screen.get("screen"), screen.get("target_chosen"),
            action.get("kind"), action.get("move_id"), action.get("target_pos"),
            tuple((entry.get("id"), entry.get("index"), entry.get("move_id"),
                   entry.get("view_pos"), entry.get("enabled"), entry.get("label"),
                   entry.get("pp")) for entry in entries),
        )

    def _menu_point(self, menu_name: str, index: int, screen: Screen) -> Point:
        try:
            if isinstance(self._menus, Mapping):
                menu = self._menus[menu_name]
            elif hasattr(self._menus, "menu"):
                menu = self._menus.menu(menu_name)
            else:
                menu = self._menus(menu_name)
        except KeyError as exc:
            code = "UNSUPPORTED_TARGET_LAYOUT" if menu_name == "target" else "UNSUPPORTED_LAYOUT"
            raise BattleInputError(code, "no ROM touch table for %s" % menu_name, screen) from exc
        except ValueError as exc:
            raise BattleInputError("INVALID_TOUCH_REGION", str(exc), screen) from exc
        regions = getattr(menu, "regions", None)
        if not isinstance(regions, (list, tuple)) or not regions:
            raise BattleInputError("INVALID_TOUCH_REGION", "ROM menu has no touch regions", screen)
        checked = []
        for region in regions:
            if not isinstance(region, (list, tuple)) or len(region) != 4:
                raise BattleInputError("INVALID_TOUCH_REGION", "malformed ROM touch region", screen)
            top, bottom, left, right = region
            if any(type(value) is not int for value in region):
                raise BattleInputError("INVALID_TOUCH_REGION", "non-integer ROM touch region", screen)
            if not (0 <= top < bottom <= 192 and 0 <= left < right <= 255):
                raise BattleInputError("INVALID_TOUCH_REGION", "invalid ROM touch region %r" % (region,), screen)
            checked.append((top, bottom, left, right))
        for i, first in enumerate(checked):
            for second in checked[i + 1:]:
                if (max(first[0], second[0]) < min(first[1], second[1])
                        and max(first[2], second[2]) < min(first[3], second[3])):
                    raise BattleInputError("AMBIGUOUS_LAYOUT", "overlapping ROM touch regions", screen)
        if menu_name == "target" and len(checked) != 1:
            raise BattleInputError("AMBIGUOUS_LAYOUT", "single target requires exactly one ROM region", screen)
        if index >= len(checked):
            raise BattleInputError("INVALID_TOUCH_REGION", "entry has no ROM touch region", screen)
        top, bottom, left, right = checked[index]
        point = ((left + right) // 2, (top + bottom) // 2)
        if not (0 <= point[0] < 256 and 0 <= point[1] < 192):
            raise BattleInputError("INVALID_TOUCH_REGION", "touch center is outside the bottom screen", screen)
        return point

    def _touch_plan(self, plan: _Plan) -> Tuple[Screen, Decision]:
        self._disabled()
        # This fresh read is the forward check: stale plans never reach touch.
        confirmed = self._read_screen()
        try:
            current = self._plan(confirmed, plan.role, plan.selector, plan.menu_name)
        except BattleInputError as exc:
            if exc.code in ("BATTLE_BUSY", "INVALID_TOUCH_REGION", "AMBIGUOUS_LAYOUT",
                            "UNSUPPORTED_LAYOUT", "UNSUPPORTED_TARGET_LAYOUT"):
                raise
            raise BattleInputError("SCREEN_CHANGED", "screen changed before touch confirmation", confirmed) from exc
        if current.signature != plan.signature or current.point != plan.point:
            raise BattleInputError("SCREEN_CHANGED", "screen layout changed before touch confirmation", confirmed)

        self._touch(*plan.point)
        # No subsequent input is allowed until this synchronous RAM readback.
        after = self._read_screen()
        return after, Decision(plan.role, plan.entry_id, plan.index, plan.point)

    def _is_menu(self, screen: Screen, name: str) -> bool:
        kind, number = _SCREEN[name]
        return screen.get("kind") == kind and screen.get("screen") == number

    def _require_close_after_move(self, screen: Screen) -> None:
        if self._is_menu(screen, "move"):
            raise BattleInputError("SELECTION_NOT_CONFIRMED", "move menu did not accept the touch", screen)
        self._require_close(screen, "move")

    def _require_close(self, screen: Screen, previous: str) -> None:
        kind = screen.get("kind")
        if screen.get("screen") == 0 and kind in _CLOSE_KINDS:
            return
        if kind in _FIELD_KINDS and screen.get("screen") is None:
            return
        raise BattleInputError("SCREEN_CHANGED", "%s selection did not reach a close/animation screen" % previous, screen)

    def _require_move_action(self, screen: Screen, move_id: int) -> None:
        action = screen.get("action")
        if (not isinstance(action, Mapping) or action.get("kind") != 1
                or action.get("move_id") != move_id):
            raise BattleInputError("ACTION_NOT_CONFIRMED", "RAM did not confirm the selected Fight move", screen)

    def _require_target_action(self, screen: Screen, view_pos: Optional[int]) -> None:
        action = screen.get("action") or {}
        # The sole entry supplies identity; target_pos == 6 is the RAM unset sentinel.
        if (screen.get("target_chosen") is not True or view_pos is None
                or action.get("target_pos") != view_pos):
            raise BattleInputError("TARGET_NOT_CONFIRMED", "RAM did not confirm the selected target", screen)


__all__ = [
    "BattleInput", "BattleInputError", "BattleResult", "BattleSelection", "Decision", "Fight", "Run",
]
