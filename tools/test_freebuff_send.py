import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402
import freebuff_send as f


class FakeBackend:
    """In-memory Terminal/process double; no subprocess or AppleScript runs."""

    def __init__(self, tabs=None, contents=None, busy=False, focus_results=None,
                 process_info=None, listings=None, focus_result=True,
                 focus_delegate=None, focus_diagnostic=None):
        self.tabs = list(tabs) if tabs is not None else [
            f.TabRef(59, 1, f.DEFAULT_TTY)
        ]
        self.listings = list(listings) if listings is not None else []
        self.focus_result = focus_result
        self.focus_delegate = focus_delegate
        self.focus_diagnostic = focus_diagnostic
        self.last_focus_diagnostic = None
        self.contents_responses = list(contents) if contents is not None else [f.PLACEHOLDER]
        self.default_contents = f.PLACEHOLDER
        self.busy = busy
        self.focus_results = list(focus_results) if focus_results is not None else []
        self.process_info = process_info or f.ProcessInfo(f.DEFAULT_PID, "ttys001", "freebuff")
        self.events = []
        self.typed = []
        self.enter_count = 0
        self.title = "Freebuff"

    def process(self, pid):
        self.events.append(("process", pid))
        return self.process_info

    def list_tabs(self):
        self.events.append(("list",))
        if self.listings:
            return list(self.listings.pop(0))
        return list(self.tabs)

    def state(self, tab):
        self.events.append(("state", tab.window_id, tab.tab_index))
        return f.TabState(tab.tty, self.busy, True, True, self.title)

    def contents(self, tab):
        self.events.append(("contents", tab.window_id, tab.tab_index))
        if self.contents_responses:
            return self.contents_responses.pop(0)
        return self.default_contents

    def focus(self, tab):
        self.events.append(("focus", tab.window_id, tab.tab_index))
        if self.focus_delegate is not None:
            try:
                return self.focus_delegate.focus(tab)
            finally:
                self.last_focus_diagnostic = self.focus_delegate.last_focus_diagnostic
        reported = self.focus_result if self.focus_result is True or self.focus_result is False else None
        raw = "true\n" if self.focus_result is True else "false\n" if self.focus_result is False else ""
        self.last_focus_diagnostic = self.focus_diagnostic or f.CommandDiagnostic(
            0, raw, "", reported)
        return self.focus_result

    def focus_state(self, tab):
        self.events.append(("verify", tab.window_id, tab.tab_index))
        ok = self.focus_results.pop(0) if self.focus_results else True
        return f.FocusState(
            tab.tty, ok, ok, self.title, ok, self.title if ok else "Another window",
            front_window_id=tab.window_id if ok else -1
        )

    def type_character(self, char):
        self.events.append(("type", char))
        self.typed.append(char)

    def enter(self):
        self.enter_count += 1
        self.events.append(("enter", self.enter_count))
        if self.enter_count == 1:
            self.title = "Freebuff: ping"


def successful_backend(**kwargs):
    return FakeBackend(
        contents=[f.PLACEHOLDER, f.PLACEHOLDER, "ping▍", "after first", "after second"],
        **kwargs
    )


def backend_with_focus_result(result, **kwargs):
    delegate = f.TerminalBackend(runner=mock.Mock(return_value=result))
    return successful_backend(focus_delegate=delegate, **kwargs), delegate


def make_sender(backend):
    sleeps = []
    return f.FreebuffSender(backend=backend, sleep=sleeps.append), sleeps


def assert_no_key_or_focus(test, backend):
    test.assertFalse([event for event in backend.events
                      if event[0] in {"focus", "type", "enter"}])


