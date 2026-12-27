"""Structure of `/quenching-git push`'s spec-store confirmation and of its lease path.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What it keeps
is the published tool calls, the payload field the confirmation reads, the step order and the
Done-when markers. The behaviors once pinned as sentences — the store shown only when `pending` is
non-null and always bound for `origin`, the invariant that nothing but the branch and the confirmed
store is sent, a lease push that does not send the store and names `specs_external(verb="push")`
without running it — move to evals (spec 2618 task 1.5).
"""

from pathlib import Path
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_done_when, assert_step_order, assert_tool_call, workflow_steps

ROOT = Path(__file__).resolve().parents[2]
PUSH = ROOT / "quenching/skills/quenching-git/references/push.md"
RUNNER = ROOT / "quenching/agents/spec-runner.md"
STEPS = workflow_steps(PUSH)


class PushProseTests(unittest.TestCase):
    def test_the_confirmation_reads_the_pending_store_before_the_publication(self):
        # Structure: step 4 reads the store through `specs_read(verb="status")` and its `pending`
        # field, and it comes before step 5 publishes.
        assert_step_order(self, PUSH, 4, 5)
        assert_done_when(self, PUSH, 4, 5)
        body = STEPS[4]["body"]
        assert_tool_call(self, body, "specs_read", verb="status", contains=("spec=",))
        assert_tool_call(self, body, "specs_read", verb="list")
        self.assertIn("`pending`", body)

    def test_a_session_with_no_person_returns_the_sheet_and_publishes_nothing(self):
        # Contract: the two report fields the conductor parses, and the tool the refusal covers, in
        # the flow's confirmation step and in the runner that is told to push.
        boundaries = RUNNER.read_text(encoding="utf-8").split("## Git boundaries", 1)[1].split("\n## ", 1)[0]
        for body in (STEPS[4]["body"], boundaries):
            for token in ("`STATE: blocked`", "`NOTE: needs-human:`"):
                assert_contract(self, body, token, reader="the conductor reading the sub-agent's report")
            assert_tool_call(self, body, "git_external", verb="push")

    def test_the_normal_push_is_the_verb_that_syncs_the_store(self):
        # Structure: step 3 publishes through `git_external(verb="push")`, the verb that sends the store.
        assert_tool_call(self, STEPS[3]["body"], "git_external", verb="push",
                         contains=("branch=<branch>", "remote=<remote>"))

    def test_the_lease_path_names_the_store_push_as_its_own_call(self):
        # Structure: step 5 names the separate store push call.
        assert_tool_call(self, STEPS[5]["body"], "specs_external", verb="push")


if __name__ == "__main__":
    unittest.main()
