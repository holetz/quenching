"""Structure of the `conclude` flow: step order, Done-when markers, links, calls, contract fields.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. The behavior
guarantees once pinned here as literal sentences — the rename sweep of step 2, the branch
vocabulary of step 3, the sweep's evidence rule and the post-step-5 write rule — move to evals
(spec 2618 task 1.5) and leave no wording pin in this file.
"""
from __future__ import annotations

import pathlib
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import (
    assert_contract,
    assert_done_when,
    assert_heading_order,
    assert_step_links_resolve,
    assert_step_order,
    assert_step_title,
    assert_tool_call,
    fenced_code,
    tool_calls,
    workflow_steps,
)

CONCLUDE = (pathlib.Path(__file__).resolve().parent.parent
            / "skills" / "quenching-specs" / "references" / "conclude.md")
STEPS = workflow_steps(CONCLUDE)


class ConcludeWorkflowStructure(unittest.TestCase):
    def test_the_nine_steps_are_numbered_in_order(self):
        # Fails if a `### N.` heading is dropped or two steps swap places.
        assert_step_order(self, CONCLUDE, 1, 2, 3, 4, 5, 6, 7, 8, 9)

    def test_every_step_keeps_its_done_when_marker(self):
        # Fails if any step loses its `**Done when:**` marker.
        assert_done_when(self, CONCLUDE, 1, 2, 3, 4, 5, 6, 7, 8, 9)

    def test_every_step_link_resolves_to_its_own_file(self):
        # Fails if a `Run it from [step N](...)` target is missing or names another step.
        assert_step_links_resolve(self, CONCLUDE)

    def test_the_invariants_follow_the_workflow(self):
        # Fails if either top-level section heading disappears or changes order.
        assert_heading_order(self, CONCLUDE.read_text(encoding="utf-8"),
                             "Workflow", "Invariants")


class ConcludeFlowSweep(unittest.TestCase):
    def test_the_sweep_is_its_own_step_before_the_gate(self):
        # Fails if step 6 is dropped, step 7 precedes it, or either heading loses its term.
        assert_step_order(self, CONCLUDE, 6, 7)
        assert_step_title(self, CONCLUDE, 6, "Sweep")
        assert_step_title(self, CONCLUDE, 7, "gate")

    def test_the_sweep_candidate_is_read_and_formatted_for_the_next_session(self):
        text = STEPS[6]["body"]
        # Structure: the call exists in step 6 and its tool/verb are published.
        assert_tool_call(self, text, "components_read", verb="session_digest")
        # Contract: the session that develops the captured spec reads these `## Problem` fields.
        reader = "the session that develops the captured spec"
        assert_contract(self, text, "Minimal fix proposed:", reader=reader)
        assert_contract(self, text, "**Insumos**", reader=reader)
        # Behavior left to an eval (spec 2618 task 1.5): the evidence rule for a candidate, the
        # zero-result rule, "never develop the captured spec", and where the fix lives.

    def test_the_sweep_reports_through_the_report_block(self):
        # Structure: step 9 loads the report mold through a published tool call. What the report
        # says about the sweep is behavior left to an eval (spec 2618 task 1.5), as are the two
        # invariants (capture in the finding run, judge the automation).
        assert_tool_call(self, STEPS[9]["body"], "components_read", verb="read",
                         contains=("report-mold.md",))


class ConcludeTellsThePo(unittest.TestCase):
    def test_the_sweep_step_cites_the_notes_rule_before_it_closes(self):
        step = (CONCLUDE.parent / "specs-conclude/step-6-sweep.md"
                ).read_text(encoding="utf-8")
        self.assertLess(step.index("specs-develop/notes.md"), step.index("## Closing the step"))


class ConcludeArchivesAfterTheMerge(unittest.TestCase):
    """The store is a git ref every reader sees at once, so a `done` archive before the merge
    publishes a close over a PR that can still stall (specs 1518, 1028798, 1030888)."""

    def test_no_done_archive_before_the_hand_off(self):
        # Structure: every promote call before step 8 carries `outcome="abandoned"`, never `done`.
        # Fails if a done promote enters an earlier step or the abandonment is dropped.
        before_merge = "\n".join(step["body"] for number, step in STEPS.items() if number < 8)
        calls = [call for call in tool_calls(fenced_code(before_merge), "specs_write")
                 if 'verb="promote"' in call]
        self.assertTrue(calls)
        for call in calls:
            self.assertIn('outcome="abandoned"', call)
            self.assertNotIn('outcome="done"', call)

    def test_step_four_writes_the_outcome_and_archives_only_an_abandonment(self):
        # Structure: step 4 exists with the Outcome heading and a valid promote call.
        assert_step_order(self, CONCLUDE, 4)
        assert_step_title(self, CONCLUDE, 4, "Outcome")
        assert_tool_call(self, STEPS[4]["body"], "specs_write", verb="promote",
                         contains=('outcome="abandoned"',))

    def test_the_post_merge_close_follows_the_hand_off(self):
        # Structure: step 8 after step 7, and its reconcile call exists with write=true.
        assert_step_order(self, CONCLUDE, 7, 8)
        assert_tool_call(self, STEPS[8]["body"], "specs_write", verb="reconcile",
                         contains=("write=true",))


if __name__ == "__main__":
    unittest.main()
