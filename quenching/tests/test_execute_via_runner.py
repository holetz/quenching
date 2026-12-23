"""Structure of `shared.autonomy.executeVia` in the execute flow.

With `session` step 1 only names the key and the runner reference stays a link; with `runner`
(the default) the reference launches the spec-runner with a pointer brief and relays its fixed
report. A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the key and its values, the link only step 1 carries, the order of the approval and
the launch, the brief's fields and size, the words it must never carry, and the fixed lines other
readers parse (`Return format: agents/spec-runner.md`, `NOTE: execute-done:`). The behavior once
pinned as sentences moves to evals (spec 2618 task 1.5): a sub-agent never delegating; passing
`model` explicitly, `opus` on `high`/`xhigh`; asking the human on a `needs-human:` and never
re-running a failure silently; chaining the conclude unasked under declared autonomy; and the
autopilot adopting the `pr` its `conclude` recorded.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call
from quenching.config.autonomy import DEFAULTS, EXECUTE_VIA

ROOT = Path(__file__).resolve().parents[2]
STEPS = ROOT / "quenching/skills/quenching-specs/references/specs-execute"
STEP_1 = (STEPS / "step-1-select-the-spec.md").read_text(encoding="utf-8")
VIA = (STEPS / "via-runner.md").read_text(encoding="utf-8")
EXECUTE = (ROOT / "quenching/skills/quenching-specs/references/execute.md").read_text(encoding="utf-8")
STEP_7 = (STEPS / "step-7-report-and-hand-off.md").read_text(encoding="utf-8")
BRIEF = re.search(r"```text\n(.*?)```", VIA, re.S).group(1)
RETURN_POINTER = "Return format: agents/spec-runner.md"


class ExecuteViaRunnerTests(unittest.TestCase):
    def test_default_is_runner(self):
        self.assertEqual("runner", DEFAULTS["executeVia"])

    def test_step_1_gates_the_runner_reference_on_the_key_and_on_holding_task(self):
        self.assertIn("shared.autonomy.executeVia", STEP_1)
        assert_tool_call(self, STEP_1, "config_read", verb="show", contains=("effective=true",))
        for value in EXECUTE_VIA:
            self.assertIn(f"`{value}`", STEP_1)
        self.assertIn("`Task`", STEP_1)
        link = re.search(r"\]\(([^)]*via-runner\.md)\)", STEP_1)
        self.assertIsNotNone(link, "step 1 must link the runner reference")
        self.assertTrue((STEPS / "via-runner.md").is_file())

    def test_the_session_path_reads_no_runner_text(self):
        # the flow index and the other steps never cite the reference: only step 1's gate does
        self.assertNotIn("via-runner", EXECUTE)
        for step in STEPS.glob("step-[2-7]*.md"):
            self.assertNotIn("via-runner", step.read_text(encoding="utf-8"), step.name)

    def test_the_runner_reference_launches_the_agent_with_the_pointer_brief(self):
        self.assertIn("spec-runner", VIA)
        self.assertIn("`Task`", VIA)
        self.assertIn("1,500 characters", VIA)
        self.assertNotIn("quenching/agents/", VIA)
        # Contract: the runner's execute step 7 reads this pointer to skip the report mold.
        assert_contract(self, BRIEF, f'{RETURN_POINTER}, section "Return format"',
                        reader="execute step 7, run by the spec-runner")
        for field in ("Base: <base>", "Spec: <id>", "Worktree:", "Branch:"):
            assert_contract(self, BRIEF, field, reader="spec-runner, reading its brief")

    def test_the_brief_never_carries_the_words_that_widen_the_runner(self):
        # A brief with either word makes the runner develop or conclude on its own.
        for word in ("autonomous", "conclude"):
            self.assertIsNone(re.search(rf"\b{word}\b", BRIEF), word)

    def test_the_brief_carries_the_git_boundary_sentence(self):
        # Contract: the spec-orchestrator's Git boundaries require it verbatim in every prompt.
        orchestrator = (ROOT / "quenching/agents/spec-orchestrator.md").read_text(encoding="utf-8")
        sentence = "No git stash, checkout or reset; work only in your worktree."
        assert_contract(self, orchestrator, sentence, reader="spec-runner (verbatim prompt line)")
        assert_contract(self, BRIEF, sentence, reader="spec-runner (verbatim prompt line)")

    def test_the_runner_reference_relays_the_report_by_state(self):
        # Contract: the runner returns this NOTE prefix (spec-runner.md), this session reads it.
        assert_contract(self, VIA, "NOTE: execute-done:", reader="via-runner step 2")
        for state in ("`continue`", "`blocked`", "`failed`"):
            self.assertIn(state, VIA)
        self.assertIn("**Done when:**", VIA)

    def test_the_approval_is_settled_before_the_launch(self):
        self.assertLess(VIA.index("step-3-settle-the-approval.md"), VIA.index("```text"))

    def test_the_brief_example_fits_its_own_limit(self):
        self.assertLess(len(BRIEF), 1500)

    def test_the_runner_follows_the_notes_rule(self):
        runner = (ROOT / "quenching/agents/spec-runner.md").read_text(encoding="utf-8")
        self.assertIn("specs-develop/notes.md", runner)

    def test_step_7_skips_the_mold_for_the_spec_runner(self):
        assert_contract(self, STEP_7, f"`{RETURN_POINTER}`", reader="execute step 7")

    def test_no_reference_cites_the_agents_by_the_source_only_path(self):
        refs = STEPS.parent
        for ref in list(refs.glob("*.md")) + list(STEPS.glob("*.md")):
            self.assertNotIn("quenching" + "/agents/spec-", ref.read_text(encoding="utf-8"), ref.name)


if __name__ == "__main__":
    unittest.main()
