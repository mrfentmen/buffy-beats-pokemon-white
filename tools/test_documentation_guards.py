import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import test_00_offline  # noqa: F401,E402


class DocumentationGuardTests(unittest.TestCase):
    def test_resume_documents_are_offline_and_authorization_gated(self):
        cases = {
            "CONTINUE_PROMPT.md": (
                "Work offline only", "fresh explicit bounded authorization",
                "Do not start the emulator", "WHITE_LAUNCH_BLOCKED",
            ),
            "PLAN.md": (
                "Historical plan only", "Tools and current restrictions",
                "Raw `mcp_client`, Kotlin UI players, and dev probes are not authorization",
            ),
            "docs/BEAT_PLAN.md": (
                "Historical route reference only", "Current rules and evidence protocol",
                "Offline build work uses typed RAM/ROM decoders and mocked tests only",
            ),
        }
        for relative, markers in cases.items():
            with self.subTest(document=relative):
                with open(os.path.join(ROOT, relative), encoding="utf-8") as handle:
                    text = handle.read()
                for marker in markers:
                    self.assertIn(marker, text)
                self.assertNotIn("python3 tools/mcp_client.py call", text)
                self.assertNotIn("tools/ocr.py needs", text)


if __name__ == "__main__":
    unittest.main()