class PreflightTests(unittest.TestCase):
    def test_preflight_remaps_by_tty_and_is_read_only(self):
        backend = FakeBackend(tabs=[
            f.TabRef(10, 1, "/dev/ttys002"),
            f.TabRef(59, 2, f.DEFAULT_TTY),
        ])
        sender, _ = make_sender(backend)
        result = sender.preflight()
        self.assertEqual((result.tab.window_id, result.tab.tab_index), (59, 2))
        self.assertEqual(result.tty, f.DEFAULT_TTY)
        assert_no_key_or_focus(self, backend)
        self.assertEqual([event[0] for event in backend.events],
                         ["process", "list", "state", "contents"])

    def test_missing_tty_is_rejected(self):
        backend = FakeBackend(tabs=[f.TabRef(10, 1, "/dev/ttys002")])
        sender, _ = make_sender(backend)
        with self.assertRaisesRegex(f.PreflightError, "0 Terminal tabs"):
            sender.preflight()
        assert_no_key_or_focus(self, backend)

    def test_duplicate_tty_is_rejected(self):
        backend = FakeBackend(tabs=[
            f.TabRef(59, 1, f.DEFAULT_TTY),
            f.TabRef(60, 1, "ttys001"),
        ])
        sender, _ = make_sender(backend)
        with self.assertRaisesRegex(f.PreflightError, "2 Terminal tabs"):
            sender.preflight()
        assert_no_key_or_focus(self, backend)

    def test_pid_args_and_tty_are_verified(self):
        cases = [
            f.ProcessInfo(f.DEFAULT_PID, "ttys001", "/bin/echo freebuff"),
            f.ProcessInfo(f.DEFAULT_PID, "ttys002", "freebuff"),
            f.ProcessInfo(9999, "ttys001", "freebuff"),
        ]
        for info in cases:
            with self.subTest(info=info):
                backend = FakeBackend(process_info=info)
                sender, _ = make_sender(backend)
                with self.assertRaises(f.PreflightError):
                    sender.preflight()
                assert_no_key_or_focus(self, backend)
                self.assertEqual([event[0] for event in backend.events], ["process"])

    def test_composer_parser_accepts_saved_placeholder_and_cursor(self):
        self.assertEqual(f.extract_draft("│  " + f.PLACEHOLDER + "   │"), "")
        self.assertEqual(f.extract_draft("│  ping▍   │"), "ping")
        self.assertEqual(f.extract_draft("ping▍"), "ping")

    def test_ambiguous_composer_is_rejected(self):
        for contents in ("ping", "ping▍▍", "prefix " + f.PLACEHOLDER, "   "):
            with self.subTest(contents=contents):
                with self.assertRaises(f.AmbiguousComposerError):
                    f.extract_draft(contents)


