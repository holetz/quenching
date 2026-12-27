"""`cq git pr` with a spec, on a head that is not the spec's own branch."""
from __future__ import annotations

import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import pull
from quenching.specs.parse.records import spec_records
from test_git_merge_guards import URL, Base, Gh

FLOW = {"flow": "integration", "base": "develop", "releaseBranch": "main"}
MEMBERS = "## Tasks\n\n- [x] S1 S — spec: #1\n"


class OpensGh(Gh):
    """`Gh`, which also opens PR #7."""

    def __call__(self, *argv, stdin=None):
        if argv[:2] == ("pr", "create"):
            self.calls.append(argv)
            return 0, self.url + "\n", ""
        return super().__call__(argv[0], *argv[1:], stdin=stdin)


class PrBase(Base):
    def setUp(self):
        super().setUp()
        for patcher in (mock.patch("quenching.git.base.branch_flow", return_value=FLOW),
                        mock.patch.object(pull, "boards_gate", return_value=None),
                        mock.patch.object(pull, "check_flow_branches"),
                        mock.patch.object(pull, "declared_promotion")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, gh, action, *, remote=None, **fields):
        args = SimpleNamespace(action=action, json=True, title="t", body="b", work_item=None,
                               transition_work_items=False, delete_source_branch=False,
                               url=URL, number=7, wait=0)
        vars(args).update(fields)
        on_remote = (lambda cwd, branch: {}) if remote is None else remote
        with mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_head_on_remote", side_effect=on_remote), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(args)
        return code, json.loads(out.getvalue())

    def create(self, spec, base, head, **kw):
        gh = OpensGh(head=head, base=base)
        return self.call(gh, "create", spec=spec, base=base, head=head, **kw), gh

    def record(self, spec, base, head, **kw):
        fork = kw.pop("fork", False)
        return self.call(Gh(head=head, base=base, fork=fork), "record", spec=spec, head=head, **kw)

    def records(self, spec):
        return spec_records(self.backend.read_spec(int(spec))[0]["frontmatter"])


class TheCompositeReleasePullRequest(PrBase):
    def composite(self, extra=""):
        self.spec()                       # spec 1, the member
        self.spec(extra, tasks=MEMBERS)
        return "2"

    def test_create_accepts_the_integration_branch_and_stamps_pr(self):
        spec = self.composite()
        (code, result), _ = self.create(spec, "main", "develop")
        self.assertEqual((code, result.get("ok")), (0, True), result)
        self.assertEqual(self.records(spec)["pr"]["number"], "7")

    def test_create_accepts_a_release_head_beside_another_recorded_branch(self):
        spec = self.composite("branch: {base: develop, work: plan/2-composite}\n")
        (code, result), _ = self.create(spec, "main", "plan/release-2026-10-25")
        self.assertEqual((code, result.get("ok")), (0, True), result)

    def test_record_accepts_it_and_merge_still_does(self):
        spec = self.composite()
        code, result = self.record(spec, "main", "develop")
        self.assertEqual((code, result.get("ok")), (0, True), result)
        code, result = self.run_pr(Gh(head="develop", base="main"), spec=spec)
        self.assertEqual((code, result.get("ok")), (0, True), result)

    def test_a_forks_release_pull_request_and_a_member_branch_stay_refused(self):
        spec = self.composite()
        code, result = self.record(spec, "main", "develop", fork=True)
        self.assertEqual((code, result.get("code")), (2, "git-pr-spec-head-mismatch"), result)
        (code, result), gh = self.create(spec, "main", "plan/1-x")
        self.assertEqual((code, result.get("code"), gh.calls), (2, "git-pr-spec-head-mismatch", []),
                         result)


if __name__ == "__main__":
    unittest.main()
