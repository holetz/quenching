"""Contract of `shared.autonomy.executeVia` in the execute flow.

The flow is prose, so the test reads what the flow loads: with `session` step 1 only
names the key and the runner reference stays a link; with `runner` (the default) the reference launches the
spec-runner with the pointer brief and relays its fixed report.
"""
from pathlib import Path
import re
import unittest

import _paths  # noqa: F401
from quenching.config.autonomy import DEFAULTS

ROOT = Path(__file__).resolve().parents[2]
STEPS = ROOT / "quenching/skills/quenching-specs/references/specs-execute"
STEP_1 = (STEPS / "step-1-select-the-spec.md").read_text(encoding="utf-8")
VIA = (STEPS / "via-runner.md").read_text(encoding="utf-8")
EXECUTE = (ROOT / "quenching/skills/quenching-specs/references/execute.md").read_text(encoding="utf-8")


class ExecuteViaRunnerTests(unittest.TestCase):
    def test_default_is_runner(self):
        self.assertEqual("runner", DEFAULTS["executeVia"])

    def test_step_1_gates_the_runner_reference_on_the_key_and_on_holding_task(self):
        self.assertIn("shared.autonomy.executeVia", STEP_1)
        self.assertIn("via-runner.md", STEP_1)
        self.assertIn("`runner` (the default)", STEP_1)
        self.assertIn("`session`, or no `Task`", STEP_1)
        self.assertIn("a sub-agent never delegates", STEP_1)

    def test_the_session_path_reads_no_runner_text(self):
        # the flow index and the other steps never cite the reference: only step 1's gate does
        self.assertNotIn("via-runner", EXECUTE)
        for step in STEPS.glob("step-[2-7]*.md"):
            self.assertNotIn("via-runner", step.read_text(encoding="utf-8"), step.name)

    def test_the_runner_reference_launches_the_agent_with_the_pointer_brief(self):
        flat = " ".join(VIA.split())
        self.assertIn("spec-runner", flat)
        self.assertIn("`Task`", flat)
        self.assertIn("1,500 characters", flat)
        self.assertIn('Return format: agents/spec-runner.md, section "Return format"', flat)
        self.assertNotIn("quenching/agents/", flat)
        self.assertIn("pass `model` explicitly", flat)
        self.assertIn("`opus` on `high` or `xhigh`", flat)
        self.assertIn("Branch: <only when this run's input asked for a plain branch", flat)
        self.assertIn("No git stash, checkout or reset", flat)
        self.assertIn("never carries the word `autonomous` or `conclude`", flat)

    def test_the_runner_reference_relays_the_report_and_keeps_the_dialogue(self):
        flat = " ".join(VIA.split())
        self.assertIn("Relay the fixed report", flat)
        self.assertIn("NOTE: execute-done:", flat)
        self.assertIn("this session asks the human", flat)
        self.assertIn("never re-run it silently", flat)

    def test_the_approval_is_settled_before_the_launch(self):
        self.assertLess(VIA.index("step-3-settle-the-approval.md"), VIA.index("```text"))

    def test_declared_autonomy_chains_the_conclude_from_this_session(self):
        self.assertIn("run it here, unasked, when this run declared autonomy", " ".join(VIA.split()))

    def test_the_brief_example_fits_its_own_limit(self):
        block = re.search(r"```text\n(.*?)```", VIA, re.S).group(1)
        self.assertLess(len(block), 1500)

    def test_step_7_skips_the_mold_for_the_spec_runner(self):
        flat = " ".join((STEPS / "step-7-report-and-hand-off.md").read_text(encoding="utf-8").split())
        self.assertIn("`Return format: agents/spec-runner.md`", flat)

    def test_no_reference_cites_the_agents_by_the_source_only_path(self):
        refs = STEPS.parent
        for ref in list(refs.glob("*.md")) + list(STEPS.glob("*.md")):
            self.assertNotIn("quenching" + "/agents/spec-", ref.read_text(encoding="utf-8"), ref.name)

    def test_autopilot_adopts_the_recorded_pr(self):
        flat = " ".join((STEPS.parent / "autopilot.md").read_text(encoding="utf-8").split())
        self.assertIn("adopting the `pr` its `conclude` recorded", flat)


if __name__ == "__main__":
    unittest.main()
