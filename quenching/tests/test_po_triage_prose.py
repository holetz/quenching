"""Prose check (spec 2661): every `verb="forecast"` call cited by the PO playbooks and the triage
names a question, and the triage says the `rank` carries the current `priority`."""
import _paths  # noqa: F401
import re
import unittest
from pathlib import Path

REFS = Path(__file__).resolve().parents[1] / "skills" / "quenching-specs" / "references"
QUESTION = re.compile(r"\b(items|epic|milestone|by|dues|what_if)=")


class ForecastProse(unittest.TestCase):
    def test_every_forecast_call_names_a_question(self):
        for rel in ("po/playbooks.md", "triage.md"):
            text = (REFS / rel).read_text(encoding="utf-8")
            calls = re.findall(r'specs_read\(verb="forecast"[^)]*\)', text)
            if rel == "po/playbooks.md":
                self.assertTrue(calls, rel)
            for call in calls:
                self.assertRegex(call, QUESTION, f"{rel}: {call}")

    def test_triage_priority_comes_from_rank(self):
        text = (REFS / "triage.md").read_text(encoding="utf-8")
        self.assertIn("the `rank` call carries each spec's current `priority`", text)
        self.assertNotIn("The `list` call carries each spec's current `priority`", text)

    def test_triage_explains_a_place_that_comes_from_a_milestone(self):
        text = (REFS / "triage.md").read_text(encoding="utf-8")
        self.assertIn("A place that comes from a milestone is explained", text)
        self.assertIn("`milestone-order`", text)

    def test_triage_lists_the_findings_and_changes_none(self):
        text = (REFS / "triage.md").read_text(encoding="utf-8")
        self.assertIn('specs_read(verb="findings")', text)
        self.assertIn("`sp-element-unsupported`", text)
        self.assertNotIn("finding_set", text)


if __name__ == "__main__":
    unittest.main()
