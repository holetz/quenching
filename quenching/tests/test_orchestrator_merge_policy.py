"""Structure: the orchestrator merges only under a policy that names the merge, through its verbs.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this
file keeps is the canonical policy texts the orchestrator parses from an epic's `## Design`, the
merge and reconcile calls of its Git boundaries, a grant with no raw `git`, and the merge verb's
reason codes it maps. That the autopilot still writes the canonical text is covered by
`test_autonomy_prose.AutonomyProseTests.test_autopilot_reads_its_keys_and_writes_the_canonical_text`.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_contract, assert_tool_call
from quenching.git import window

ROOT = Path(__file__).resolve().parents[2]
ORCHESTRATOR = ROOT / "quenching/agents/spec-orchestrator.md"
IMPROVE = ROOT / "quenching/skills/quenching-specs/references/improve.md"
AUTOPILOT = ROOT / "quenching/skills/quenching-specs/references/autopilot.md"
MERGE = ROOT / "quenching/skills/quenching-git/references/merge.md"
MERGE_VERB = ROOT / "quenching/assets/bin/quenching/git/pull.py"
CANONICAL = "forced execution, push, PR and merge of every member"
NO_MERGE = "no forced execution, no push, no merge"
READER = "spec-orchestrator, step 4 (the merge word)"


def flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


class MergePolicyTests(unittest.TestCase):
    def test_orchestrator_requires_the_policy_to_name_the_merge(self):
        body = flat(ORCHESTRATOR)
        assert_contract(self, body, CANONICAL, reader=READER)
        self.assertNotIn("carries the dated autonomy policy", body)

    def test_the_merge_goes_through_the_verbs_and_the_grant_has_no_raw_git(self):
        text = ORCHESTRATOR.read_text(encoding="utf-8")
        boundaries = text.split("## Git boundaries", 1)[1].split("\n## ", 1)[0]
        assert_tool_call(self, boundaries, "git_external", verb="pr_merge")
        assert_tool_call(self, boundaries, "specs_write", verb="reconcile", contains=("write=true",))
        tools = next(x for x in text.split("---")[1].splitlines() if x.startswith("tools:"))
        self.assertIsNone(re.search(r"Bash\(git[ :]", tools), "a raw git grant would allow `git merge`")
        self.assertNotIn("never merge or close a spec yourself", flat(ORCHESTRATOR))

    def test_merge_reasons_stamp_failed_and_checks_unreadable_are_mapped(self):
        body = flat(ORCHESTRATOR)
        verb = MERGE_VERB.read_text(encoding="utf-8")
        for reason in ("stamp-failed", "checks-unreadable", "merge-state"):
            self.assertIn(f"`{reason}`", body)
            self.assertIn(f'"{reason}"', verb)

    def test_the_release_window_is_mapped_as_a_wait_wherever_the_merge_is_run(self):
        """Spec 2698: each reader of the `pr_merge` reasons names this one, as the verb writes it."""
        self.assertEqual("release-window", window.REASON)
        for path in (ORCHESTRATOR, MERGE, AUTOPILOT):
            self.assertIn(window.REASON, flat(path), path)
        assert_contract(self, flat(ORCHESTRATOR), "waiting release-window: release", reader=READER)
        self.assertIn(f"`{window.UNREADABLE}`", flat(ORCHESTRATOR))

    def test_a_merged_hotfix_is_owed_to_the_conclude_that_pays_it(self):
        """The orchestrator holds no grant for the back-merge, and conclude runs it when archived."""
        body = flat(ORCHESTRATOR)
        assert_contract(self, body, "hotfix pending: /quenching-specs conclude <id>", reader=READER)
        assert_tool_call(self, body, "git_read", verb="base")
        self.assertNotIn("Bash(cq git back-merge", body)
        folder = ROOT / "quenching/skills/quenching-specs/references/specs-conclude"
        for name in ("step-1-resolve.md", "step-8-archive.md"):
            resuming = flat(folder / name).split("**Resuming.**", 1)[1].split("**Under", 1)[0]
            # the date alone proves no back-merge: one that failed is run again
            self.assertIn("the closing of a hotfix, `released` or not", resuming, name)
            self.assertNotIn("no `released` record", resuming, name)
        closing = flat(folder / "step-8-archive.md").split("**A hotfix is in production", 1)[1]
        self.assertIn("`released` only when the spec has none", closing)
        self.assertIn("always run the back-merge", closing)

    def test_improve_records_the_canonical_texts(self):
        body = flat(IMPROVE)
        assert_contract(self, body, CANONICAL, reader=READER)
        assert_contract(self, body, NO_MERGE, reader=READER)


if __name__ == "__main__":
    unittest.main()
