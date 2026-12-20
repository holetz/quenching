"""Structure of the post-merge step that archives a done spec and retires its worktree.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. This file keeps
the step order, the title, the published calls and their order and arguments, and the absence of
the retire verb from step 7. The behavior guarantees once pinned here as literal sentences —
`reconcile` releasing a slot and never forcing a refusal row, a slot never retired, step 8 adding
no archive logic of its own, the post-merge close asking nothing under `autonomous`, a retire
refusal reported as information and never retried with a stronger flag — move to evals (spec 2618
task 1.5).
"""
from __future__ import annotations

import pathlib
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import (
    assert_done_when,
    assert_step_links_resolve,
    assert_step_order,
    assert_step_title,
    assert_tool_call,
    tool_calls,
    workflow_steps,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONCLUDE = ROOT / "skills" / "quenching-specs" / "references" / "conclude.md"
STEPS = workflow_steps(CONCLUDE)


def step(number: int) -> str:
    """The flow's step `number`, with its linked file inlined where the link stood."""
    return STEPS[number]["body"]


class ConcludeRetiresTheWorktree(unittest.TestCase):
    def test_step_eight_follows_the_gate_and_keeps_its_markers(self):
        # Fails if step 8 is dropped, reordered before the gate, loses its title or Done-when.
        assert_step_order(self, CONCLUDE, 7, 8)
        assert_step_title(self, CONCLUDE, 8, "worktree")
        assert_done_when(self, CONCLUDE, 8)
        assert_step_links_resolve(self, CONCLUDE)

    def test_the_worktree_retire_call_is_published_from_the_base_checkout(self):
        # Structure: the retire call exists, validates, and every argument names its role; the
        # order this step tells is the base checkout, never the worktree it removes.
        call = assert_tool_call(
            self, step(8), "git_write", verb="worktree_retire",
            contains=(
                "path=",
                'branch="<branch.work>"',
                'base="<branch.base>"',
                'root="<the base\'s checkout>"',
            ),
        )
        # Structure: no forcing flag reaches the retire call.
        self.assertNotIn("--force", call)
        self.assertNotIn("--discard-ignored", call)

    def test_the_retire_runs_after_reconcile_and_the_base_refresh(self):
        # Structure: the post-merge close reconciles and refreshes the base, then retires; a
        # dropped or reordered call breaks the order the step reads in.
        body = step(8)
        assert_tool_call(self, body, "specs_write", verb="reconcile", contains=("write=true",))
        assert_tool_call(self, body, "git_write", verb="refresh")
        assert_tool_call(self, body, "git_write", verb="worktree_retire")
        self.assertLess(body.index('specs_write(verb="reconcile"'),
                        body.index('git_write(verb="worktree_retire"'))
        self.assertLess(body.index('git_write(verb="refresh")'),
                        body.index('git_write(verb="worktree_retire"'))

    def test_the_autonomous_block_exists_in_step_eight(self):
        # Structure: the `**Under `autonomous`.**` block of step 8 is present; what it answers
        # (nothing asked, never forced) is behavior left to an eval (spec 2618 task 1.5).
        self.assertIn("**Under `autonomous`.**", step(8))

    def test_step_seven_invokes_no_worktree_retire(self):
        # Structure: the gate step carries no retire call, so the abandoned path removes no
        # worktree; a retire verb added to step 7 fails here.
        self.assertEqual([], [call for call in tool_calls(step(7), "git_write")
                              if 'verb="worktree_retire"' in call])
        self.assertNotIn("worktree_retire", step(7))

    def test_the_resumed_already_merged_row_names_step_eight(self):
        # Structure: the `**Resuming.**` paragraph of step 1 is what a resumed run reads; it names
        # step 8, so a dropped or renamed pointer orphans the resume.
        body = step(1)
        resuming = body[body.index("**Resuming.**"):body.index("**Under `autonomous`.**")]
        self.assertIn("step 8", resuming)


if __name__ == "__main__":
    unittest.main()