class SendTests(unittest.TestCase):
    def test_authorization_is_required_before_any_inspection(self):
        for authorized in (False, None, 1, "yes"):
            with self.subTest(authorized=authorized):
                backend = successful_backend()
                sender, _ = make_sender(backend)
                with self.assertRaises(f.AuthorizationError):
                    sender.send("ping", authorized=authorized)
                self.assertEqual(backend.events, [])

    def test_message_must_be_exact_and_single_line(self):
        for message in ("", " ping", "ping ", "ping\n", "ping\t", "ping▍"):
            with self.subTest(message=message):
                backend = successful_backend()
                sender, _ = make_sender(backend)
                with self.assertRaises(f.AuthorizationError):
                    sender.send(message, authorized=True)
                self.assertEqual(backend.events, [])

    def test_terminal_busy_flag_does_not_block_idle_composer(self):
        backend = successful_backend(busy=True)
        sender, _ = make_sender(backend)
        result = sender.send("ping", authorized=True)
        self.assertEqual(result.message, "ping")
        self.assertEqual(backend.enter_count, 2)

    def test_active_task_placeholder_is_not_idle(self):
        backend = FakeBackend(contents=[f.ALT_PLACEHOLDER])
        sender, _ = make_sender(backend)
        with self.assertRaisesRegex(f.ComposerError, "not idle"):
            sender.preflight()
        assert_no_key_or_focus(self, backend)
        self.assertEqual(backend.enter_count, 0)

    def test_nonempty_composer_aborts_before_focus_or_typing(self):
        backend = FakeBackend(contents=["old draft▍"])
        sender, _ = make_sender(backend)
        with self.assertRaisesRegex(f.ComposerError, "nonempty"):
            sender.send("ping", authorized=True)
        assert_no_key_or_focus(self, backend)
        self.assertEqual(backend.enter_count, 0)

    def test_composer_change_after_focus_aborts_before_typing(self):
        backend = FakeBackend(contents=[f.PLACEHOLDER, "new draft▍"])
        sender, _ = make_sender(backend)
        with self.assertRaisesRegex(f.ComposerError, "changed before typing"):
            sender.send("ping", authorized=True)
        self.assertEqual(backend.typed, [])
        self.assertEqual(backend.enter_count, 0)

    def test_initial_focus_failure_aborts_before_typing(self):
        backend = successful_backend(focus_results=[False])
        sender, _ = make_sender(backend)
        with self.assertRaises(f.FocusError):
            sender.send("ping", authorized=True)
        self.assertEqual(backend.typed, [])
        self.assertEqual(backend.enter_count, 0)

    def test_focus_command_failure_aborts_before_typing(self):
        backend = successful_backend(focus_result=False, focus_results=[False])
        sender, _ = make_sender(backend)
        with self.assertRaises(f.FocusError):
            sender.send("ping", authorized=True)
        self.assertEqual(backend.typed, [])
        self.assertEqual(backend.enter_count, 0)

    def test_mapping_change_before_focus_aborts_without_focus(self):
        backend = successful_backend(listings=[
            [f.TabRef(59, 1, f.DEFAULT_TTY)],
            [f.TabRef(60, 1, f.DEFAULT_TTY)],
        ])
        sender, _ = make_sender(backend)
        with self.assertRaisesRegex(f.FocusError, "mapping changed"):
            sender.send("ping", authorized=True)
        assert_no_key_or_focus(self, backend)

    def test_dropped_final_character_aborts_without_enter_or_retype(self):
        backend = FakeBackend(contents=[f.PLACEHOLDER, f.PLACEHOLDER, "pin▍"])
        sender, _ = make_sender(backend)
        with self.assertRaisesRegex(f.DraftMismatchError, "no Enter sent"):
            sender.send("ping", authorized=True)
        self.assertEqual(backend.typed, list("ping"))
        self.assertEqual(backend.enter_count, 0)
        self.assertEqual(len([event for event in backend.events if event[0] == "type"]), 4)

    def test_mismatched_or_ambiguous_draft_never_reaches_enter(self):
        for draft, error in (("pingx▍", f.DraftMismatchError),
                             ("ping", f.AmbiguousComposerError)):
            with self.subTest(draft=draft):
                backend = FakeBackend(contents=[f.PLACEHOLDER, f.PLACEHOLDER, draft])
                sender, _ = make_sender(backend)
                with self.assertRaises(error):
                    sender.send("ping", authorized=True)
                self.assertEqual(backend.enter_count, 0)
                self.assertEqual(backend.typed, list("ping"))

    def test_two_enters_are_each_immediately_preceded_by_verification(self):
        backend = successful_backend()
        sender, sleeps = make_sender(backend)
        result = sender.send("ping", authorized=True)
        self.assertEqual(result.message, "ping")
        self.assertEqual(len(result.enters), 2)
        self.assertEqual(result.responses, ("after first", "after second"))
        self.assertEqual(backend.typed, list("ping"))
        self.assertEqual(backend.enter_count, 2)
        enter_indexes = [i for i, event in enumerate(backend.events) if event[0] == "enter"]
        self.assertEqual(len(enter_indexes), 2)
        for index in enter_indexes:
            self.assertEqual(backend.events[index - 1][0], "verify")
        self.assertFalse([event for event in backend.events[enter_indexes[0] + 1:enter_indexes[1]]
                          if event[0] == "type"])
        self.assertEqual(len([event for event in backend.events if event[0] == "focus"]), 1)
        self.assertEqual(sleeps, [f.CHAR_DELAY] * 4 + [f.ENTER_DELAY])

    def test_result_output_summarizes_responses_instead_of_dumping_terminal(self):
        backend = successful_backend()
        sender, _ = make_sender(backend)
        result = sender.send("ping", authorized=True)
        payload = result.as_dict()
        self.assertEqual([item["tail"] for item in payload["responses"]],
                         ["after first", "after second"])
        self.assertEqual([item["characters"] for item in payload["responses"]],
                         [len("after first"), len("after second")])
        self.assertTrue(all(len(item["sha256"]) == 64 for item in payload["responses"]))

    def test_failed_enter_is_not_retried(self):
        backend = successful_backend()
        sender, _ = make_sender(backend)
        with mock.patch.object(backend, "enter", side_effect=[None, False]) as enter:
            with self.assertRaisesRegex(f.FocusError, "no retry"):
                sender.send("ping", authorized=True)
        self.assertEqual(enter.call_count, 2)
        self.assertEqual(backend.typed, list("ping"))

    def test_second_focus_failure_prevents_second_enter_without_retype(self):
        backend = successful_backend(focus_results=[True, True, False])
        sender, _ = make_sender(backend)
        with self.assertRaises(f.FocusError):
            sender.send("ping", authorized=True)
        self.assertEqual(backend.enter_count, 1)
        self.assertEqual(backend.typed, list("ping"))
        self.assertEqual(len([event for event in backend.events if event[0] == "type"]), 4)


