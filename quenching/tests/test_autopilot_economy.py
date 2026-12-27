"""Structure of the autopilot's mechanical capture, economy mode and filtered `validate` calls.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the published `create`/`link_add`/`pr_merge`/`validate` calls of steps 4 and 5, the
agents economy mode launches, the cited orchestrator protocol, the `merge-state` reason the merge
verb returns, the `launches` field and the grant. The behavior once pinned as sentences — the
economy threshold (at most two `low`/`medium` members), verifying once and syncing at the merge,
and the runner going back with `conclude` on `merge-state` — moves to evals (spec 2618 task 1.5).
The resume of a blocked economy worker by `SendMessage` is covered by
`test_autopilot_conductor.ResumeInsteadOfRelaunch.test_the_resume_channel_is_a_granted_call`.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call, tool_calls, workflow_steps

ROOT = Path(__file__).resolve().parents[2]
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"
MERGE_VERB = ROOT / "quenching/assets/bin/quenching/git/pull.py"
TEXT = AUTOPILOT.read_text(encoding="utf-8")
STEPS = workflow_steps(AUTOPILOT)


class MechanicalCaptureTests(unittest.TestCase):
    def test_step_4_creates_and_links_the_members_itself(self):
        body = STEPS[4]["body"]
        self.assertIn("**Mechanical capture", body)
        self.assertIn("**Decomposition", body)
        assert_tool_call(self, body, "specs_write", verb="create", contains=("name=", "complexity="))
        assert_tool_call(self, body, "specs_write", verb="link_add",
                         contains=("members=", '"group":', '"after":'))
        # No agent of the old delegation is named (neither exists in `quenching/agents/`).
        self.assertNotIn("spec-architect", TEXT)
        self.assertNotIn("`proposal-only`", TEXT)


class EconomyModeTests(unittest.TestCase):
    def test_step_5_names_both_modes_and_their_agents(self):
        body = STEPS[5]["body"]
        self.assertIn("**Economy mode.**", body)
        self.assertIn("**Otherwise**", body)
        for agent in ("quenching-spec-runner", "quenching-spec-verifier",
                      "quenching-spec-orchestrator"):
            self.assertIn(agent, body)
            self.assertTrue((ROOT / "quenching/agents" / f"{agent.removeprefix('quenching-')}.md")
                            .is_file(), agent)

    def test_the_acceptance_rules_are_cited_from_the_orchestrator(self):
        body = STEPS[5]["body"]
        self.assertIn("`agents/spec-orchestrator.md`", body)
        self.assertTrue((ROOT / "quenching/agents/spec-orchestrator.md").is_file())

    def test_economy_publishes_through_the_merge_verb_and_its_reason(self):
        body = STEPS[5]["body"]
        assert_tool_call(self, body, "git_external", verb="pr_merge")
        self.assertIn("`merge-state`", body)
        self.assertIn('reason="merge-state"', MERGE_VERB.read_text(encoding="utf-8"))
        self.assertIn("`conclude`", body)

    def test_a_repair_is_conducted_here_and_its_review_recorded(self):
        body = STEPS[5]["body"]
        self.assertLess(body.index("**A repair is conducted by this session"),
                        body.index("**Otherwise**"))
        self.assertIn("quenching-spec-reviewer", body)
        assert_tool_call(self, body, "specs_write", verb="repair_set", contains=("review=",))

    def test_launches_are_counted_and_no_grant_is_widened(self):
        # Contract: the round record's `launches` field, read by the next round and step 8.
        assert_contract(self, STEPS[5]["body"], "`launches`", reader="the round record (step 8)")
        head = TEXT.split("---")[1]
        line = next(x for x in head.splitlines() if x.startswith("allowed-tools:"))
        grant = [x.strip() for x in re.split(r",(?![^(]*\))", line.split(":", 1)[1])]
        self.assertEqual(["Bash(cq:*)", "Bash(cq.cmd:*)", "Bash(git:*)", "Bash", "Read", "Grep",
                          "Glob", "Agent", "Task", "TaskStop", "SendMessage"], grant)


class ValidateFilteredTests(unittest.TestCase):
    def test_every_validate_call_groups_by_code(self):
        """An unfiltered sweep returns the archive's warnings (~118k chars) into the conductor."""
        calls = [call for call in tool_calls(TEXT, "specs_read") if 'verb="validate"' in call]
        self.assertTrue(calls)
        for call in calls:
            self.assertIn("by_code=true", call)


if __name__ == "__main__":
    unittest.main()
