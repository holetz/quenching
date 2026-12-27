"""`cq git pr` with a spec, on a head that is not the spec's own branch."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import _paths  # noqa: F401
from quenching.git import carried, pull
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


def git(cwd, *argv):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@example.invalid",
           "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@example.invalid"}
    return subprocess.run(["git", "-C", str(cwd), *argv], check=True, capture_output=True,
                          text=True, env=env).stdout.strip()


class CarriedGh(OpensGh):
    """`OpensGh` whose PR is at `tip`, and merged by `merge_commit`."""

    def __init__(self, *, tip, merge_commit=None, **kw):
        super().__init__(shas=(tip,), **kw)
        self.tip, self.merge_commit = tip, merge_commit

    def __call__(self, *argv, stdin=None):
        if "mergeCommit,headRefOid" in argv:
            commit = {"oid": self.merge_commit} if self.merge_commit else None
            return 0, json.dumps({"mergeCommit": commit, "headRefOid": self.tip}), ""
        return super().__call__(*argv, stdin=stdin)


class CarriedBase(PrBase):
    """A real history: spec 1 entered `develop`, `main` lacks it and has a hotfix of spec 1."""

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name) / "repo"
        self.repo.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        git(self.repo, "init", "-q", "-b", "main")
        self.commit("start")
        git(self.repo, "branch", "develop")
        git(self.repo, "switch", "-q", "-c", "plan/1-x", "develop")
        self.commit("feat(x): 1.1 work")
        git(self.repo, "switch", "-q", "-c", "plan/2-y")          # stacked on spec 1
        self.commit("feat(y): 1.1 other")
        git(self.repo, "switch", "-q", "develop")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #1 from o/plan/1-x",
            "plan/1-x")
        os.chdir(self.repo)
        self.spec()
        self.spec()

    def commit(self, subject):
        git(self.repo, "commit", "-q", "--allow-empty", "-m", subject)

    def sha(self, rev):
        return git(self.repo, "rev-parse", rev)

    def remote(self, cwd, branch):
        try:
            sha = self.sha(f"refs/heads/{branch}")
        except subprocess.CalledProcessError:
            sha = None
        return {"remote": "origin", "sha": sha, "error": None}

    def open(self, spec, base, head, **kw):
        gh = CarriedGh(tip=self.sha(head), head=head, base=base)
        kw.setdefault("remote", self.remote)
        return self.call(gh, "create", spec=spec, base=base, head=head, **kw), gh

    def refused(self, outcome, code="git-pr-spec-head-mismatch"):
        (status, result), gh = outcome
        self.assertEqual((status, result.get("code")), (2, code), result)
        self.assertEqual([c for c in gh.calls if c[:2] == ("pr", "create")], [])
        self.assertIn("without spec=", result["message"])
        return result["message"]

    def untouched(self, spec="1"):
        records = self.records(spec)
        self.assertEqual([records.get(k) for k in ("branch", "pr", "merge")], [None] * 3)


class ALongBranchThatCarriesTheSpec(CarriedBase):
    def accepted(self, outcome):
        (status, result), _ = outcome
        self.assertEqual((status, result.get("ok")), (0, True), result)
        self.assertEqual(result["pr"], {"ok": True, "stamped": False, "reason": "carried"})
        self.untouched()

    def test_a_promotion_is_accepted_and_stamps_nothing(self):
        self.accepted(self.open("1", "main", "develop"))

    def test_a_back_merge_of_the_primary_or_by_branch_is_accepted(self):
        git(self.repo, "switch", "-q", "main")
        self.commit("hotfix/1-z: urgent")
        git(self.repo, "branch", "back-merge/2026-12-26")
        self.accepted(self.open("1", "develop", "main"))
        self.accepted(self.open("1", "develop", "back-merge/2026-12-26"))

    def test_azure_work_items_name_the_spec(self):
        self.assertTrue(carried.names("Merged PR 3: x", "Related work items: #9, #1", "1"))
        self.assertFalse(carried.names("feat(x): 1.1 work", "", "1"))

    def test_a_revert_of_the_specs_merge_is_no_proof(self):
        for subject in ('Revert "Merge pull request #9 from o/plan/1-x"',
                        'Revert "plan/1-x: 1.1 work"'):
            self.assertFalse(carried.names(subject, "", "1"), subject)
        self.assertFalse(carried.names('Revert "Merged PR 9: x"', "Related work items: #1", "1"))

    def test_work_items_count_only_on_a_line_that_starts_with_them(self):
        self.assertFalse(carried.names("chore: x", 'see "Related work items: #1" there', "1"))
        self.assertFalse(carried.names("chore: x", "> Related work items: #1", "1"))
        self.assertTrue(carried.names("Merged PR 3: x", "text\n\nRelated work items: #1", "1"))

    def test_a_subject_prefix_counts_only_in_the_branch_form(self):
        prose = "/".join(("docs", "1-notes are stale"))   # prose, not a cited path
        for subject in (prose, f"{prose}: fix them"):
            self.assertFalse(carried.names(subject, "", "1"), subject)
        for subject in ("plan/1-x: 1.1 work", "plan/1-x: merge (merge-commit)",
                        "Merge pull request #9 from o/plan/1-x",
                        "Merge pull request 9 from plan/1-x into develop",
                        "Merge branch 'plan/1-x' into develop",
                        "Merge remote-tracking branch 'origin/plan/1-x'"):
            self.assertTrue(carried.names(subject, "", "1"), subject)

    def test_an_unreadable_history_is_refused_at_record(self):
        gh = CarriedGh(tip=self.sha("develop"), head="develop", base="main")
        status, result = self.call(gh, "record", spec="1", head="develop", remote=lambda *a: {})
        self.assertEqual((status, result.get("code")), (2, "git-pr-spec-carry-unread"), result)
        self.untouched()

    def test_record_of_a_merged_one_reads_the_merged_range(self):
        tip = self.sha("develop")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #7 from o/develop",
            "develop")
        gh = CarriedGh(tip=tip, merge_commit=self.sha("main"), head="develop", base="main",
                       states=("MERGED",))
        status, result = self.call(gh, "record", spec="1", head="develop", remote=self.remote)
        self.assertEqual((status, result.get("ok")), (0, True), result)
        self.assertEqual(result["pr"]["reason"], "carried")
        self.untouched()

    def test_record_accepts_it_and_stamps_nothing(self):
        gh = CarriedGh(tip=self.sha("develop"), head="develop", base="main")
        status, result = self.call(gh, "record", spec="1", head="develop", remote=self.remote)
        self.assertEqual((status, result.get("ok")), (0, True), result)
        self.untouched()

    def test_another_specs_topic_branch_is_refused_though_it_carries_the_commits(self):
        self.refused(self.open("1", "main", "plan/2-y"))
        self.refused(self.open("1", "develop", "plan/2-y"))

    def test_a_forks_head_is_refused(self):
        gh = CarriedGh(tip=self.sha("develop"), head="develop", base="main", fork=True)
        status, result = self.call(gh, "record", spec="1", head="develop", remote=self.remote)
        self.assertEqual((status, result.get("code")), (2, "git-pr-spec-head-mismatch"), result)
        status, result = self.run_pr(gh, spec="1")
        self.assertEqual((status, result.get("code"), gh.merges()),
                         (2, "git-pr-spec-head-mismatch", []), result)

    def test_a_long_branch_without_the_commits_is_refused(self):
        self.refused(self.open("2", "main", "develop"))

    def test_an_unreadable_history_is_refused(self):
        code = "git-pr-spec-carry-unread"
        for remote in (lambda *a: {},
                       lambda *a: {"remote": "origin", "sha": None, "error": "timed out"},
                       lambda *a: {"remote": "origin", "sha": "f" * 40, "error": None}):
            self.refused(self.open("1", "main", "develop", remote=remote), code)
        clone = self.repo.parent / "shallow"
        git(self.repo, "clone", "-q", "--depth=1", "--no-single-branch",
            self.repo.as_uri(), str(clone))
        os.chdir(clone)
        self.assertIn("shallow", self.refused(self.open("1", "main", "develop"), code))

    def test_a_repair_keeps_its_review_check(self):
        self.backend = type(self.backend)()
        self.spec("repair: {findings: a, state: built}\n")
        message = self.refused(self.open("1", "main", "develop"), "git-pr-repair-unreviewed")
        self.assertIn("open this pull request without spec=", message)


class ACarriedMerge(CarriedBase):
    def merge(self, gh, spec="1"):
        with mock.patch.object(pull, "_gh", side_effect=gh), \
                mock.patch.object(pull, "_head_on_remote", side_effect=self.remote), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(SimpleNamespace(action="merge", url=URL, wait=0, json=True,
                                               spec=spec, number=None))
        return code, json.loads(out.getvalue())

    def carried_merge(self, gh):
        status, result = self.merge(gh)
        self.assertEqual((status, result.get("ok")), (0, True), result)
        self.assertEqual(result["merge"], {"ok": True, "stamped": False, "reason": "carried"})
        self.untouched()

    def test_a_promotion_merges_and_stamps_nothing(self):
        gh = CarriedGh(tip=self.sha("develop"), head="develop", base="main")
        self.carried_merge(gh)
        self.assertEqual(len(gh.merges()), 1)

    def test_an_already_merged_one_is_read_from_its_merge_commit(self):
        tip = self.sha("develop")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "Merge pull request #7 from o/develop",
            "develop")
        gh = CarriedGh(tip=tip, merge_commit=self.sha("main"), head="develop", base="main",
                       states=("MERGED",))
        self.carried_merge(gh)
        gh = CarriedGh(tip=tip, head="develop", base="main", states=("MERGED",))
        status, result = self.merge(gh)
        self.assertEqual((status, result.get("code")), (2, "git-pr-spec-carry-unread"), result)

    def test_another_specs_topic_branch_is_never_merged(self):
        gh = CarriedGh(tip=self.sha("plan/2-y"), head="plan/2-y", base="main")
        status, result = self.merge(gh)
        self.assertEqual((status, result.get("code"), gh.merges()),
                         (2, "git-pr-spec-head-mismatch", []), result)


if __name__ == "__main__":
    unittest.main()