class CliTests(unittest.TestCase):
    def test_preflight_only_cli_is_read_only(self):
        backend = FakeBackend()
        sender, _ = make_sender(backend)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = f.main(["preflight", "--pid", "1493", "--tty", "/dev/ttys001"],
                            sender=sender)
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output.getvalue())["window_id"], 59)
        assert_no_key_or_focus(self, backend)

    def test_send_cli_requires_authorization_before_constructing_sender(self):
        backend = successful_backend()
        sender, _ = make_sender(backend)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            status = f.main(["send", "--message", "ping"], sender=sender)
        self.assertEqual(status, 2)
        self.assertIn("--authorize-send", errors.getvalue())
        self.assertEqual(backend.events, [])

    def test_send_cli_requires_message(self):
        backend = successful_backend()
        sender, _ = make_sender(backend)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                f.main(["send", "--authorize-send"], sender=sender)
        self.assertEqual(backend.events, [])

    def test_send_cli_rejects_duplicate_message(self):
        backend = successful_backend()
        sender, _ = make_sender(backend)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                f.main(["send", "--authorize-send", "--message", "ping",
                        "--message", "ping"], sender=sender)
        self.assertEqual(backend.events, [])


class BackendTests(unittest.TestCase):
    def test_ps_and_read_only_osascript_are_mocked(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs))
            if argv[0] == "ps":
                output = "1493 ttys001 freebuff\n"
            elif "repeat with w in windows" in argv[-1]:
                output = "59\t1\t/dev/ttys001\ttrue\tfalse\n\n"
            elif "return contents of tab" in argv[-1]:
                output = f.PLACEHOLDER
            else:
                output = ""
            return subprocess.CompletedProcess(argv, 0, output, "")

        with mock.patch.object(f.subprocess, "run", side_effect=fake_run):
            backend = f.TerminalBackend()
            info = backend.process(1493)
            tabs = backend.list_tabs()
            contents = backend.contents(tabs[0])
        self.assertEqual(info.args, "freebuff")
        self.assertEqual(tabs[0].window_id, 59)
        self.assertEqual(contents, f.PLACEHOLDER)
        self.assertEqual(len(calls), 3)
        for argv, kwargs in calls:
            self.assertNotIn("shell", kwargs)
            self.assertTrue(kwargs["capture_output"])
            self.assertTrue(kwargs["text"])
            if argv[0] == "osascript":
                script = argv[-1]
                self.assertNotIn("activate", script)
                self.assertNotIn("keystroke", script)
                self.assertNotIn("key code", script)

    def test_action_text_is_passed_as_argv_not_applescript_source(self):
        runner = mock.Mock(return_value="")
        backend = f.TerminalBackend(runner=runner)
        backend.type_character("g")
        argv = runner.call_args.args[0]
        self.assertEqual(argv[-2:], ["--", "g"])
        self.assertNotIn('"g"', argv[2])
        self.assertNotIn("keystroke g", argv[2])
        backend.enter()
        self.assertIn("key code 36", runner.call_args.args[0][-1])


