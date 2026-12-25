#!/usr/bin/env python3
"""Disabled legacy farm automation; no farm entry point is currently enabled.

The old heal/battle/farm functions accepted raw settle outcomes and could send
input without strict normalized outcome evidence.  They are intentionally
removed.  Only the pure move-selection helper remains for offline callers.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)
import gen5ram  # noqa: E402  (static move metadata for the pure helper)

OPP = {"right": "left", "left": "right", "up": "down", "down": "up"}
GRASS = (748, 642)
DISABLED_CODE = "FARM_AUTOMATION_DISABLED"
DISABLED_MESSAGE = "legacy w5farm automation is disabled; no farm entry point is currently enabled"


class FarmError(RuntimeError):
    """Stable legacy-entry blocker; no automation is attempted."""

    def __init__(self, message=DISABLED_MESSAGE, result=None, code=DISABLED_CODE):
        super().__init__(message)
        self.result = result
        self.code = code


def _disabled(*_args, **_kwargs):
    raise FarmError()


def heal(*_args, **_kwargs):
    """Disabled: no healing automation is currently enabled."""
    _disabled()


def battle(*_args, **_kwargs):
    """Disabled: raw settle outcomes are not accepted as proof."""
    _disabled()


def farm(*_args, **_kwargs):
    """Disabled: no legacy farming loop or implicit retry remains."""
    _disabled()


def _move_choice(screen):
    """Pure move metadata selection; this function performs no RAM or input."""
    if screen.get("kind") == "battle_action":
        mon = screen.get("current_pokemon") or {}
        entries = [{"move_id": move["id"], "label": move["name"], "pp": move["pp"]}
                   for move in mon.get("moves") or [] if move["id"]]
    else:
        entries = [entry for entry in screen.get("entries") or []
                   if str(entry.get("id", "")).startswith("move:") and entry.get("enabled")]
    choices = []
    for entry in entries:
        if entry.get("pp") == 0:
            continue
        info = gen5ram.MOVES.get(str(entry.get("move_id")), {})
        if info.get("category") == "Status":
            continue
        choices.append((info.get("power") or 1, entry["label"]))
    if not choices:
        raise FarmError("no usable damaging move; switching/items are not implemented here",
                        code="NO_DAMAGING_PP")
    return max(choices, key=lambda choice: choice[0])[1]


def main(_argv=None):
    """Fail closed for every legacy CLI command, including the old state command."""
    print(DISABLED_MESSAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
