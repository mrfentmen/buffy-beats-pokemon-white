#!/usr/bin/env python3
"""Mash A through Pokémon cutscenes using the screen MCP server.

Usage:
  python3 tools/skip_cutscene.py                 # 40 A presses
  python3 tools/skip_cutscene.py 80              # 80 A presses
  python3 tools/skip_cutscene.py 120 --batch 8   # 120 presses, 8 per act call

Each act call chains up to 8 presses; fast-forward is left on, so the game runs
these settle frames without the 60 fps pacing sleep. Stop pressing when a menu,
battle, or overworld appears that you do not want A to confirm.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcp_client  # noqa: E402

MAX_CHAIN = 8
LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def press_batch(count):
    _legacy_disabled()
    args = {"action": "press_a"}
    if count > 1:
        args["then"] = ["press_a"] * (count - 1)
    result = mcp_client._with_session(
        lambda: mcp_client._rpc(
            "tools/call",
            {"name": "act", "arguments": args},
            session=mcp_client._load_session(),
        )
    )
    if result.get("isError"):
        text = " ".join(
            c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"
        )
        raise SystemExit("act failed: " + text[:500])
    return " ".join(
        c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"
    )


def main(argv):
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    parser = argparse.ArgumentParser(description="Skip a cutscene by pressing A through the screen MCP server.")
    parser.add_argument("presses", nargs="?", type=int, default=40, help="total A presses (default: 40)")
    parser.add_argument("--batch", type=int, default=MAX_CHAIN, help="presses per act call, 1-8 (default: 8)")
    args = parser.parse_args(argv)

    if args.presses < 1:
        parser.error("presses must be at least 1")
    batch_size = max(1, min(args.batch, MAX_CHAIN))

    done = 0
    while done < args.presses:
        size = min(batch_size, args.presses - done)
        reply = press_batch(size)
        done += size
        note = reply.strip().splitlines()[-1][:160] if reply.strip() else ""
        print(f"pressed A {done}/{args.presses}" + (f"  [last: {note}]" if note else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