class FocusActivationTests(unittest.TestCase):
    def test_focus_restores_window_and_waits_for_frontmost(self):
        runner = mock.Mock(return_value="true\n")
        backend = f.TerminalBackend(runner=runner)
        self.assertTrue(backend.focus(f.TabRef(59, 1, f.DEFAULT_TTY)))
        script = runner.call_args.args[0][-1]
        self.assertIn("set miniaturized of window id 59 to false", script)
        self.assertIn("set visible of window id 59 to true", script)
        self.assertIn("repeat 20 times", script)
        self.assertIn("delay 0.1", script)
        self.assertIn("return frontmost of window id 59", script)
        runner.return_value = "false\n"
        self.assertFalse(backend.focus(f.TabRef(59, 1, f.DEFAULT_TTY)))

    def test_failed_focus_stops_before_typing_or_enter(self):
        backend = successful_backend(focus_result=False, focus_results=[False])
        sender, _ = make_sender(backend)
        with self.assertRaises(f.FocusError):
            sender.send("ping", authorized=True)
        self.assertEqual(backend.typed, [])
        self.assertEqual(backend.enter_count, 0)


class FocusDiagnosticTests(unittest.TestCase):
    def test_advisory_false_still_requires_independent_verification(self):
        backend, _ = backend_with_focus_result("false\n")
        sender, _ = make_sender(backend)
        with mock.patch.object(sender, "_verify_focus", wraps=sender._verify_focus) as verify:
            result = sender.send("ping", authorized=True)
        self.assertEqual(verify.call_count, 3)  # Initial check plus both Enters.
        self.assertEqual(backend.enter_count, 2)
        self.assertIs(backend.last_focus_diagnostic.reported, False)
        payload = result.as_dict()
        self.assertIs(payload["focus_diagnostic"]["reported"], False)
        self.assertEqual(payload["focus_diagnostic"]["stdout"], "false\n")

        failed, _ = backend_with_focus_result("false\n", focus_results=[False])
        failed_sender, _ = make_sender(failed)
        with mock.patch.object(
                failed_sender, "_verify_focus", wraps=failed_sender._verify_focus) as verify:
            with self.assertRaises(f.FocusError) as raised:
                failed_sender.send("ping", authorized=True)
        self.assertEqual(verify.call_count, 1)
        self.assertEqual(failed.typed, [])
        self.assertEqual(failed.enter_count, 0)
        self.assertIs(failed.last_focus_diagnostic.reported, False)
        self.assertIn("false", str(raised.exception))

    def test_empty_malformed_and_nonzero_focus_abort_before_verification_or_input(self):
        results = [
            "",
            "not-a-boolean\n",
            subprocess.CompletedProcess(
                ["osascript"], 7, "partial stdout\n", "raw focus stderr\n"),
        ]
        for result in results:
            with self.subTest(result=result):
                backend, _ = backend_with_focus_result(result)
                sender, _ = make_sender(backend)
                with mock.patch.object(
                        sender, "_verify_focus", wraps=sender._verify_focus) as verify:
                    with self.assertRaises(f.FocusError) as raised:
                        sender.send("ping", authorized=True)
                verify.assert_not_called()
                self.assertEqual(backend.typed, [])
                self.assertEqual(backend.enter_count, 0)
                diagnostic = backend.last_focus_diagnostic
                self.assertIsNotNone(diagnostic)
                self.assertIsNone(diagnostic.reported)
                self.assertIn("stdout", str(raised.exception))
                if isinstance(result, subprocess.CompletedProcess):
                    self.assertEqual(diagnostic.returncode, 7)
                    self.assertEqual(diagnostic.stdout, "partial stdout\n")
                    self.assertEqual(diagnostic.stderr, "raw focus stderr\n")
                    self.assertIn("raw focus stderr", str(raised.exception))

    def test_sender_requires_matching_window_id(self):
        for front_id, succeeds in ((59, True), (-1, False), (60, False)):
            with self.subTest(front_id=front_id):
                backend = successful_backend()
                sender, _ = make_sender(backend)
                tab = backend.tabs[0]
                state = f.FocusState(
                    tab.tty, True, True, "Freebuff", True, "Freebuff", front_id)
                with mock.patch.object(backend, "focus_state", return_value=state):
                    if succeeds:
                        sender.send("ping", authorized=True)
                        self.assertEqual(backend.enter_count, 2)
                    else:
                        with self.assertRaises(f.FocusError):
                            sender.send("ping", authorized=True)
                        self.assertEqual(backend.typed, [])
                        self.assertEqual(backend.enter_count, 0)
        default_state = f.FocusState(
            f.DEFAULT_TTY, True, True, "Freebuff", True, "Freebuff")
        self.assertEqual(default_state.front_window_id, -1)

    def test_main_focus_failures_return_2_with_zero_input(self):
        cases = [
            ("false\n", [False]),
            ("", []),
            ("malformed\n", []),
            (subprocess.CompletedProcess(
                ["osascript"], 9, "raw stdout\n", "raw stderr\n"), []),
        ]
        for result, focus_results in cases:
            with self.subTest(result=result):
                backend, _ = backend_with_focus_result(
                    result, focus_results=focus_results)
                sender, _ = make_sender(backend)
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    status = f.main(
                        ["send", "--authorize-send", "--message", "ping"], sender=sender)
                self.assertEqual(status, 2)
                self.assertEqual(stdout.getvalue(), "")
                self.assertEqual(backend.typed, [])
                self.assertEqual(backend.enter_count, 0)
                self.assertIn("error:", stderr.getvalue())
                if isinstance(result, subprocess.CompletedProcess):
                    self.assertIn("raw stdout", stderr.getvalue())
                    self.assertIn("raw stderr", stderr.getvalue())

    def test_default_focus_runner_preserves_raw_nonzero_diagnostics(self):
        completed = subprocess.CompletedProcess(
            ["osascript"], 5, "raw out\n", "raw err\n")
        with mock.patch.object(f.subprocess, "run", return_value=completed) as run:
            backend = f.TerminalBackend()
            with self.assertRaises(f.FocusError) as raised:
                backend.focus(f.TabRef(59, 1, f.DEFAULT_TTY))
        run.assert_called_once()
        diagnostic = backend.last_focus_diagnostic
        self.assertEqual(diagnostic.returncode, 5)
        self.assertEqual(diagnostic.stdout, "raw out\n")
        self.assertEqual(diagnostic.stderr, "raw err\n")
        self.assertIn("raw out", str(raised.exception))
        self.assertIn("raw err", str(raised.exception))


