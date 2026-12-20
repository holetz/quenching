"""Structure of the autopilot conductor: the dirty base of step 1, the `## Design` write of step 4,
the resume channel of the invariants and the brief of step 5.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the step order and Done-when markers, the published calls (`git status --short`,
the `## Design` read and write, `session_cache`, `SendMessage`), the cited section of
`context-discipline.md`, the grant of the resume channel and the record fields a later round reads
(`dirty:`, `resumes:`, `launches`). The behavior once pinned as sentences moves to evals (spec 2618
task 1.5): telling the human's dirty paths from the run's; the two authorized answers and the stop
before the first launch; appending to `## Design` instead of rewriting it; writing every delegated
decision before the launch it governs; resuming an answered `needs-human:` in the same agent inside
the measured window, with the cold-relaunch exceptions; a resume not counting as a launch; and the
brief opening with its fixed text and closing with its variables.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import (
    assert_contract,
    assert_done_when,
    assert_step_order,
    assert_step_title,
    assert_tool_call,
    heading_titles,
    workflow_steps,
)

ROOT = Path(__file__).resolve().parents[2]
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"
CONTEXT_DISCIPLINE = ROOT / "docs/standards/automation/context-discipline.md"
TEXT = AUTOPILOT.read_text(encoding="utf-8")
STEPS = workflow_steps(AUTOPILOT)
CACHE_SECTION = "The prompt cache is a per-harness measurement"
ROUND_READER = "the next round's step 1, resuming from the round record"


def invariants() -> str:
    """The `## Invariants` section of the autopilot body."""
    return TEXT.split("## Invariants", 1)[1].split("\n## ", 1)[0]


def frontmatter_list(key: str) -> list[str]:
    head = TEXT.split("---")[1]
    line = next(x for x in head.splitlines() if x.startswith(f"{key}:"))
    return [x.strip() for x in re.split(r",(?![^(]*\))", line.split(":", 1)[1]) if x.strip()]


class WorkflowShape(unittest.TestCase):
    def test_the_eight_steps_are_in_order_with_their_markers(self):
        assert_step_order(self, AUTOPILOT, 1, 2, 3, 4, 5, 6, 7, 8)
        assert_done_when(self, AUTOPILOT, 1, 2, 3, 4, 5, 6, 7, 8)
        assert_step_title(self, AUTOPILOT, 1, "Health")
        assert_step_title(self, AUTOPILOT, 4, "Composition")
        assert_step_title(self, AUTOPILOT, 5, "Orchestrate")


class DirtyBaseDecision(unittest.TestCase):
    def test_step_1_reads_the_checkout_and_records_the_answer(self):
        body = STEPS[1]["body"]
        self.assertIn("`git status --short`", body)
        self.assertIn("origin/<base>", body)
        # Contract: a resumed round reads the `dirty:` line to tell the human's paths from its own.
        assert_contract(self, body, "`dirty: <n> path(s)", reader=ROUND_READER)
        # The stop marker of a round that cannot decide.
        self.assertIn("`STATE: blocked`", body)


class DecisionsPersistedInTheDesign(unittest.TestCase):
    def test_step_4_reads_the_design_before_it_writes_it(self):
        body = STEPS[4]["body"]
        read = assert_tool_call(self, body, "specs_read", verb="section", contains=('"Design"',))
        write = assert_tool_call(self, body, "specs_write", verb="section_write",
                                 contains=('heading="Design"',))
        self.assertLess(body.index(read), body.index(write), "the read must precede the write")

    def test_the_design_is_written_before_the_launch_of_step_5(self):
        # The decisions land in step 4, which runs before step 5 launches anything.
        assert_step_order(self, AUTOPILOT, 4, 5)
        assert_done_when(self, AUTOPILOT, 4)


class ResumeInsteadOfRelaunch(unittest.TestCase):
    def test_the_resume_channel_is_a_granted_call(self):
        self.assertIn("SendMessage({to: <agentId>})", invariants())
        self.assertIn("SendMessage", frontmatter_list("allowed-tools"))
        self.assertIn("SendMessage", STEPS[5]["body"])

    def test_the_window_is_read_from_the_cache_verb_and_the_cited_section(self):
        body = invariants()
        assert_tool_call(self, body, "components_read", verb="session_cache")
        self.assertIn(f"§{CACHE_SECTION}", body)
        self.assertIn(CACHE_SECTION, heading_titles(CONTEXT_DISCIPLINE.read_text(encoding="utf-8")))

    def test_the_round_record_counts_resumes_apart_from_launches(self):
        body = invariants()
        for field in ("`launches`", "`resumes`", "`resumes:`"):
            assert_contract(self, body, field, reader=ROUND_READER)


class BriefWithAStablePrefix(unittest.TestCase):
    def test_step_5_cites_the_cache_measurement(self):
        body = STEPS[5]["body"]
        assert_tool_call(self, body, "components_read", verb="session_cache")
        self.assertIn(CACHE_SECTION.split(" is ")[0], body)

    def test_the_orchestrator_brief_carries_its_ceiling(self):
        # Contract: the spec-orchestrator reads `maxWorkers=` from its prompt (its step 1).
        assert_contract(self, STEPS[5]["body"], "`maxWorkers=<n>`",
                        reader="spec-orchestrator, protocol step 1")


if __name__ == "__main__":
    unittest.main()
