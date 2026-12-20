"""Structure: the worker budget is a size estimate; only the conductor budget stops a run.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the runner's `## Budget` section and its citation, the absence of the `NOTE: budget:`
prefix (the one the autopilot relaunches on) from the runner, the section-boundary sub-step of
execute and its citation, and the orchestrator's conductor budget agreeing with the one
`session context` enforces. The behavior once pinned as sentences — the runner's estimate not being
a stop limit and the section boundary never being a question — moves to evals (spec 2618 task
1.5). The autopilot relaunching on `budget:` is covered by
`test_autopilot_budget.OrchestratorBudgetTests.test_the_audit_step_measures_and_returns_the_budget_note`.
The standard's own sentences are durable knowledge, outside the instruction surface, and stay pinned.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _flow import flow_text
from _surface import heading_titles
from quenching.session.commands.context import BUDGETS

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "quenching/agents/spec-runner.md"
ORCHESTRATOR = ROOT / "quenching/agents/spec-orchestrator.md"
SPECS = ROOT / "quenching/skills/quenching-specs/references"
STEP_5 = SPECS / "specs-execute/step-5-implement-tasks.md"
CADENCE = ROOT / "quenching/references/specs-execute/execution-cadence.md"
STANDARD = ROOT / "docs/standards/automation/context-discipline.md"
STANDARD_HEADINGS = heading_titles(STANDARD.read_text(encoding="utf-8"))


def flat(path):
    return re.sub(r"\s+", " ", flow_text(path))


class TheWorkerEstimateTests(unittest.TestCase):
    def test_runner_never_returns_a_budget_stop(self):
        runner = RUNNER.read_text(encoding="utf-8")
        budget = runner.split("## Budget", 1)[1].split("\n## ", 1)[0]
        self.assertIn("§Measured", budget)
        self.assertIn("Measured context budgets", STANDARD_HEADINGS)
        flat_runner = " ".join(runner.split())
        self.assertNotIn("NOTE: budget:", flat_runner)
        self.assertNotIn("budget stop", flat_runner)

    def test_execute_boundary_is_its_own_sub_step_with_its_citation(self):
        body = flat(SPECS / "execute.md")
        step = body[body.index("h. **At a section boundary"):body.index("**Pause if:**")]
        self.assertIn("§The section boundary", step)
        self.assertTrue(any(title.startswith("The section boundary")
                            for title in heading_titles(CADENCE.read_text(encoding="utf-8"))))
        self.assertNotIn("exit 1", step)


class TheConductorStopTests(unittest.TestCase):
    def test_orchestrator_budget_matches_the_enforced_conductor_budget(self):
        orchestrator = flat(ORCHESTRATOR)
        self.assertIn(f"{BUDGETS['conductor'] // 1000}k tokens", orchestrator)
        self.assertIn(f"{BUDGETS['worker'] // 1000}k", orchestrator)
        self.assertNotIn("budget stop without progress", orchestrator)


class TheStandardTests(unittest.TestCase):
    def test_standard_reserves_the_stop_for_the_conductor(self):
        standard = flat(STANDARD)

        self.assertIn("The worker budget is a size estimate, not a stop limit", standard)
        self.assertIn("Only the conductor budget is enforced", standard)
        self.assertNotIn("Only the worker budget is enforced", standard)


if __name__ == "__main__":
    unittest.main()
