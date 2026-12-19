"""The conduct contract tells conversation from a request before acting, in both copies."""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
COPIES = (
    ROOT / "docs" / "standards" / "agents" / "communication.md",
    ROOT / "quenching" / "assets" / "knowledge" / "standards" / "agents" / "communication.md",
)


class ConductSeparatesConversationFromRequestTest(unittest.TestCase):
    def test_both_copies_carry_the_obligation(self):
        for path in COPIES:
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                text = " ".join(path.read_text(encoding="utf-8").split())
                self.assertIn("Four obligations hold in **every** task", text)
                self.assertIn("**Tell conversation from a request before acting.**", text)
                self.assertIn("A question is a doubt: answer it and stop", text)
                self.assertIn("check the fact, answer briefly and stop", text)
                self.assertIn("a request identified with confidence is executed without asking for an ok", text)

    def test_the_why_section_counts_the_fourth(self):
        for path in COPIES:
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                text = " ".join(path.read_text(encoding="utf-8").split())
                self.assertIn('"tell conversation from a request" are not local preferences', text)


if __name__ == "__main__":
    unittest.main()
