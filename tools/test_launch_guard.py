import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402

ROOT = Path(HERE).parent
REAL_LAUNCHER = ROOT / "run.sh"
FAKE_JAVA_RELATIVE = Path("tools/java/Contents/Home/bin/java")

# Reviewed full-script allowlist. Any added Java, exec, or other process-launch
# line changes the script and makes the fixture fail before subprocess.run.
EXPECTED_LAUNCHER = '''#!/bin/bash
# Disabled Pokémon White launcher. Emulator startup is blocked during offline reader work.
# Historical usage: ./run.sh /path/to/white.nds
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -x "$DIR/tools/java/Contents/Home/bin/java" ]; then
  JAVA="$DIR/tools/java/Contents/Home/bin/java"
elif [ -x /opt/homebrew/opt/openjdk@21/bin/java ]; then
  JAVA=/opt/homebrew/opt/openjdk@21/bin/java
else
  JAVA=java
fi
JAR="$DIR/tools/app/ai-plays-online-screen-mcp.jar"
ROM="${1:-$POKEMON_ROM}"
if [ -z "$ROM" ]; then
  echo "No ROM path. Use: ./run.sh /path/to/white.nds"
  exit 1
fi
if [ ! -f "$ROM" ]; then
  echo "ROM not found: $ROM"
  exit 1
fi
if [ ! -f "$JAR" ]; then
  echo "Patched jar missing: $JAR. Run tools/build_app.sh first."
  exit 1
fi
# shortcut: remove this guard only with fresh explicit bounded live authorization and jar verification.
echo "WHITE_LAUNCH_BLOCKED: autonomous emulator launch is disabled" >&2
exit 1
# Install the Pokemon White profile and walkthrough the app reads at startup.
# games.json is only copied when absent so local overrides are never overwritten.
DATA_DIR="${AI_PLAYS_ONLINE_DATA_DIR:-$HOME/.ai-plays-online}"
mkdir -p "$DATA_DIR/walkthroughs"
[ -f "$DATA_DIR/games.json" ] || cp "$DIR/harness/games.json" "$DATA_DIR/games.json"
cp "$DIR/harness/walkthroughs/pokemon-white.json" "$DATA_DIR/walkthroughs/pokemon-white.json"
export DECISION_BACKEND=mcp
export MCP_PORT="${MCP_PORT:-3333}"
# JAVA_OPTS is optional (for example: JAVA_OPTS="-Duser.home=/tmp/test-home").
exec "$JAVA" ${JAVA_OPTS:-} -jar "$JAR" "$ROM"
'''


def _reviewed_fixture_script(text):
    if text != EXPECTED_LAUNCHER:
        raise RuntimeError("unsafe launch fixture: full-script allowlist mismatch")
    replacements = (
        ('"$DIR/tools/java/Contents/Home/bin/java"', '"$FIXTURE_JAVA"'),
        ('/opt/homebrew/opt/openjdk@21/bin/java', '"$FIXTURE_JAVA"'),
        ('\n  JAVA=java\n', '\n  JAVA="$FIXTURE_JAVA"\n'),
        ('exec "$JAVA"', 'exec "$FIXTURE_JAVA"'),
    )
    for old, new in replacements:
        if old not in text:
            raise RuntimeError("unsafe launch fixture: approved Java target is missing")
        text = text.replace(old, new)
    for forbidden in ("/usr/bin/java", "/opt/homebrew", "JAVA=java", 'exec "$JAVA"'):
        if forbidden in text:
            raise RuntimeError("unsafe launch fixture: real Java target remains")
    return text


class LaunchGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.launcher = self.root / "run.sh"
        self.fixture_text = _reviewed_fixture_script(
            REAL_LAUNCHER.read_text(encoding="utf-8")
        )
        self.launcher.write_text(self.fixture_text, encoding="utf-8")

        self.rom = self.root / "dummy-white.nds"
        self.rom.write_bytes(b"dummy ROM; never emulated\n")
        self.jar = self.root / "tools/app/ai-plays-online-screen-mcp.jar"
        self.jar.parent.mkdir(parents=True)
        self.jar.write_bytes(b"dummy jar; never executed\n")

        games = self.root / "harness/games.json"
        games.parent.mkdir(parents=True)
        games.write_text("{}\n", encoding="utf-8")
        walkthrough = self.root / "harness/walkthroughs/pokemon-white.json"
        walkthrough.parent.mkdir(parents=True)
        walkthrough.write_text("{}\n", encoding="utf-8")

        self.java_log = self.root / "fake-java.log"
        self.side_effect_log = self.root / "side-effects.log"
        self.data_dir = self.root / "data"
        self.fake_java = self.root / FAKE_JAVA_RELATIVE
        self.fake_java.parent.mkdir(parents=True)
        self._write_executable(
            self.fake_java,
            "#!/bin/bash\n"
            "printf '%s\\n' \"$*\" >> \"$JAVA_LOG\"\n"
            "exit 99\n",
        )

        # PATH contains only fixture commands. mkdir/cp cannot perform writes;
        # dirname uses shell builtins; every Java fallback is also fake.
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self._write_executable(
            self.bin_dir / "dirname",
            "#!/bin/bash\n"
            "case \"${1:-}\" in\n"
            "  */*) printf '%s\\n' \"${1%/*}\" ;;\n"
            "  *) printf '%s\\n' \".\" ;;\n"
            "esac\n",
        )
        for name in ("mkdir", "cp"):
            self._write_executable(
                self.bin_dir / name,
                "#!/bin/bash\n"
                "printf '%s\\n' \"$0 $*\" >> \"$SIDE_EFFECT_LOG\"\n"
                "exit 99\n",
            )
        shutil.copy2(self.fake_java, self.bin_dir / "java")
        self.bin_dir.joinpath("java").chmod(0o755)

        self.env = {
            "PATH": str(self.bin_dir),
            "HOME": str(self.root / "home"),
            "LANG": "C",
            "LC_ALL": "C",
            "AI_PLAYS_ONLINE_DATA_DIR": str(self.data_dir),
            "WHITE_LIVE_AUTHORIZED": "1",
            "JAVA_LOG": str(self.java_log),
            "SIDE_EFFECT_LOG": str(self.side_effect_log),
            "FIXTURE_JAVA": str(self.fake_java),
            "JAVA_OPTS": "",
        }
        self._prove_fixture()

    def _write_executable(self, path, text):
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def _prove_fixture(self):
        if self.launcher.read_text(encoding="utf-8") != self.fixture_text:
            raise RuntimeError("unsafe launch fixture: script changed after review")
        executables = [self.fake_java, self.bin_dir / "java"]
        executables += [self.bin_dir / name for name in ("dirname", "mkdir", "cp")]
        if not all(os.access(path, os.X_OK) for path in executables):
            raise RuntimeError("unsafe launch fixture: fake process target is not executable")

    def run_launcher(self, *args):
        self._prove_fixture()
        return subprocess.run(
            ["/bin/bash", "--noprofile", "--norc", str(self.launcher),
             *(str(arg) for arg in args)],
            cwd=self.root,
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10,
            check=False,
        )

    def assert_no_launch_side_effects(self):
        self.assertFalse(self.java_log.exists(), "fake Java was invoked")
        self.assertFalse(self.side_effect_log.exists(), "mkdir/cp was invoked")
        self.assertFalse(self.data_dir.exists(), "launcher created the data directory")

    def test_authorization_environment_does_not_bypass_guard(self):
        result = self.run_launcher(self.rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("WHITE_LAUNCH_BLOCKED", result.stdout)
        self.assert_no_launch_side_effects()

    def test_missing_rom_preserves_diagnostic(self):
        missing = self.root / "missing.nds"
        result = self.run_launcher(missing)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"ROM not found: {missing}", result.stdout)
        self.assertNotIn("WHITE_LAUNCH_BLOCKED", result.stdout)
        self.assert_no_launch_side_effects()

    def test_missing_jar_preserves_diagnostic(self):
        self.jar.unlink()
        result = self.run_launcher(self.rom)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            f"Patched jar missing: {self.jar}. Run tools/build_app.sh first.",
            result.stdout,
        )
        self.assertNotIn("WHITE_LAUNCH_BLOCKED", result.stdout)
        self.assert_no_launch_side_effects()

    def test_no_rom_argument_preserves_diagnostic(self):
        result = self.run_launcher()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No ROM path. Use: ./run.sh /path/to/white.nds", result.stdout)
        self.assertNotIn("WHITE_LAUNCH_BLOCKED", result.stdout)
        self.assert_no_launch_side_effects()

    def test_full_script_allowlist_rejects_unapproved_process_lines(self):
        attacks = (
            "/usr/bin/java -version\n",
            "exec /usr/bin/java -version\n",
            "java -version\n",
            "/bin/echo attacked >> \"$JAVA_LOG\"\n",
        )
        for attack in attacks:
            with self.subTest(attack=attack):
                self.launcher.write_text(
                    self.fixture_text.replace(
                        'echo "WHITE_LAUNCH_BLOCKED', attack + 'echo "WHITE_LAUNCH_BLOCKED', 1,
                    ),
                    encoding="utf-8",
                )
                with mock.patch.object(subprocess, "run") as run:
                    with self.assertRaisesRegex(RuntimeError, "unsafe launch fixture"):
                        self.run_launcher(self.rom)
                    run.assert_not_called()
                self.assert_no_launch_side_effects()

    def test_fixture_has_minimal_environment_and_no_real_java_or_app_target(self):
        self.assertEqual(set(self.env), {
            "PATH", "HOME", "LANG", "LC_ALL", "AI_PLAYS_ONLINE_DATA_DIR",
            "WHITE_LIVE_AUTHORIZED", "JAVA_LOG", "SIDE_EFFECT_LOG",
            "FIXTURE_JAVA", "JAVA_OPTS",
        })
        self.assertEqual(self.env["PATH"], str(self.bin_dir))
        text = self.launcher.read_text(encoding="utf-8")
        for forbidden in (
            "/usr/bin/java", "/opt/homebrew", "JAVA=java", 'exec "$JAVA"',
            str(ROOT / "tools/app"),
        ):
            self.assertNotIn(forbidden, text)
        self.assertIn('exec "$FIXTURE_JAVA"', text)
        self.assertEqual(self.jar.read_bytes(), b"dummy jar; never executed\n")
        self.assert_no_launch_side_effects()


if __name__ == "__main__":
    unittest.main()
