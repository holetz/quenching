"""Structure of the recap `execute` shows before it asks for a missing approval.

It pins what breaks: the recap is reached from step 3 alone, the approval is settled before the
claim, an `autonomous` run never reaches it, the person has the three answers, and the `git log`
hides no change. How the recap reads is not pinned; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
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

    def test_a_revocation_is_shown_before_every_approval_question(self):
        recap = read(RECAP)
        self.assertLess(recap.index('specs_read(verb="status"'), recap.index("**1. Read.**"))
        self.assertIn("`revoke`", recap[:recap.index("**1. Read.**")])
        question = recap[recap.index("**3. Ask**"):recap.index("- **Approve**")]
        develop = (ROOT / "quenching/references/specs-develop/questions.md").read_text(encoding="utf-8")
        develop = develop[develop.index("## Approval"):develop.index("| Recommendation |")]
        for text in (question, develop):
            for said in ("`revoked`", "`date`", "`person`, else `by`", "`reason`"):
                self.assertIn(said, text)
        # Back from the runner the question is the recap's, never one of the NOTE alone.
        returned = read("via-runner.md").partition("**2. Relay")[2]
        self.assertIn("as in 1", returned)
        self.assertNotIn("human-in-context", returned)

    def test_a_block_on_an_approval_that_still_stands_launches_no_runner(self):
        returned = " ".join(read("via-runner.md").partition("**2. Relay")[2].split())
        sentence = next((s for s in re.split(r"(?<=\.) ", returned)
                         if "still shows `approved`" in s), "")
        self.assertIn("stops", sentence)
        self.assertIn("never launch", sentence)

    def test_a_revocation_under_way_launches_no_runner(self):
        returned = " ".join(read("via-runner.md").partition("**2. Relay")[2].split())
        self.assertIn("a revocation under way: say so and stop", returned)

    def test_an_answered_block_still_launches_the_runner_again(self):
        returned = " ".join(read("via-runner.md").partition("**2. Relay")[2].split())
        self.assertIn("launch the runner again with the same brief", returned)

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

    def test_the_log_starts_when_the_capture_day_begins_anywhere(self):
        # The capture day is local to who captured: at UTC+14 it begins at 10:00Z of the day before.
        since = re.search(r'--since="(<date>[^"]*)"', read(RECAP)).group(1)
        self.assertIn("date", STATUS_KEYS)
        with tempfile.TemporaryDirectory() as repo:
            def git(*argv, at=""):
                return subprocess.run(
                    ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.test", *argv],
                    env={**os.environ, "GIT_COMMITTER_DATE": at or "2026-12-31T00:00:00Z"},
                    capture_output=True, text=True, check=True).stdout.split()
            git("init", "-q")
            for at in ("2026-12-28T09:59:59Z", "2026-12-28T10:00:00Z", "2026-12-28T23:30:00Z"):
                git("commit", "-q", "--allow-empty", "-m", at, at=at)
            self.assertEqual(["2026-12-28T23:30:00Z", "2026-12-28T10:00:00Z"],
                             git("log", "--format=%s", "--since=" + since.replace("<date>", "2026-12-29")))

    def test_the_log_sees_a_merge_of_older_commits(self):
        # `--since` reads the commit date: without the merges, a PR written before the spec was
        # developed and merged after it would be missing.
        log = next(line for line in read(RECAP).splitlines() if line.startswith("git log"))
        self.assertIn("--first-parent", log)
        self.assertNotIn("--no-merges", log)


if __name__ == "__main__":
    unittest.main()