class FocusWindowIdTests(unittest.TestCase):
    def test_focus_state_uses_terminal_window_id_not_system_events_window_list(self):
        runner = mock.Mock(return_value="/dev/ttys001\ttrue\ttrue\tFreebuff\ttrue\t59")
        backend = f.TerminalBackend(runner=runner)
        state = backend.focus_state(f.TabRef(59, 1, f.DEFAULT_TTY))
        self.assertEqual(state.front_window_id, 59)
        script = runner.call_args.args[0][-1]
        self.assertNotIn("name of front window of process", script)
        self.assertIn("repeat with candidate in windows", script)

    def test_verify_focus_accepts_matching_id_without_window_title(self):
        backend = FakeBackend()
        sender, _ = make_sender(backend)
        tab = backend.tabs[0]
        state = f.FocusState(tab.tty, True, True, "", True, "", tab.window_id)
        with mock.patch.object(backend, "focus_state", return_value=state):
            self.assertEqual(sender._verify_focus(tab, f.DEFAULT_PID, f.DEFAULT_TTY), tab)

    def test_verify_focus_rejects_missing_or_mismatched_id(self):
        for front_id in (-1, 60):
            with self.subTest(front_id=front_id):
                backend = FakeBackend()
                sender, _ = make_sender(backend)
                tab = backend.tabs[0]
                state = f.FocusState(tab.tty, True, True, "Freebuff", True, "Freebuff", front_id)
                with mock.patch.object(backend, "focus_state", return_value=state):
                    with self.assertRaises(f.FocusError):
                        sender._verify_focus(tab, f.DEFAULT_PID, f.DEFAULT_TTY)


if __name__ == "__main__":
    unittest.main()
