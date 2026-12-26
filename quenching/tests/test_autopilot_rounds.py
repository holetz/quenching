"""Structure of the autopilot's rounds: the flags, the relevance labels, the resumable round record
and the launch ceiling.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the flags, the `shared.guidance.autopilot` key, the scout's four labels and the
`Outcome`/`promote` calls they lead to, the round record's path and fields a resumed round reads,
and the launch default the key's validation shares. The behavior once pinned as sentences — one
round by default, the queue taking the open members of earlier rounds, the next round opening in a
fresh context or stopping when a sub-agent cannot launch, an open round resuming at its next step,
and the ceiling binding the whole tree — moves to evals (spec 2618 task 1.5). The exact grant is
covered by `test_autopilot_budget.AutopilotTreeCeilingTests.test_allowed_tools_are_exactly_the_grant`.
"""
from __future__ import annotations

import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_step_order, assert_tool_call, workflow_steps
from quenching.config.autonomy import DEFAULTS

ROOT = Path(__file__).resolve().parents[2]
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"
TEXT = AUTOPILOT.read_text(encoding="utf-8")
STEPS = workflow_steps(AUTOPILOT)
ROUND_READER = "the next round's step 1, resuming from the round record"


class AutopilotRoundsTests(unittest.TestCase):
    def test_the_round_flags_exist(self):
        for flag in ("`--until-dry`", "`--until <date-time with offset>`", "`--max-launches <n>`"):
            self.assertIn(flag, TEXT)

    def test_the_launch_default_matches_the_key(self):
        self.assertIn("shared.autonomy.maxLaunches", TEXT)
        self.assertIn(f"default **{DEFAULTS['maxLaunches']}**", TEXT)

    def test_step_2_classifies_with_the_four_labels_and_abandons_with_evidence(self):
        body = STEPS[2]["body"]
        self.assertIn("`shared.guidance.autopilot`", body)
        for label in ("`relevant`", "`superseded`", "`stale`", "`needs-human`"):
            self.assertIn(label, body)
        assert_tool_call(self, body, "specs_write", verb="section_write",
                         contains=('heading="Outcome"',))
        assert_tool_call(self, body, "specs_write", verb="promote", contains=('outcome="abandoned"',))

    def test_step_2_settles_the_findings_of_an_archived_spec(self):
        body = STEPS[2]["body"]
        assert_tool_call(self, body, "specs_read", verb="findings")
        self.assertIn("`settle: true`", body)
        self.assertIn("`sp-element-unsupported`", body)
        for contains in (("resolve=", 'proof="spec:<ref>"', "from_state="),
                         ("reopen=", "from_state=")):
            assert_tool_call(self, body, "specs_write", verb="finding_set", contains=contains)

    def test_step_6_registers_each_finding_with_its_composite_and_head(self):
        body = STEPS[6]["body"]
        assert_tool_call(self, body, "specs_write", verb="finding_new",
                         contains=('stage="review"', "spec=<composite>", "commit=<head>"))
        assert_tool_call(self, body, "specs_write", verb="finding_set",
                         contains=("spec=<new spec>", 'from_state="open"'))
        self.assertIn("`sp-element-unsupported`", body)

    def test_the_findings_of_one_review_become_one_repair_that_is_not_reviewed_twice(self):
        body = STEPS[6]["body"]
        assert_tool_call(self, body, "specs_write", verb="repair_set", contains=("open=",))
        self.assertIn("`repair` block", body.split("The range gets one review.")[1].split("\n\n")[0])

    def test_step_2_sends_the_findings_of_a_stopped_repair_to_its_redesign(self):
        body = STEPS[2]["body"]
        self.assertIn("`Redesign after repair <ref>`", body)
        assert_tool_call(self, body, "specs_write", verb="finding_set",
                         contains=("spec=<that spec>", "from_state=<from>"))
        # The redesign is looked for before the row that gives the finding back.
        self.assertLess(body.index("Redesign after repair"), body.index("reopen=<why>"))

    def test_the_round_record_is_a_readable_contract(self):
        invariants = TEXT.split("## Invariants", 1)[1].split("\n## ", 1)[0]
        for field in ("autopilot/<date>/rounds.md", "`launches`", "`resumes`", "`open|closed`",
                      "`reviewer:`"):
            assert_contract(self, invariants, field, reader=ROUND_READER)
        # Step 1 reads the record before anything else of the round opens.
        self.assertIn("round record", STEPS[1]["body"])

    def test_the_stop_decision_follows_the_gate(self):
        assert_step_order(self, AUTOPILOT, 7, 8)
        self.assertIn("**fresh context**", STEPS[7]["body"])


if __name__ == "__main__":
    unittest.main()
