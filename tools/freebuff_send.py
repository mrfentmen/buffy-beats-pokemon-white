#!/usr/bin/env python3
"""Guarded, stdlib-only Freebuff Terminal.app sender.

Read-only validation:
  python3 tools/freebuff_send.py preflight --pid 1493 --tty /dev/ttys001

A send requires both an explicit flag and one exact, single-line message:
  python3 tools/freebuff_send.py send --pid 1493 --tty /dev/ttys001 --authorize-send --message 'ping'

The sender always remaps the Terminal tab by tty, types one character at a
time, reads the composer back, and verifies the target immediately before each
of two Enter presses. Importing this module has no side effects.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass

DEFAULT_PID = 1493
DEFAULT_TTY = "/dev/ttys001"
PLACEHOLDER = "Enter a coding task or / for commands"
ALT_PLACEHOLDER = "Add to the current task (/ for commands)"
CURSOR = "▍"
CHAR_DELAY = 0.2
ENTER_DELAY = 0.5


class FreebuffSendError(RuntimeError):
    """An expected validation or safety failure."""


class PreflightError(FreebuffSendError):
    pass


class AuthorizationError(FreebuffSendError):
    pass


class ComposerError(FreebuffSendError):
    pass


class AmbiguousComposerError(ComposerError):
    pass


class FocusError(FreebuffSendError):
    pass


class DraftMismatchError(FreebuffSendError):
    pass


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    tty: str
    args: str


@dataclass(frozen=True)
class TabRef:
    window_id: int
    tab_index: int
    tty: str
    selected: bool = False
    busy: bool = False

    def identity(self):
        return (self.window_id, self.tab_index, canonical_tty(self.tty))


@dataclass(frozen=True)
class TabState:
    tty: str
    busy: bool
    selected: bool
    frontmost: bool
    title: str


@dataclass(frozen=True)
class FocusState:
    tty: str
    selected: bool
    window_frontmost: bool
    window_title: str
    terminal_frontmost: bool
    front_window_title: str
    front_window_id: int = -1


@dataclass(frozen=True)
class CommandDiagnostic:
    returncode: int
    stdout: str
    stderr: str
    reported: object = None

    def as_dict(self):
        return {
            "returncode": self.returncode,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "reported": self.reported,
        }

    def describe(self):
        return (f"returncode={self.returncode}, stdout={self.stdout!r}, "
                f"stderr={self.stderr!r}")


@dataclass(frozen=True)
class PreflightResult:
    pid: int
    tty: str
    tab: TabRef

    def as_dict(self):
        return {
            "ok": True,
            "pid": self.pid,
            "tty": self.tty,
            "window_id": self.tab.window_id,
            "tab_index": self.tab.tab_index,
            "composer_empty": True,
        }


@dataclass(frozen=True)
class SendResult:
    message: str
    tab: TabRef
    enters: tuple
    responses: tuple
    focus_diagnostic: object = None

    def as_dict(self):
        return {
            "ok": True,
            "message": self.message,
            "window_id": self.tab.window_id,
            "tab_index": self.tab.tab_index,
            "tty": self.tab.tty,
            "focus_diagnostic": (
                self.focus_diagnostic.as_dict()
                if self.focus_diagnostic is not None else None
            ),
            "enters": [
                {"window_id": tab.window_id, "tab_index": tab.tab_index, "tty": tab.tty}
                for tab in self.enters
            ],
            "responses": [
                {
                    "characters": len(response),
                    "sha256": hashlib.sha256(response.encode("utf-8")).hexdigest(),
                    "tail": response[-800:],
                }
                for response in self.responses
            ],
        }


def normalize_tty(value):
    """Return a tty without /dev/, rejecting missing or ambiguous values."""
    if not isinstance(value, str):
        raise PreflightError("tty must be text")
    value = value.strip()
    if value.startswith("/dev/"):
        value = value[5:]
    if (not value or value in {"??", "unknown", "missing value"}
            or any(char.isspace() for char in value)):
        raise PreflightError("invalid or missing tty")
    return value


def canonical_tty(value):
    return "/dev/" + normalize_tty(value)


def _boolean(value):
    value = value.strip().lower()
    if value == "true":
        return True
    if value == "false":
        return False
    raise FreebuffSendError("invalid AppleScript boolean: " + repr(value))


def _exact_equal(left, right):
    """Compare UTF-8 bytes, without stripping or normalizing either value."""
    try:
        return left.encode("utf-8") == right.encode("utf-8")
    except (AttributeError, UnicodeEncodeError) as exc:
        raise FreebuffSendError("text is not valid UTF-8") from exc


def validate_message(message):
    """Reject input that could add keys or make composer readback ambiguous."""
    if not isinstance(message, str) or not message:
        raise AuthorizationError("an exact nonempty --message is required")
    if message != message.strip():
        raise AuthorizationError("leading/trailing whitespace is not supported")
    if any(ord(char) < 32 or ord(char) == 127 for char in message):
        raise AuthorizationError("control characters and newlines are not supported")
    if CURSOR in message or "│" in message:
        raise AuthorizationError("composer cursor/border characters are not supported")
    try:
        message.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise AuthorizationError("message is not valid UTF-8") from exc
    return message


def _marker_prefix(contents, position, marker_length):
    """Extract text next to a composer marker, or reject ambiguous UI text."""
    line_start = contents.rfind("\n", 0, position) + 1
    line_end = contents.find("\n", position)
    if line_end < 0:
        line_end = len(contents)
    prefix = contents[line_start:position]
    border = prefix.rfind("│")
    if border >= 0:
        prefix = prefix[border + 1:]
        # Terminal's composer border contributes two spaces of padding.
        if prefix.startswith("  "):
            prefix = prefix[2:]
    suffix = contents[position + marker_length:line_end]
    next_border = suffix.find("│")
    padding = suffix[:next_border] if next_border >= 0 else suffix
    if padding.strip():
        raise AmbiguousComposerError("composer marker has unexpected adjacent text")
    return prefix, border >= 0


def extract_draft(contents):
    """Read the visible composer from Terminal tab contents.

    A nonempty composer must have exactly one cursor marker. Empty composers
    must be empty output or contain exactly one known placeholder. Anything
    else is ambiguous and is rejected rather than guessed at.
    """
    if not isinstance(contents, str):
        raise AmbiguousComposerError("Terminal contents are not text")
    if contents == "":
        return ""
    cursor_count = contents.count(CURSOR)
    placeholder_counts = [contents.count(marker) for marker in (PLACEHOLDER, ALT_PLACEHOLDER)]
    if cursor_count:
        if cursor_count != 1 or any(placeholder_counts):
            raise AmbiguousComposerError("multiple or mixed composer markers")
        position = contents.index(CURSOR)
        prefix, had_border = _marker_prefix(contents, position, len(CURSOR))
        if had_border and prefix != prefix.strip():
            raise AmbiguousComposerError("composer padding is ambiguous")
        if not had_border and prefix != prefix.strip():
            raise AmbiguousComposerError("composer whitespace is ambiguous")
        return prefix
    markers = [(marker, contents.count(marker)) for marker in (PLACEHOLDER, ALT_PLACEHOLDER)
               if marker in contents]
    if len(markers) == 1 and markers[0][1] == 1:
        marker = markers[0][0]
        prefix, _ = _marker_prefix(contents, contents.index(marker), len(marker))
        if prefix.strip():
            raise AmbiguousComposerError("placeholder is not isolated in the composer")
        return ""
    raise AmbiguousComposerError("composer is not empty or has no unambiguous cursor")


def run_command_detailed(argv):
    """Return raw command output, including nonzero results, for diagnostics."""
    try:
        result = subprocess.run(argv, capture_output=True, text=True, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise FreebuffSendError("could not execute local inspection command") from exc
    return CommandDiagnostic(
        result.returncode, result.stdout or "", result.stderr or "")


def run_command(argv):
    """Run one argv command; callers must never supply shell=True."""
    diagnostic = run_command_detailed(argv)
    if diagnostic.returncode != 0:
        detail = diagnostic.stderr.strip().splitlines()
        suffix = detail[-1] if detail else "exit " + str(diagnostic.returncode)
        raise FreebuffSendError("local command failed: " + suffix)
    return diagnostic.stdout


def _coerce_diagnostic(value):
    if isinstance(value, CommandDiagnostic):
        return value
    if isinstance(value, subprocess.CompletedProcess):
        return CommandDiagnostic(
            value.returncode, value.stdout or "", value.stderr or "")
    if isinstance(value, str):
        return CommandDiagnostic(0, value, "")
    raise FocusError("Terminal focus returned an invalid result")


LIST_TABS_SCRIPT = '''tell application "Terminal"
    set delim to character id 9
    set output to ""
    repeat with w in windows
        set wid to id of w
        set n to 0
        repeat with t in tabs of w
            set n to n + 1
            set output to output & (wid as text) & delim & (n as text) & delim & (tty of t) & delim & ((selected of t) as text) & delim & ((busy of t) as text) & linefeed
        end repeat
    end repeat
    return output
end tell'''

TYPE_SCRIPT = '''on run argv
    if (count of argv) is not 1 then error "expected one character"
    tell application "System Events"
        keystroke (item 1 of argv)
    end tell
end run'''

ENTER_SCRIPT = '''tell application "System Events" to key code 36'''


class TerminalBackend:
    """The only module boundary that executes ps or osascript."""

    def __init__(self, runner=None, diagnostic_runner=None):
        self.runner = runner if runner is not None else run_command
        self.diagnostic_runner = diagnostic_runner
        self._default_diagnostic_runner = runner is None and diagnostic_runner is None
        self.last_focus_diagnostic = None

    def _run_focus_command(self, argv):
        if self.diagnostic_runner is not None:
            return self.diagnostic_runner(argv)
        if self._default_diagnostic_runner:
            return run_command_detailed(argv)
        return self.runner(argv)

    def process(self, pid):
        output = self.runner(["ps", "-p", str(pid), "-o", "pid=", "-o", "tty=", "-o", "args="])
        parts = output.strip().split(None, 2)
        if len(parts) != 3:
            raise PreflightError("ps returned missing or ambiguous process data")
        try:
            actual_pid = int(parts[0])
        except ValueError as exc:
            raise PreflightError("ps returned an invalid PID") from exc
        return ProcessInfo(actual_pid, parts[1], parts[2])

    def list_tabs(self):
        output = self.runner(["osascript", "-e", LIST_TABS_SCRIPT])
        tabs = []
        for line in output.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) != 5:
                raise PreflightError("ambiguous Terminal tab mapping")
            try:
                window_id, tab_index = int(parts[0]), int(parts[1])
            except ValueError as exc:
                raise PreflightError("invalid Terminal window/tab ID") from exc
            if window_id <= 0 or tab_index <= 0:
                raise PreflightError("invalid Terminal window/tab ID")
            tabs.append(TabRef(window_id, tab_index, canonical_tty(parts[2]),
                               _boolean(parts[3]), _boolean(parts[4])))
        return tabs

    def state(self, tab):
        script = f'''tell application "Terminal"
    set delim to character id 9
    set w to window id {tab.window_id}
    set t to tab {tab.tab_index} of w
    return (tty of t) & delim & ((busy of t) as text) & delim & ((selected of t) as text) & delim & ((frontmost of w) as text) & delim & (name of w)
end tell'''
        parts = self.runner(["osascript", "-e", script]).rstrip("\r\n").split("\t")
        if len(parts) != 5:
            raise FreebuffSendError("ambiguous Terminal tab state")
        return TabState(canonical_tty(parts[0]), _boolean(parts[1]), _boolean(parts[2]),
                        _boolean(parts[3]), parts[4])

    def contents(self, tab):
        script = f'''tell application "Terminal"
    return contents of tab {tab.tab_index} of window id {tab.window_id}
end tell'''
        return self.runner(["osascript", "-e", script])

    def focus(self, tab):
        # Numeric IDs come from the fresh tty mapping; no window number is guessed.
        script = f'''tell application "Terminal"
    activate
    set miniaturized of window id {tab.window_id} to false
    set visible of window id {tab.window_id} to true
    set frontmost of window id {tab.window_id} to true
    set selected of tab {tab.tab_index} of window id {tab.window_id} to true
    repeat 20 times
        if frontmost of window id {tab.window_id} then exit repeat
        delay 0.1
    end repeat
    return frontmost of window id {tab.window_id}
end tell'''
        self.last_focus_diagnostic = None
        argv = ["osascript", "-e", script]
        try:
            raw = self._run_focus_command(argv)
        except FreebuffSendError as exc:
            raise FocusError("Terminal focus command failed; " + str(exc)) from exc
        except (OSError, subprocess.SubprocessError) as exc:
            diagnostic = CommandDiagnostic(
                getattr(exc, "returncode", -1), getattr(exc, "stdout", "") or "",
                getattr(exc, "stderr", "") or str(exc))
            self.last_focus_diagnostic = diagnostic
            raise FocusError(
                "Terminal focus command failed; " + diagnostic.describe()) from exc
        diagnostic = _coerce_diagnostic(raw)
        self.last_focus_diagnostic = diagnostic
        if diagnostic.returncode != 0:
            raise FocusError(
                "Terminal focus command failed; " + diagnostic.describe())
        normalized = diagnostic.stdout.strip().lower()
        if normalized not in {"true", "false"}:
            raise FocusError(
                "Terminal focus returned malformed output; " + diagnostic.describe())
        reported = normalized == "true"
        self.last_focus_diagnostic = CommandDiagnostic(
            diagnostic.returncode, diagnostic.stdout, diagnostic.stderr, reported)
        # False is an advisory report, never a successful focus verification.
        return reported

    def focus_state(self, tab):
        script = f'''tell application "Terminal"
    set delim to character id 9
    set w to window id {tab.window_id}
    set t to tab {tab.tab_index} of w
    set targetTTY to tty of t
    set targetSelected to selected of t
    set targetFrontmost to frontmost of w
    set targetName to name of w
    set frontId to -1
    repeat with candidate in windows
        if frontmost of candidate then set frontId to id of candidate
    end repeat
end tell
tell application "System Events"
    set terminalFrontmost to frontmost of process "Terminal"
end tell
return targetTTY & delim & (targetSelected as text) & delim & (targetFrontmost as text) & delim & targetName & delim & (terminalFrontmost as text) & delim & (frontId as text)'''
        parts = self.runner(["osascript", "-e", script]).rstrip("\r\n").split("\t")
        if len(parts) != 6:
            raise FocusError("ambiguous frontmost Terminal state")
        try:
            front_window_id = int(parts[5])
        except ValueError as exc:
            raise FocusError("invalid frontmost Terminal window id") from exc
        return FocusState(canonical_tty(parts[0]), _boolean(parts[1]), _boolean(parts[2]),
                          parts[3], _boolean(parts[4]), parts[3], front_window_id)

    def type_character(self, char):
        if not isinstance(char, str) or len(char) != 1:
            raise ValueError("type_character accepts exactly one character")
        # argv keeps message text out of AppleScript source.
        self.runner(["osascript", "-e", TYPE_SCRIPT, "--", char])

    def enter(self):
        self.runner(["osascript", "-e", ENTER_SCRIPT])


class FreebuffSender:
    def __init__(self, backend=None, sleep=None):
        self.backend = backend if backend is not None else TerminalBackend()
        self.sleep = sleep if sleep is not None else time.sleep

    def _validate_process(self, pid, tty):
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            raise PreflightError("PID must be a positive integer")
        expected_tty = canonical_tty(tty)
        info = self.backend.process(pid)
        if info.pid != pid:
            raise PreflightError("PID changed during preflight")
        if canonical_tty(info.tty) != expected_tty:
            raise PreflightError(f"PID {pid} is on {info.tty}, not {expected_tty}")
        try:
            argv = shlex.split(info.args)
        except ValueError as exc:
            raise PreflightError("could not parse Freebuff PID args") from exc
        if not argv or os.path.basename(argv[0]) != "freebuff":
            raise PreflightError(f"PID {pid} args are not Freebuff: {info.args!r}")
        return expected_tty

    def _find_tab(self, expected_tty):
        matches = [tab for tab in self.backend.list_tabs()
                   if canonical_tty(tab.tty) == expected_tty]
        if len(matches) != 1:
            raise PreflightError(
                f"{expected_tty} maps to {len(matches)} Terminal tabs; expected exactly one")
        return matches[0]

    def _read_composer(self, tab):
        state = self.backend.state(tab)
        if canonical_tty(state.tty) != canonical_tty(tab.tty):
            raise AmbiguousComposerError("tab tty changed while reading composer")
        contents = self.backend.contents(tab)
        draft = extract_draft(contents)
        # Terminal's busy flag only means a foreground CLI exists. Require the
        # idle new-task placeholder instead of treating that flag as AI state.
        if draft == "" and contents.count(PLACEHOLDER) != 1:
            raise ComposerError("composer is not idle and empty; no keys sent")
        return draft

    def preflight(self, pid=DEFAULT_PID, tty=DEFAULT_TTY):
        """Inspect process, mapping, and composer without focus or keystrokes."""
        expected_tty = self._validate_process(pid, tty)
        tab = self._find_tab(expected_tty)
        draft = self._read_composer(tab)
        if draft != "":
            raise ComposerError("composer is nonempty; no keys sent")
        return PreflightResult(pid, expected_tty, tab)

    def _refresh_mapping(self, tab, pid, expected_tty):
        self._validate_process(pid, expected_tty)
        current = self._find_tab(expected_tty)
        if current.identity() != tab.identity():
            raise FocusError("Terminal mapping changed; aborting instead of using a new window")
        return current

    def _verify_focus(self, tab, pid, expected_tty):
        # All read-only revalidation happens before the final focus query.
        current = self._refresh_mapping(tab, pid, expected_tty)
        state = self.backend.focus_state(current)
        if canonical_tty(state.tty) != expected_tty:
            raise FocusError("focused tab tty does not match the mapped tty")
        if not (state.selected and state.window_frontmost and state.terminal_frontmost):
            raise FocusError("Terminal or mapped tab is not frontmost")
        if state.front_window_id != current.window_id:
            raise FocusError("Terminal front window ID is not the mapped Freebuff window")
        return current

    def _verify_focus_with_diagnostic(self, tab, pid, expected_tty, diagnostic):
        try:
            return self._verify_focus(tab, pid, expected_tty)
        except FocusError as exc:
            if diagnostic is None:
                raise
            raise FocusError(
                str(exc) + "; focus diagnostic: " + diagnostic.describe()) from exc

    def send(self, message, *, authorized=False, pid=DEFAULT_PID, tty=DEFAULT_TTY):
        """Send exactly message with two verified Enters, or abort without retrying."""
        if authorized is not True:
            raise AuthorizationError("send requires explicit authorized=True / --authorize-send")
        validate_message(message)
        checked = self.preflight(pid=pid, tty=tty)
        expected_tty = checked.tty
        tab = self._refresh_mapping(checked.tab, pid, expected_tty)
        focus_result = None
        try:
            focus_result = self.backend.focus(tab)
        finally:
            focus_diagnostic = getattr(self.backend, "last_focus_diagnostic", None)
        if focus_result is not True and focus_result is not False:
            message = "Terminal focus returned an invalid advisory result"
            if focus_diagnostic is not None:
                message += "; focus diagnostic: " + focus_diagnostic.describe()
            raise FocusError(message)
        # False is advisory, not success. Independent verification is mandatory.
        self._verify_focus_with_diagnostic(tab, pid, expected_tty, focus_diagnostic)
        if self._read_composer(tab) != "":
            raise ComposerError("composer changed before typing; no keys sent")
        for char in message:
            self.backend.type_character(char)
            self.sleep(CHAR_DELAY)
        self.sleep(ENTER_DELAY)
        draft = self._read_composer(tab)
        if not _exact_equal(draft, message):
            raise DraftMismatchError(
                f"draft mismatch: expected {message!r}, got {draft!r}; no Enter sent")

        enters, responses = [], []
        for _ in range(2):
            verified = self._verify_focus_with_diagnostic(
                tab, pid, expected_tty, focus_diagnostic)
            # No inspection, focus change, or typing belongs between these two calls.
            if self.backend.enter() is False:
                raise FocusError("Enter keypress failed; no retry attempted")
            enters.append(verified)
            # Read-only response inspection happens after the keypress. It is
            # also the required inspection after the first Enter.
            responses.append(self.backend.contents(verified))
        return SendResult(
            message, tab, tuple(enters), tuple(responses), focus_diagnostic)


class _UniqueMessage(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            parser.error(option_string + " may only be supplied once")
        setattr(namespace, self.dest, values)


def build_parser():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subparsers = parser.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--pid", type=int, default=DEFAULT_PID)
    common.add_argument("--tty", default=DEFAULT_TTY)
    preflight = subparsers.add_parser("preflight", parents=[common],
                                      help="read-only validation; never focuses or types")
    preflight.set_defaults(command="preflight")
    send = subparsers.add_parser("send", parents=[common],
                                 help="authorized two-Enter send")
    send.add_argument("--authorize-send", action="store_true",
                      help="explicitly authorize this exact message and two Enters")
    send.add_argument("--message", required=True, action=_UniqueMessage,
                      help="exact single-line message; passed without stripping")
    send.set_defaults(command="send")
    return parser


def main(argv=None, *, sender=None):
    args = build_parser().parse_args(argv)
    if args.command == "send" and not args.authorize_send:
        print("error: send requires --authorize-send", file=sys.stderr)
        return 2
    try:
        client = sender if sender is not None else FreebuffSender()
        if args.command == "preflight":
            result = client.preflight(pid=args.pid, tty=args.tty)
        else:
            result = client.send(args.message, authorized=args.authorize_send,
                                 pid=args.pid, tty=args.tty)
    except FreebuffSendError as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result.as_dict(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
