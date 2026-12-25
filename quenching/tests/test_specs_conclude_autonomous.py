"""Structure of the `autonomous` PR path of `conclude` and the runner's `PR:` report line.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the published `Skill` calls, the order of the steps, the named finding code, the
cited headings and the fixed `PR:` line the spec-orchestrator reads. The behavior guarantees
once pinned here as literal sentences — the autonomous run owning its own push, outside
`autonomous` the `low` path chaining the handoff and `medium`/`high`/`xhigh` naming it and
stopping, the generated-zone and union-only conflict answers, deleting only the listed paths
the branch added, and the orchestrator adopting the PR after the verifier PASS — move to evals
(spec 2618 task 1.5).
"""
from __future__ import annotations

import pathlib
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import (
    assert_contract,
    assert_step_order,
    assert_step_title,
    assert_tool_call,
    fenced_code,
    heading_titles,
    workflow_steps,
)

ROOT = pathlib.Path(__file__).resolve().parents[2]
CONCLUDE = ROOT / "quenching" / "skills" / "quenching-specs" / "references" / "conclude.md"
RUNNER = ROOT / "quenching" / "agents" / "spec-runner.md"
ZONES_STANDARD = ROOT / "docs" / "standards" / "architecture" / "generated-listings.md"
HOMES = ROOT / "quenching" / "references" / "knowledge-add" / "homes.md"
DEPLOY_CLI = ROOT / "quenching" / "assets" / "bin" / "quenching" / "deploy" / "cli.py"
STEPS = workflow_steps(CONCLUDE)


def step(number: int) -> str:
    """The flow's step `number`, with its linked file inlined where the link stood."""
    return STEPS[number]["body"]


class ConcludeAutonomous(unittest.TestCase):
    def test_it_invokes_pr_create_with_the_autonomous_word(self):
        # Structure: step 7 publishes the autonomous `pr-create` call inside a fenced block.
        body = step(7)
        assert_step_order(self, CONCLUDE, 7)
        assert_step_title(self, CONCLUDE, 7, "gate")
        self.assertIn('Skill("quenching-git", "pr-create <id> autonomous")', fenced_code(body))
        # Structure: a bold `autonomous` block of step 7 states that the run opens the PR.
        self.assertRegex(body, r"\*\*Under `autonomous`[^*\n]*\bPR\b")
        self.assertIn("pr-create <id> autonomous", body)

    def test_outside_autonomous_the_handoff_is_the_plain_pr_create_call(self):
        # Structure: step 7 publishes the plain `pr-create` call for the `low` path; the
        # named-handoff stop is behavior left to an eval (spec 2618 task 1.5).
        body = step(7)
        calls = re.findall(r'Skill\("quenching-git", "pr-create <id>"\)', fenced_code(body))
        self.assertEqual(len(calls), 1, "the plain pr-create Skill call must be published once")
        self.assertIn("`low`", body)

    def test_a_conflict_only_inside_a_generated_zone_is_mechanical(self):
        # Structure: the step names every zone of the standard's table itself (the deploy does not
        # install that standard), each owner verb is a valid published call, and the mechanical
        # command is `git merge-file --theirs`.
        body = step(7)
        self.assertNotIn("generated-listings.md", body)
        rows = re.findall(r"^\|.*?\| `<!-- (.+?)(?:-start)? -->` / ",
                          ZONES_STANDARD.read_text(encoding="utf-8"), re.M)
        self.assertEqual(len(rows), 3, rows)
        for marker in rows:
            self.assertIn(marker, body)
        assert_tool_call(self, body, "proof_write", verb="readme", contains=("write=true",))
        assert_tool_call(self, body, "ops_write", verb="registry", contains=("write=true",))
        assert_tool_call(self, body, "knowledge_write", verb="listing", contains=("write=true",))
        self.assertIn("git merge-file --theirs", body)
        self.assertIn("git merge --abort", body)
        self.assertIn("needs-human", body)

    def test_a_union_only_conflict_in_an_okf_index_listing_is_mechanical(self):
        # Structure: the `--union` command is published, the homes citation resolves to its
        # heading, and the stop path is `git merge --abort` plus `needs-human`.
        body = step(7)
        self.assertIn("git merge-file --union", body)
        self.assertIn("§Updating `index.md`", body)
        self.assertTrue(any(title.startswith("Updating `index.md`")
                            for title in heading_titles(HOMES.read_text(encoding="utf-8"))))
        self.assertIn("git merge --abort", body)
        self.assertIn("needs-human", body)

    def test_generated_files_the_base_manifest_does_not_own_are_deleted_then_rewritten(self):
        # Structure: the refusal code is one the deploy CLI publishes, and the command that reads
        # the added paths filters by `--diff-filter=A` over `origin/<base>...HEAD`.
        body = step(7)
        self.assertIn("ct-deploy-unowned", DEPLOY_CLI.read_text(encoding="utf-8"))
        self.assertIn("ct-deploy-unowned", body)
        self.assertIn("--diff-filter=A", body)
        self.assertIn("origin/<base>...HEAD", body)
        self.assertIn("git diff --name-only", body)


class RunnerReportsThePrRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = RUNNER.read_text(encoding="utf-8")
        cls.report = fenced_code(cls.text)

    def test_the_report_line_names_the_pr_record(self):
        # Contract: the spec-orchestrator reads the `PR:` line of the runner's fixed report.
        literal = "PR: <the url of the spec's `pr` record, or ->"
        assert_contract(self, self.report, literal, reader="the spec-orchestrator")
        line = next(line for line in self.report.splitlines() if line.startswith("PR:"))
        self.assertIn("`pr` record", line)

    def test_the_runner_adopts_rather_than_opens_a_second(self):
        # Structure: the runner names the provider PR call and the two agents that share it;
        # adopting on PASS is behavior left to an eval (spec 2618 task 1.5).
        self.assertIn("pr-create <id> autonomous", self.text)
        self.assertIn("spec-orchestrator", self.text)
        self.assertIn("spec-verifier", self.text)
        self.assertIn("ADOPTS", self.text)


if __name__ == "__main__":
    unittest.main()
