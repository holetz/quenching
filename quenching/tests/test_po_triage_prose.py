"""Prose check (spec 2661): every `verb="forecast"` call cited by the PO playbooks names a
question."""
import _paths  # noqa: F401
import re
import unittest
from pathlib import Path

REFS = Path(__file__).resolve().parents[1] / "skills" / "quenching-specs" / "references"
QUESTION = re.compile(r"\b(items|epic|milestone|by|dues|what_if)=")


class ForecastProse(unittest.TestCase):
    def test_every_forecast_call_names_a_question(self):
        text = (REFS / "po/playbooks.md").read_text(encoding="utf-8")
        calls = re.findall(r'specs_read\(verb="forecast"[^)]*\)', text)
        self.assertTrue(calls)
        for call in calls:
            self.assertRegex(call, QUESTION, call)


class DirectLinksAndQueueProse(unittest.TestCase):
    """Spec 3287: the copied lists are of direct links, and a milestone is dated by the queue."""

    def test_the_playbook_says_both(self):
        text = " ".join((REFS / "po/playbooks.md").read_text(encoding="utf-8").split())
        self.assertIn("whole wanted list of direct links", text)
        self.assertIn('specs_read(verb="forecast", what_if=[""])', text)
        self.assertIn("`epic=<id>` and `milestone=<id>` ignore the queue", text)


if __name__ == "__main__":
    unittest.main()
