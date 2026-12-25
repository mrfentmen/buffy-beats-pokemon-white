#!/usr/bin/env python3
"""Text / cutscene skipper for Pokémon White: press A fast until the dialogue stops.

Gating (so it never mashes A in a menu or overworld by accident):
  - takes a screenshot through the MCP `screenshot` tool and OCRs both screens with
    tools/ocr.py (run this with a Python that has Pillow + pyobjc Vision, see
    CONTINUE_PROMPT.md).  It stops when a menu / choice token shows up
    (YES / NO / FIGHT / BAG / POKéMON / RUN / ...) or the screens stop looking like
    dialogue.
  - the RAM message buffer (gen5ram.MESSAGE_TEXT, one small read_memory per press)
    gives the exact dialogue text and tells when a press advanced the page: while the
    buffer text changes the loop skips OCR; when it stops changing it re-OCRs to decide
    whether dialogue is over or just a dropped press.

Usage (with the Vision/Pillow python):
  python3 tools/g5skip.py                # skip the current dialogue
  python3 tools/g5skip.py --max 300      # press cap
  python3 tools/g5skip.py --until "YES"  # extra stop regex on the RAM dialogue text
  python3 tools/g5skip.py --hold 2 --settle 10   # press timing
"""
import argparse
import base64
import io
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen5ram  # noqa: E402
import mcp_client as mc  # noqa: E402

LEGACY_AUTOMATION_DISABLED = "LEGACY_AUTOMATION_DISABLED"


def _legacy_disabled():
    raise RuntimeError(LEGACY_AUTOMATION_DISABLED)


# Short all-caps menu / choice lines (OCR sometimes reads FIGHT as FICHT).
MENU_TOKEN = re.compile(
    r"^\s*(?:[•*]\s*)?(?:YES|NO|FIGHT!?|FICHT!?|F1GHT!?|BAG|POKéMON|POKEMON|POKÉMON|RUN|"
    r"NEW NAME|SAVE|OPTIONS|EXIT|OK\?|New Game|Continue)\s*$"
)
STOP_PHRASE = re.compile(
    r"(OK\?|Is this name|Are you a boy|Your name|Are you sure|Would you like|"
    r"Do you want|Give a nickname|Press the button)",
    re.I,
)
CHROME = re.compile(r"^(#?\s*IR\b|\*?\s*ONLINE\s*#?\s*WIRELESS|\d+:\d+|\d{1,2})\s*$", re.I)


def _decode(raw):
    """Message buffer bytes -> list of non-empty pages (same rules as gen5ram.message)."""
    text = raw.decode("utf-16le", "replace")
    if "\uffff" in text:
        text = text.split("\uffff")[0]
    text = "".join(
        ch for ch in text
        if ch >= " " and ord(ch) < 0xA000 and not (0xE000 <= ord(ch) <= 0xF8FF)
    )
    pages = [p.replace("\ufeff", "").strip() for p in text.split("\ufffe")]
    return [p for p in pages if p]


def read_pages():
    _legacy_disabled()
    return _decode(gen5ram.mcp_read_memory(gen5ram.MESSAGE_TEXT, gen5ram.MESSAGE_SIZE))


def _images(res):
    _legacy_disabled()
    from PIL import Image
    out = []
    for c in res.get("content", []):
        if c.get("type") == "image":
            try:
                out.append(Image.open(io.BytesIO(base64.b64decode(c.get("data", "")))))
            except Exception:
                pass
    return out


def screenshot():
    _legacy_disabled()
    res = mc._with_session(
        lambda: mc._rpc("tools/call", {"name": "screenshot", "arguments": {}}, session=mc._load_session())
    )
    if res.get("isError"):
        raise RuntimeError("screenshot failed")
    return _images(res)


def press_a(hold, settle):
    """One press_a act call -> (reply dict, [top image, bottom image])."""
    _legacy_disabled()
    args = {
        "action": {"type": "press", "button": "a", "hold": hold, "settle": settle},
        "reasoning": "skip text",
    }
    res = mc._with_session(
        lambda: mc._rpc("tools/call", {"name": "act", "arguments": args}, session=mc._load_session())
    )
    texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
    if res.get("isError"):
        raise RuntimeError("act failed: " + " ".join(texts)[:300])
    reply = {}
    try:
        reply = json.loads(texts[0]) if texts else {}
    except (ValueError, IndexError):
        pass
    return reply, _images(res)


