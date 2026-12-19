#!/usr/bin/env python3
"""Tiny MCP client for ai-plays-online (streamable HTTP, Python stdlib only).

Usage:
  python3 tools/mcp_client.py init                 # handshake, list tools
  python3 tools/mcp_client.py tools                # list tools
  python3 tools/mcp_client.py call get_state '{}'  # call a tool
  python3 tools/mcp_client.py call act '{"type":"..."}'
  python3 tools/mcp_client.py call act @args.json  # args from file
  python3 tools/mcp_client.py raw <method> [json-params]
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ.get("MCP_URL", "http://127.0.0.1:3333/mcp")
HERE = os.path.dirname(os.path.abspath(__file__))
SESSION_FILE = os.environ.get("MCP_SESSION_FILE", os.path.join(HERE, ".mcp_session"))
PROTO = "2025-03-26"


def _post(payload, session=None, timeout=180):
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTO,
    }
    if session:
        headers["Mcp-Session-Id"] = session
    req = urllib.request.Request(
        URL, data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            sid = r.headers.get("Mcp-Session-Id")
            raw = r.read().decode("utf-8", "replace")
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code}: {body[:600]}")
    except urllib.error.URLError as e:
        raise SystemExit(f"Cannot reach MCP server at {URL}: {e.reason}")
    if not raw.strip():
        return None, sid
    if "text/event-stream" in ctype:
        msgs = []
        for line in raw.splitlines():
            if line.startswith("data:"):
                s = line[5:].strip()
                if s:
                    msgs.append(json.loads(s))
        return (msgs[-1] if msgs else None), sid
    return json.loads(raw), sid


def _load_session():
    try:
        with open(SESSION_FILE) as f:
            return f.read().strip() or None
    except OSError:
        return None


def _save_session(sid):
    if sid:
        with open(SESSION_FILE, "w") as f:
            f.write(sid)


def _rpc(method, params=None, notify=False, session=None):
    payload = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        payload["params"] = params
    if not notify:
        payload["id"] = 1
    msg, sid = _post(payload, session)
    _save_session(sid)
    if msg is None:
        return None
    if "error" in msg:
        raise RuntimeError("RPC error: " + json.dumps(msg["error"])[:600])
    return msg.get("result")


def _init():
    res = _rpc(
        "initialize",
        {
            "protocolVersion": PROTO,
            "capabilities": {},
            "clientInfo": {"name": "bond", "version": "0.1"},
        },
    )
    _rpc("notifications/initialized", None, notify=True, session=_load_session())
    return res


def _with_session(fn):
    """Run fn(), re-initializing once if the session is stale (app restarted)."""
    if not _load_session():
        _init()
    try:
        return fn()
    except RuntimeError as e:
        if "HTTP 400" in str(e) or "HTTP 404" in str(e) or "session" in str(e).lower():
            try:
                os.remove(SESSION_FILE)
            except OSError:
                pass
            _init()
            return fn()
        raise


def _print_tools(tools):
    for t in tools:
        print(f"- {t.get('name')}: {(t.get('description') or '').strip().splitlines()[0][:110]}")


def main(argv):
    if len(argv) < 2:
        print(__doc__.strip())
        return 1
    cmd = argv[1]
    if cmd == "init":
        res = _init()
        info = (res or {}).get("serverInfo", {})
        print("server:", info.get("name"), info.get("version"))
        tools = _with_session(lambda: _rpc("tools/list", {}, session=_load_session()))
        _print_tools(tools.get("tools", []))
        return 0
    if cmd == "tools":
        tools = _with_session(lambda: _rpc("tools/list", {}, session=_load_session()))
        _print_tools(tools.get("tools", []))
        return 0
    if cmd == "call":
        if len(argv) < 3:
            raise SystemExit("usage: mcp_client.py call <tool> [json-args]")
        tool = argv[2]
        raw = argv[3] if len(argv) > 3 else "{}"
        if raw.startswith("@"):
            with open(raw[1:]) as f:
                raw = f.read()
        args = json.loads(raw)
        res = _with_session(
            lambda: _rpc("tools/call", {"name": tool, "arguments": args}, session=_load_session())
        )
        parts = []
        image_dir = os.path.join(HERE, ".mcp_images")
        image_index = 0
        for c in res.get("content", []):
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            elif c.get("type") == "image":
                os.makedirs(image_dir, exist_ok=True)
                ext = "jpg" if c.get("mimeType") == "image/jpeg" else "png"
                label = ("top" if image_index == 0 else "bottom") if image_index < 2 else f"img{image_index}"
                path = os.path.join(image_dir, f"{tool}_{label}.{ext}")
                with open(path, "wb") as f:
                    f.write(base64.b64decode(c.get("data", "")))
                parts.append(f"[image saved: {path}]")
                image_index += 1
            else:
                parts.append(f"[{c.get('type')} content]")
        if res.get("isError"):
            print("TOOL ERROR:")
        print("\n".join(parts) if parts else json.dumps(res))
        return 0
    if cmd == "raw":
        method = argv[2]
        params = json.loads(argv[3]) if len(argv) > 3 else {}
        res = _with_session(lambda: _rpc(method, params, session=_load_session()))
        print(json.dumps(res, ensure_ascii=False))
        return 0
    print(__doc__.strip())
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
