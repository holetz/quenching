"""Structure and record contract: no budget gate before approval, the build cost measured at conclude.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this file
keeps is the absence of the budget fields from the approval close, the order of the meter call
before the archive in conclude step 4, and the `buildCost` record fields `cq specs record` stores.
The behavior once pinned as sentences — approval never gating on a token budget, measuring only an
explicit build-only scope and never inferring it, an unmeasured Codex run being `unavailable`,
`maxRequestExposureTokens` reported per model and never as a context peak — moves to an eval
(spec 2618 task 1.5). The manual (`quenching/README.md`) is not instruction surface and keeps its
markers.
"""
from pathlib import Path
import re
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_step_title, assert_tool_call, workflow_steps

PLUGIN = Path(__file__).resolve().parents[1]
CLOSE = PLUGIN / "skills/quenching-specs/references/specs-develop/step-8-close.md"
QUESTIONS = PLUGIN / "references/specs-develop/questions.md"
CONCLUDE = PLUGIN / "skills/quenching-specs/references/conclude.md"
BUDGET_FIELDS = ("overBudget", "workerBudgetTokens")


def prose(path):
    raw = (PLUGIN / path).read_text(encoding="utf-8")
    return re.sub(r"\s+", " ", raw.replace("**", "").replace("`", ""))


def section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}.*?\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return match.group(1) if match else ""


class BuildSizeApproval(unittest.TestCase):
    def test_develop_runs_no_size_check_before_approval(self):
        # Structure: the close step reads no budget field and stops on no budget marker.
        close = CLOSE.read_text(encoding="utf-8")
        self.assertTrue(close.startswith("### 8. Close"))
        for marker in (*BUDGET_FIELDS, "STATE: blocked", "needs-human: <budget"):
            self.assertNotIn(marker, close)

    def test_shared_approval_rule_never_gates_on_a_budget(self):
        # Structure: the approval section exists and reads no budget field.
        close = section(QUESTIONS.read_text(encoding="utf-8"), "Approval —")
        self.assertTrue(close, "## Approval — is missing")
        for marker in BUDGET_FIELDS:
            self.assertNotIn(marker, close)

    def test_manual_describes_a_heuristic_without_guaranteeing_fit(self):
        text = prose("README.md")
        for marker in ("cq specs estimate", "bytes / 4", "200000", "never proves", "unresolved"):
            self.assertIn(marker, text)


class HumanAttentionAtDevelop(unittest.TestCase):
    def test_only_the_exception_is_classified_at_develop_and_recorded(self):
        refs = CLOSE.parent
        compose = (refs / "step-4-compose.md").read_text(encoding="utf-8")
        for marker in ("`decide`", "`review`", "`act`", "`0, 5, 15, 30, 60, 120`",
                       "Record nothing, except", "a written reason to pass the default",
                       "Never ask an agent how long"):
            self.assertIn(marker, compose)
        apply = (refs / "step-7-apply.md").read_text(encoding="utf-8")
        self.assertIn('specs_write(verb="effort", spec=<id>, decide=<n>', apply)


class ObservedCostAtConclude(unittest.TestCase):
    def test_measurement_precedes_archive_and_has_explicit_build_scope(self):
        # Order: step 4 runs the meter, then the record write, then the archive.
        assert_step_title(self, CONCLUDE, 4, "Outcome")
        step = workflow_steps(CONCLUDE)[4]["body"]
        meter = assert_tool_call(self, step, "components_read", verb="session_cost",
                                 contains=("transcript=",))
        record = assert_tool_call(self, step, "specs_write", verb="record",
                                  contains=('name="buildCost"',))
        promote = assert_tool_call(self, step, "specs_write", verb="promote")
        self.assertLess(step.index(meter), step.index(record))
        self.assertLess(step.index(record), step.index(promote))
        self.assertNotIn("cq session cost", CONCLUDE.read_text(encoding="utf-8"))
        # Contract: the `buildCost` record fields and statuses `cq specs record` stores and the
        # verifier/report read back.
        for literal in ('"status": "measured"', '"status": "unavailable"', '"measurements":',
                        '"source":', '"reason":'):
            assert_contract(self, step, literal, reader="cq specs record (buildCost)")
        # Structure: the meter fields the step reads are fields the meter publishes.
        meter_src = (PLUGIN / "assets/bin/quenching/session/commands/cost.py").read_text(
            encoding="utf-8")
        for field in ("byModel", "maxWindow"):
            self.assertIn(field, step)
            self.assertIn(field, meter_src)

    def test_agent_time_is_measured_by_the_verb_before_the_archive(self):
        step = workflow_steps(CONCLUDE)[4]["body"]
        measure = assert_tool_call(self, step, "specs_write", verb="agent_time",
                                   contains=("write=true",))
        promote = assert_tool_call(self, step, "specs_write", verb="promote")
        self.assertLess(step.index(measure), step.index(promote))


if __name__ == "__main__":
    unittest.main()
