"""`common/workref.py`: the branch and subject names a spec's work may carry."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401
from quenching.common import workref
from quenching.session.commands.cache import _claude_spec
from quenching.specs.commands.next import _work_ref

HOOKS = Path(__file__).resolve().parent.parent / "assets" / "hooks"


class BranchSpec(unittest.TestCase):
    def test_the_default_and_every_semantic_type_carry_the_id(self):
        for kind in ("plan", *workref.TYPES):
            with self.subTest(kind=kind):
                self.assertEqual("42", workref.branch_spec(f"{kind}/42-um-nome"))

    def test_a_date_an_unknown_prefix_and_a_bare_name_are_no_spec(self):
        for name in ("chore/2026-12-17-nota", "estudo/42-x", "develop", "feat/sem-id", "feat/42", "", None):
            with self.subTest(name=name):
                self.assertIsNone(workref.branch_spec(name))

    def test_the_type_is_the_prefix_of_a_spec_branch_alone(self):
        for kind in ("plan", *workref.TYPES):
            with self.subTest(kind=kind):
                self.assertEqual(kind, workref.branch_type(f"{kind}/12-x"))
        for name in ("hotfix/2026-12-17-nota", "hotfix/sem-id", "main", "", None):
            with self.subTest(name=name):
                self.assertIsNone(workref.branch_type(name))

    def test_the_pointer_hook_repeats_the_same_types(self):
        body = (HOOKS / "spec-pointer.py").read_text(encoding="utf-8")
        listed = re.search(r"\(\?:plan\|([a-z|]+)\)/", body)
        self.assertEqual(workref.TYPES, tuple(listed[1].split("|")))

    def test_the_opencode_pointer_repeats_the_same_types(self):
        body = (HOOKS.parents[2] / "integrations" / "opencode-guard" / "src" / "guard.ts").read_text(encoding="utf-8")
        listed = re.search(r"\(\?:plan\|([a-z|]+)\)\\/", body)
        self.assertEqual(workref.TYPES, tuple(listed[1].split("|")))


class Subjects(unittest.TestCase):
    def test_the_conclude_is_read_in_the_form_the_branch_uses(self):
        for subject, branch, want in (
                ("plan/7-a: conclude docs: x", "plan/7-a", True),
                ("plan/7-a: conclude docs: x", "feat/7-b", True),
                ("plan/8-a: conclude docs: x", "feat/7-b", False),
                ("feat(git): conclude review: x", "feat/7-b", True),
                ("docs: conclude release: x", "feat/7-b", True),
                ("feat(git): conclude review: x", "plan/7-a", False),
                ("feat(git): 1.1 conclude docs: x", "feat/7-b", False),
                ("feat(git): conclude the parser", "feat/7-b", False)):
            with self.subTest(subject=subject, branch=branch):
                self.assertEqual(want, workref.is_conclude(subject, branch))

    def test_a_semantic_subject_of_the_cycle_is_kept_as_own(self):
        for subject, want in (("plan/7-a: 1.1 x", True), ("plan/8-a: 1.1 x", False),
                              ("feat(git): 1.1 x", True), ("docs(git): conclude docs: x", True),
                              ("feat(git): adiciona x", False), ("Merge pull request #1 from x", False)):
            with self.subTest(subject=subject):
                self.assertEqual(want, workref.is_own_subject(subject, "7"))


class Readers(unittest.TestCase):
    def test_next_finds_a_live_typed_branch_with_no_record(self):
        self.assertEqual("feat/7-b", _work_ref({}, 7, "Alfa", {"develop", "feat/7-b", "feat/70-c"}))

    def test_next_prefers_the_default_and_the_record(self):
        heads = {"plan/7-alfa", "feat/7-b"}
        self.assertEqual("plan/7-alfa", _work_ref({}, 7, "Alfa", heads))
        record = {"branch": {"base": "develop", "work": "fix/7-c"}}
        self.assertEqual("fix/7-c", _work_ref(record, 7, "Alfa", heads))

    def test_the_session_cost_reads_the_typed_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.jsonl"
            path.write_text(json.dumps({"type": "user", "gitBranch": "fix/640-x"}) + "\n")
            self.assertEqual("640", _claude_spec(path))


if __name__ == "__main__":
    unittest.main()
