"""`cq specs record <id> branch --supersede <reason>` is the one audited way to move `branch.work`.

`branch:` is write-once: a rebuilt branch (a human's decision, or an epic's policy) had no route
into the record, and `pr create --spec` refused the new head because it is not `branch.work`. The
supersede path replaces `work`, keeps the previous head in `supersedes` and the why in `reason`;
every other write-once record, and a plain `--set` over a present `branch`, still refuse."""
import io
import json
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

from test_specs_create_collapse import _Workspace
from quenching.git import pull, worktree
from quenching.specs.commands import fields as fields_module
from quenching.specs.commands.fields import cmd_record
from quenching.specs.commands.output import Emitter


class TheBranchSupersede(_Workspace):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(fields_module, "open_backend",
                                  lambda _root: (self.backend, {}))
        patch.start()
        self.addCleanup(patch.stop)
        code, obj = self.run_new(title="plain", stdin="## Problem\n\nP.\n")
        self.assertEqual(code, 0, obj)
        self.spec = max(self.backend.docs)
        self.old = f"plan/{self.spec}-rebuild"
        self.new = f"plan/{self.spec}-rebuild-r2"

    def record(self, name, *pairs, supersede=None):
        buf = io.StringIO()
        args = SimpleNamespace(json=True, spec=str(self.spec), name=name, set=list(pairs),
                               supersede=supersede)
        with redirect_stdout(buf):
            code = cmd_record(args, self.root, Emitter())
        return code, json.loads(buf.getvalue())

    def branch(self):
        return self.read_back(self.spec)["frontmatter"].get("branch")

    def stamp_branch(self):
        code, obj = self.record("branch", "base=main", f"work={self.old}")
        self.assertEqual(code, 0, obj)

    def test_supersede_moves_work_and_keeps_the_previous_head_and_the_reason(self):
        self.stamp_branch()
        code, obj = self.record("branch", f"work={self.new}",
                                supersede="rebuilt clean after a local amend")
        self.assertEqual(code, 0, obj)
        self.assertEqual(self.branch(), {"base": "main", "work": self.new,
                                         "supersedes": self.old,
                                         "reason": "rebuilt clean after a local amend"})

    def test_supersede_drops_the_old_heads_review_signature(self):
        self.stamp_branch()
        code, obj = self.record("reviewed", "date=2026-11-29")
        self.assertEqual(code, 0, obj)
        self.assertEqual(self.read_back(self.spec)["frontmatter"].get("reviewed"),
                         {"date": "2026-11-29"})
        code, obj = self.record("branch", f"work={self.new}", supersede="rebuilt on develop")
        self.assertEqual(code, 0, obj)
        self.assertNotIn("reviewed", self.read_back(self.spec)["frontmatter"])
        self.assertEqual(self.branch()["work"], self.new)

    def test_a_plain_set_over_a_present_branch_is_still_write_once(self):
        self.stamp_branch()
        code, obj = self.record("branch", f"work={self.new}")
        self.assertEqual((code, obj["code"]), (2, "sp-record-write-once"))
        code, obj = self.record("branch", f"supersedes={self.old}", f"work={self.new}")
        self.assertEqual((code, obj["code"]), (2, "sp-record-write-once"))
        self.assertEqual(self.branch()["work"], self.old)

    def test_restamping_the_recorded_value_succeeds_without_writing(self):
        self.stamp_branch()
        with mock.patch.object(self.backend, "write_spec") as write:
            code, obj = self.record("branch", "base=main", f"work={self.old}")
        self.assertEqual((code, obj["ok"], obj["value"]),
                         (0, True, {"base": "main", "work": self.old}), obj)
        write.assert_not_called()

    def test_the_worktree_stamp_of_a_resumed_branch_succeeds(self):
        # The stamp resolves its root from the cwd, and the checkout the suite runs in may not
        # resolve its declared git flow.
        with mock.patch.object(worktree, "find_repo_root", lambda _cwd: self.root):
            for _ in range(2):
                stamp = worktree._stamp_branch(str(self.spec), "main", self.old)
                self.assertEqual(stamp, {"ok": True, "value": {"base": "main", "work": self.old}})

    def test_a_restamp_differing_in_one_field_is_still_write_once(self):
        self.stamp_branch()
        code, obj = self.record("branch", "base=develop", f"work={self.old}")
        self.assertEqual((code, obj["code"]), (2, "sp-record-write-once"))

    def test_supersedes_and_reason_are_never_set_by_hand(self):
        for pair in (f"supersedes={self.old}", "reason=why"):
            code, obj = self.record("branch", "base=main", f"work={self.new}", pair)
            self.assertEqual((code, obj["code"]), (2, "sp-record-supersede-only"), pair)
        self.assertIsNone(self.branch())

    def test_supersede_with_nothing_recorded_refuses(self):
        code, obj = self.record("branch", "base=main", f"work={self.new}", supersede="why")
        self.assertEqual((code, obj["code"]), (2, "sp-record-supersede-nothing"))
        self.assertIsNone(self.branch())

    def test_supersede_to_the_same_head_or_without_work_refuses(self):
        self.stamp_branch()
        for pairs in ([f"work={self.old}"], ["base=main"]):
            code, obj = self.record("branch", *pairs, supersede="why")
            self.assertEqual((code, obj["code"]), (2, "sp-record-supersede-same"), pairs)
        self.assertEqual(self.branch(), {"base": "main", "work": self.old})

    def test_supersede_without_a_reason_refuses(self):
        self.stamp_branch()
        for reason in ("", "   "):
            code, obj = self.record("branch", f"work={self.new}", supersede=reason)
            self.assertEqual((code, obj["code"]), (2, "sp-record-supersede-reason"), reason)
        self.assertEqual(self.branch()["work"], self.old)

    def test_supersede_reason_carries_no_line_break(self):
        self.stamp_branch()
        code, obj = self.record("branch", f"work={self.new}", supersede="a\nb")
        self.assertEqual((code, obj["code"]), (2, "sp-bad-scalar"))
        self.assertEqual(self.branch()["work"], self.old)

    def test_supersede_on_another_record_refuses(self):
        for name, pairs in (("merge", ["strategy=merge"]), ("pr", ["number=1"])):
            code, obj = self.record(name, *pairs, supersede="why")
            self.assertEqual((code, obj["code"]), (2, "sp-record-supersede-not-branch"), name)

    def test_pr_create_owns_the_new_head_after_the_supersede(self):
        self.stamp_branch()
        code, obj = self.record("branch", f"work={self.new}", supersede="rebuilt")
        self.assertEqual(code, 0, obj)
        with mock.patch.object(pull, "open_backend", lambda _root: (self.backend, {})):
            self.assertIsNone(pull._spec_vs_head(str(self.spec), self.new))
            refused = pull._spec_vs_head(str(self.spec), self.old)
        self.assertEqual(refused["code"], "git-pr-spec-head-mismatch")


if __name__ == "__main__":
    unittest.main()
