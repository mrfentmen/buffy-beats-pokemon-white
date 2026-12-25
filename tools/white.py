#!/usr/bin/env python3
"""Pokémon White screen-MCP driver: act, OCR, and dialogue skipping.

Run with a Python that has Pillow + pyobjc-framework-Vision (the little-brother venv).
Usage:
  python tools/white.py state
  python tools/white.py act '{"action":"press_a"}' [--then ...]
  python tools/white.py skip [--max 40] [--until REGEX]
"""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcp_client as mc  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_DIR = os.path.join(HERE, ".mcp_images")

LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


def _call(name, args):
    _legacy_disabled()
    res = mc._with_session(
        lambda: mc._rpc("tools/call", {"name": name, "arguments": args}, session=mc._load_session())
    )
    texts, images = [], []
    for c in res.get("content", []):
        if c.get("type") == "text":
            texts.append(c.get("text", ""))
        elif c.get("type") == "image":
            images.append(base64.b64decode(c.get("data", "")))
    if res.get("isError"):
        raise RuntimeError("TOOL ERROR: " + "\n".join(texts))
    for label, data in zip(("current_top.png", "current_bottom.png"), images):
        with open(os.path.join(IMG_DIR, label), "wb") as f:
            f.write(data)
    return "\n".join(texts), images


def _parse_action(raw):
    raw = raw.strip()
    if raw.startswith(("{", "[", '"')):
        return json.loads(raw)
    return raw


def state():
    _legacy_disabled()
    text, _ = _call("get_state", {})
    try:
        return json.loads(text)
    except Exception:
        return {"raw": text}


def act(action, then=None, why="play", settle=None):
    _legacy_disabled()
    if isinstance(action, dict) and settle is not None:
        action = dict(action, settle=settle)
    args = {"action": action, "reasoning": why}
    if then:
        args["then"] = then
    text, _ = _call("act", args)
    try:
        return json.loads(text)
    except Exception:
        return {"raw": text}


def _img(screen):
    _legacy_disabled()
    from PIL import Image
    return Image.open(os.path.join(IMG_DIR, f"current_{screen}.png"))


def ocr_screen(screen):
    _legacy_disabled()
    try:
        import ocr
        return ocr.read_text(_img(screen))
    except Exception as e:
        return f"[ocr error: {e}]"


def screen_text():
    _legacy_disabled()
    return ocr_screen("top"), ocr_screen("bottom")


def screens_hash():
    _legacy_disabled()
    out = []
    for screen in ("top", "bottom"):
        out.append(hashlib.sha256(_img(screen).tobytes()).hexdigest())
    return tuple(out)


STOP_DEFAULT = re.compile(
    r"^\s*(YES|NO|•\s*NO|New Game|Continue|NEW NAME|FIGHT|BAG|POKéMON|RUN)\s*$|"
    r"(OK\?|Is this name|Are you a boy|Your name|Are you sure|Would you like|Do you want|"
    r"Give a nickname|Press the button)",
    re.I | re.M,
)


def press_many(n, button="a", hold=6, settle=22, why="skip text"):
    _legacy_disabled()
    one = {"type": "press", "button": button, "hold": hold, "settle": settle}
    return act(one, then=[one] * (n - 1), why=why)


def skip(max_batches=40, batch=8, until=None, quiet=False):
    """Spam A (8 per MCP call) until OCR matches a decision prompt or text stops."""
    _legacy_disabled()
    pat = re.compile(until, re.I | re.M) if until else STOP_DEFAULT
    no_text = 0
    for i in range(max_batches):
        press_many(batch)
        top, bottom = screen_text()
        blob = top + "\n" + bottom
        if not quiet:
            line = " / ".join(x for x in blob.splitlines() if x.strip())[-200:]
            print(f"A x{batch} ({i+1}/{max_batches}): {line}", flush=True)
        m = pat.search(blob)
        if m:
            if not quiet:
                print(f"STOP matched {m.group(0)!r}", flush=True)
            return top, bottom
        if not blob.strip():
            no_text += 1
            if no_text >= 2:
                if not quiet:
                    print("STOP no text on screen", flush=True)
                return top, bottom
        else:
            no_text = 0
    return screen_text()


def main(argv=None):
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("state")
    a = sub.add_parser("act")
    a.add_argument("action")
    a.add_argument("--then", action="append", default=[])
    a.add_argument("--why", default="play")
    s = sub.add_parser("skip")
    s.add_argument("--max", type=int, default=40)
    s.add_argument("--batch", type=int, default=8)
    s.add_argument("--until", default=None)
    s.add_argument("--nocheck", action="store_true")
    p2 = sub.add_parser("spam")
    p2.add_argument("--max", type=int, default=4)
    p2.add_argument("--batch", type=int, default=8)
    sub.add_parser("ocr")
    args = p.parse_args(argv)

    if args.cmd == "state":
        st = state()
        print(json.dumps({k: st.get(k) for k in ("mode", "fast_forward", "last_action", "last_action_reports", "notes")}, ensure_ascii=False))
        top, bottom = screen_text()
        print("== TOP\n" + top + "\n== BOTTOM\n" + bottom)
    elif args.cmd == "act":
        then = [_parse_action(x) for x in args.then]
        print(json.dumps(act(_parse_action(args.action), then=then, why=args.why), ensure_ascii=False)[:2500])
        top, bottom = screen_text()
        print("== TOP\n" + top + "\n== BOTTOM\n" + bottom)
    elif args.cmd == "skip":
        if args.nocheck:
            for i in range(args.max):
                press_many(args.batch, why="spam A")
            print(f"spammed A x{args.max * args.batch}", flush=True)
            top, bottom = screen_text()
        else:
            top, bottom = skip(max_batches=args.max, batch=args.batch, until=args.until)
        print("== TOP\n" + top + "\n== BOTTOM\n" + bottom)
    elif args.cmd == "spam":
        for i in range(args.max):
            press_many(args.batch, why="spam A")
        print(f"spammed A x{args.max * args.batch}", flush=True)
        top, bottom = screen_text()
        print("== TOP\n" + top + "\n== BOTTOM\n" + bottom)
    elif args.cmd == "ocr":
        top, bottom = screen_text()
        print("== TOP\n" + top + "\n== BOTTOM\n" + bottom)


if __name__ == "__main__":
    main()
