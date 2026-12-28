"""Prose check (spec 3263): the autopilot is what ranks, at the end of its step 2."""
import _paths  # noqa: F401
import re
import unittest
from pathlib import Path

BODY = (Path(__file__).resolve().parents[1] / "skills" / "quenching-specs" / "references"
        / "autopilot.md").read_text(encoding="utf-8")
STEP = BODY[BODY.index("### 2. Queue"):BODY.index("### 3. Map")]


class Ranking(unittest.TestCase):
    def test_the_sub_agent_ranks_from_the_rows_and_the_direction(self):
        for term in ('specs_read(verb="rank"', "`quenching-spec-scout`", "`direction:`",
                     "Write nothing.", "**Check the table**"):
            self.assertIn(term, STEP)

    def test_every_write_of_the_order_is_named(self):
        written = set(re.findall(r'specs_write\(verb="([a-z_]+)"', STEP[STEP.index("**The ranking.**"):]))
        self.assertEqual({"record", "service", "milestone_order"}, written)

    def test_the_report_prints_the_ranking(self):
        self.assertIn("Print: the ranking", BODY)


if __name__ == "__main__":
    unittest.main()
