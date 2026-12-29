"""Structure of the recap `execute` shows before it asks for a missing approval.

It pins what breaks: the recap is reached from step 3 alone, the approval is settled before the
claim, an `autonomous` run never reaches it, the person has the three answers, and the `git log`
date carries a time. How the recap reads is not pinned; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` imports
from _surface import assert_tool_call
from quenching.specs import contract

ROOT = Path(__file__).resolve().parents[2]
REFERENCES = ROOT / "quenching/skills/quenching-specs/references"
STEPS = REFERENCES / "specs-execute"
RECAP = "step-3b-recap.md"
STATUS_KEYS = set(contract.load_contract()["$defs"]["specStatus"]["properties"])


def read(name: str) -> str:
    return (STEPS / name).read_text(encoding="utf-8")


class ExecuteRecapTests(unittest.TestCase):
    def test_only_step_3_loads_the_recap(self):
        citing = [p.name for p in sorted(REFERENCES.rglob("*.md"))
                  if RECAP in p.read_text(encoding="utf-8")]
        self.assertEqual(["step-3-settle-the-approval.md"], citing)

    def test_the_autonomous_run_blocks_with_no_recap(self):
        bullet = re.search(r"- \*\*`approved` unset\*\*.*?(?=\n- )",
                           read("step-3-settle-the-approval.md"), re.S).group(0)
        self.assertIn(RECAP, bullet)
        self.assertIn("Under `autonomous`", bullet)
        self.assertIn("STATE: blocked", bullet)

    def test_the_approval_is_settled_before_the_claim(self):
        step_2 = read("step-2-tree-isolation-state.md")
        self.assertLess(step_2.index("step-3-settle-the-approval.md"),
                        step_2.index('specs_external(verb="claim_acquire"'))

    def test_the_approval_comes_back_to_the_claim(self):
        paragraph = next(p for p in read("step-2-tree-isolation-state.md").split("\n\n")
                         if "step-3-settle-the-approval.md" in p)
        self.assertIn("come back", paragraph)

    def test_a_held_or_waiting_spec_stops_before_the_recap(self):
        recap = read(RECAP)
        before = recap[:recap.index("**1. Read.**")]
        for said in ("`claim`", "`live`", "`mine`", "`steps`", "`open`", "`proposed`", "**stop**"):
            self.assertIn(said, before)
        self.assertLessEqual({"claim", "steps"}, STATUS_KEYS)

    def test_the_marks_of_files_are_no_path(self):
        self.assertIn("`(new)`", read(RECAP))
        self.assertIn("`(operational)`", read(RECAP))

    def test_the_person_approves_refines_or_stops(self):
        recap = read(RECAP)
        answers = re.findall(r"(?m)^- \*\*(\w+)\*\* →", recap)
        self.assertEqual(["Approve", "Refine", "Stop"], answers)
        assert_tool_call(self, recap, "specs_write", verb="record",
                         contains=('name="approved"', 'by="human-in-context"'))
        self.assertIn("references/develop.md", recap)

    def test_the_log_date_carries_a_time(self):
        # A bare `--since=<date>` takes the current time of day and drops that day's commits.
        since = re.search(r'--since="([^"]+)"', read(RECAP))
        self.assertIsNotNone(since)
        self.assertTrue(since.group(1).endswith("T00:00:00Z"), since.group(1))

    def test_the_log_counts_from_the_day_no_refinement_moves(self):
        # `records.refined.date` is stamped again by the refinement this step offers.
        self.assertIn('--since="<developed>', read(RECAP))
        self.assertIn("developed", STATUS_KEYS)

    def test_the_log_sees_a_merge_of_older_commits(self):
        # `--since` reads the commit date: without the merges, a PR written before the spec was
        # developed and merged after it would be missing.
        log = next(line for line in read(RECAP).splitlines() if line.startswith("git log"))
        self.assertIn("--first-parent", log)
        self.assertNotIn("--no-merges", log)


if __name__ == "__main__":
    unittest.main()
