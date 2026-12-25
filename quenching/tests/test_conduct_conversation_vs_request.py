"""The conduct contract tells conversation from a request before acting, in both copies."""

import _paths  # noqa: F401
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
                self.assertIn("Five obligations hold in **every** task", text)
                self.assertIn("**Tell conversation from a request before acting.**", text)
                self.assertIn("A question is a doubt: answer it and stop", text)
                self.assertIn("check the fact, answer briefly and stop", text)
                self.assertIn("a request identified with confidence is executed without asking for an ok", text)

    def test_the_why_section_counts_every_obligation(self):
        for path in COPIES:
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                text = " ".join(path.read_text(encoding="utf-8").split())
                self.assertIn('"leave each pending item ready to continue" are not local preferences', text)

    def test_both_copies_carry_the_pending_item_obligation(self):
        for path in COPIES:
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                text = " ".join(path.read_text(encoding="utf-8").split())
                self.assertIn("**Leave each pending item ready to continue.**", text)
                self.assertIn("what you recommend and why, and the shortest way to go on", text)
                self.assertIn("who, what to ask and what waits until then", text)
                self.assertIn("An item that only informs stays in the report", text)


if __name__ == "__main__":
    unittest.main()
