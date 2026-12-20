"""Structure: `develop` places the epic's grant authorization in step 7, before the records.

A surface test pins what breaks, never how a sentence reads; see
`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may pin. What this file
keeps is the order (the authorization block precedes the first `record` call of step 7), the cited
verifier checks resolving to the verifier's own heading, and the `## Design` the bullet lands in.
The behavior once pinned here as sentences — asking once when a task's `files:` touches a hook,
settings, a workflow, a grant or the gate, writing the dated bullet before `execute`, never at the
verify — moves to an eval (spec 2618 task 1.5).
"""

from pathlib import Path
import unittest

import _paths  # noqa: F401 — must precede the `quenching` import in _surface
from _surface import assert_tool_call, heading_titles

ROOT = Path(__file__).resolve().parents[2]
DEVELOP = ROOT / "quenching/skills/quenching-specs/references/develop.md"
APPLY = ROOT / "quenching/skills/quenching-specs/references/specs-develop/step-7-apply.md"
VERIFIER = ROOT / "quenching/agents/spec-verifier.md"


class DevelopEpicAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.body = APPLY.read_text(encoding="utf-8")

    def test_the_cited_verifier_checks_are_its_epic_authorization_heading(self):
        # Structure: "checks 9 and 10" resolves to the verifier's heading of the same name.
        self.assertIn("checks 9 and 10", self.body)
        self.assertIn("Epic authorization (checks 9 and 10)",
                      heading_titles(VERIFIER.read_text(encoding="utf-8")))
        self.assertIn("## Design", self.body)
        self.assertIn("`execute`", self.body)

    def test_the_question_sits_in_the_apply_step_before_the_records(self):
        # Order: the authorization block opens step 7, ahead of the first record write.
        self.assertIn("Run it from [step 7](.agents/skills/quenching-specs/references/"
                      "specs-develop/step-7-apply.md)", DEVELOP.read_text(encoding="utf-8"))
        self.assertTrue(heading_titles(self.body)[0].startswith("7. Apply"))
        record = assert_tool_call(self, self.body, "specs_write", verb="record")
        self.assertLess(self.body.index("authorization"), self.body.index(record))


if __name__ == "__main__":
    unittest.main()