def wait(frames):
    """Do-nothing action: let the game run `frames` frames."""
    _legacy_disabled()
    args = {"action": {"type": "wait", "frames": frames}, "reasoning": "skip text"}
    mc._with_session(
        lambda: mc._rpc("tools/call", {"name": "act", "arguments": args}, session=mc._load_session())
    )


def _ocr_pair(imgs):
    _legacy_disabled()
    import ocr
    top = ocr.read_text(imgs[0]) if len(imgs) > 0 else ""
    bot = ocr.read_text(imgs[1]) if len(imgs) > 1 else ""
    return top, bot


def _lines(txt):
    return [l.strip() for l in txt.splitlines() if l.strip()]


def classify(top_txt, bot_txt):
    """-> (kind, reason): kind is 'stop' | 'dialogue' | 'none'."""
    blob = top_txt + "\n" + bot_txt
    for l in _lines(blob):
        if MENU_TOKEN.match(l):
            return "stop", f"menu token {l!r}"
    m = STOP_PHRASE.search(blob)
    if m:
        return "stop", f"prompt {m.group(0)!r}"
    for l in _lines(blob):
        if CHROME.match(l):
            continue
        words = l.split()
        if len(l) >= 14 or len(words) >= 3:
            return "dialogue", None
    return "none", None


def skip(max_presses=200, hold=2, settle=10, until=None, quiet=False):
    _legacy_disabled()
    pat = re.compile(until, re.I | re.M) if until else None
    imgs = screenshot()
    top_txt, bot_txt = _ocr_pair(imgs)
    kind, why = classify(top_txt, bot_txt)
    if kind == "none":
        # text may still be printing: give it a moment and look again
        wait(40)
        top_txt, bot_txt = _ocr_pair(screenshot())
        kind, why = classify(top_txt, bot_txt)
    text = " / ".join(read_pages())
    if not quiet:
        print(f"start: {kind} ({why or 'dialogue'})  top={top_txt[:70]!r}  bottom={bot_txt[:70]!r}")
        if text:
            print(f"ram text: {text[:160]}")
    if kind != "dialogue":
        print("g5skip: screens do not show dialogue - nothing pressed")
        return 0
    t0 = time.time()
    presses = 0
    while presses < max_presses:
        if pat and text and pat.search(text):
            print(f"g5skip: stop - until matched {pat.search(text).group(0)!r}")
            return 0
        _reply, imgs = press_a(hold, settle)
        presses += 1
        top_txt, bot_txt = _ocr_pair(imgs)
        kind, why = classify(top_txt, bot_txt)
        if kind == "none":
            # could be mid-transition or text still printing: look again after a pause, a few times
            for _ in range(3):
                wait(60)
                top_txt, bot_txt = _ocr_pair(screenshot())
                kind, why = classify(top_txt, bot_txt)
                if kind != "none":
                    break
        text = " / ".join(read_pages())
        if not quiet:
            print(f"[{presses:3d}] {kind}{' - ' + why if why else ''}  top={top_txt[:60]!r}", flush=True)
        if kind != "dialogue":
            print(f"g5skip: stop - {why or 'no dialogue on screen'} after {presses} presses ({time.time() - t0:.1f}s)")
            return 0
    print(f"g5skip: max presses reached ({presses}, {time.time() - t0:.1f}s)  last text: {text[:120]}")
    return 0


def main(argv=None):
    raise SystemExit(LEGACY_AUTOMATION_DISABLED)
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--max", type=int, default=200, help="max A presses (default 200)")
    p.add_argument("--hold", type=int, default=2, help="frames to hold A (default 2)")
    p.add_argument("--settle", type=int, default=10, help="frames after A (default 10)")
    p.add_argument("--until", default=None, help="extra stop regex on the RAM dialogue text")
    p.add_argument("-q", "--quiet", action="store_true")
    a = p.parse_args(argv)
    return skip(max_presses=a.max, hold=a.hold, settle=a.settle, until=a.until, quiet=a.quiet)


if __name__ == "__main__":
    raise SystemExit(main())
