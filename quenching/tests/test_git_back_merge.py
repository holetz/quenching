"""`cq git back-merge` (spec 2699): the primary brought back into the integration branch by PR.

Real repositories with a bare `origin`; the provider is a fake `gh` whose merge really merges on
that `origin`, so the ancestry the verb proves afterwards is git's own."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import backmerge, pull
from test_git_inventory import Flow, git

URL = "https://github.com/o/r/pull/7"
GREEN = json.dumps([{"name": "gate", "bucket": "pass"}])


class Provider:
    """`gh` over the fixture's `origin`: one PR main → develop, its checks and its merge."""

    def __init__(self, flow: Flow, *, checks=(GREEN,), listed=(), merges=True,
                 merge_state="CLEAN", required=("gate",)) -> None:
        self.flow, self.checks, self.listed, self.merges = flow, list(checks), list(listed), merges
        self.merge_state = merge_state
        self.required = required
        self.calls: list[tuple] = []
        self.state = "OPEN"

    def verbs(self) -> list[str]:
        return [call[1] for call in self.calls if call[1] in ("create", "merge")]

    def __call__(self, *argv, stdin=None):
        self.calls.append(argv)
        if argv[:2] == ("pr", "list"):
            return 0, json.dumps(self.listed), ""
        if argv[:2] == ("pr", "create"):
            self.body = stdin
            return 0, URL + "\n", ""
        if argv[:2] == ("pr", "checks"):
            out = self.checks.pop(0) if len(self.checks) > 1 else self.checks[0]
            return 0, out, "" if out != "[]" else "no checks reported"
        if argv[0] == "api":
            if self.required is None:
                return 1, "", "HTTP 404"
            checks = [{"context": name} for name in self.required]
            return 0, json.dumps([{"type": "deletion"}, {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": checks}}]), ""
        if argv[:2] == ("pr", "merge"):
            if not self.merges:
                return 1, "", "base branch policy prohibits the merge"
            work = os.path.join(self.flow.root, "server")
            git(self.flow.root, "clone", "-q", "-b", "develop", self.flow.bare, work)
            git(work, "-c", "user.name=T", "-c", "user.email=t@example.com", "merge", "-q",
                "--no-ff", "--no-verify", "-m", "Merge pull request #7", "origin/main")
            git(work, "push", "-q", "origin", "develop")
            self.state = "MERGED"
            return 0, "", ""
        return 0, json.dumps({"state": self.state, "url": URL, "headRefOid": "abc", "baseRefName": "develop",
                              "mergeStateStatus": self.merge_state}), ""


class BackMerge(unittest.TestCase):
    def setUp(self):
        self.flow = Flow(self)
        self.repo = self.flow.repo
        self.declare({"integrationBranch": "develop", "releaseBranch": "main"})
        previous = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, previous)
        synced = {"ok": True, "skipped": "test"}
        for target, value in (("sync_store", synced), ("boards_gate", None), ("_provider", "github")):
            patcher = mock.patch.object(pull, target, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def declare(self, block: dict) -> None:
        path = pathlib.Path(self.repo, ".agents", "quenching.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"shared": {"git": block}}), encoding="utf-8")

    def hotfix(self, files: dict[str, str]) -> None:
        """A commit on the primary, pushed from elsewhere: this clone has not fetched it."""
        git(self.repo, "checkout", "-q", "main")
        before = self.flow.head("origin/main")
        for path, text in files.items():
            self.flow.write(path, text)
        self.flow.commit("hotfix/9-x: 1.1 fix")
        self.flow.push()
        git(self.repo, "update-ref", "refs/remotes/origin/main", before)

    def run_verb(self, gh=None, *, wait=0, remote="origin") -> tuple[int, dict]:
        with mock.patch.object(pull, "_gh", side_effect=gh or AssertionError("gh was called")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = backmerge.cmd_back_merge(SimpleNamespace(remote=remote, wait=wait, json=True))
        return code, json.loads(out.getvalue())

    def test_a_primary_already_contained_is_nothing_to_do(self):
        self.flow.spec("plan/7-a", {"a.txt": "a\n"})
        code, out = self.run_verb()
        self.assertEqual((0, "none"), (code, out["action"]))

    def test_a_primary_ahead_is_brought_back_by_a_merged_pr(self):
        self.flow.spec("plan/7-a", {"a.txt": "a\n"})
        self.hotfix({"fix.txt": "fix\n"})
        gh = Provider(self.flow)
        code, out = self.run_verb(gh)
        self.assertEqual((0, "merged", URL, False),
                         (code, out["action"], out.get("url"), out.get("adopted")), out)
        self.assertEqual(["create", "merge"], gh.verbs())
        create = next(c for c in gh.calls if c[1] == "create")
        self.assertIn("--base=develop", create)
        self.assertIn("--head=main", create)
        self.assertIn("hotfix/9-x: 1.1 fix", gh.body)
        self.assertEqual("fix\n", git(self.repo, "show", "origin/develop:fix.txt"))

    def test_a_conflict_leaves_the_pr_open_with_the_files_and_the_recipe(self):
        self.flow.spec("plan/7-a", {"app.txt": "feature\n", "b.txt": "b\n"})
        self.hotfix({"app.txt": "hotfix\n"})
        gh = Provider(self.flow)
        code, out = self.run_verb(gh)
        self.assertEqual((1, "back-merge-conflict", ["app.txt"], URL, "open"),
                         (code, out["reason"], out["files"], out["url"], out["action"]))
        self.assertEqual(["create"], gh.verbs())
        self.assertTrue(any("origin/main" in step for step in out["recipe"]))
        self.assertTrue(any("--base develop" in step for step in out["recipe"]))

    def test_a_git_that_cannot_foresee_the_conflict_takes_it_from_the_provider(self):
        self.hotfix({"fix.txt": "fix\n"})
        with mock.patch.object(backmerge, "conflicts", return_value=None):
            code, out = self.run_verb(Provider(self.flow, merge_state="DIRTY"))
        self.assertEqual((1, "back-merge-conflict", []), (code, out["reason"], out["files"]))
        self.assertTrue(out["recipe"])

    def test_an_open_pr_is_adopted_and_a_forks_is_not(self):
        self.hotfix({"fix.txt": "fix\n"})
        fork = {"number": 3, "url": "https://github.com/o/r/pull/3", "isCrossRepository": True}
        gh = Provider(self.flow, listed=[fork, {"number": 7, "url": URL, "isCrossRepository": False}])
        code, out = self.run_verb(gh)
        self.assertEqual((0, 7, True), (code, out["number"], out["adopted"]))
        self.assertEqual(["merge"], gh.verbs())

    def test_a_fork_alone_does_not_stand_for_the_pr(self):
        self.hotfix({"fix.txt": "fix\n"})
        gh = Provider(self.flow, listed=[{"number": 3, "url": "https://github.com/o/r/pull/3",
                                          "isCrossRepository": True}])
        self.assertEqual(7, self.run_verb(gh)[1]["number"])

    def test_red_checks_leave_the_pr_open(self):
        self.hotfix({"fix.txt": "fix\n"})
        gh = Provider(self.flow, checks=[json.dumps([{"name": "gate", "bucket": "fail"}])])
        code, out = self.run_verb(gh)
        self.assertEqual((1, "failed", "open", URL), (code, out["reason"], out["action"], out["url"]))
        self.assertEqual(["create"], gh.verbs())

    def judged(self, rows: list[tuple[str, str, str]], **provider) -> tuple[int, dict]:
        """A back-merge over `(name, bucket, event)` rows."""
        checks = json.dumps([dict(zip(("name", "bucket", "event"), row)) for row in rows])
        provider.setdefault("merge_state", "UNSTABLE")
        return self.run_verb(Provider(self.flow, checks=[checks], **provider))

    OWN = ("gate", "pass", "pull_request")

    def test_a_pending_push_run_does_not_hold_the_back_merge(self):
        self.hotfix({"fix.txt": "fix\n"})
        code, out = self.judged([self.OWN, ("gate", "pending", "push")])
        self.assertEqual((0, "merged"), (code, out["action"]), out)

    def test_what_still_holds_the_back_merge(self):
        self.hotfix({"fix.txt": "fix\n"})
        push = ("full", "pending", "push")
        for reason, rows, provider in (
                ("failed", [self.OWN, ("full", "fail", "push")], {}),
                ("failed", [("gate", "fail", "pull_request"), push], {}),
                ("pending", [self.OWN, push], {"required": ("gate", "full")}),
                ("pending", [self.OWN, push], {"required": None}),
                ("pending", [push], {}),
                ("merge-state", [self.OWN, push], {"merge_state": "BLOCKED"}),
                ("merge-state", [self.OWN], {})):
            with self.subTest(reason=reason, rows=rows, **provider):
                code, out = self.judged(rows, **provider)
                self.assertEqual((1, reason), (code, out["reason"]), out)

    def test_pr_merge_keeps_reading_every_check(self):
        gh = Provider(self.flow, merge_state="UNSTABLE")
        with mock.patch.object(pull, "_gh", side_effect=gh), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            pull._merge(SimpleNamespace(url=URL, wait=0, json=True, spec=None))
        self.assertEqual("merge-state", json.loads(out.getvalue())["reason"])
        self.assertNotIn("api", [call[0] for call in gh.calls])

    def test_checks_not_reported_yet_are_read_again_within_the_wait(self):
        self.hotfix({"fix.txt": "fix\n"})
        gh = Provider(self.flow, checks=["[]", GREEN])
        with mock.patch.object(pull, "POLL_S", 0.01):
            code, out = self.run_verb(gh, wait=60)
        self.assertEqual((0, "merged"), (code, out["action"]), out)
        self.assertEqual([GREEN], gh.checks)

    def test_without_a_wait_no_check_is_final(self):
        self.hotfix({"fix.txt": "fix\n"})
        code, out = self.run_verb(Provider(self.flow, checks=["[]"]))
        self.assertEqual((1, "no-checks"), (code, out["reason"]))

    def test_a_refused_merge_keeps_the_providers_message(self):
        self.hotfix({"fix.txt": "fix\n"})
        code, out = self.run_verb(Provider(self.flow, merges=False))
        self.assertEqual((1, "merge-refused"), (code, out["reason"]))
        self.assertIn("policy", out["message"])

    def test_refusals_open_nothing(self):
        for fields, code in (({"wait": 541}, "git-pr-wait-invalid"),
                             ({"remote": "gone"}, "git-back-merge-remote-unknown"),
                             ({"remote": "--upload-pack=x"}, "git-back-merge-remote-unknown")):
            with self.subTest(code=code):
                exit_code, out = self.run_verb(**fields)
                self.assertEqual((2, code), (exit_code, out["code"]))
        self.declare({"releaseBranch": "main"})
        exit_code, out = self.run_verb()
        self.assertEqual((2, "git-back-merge-trunk"), (exit_code, out["code"]))

    def test_a_fetch_that_fails_is_a_refusal(self):
        git(self.repo, "remote", "set-url", "origin", os.path.join(self.flow.root, "gone.git"))
        code, out = self.run_verb()
        self.assertEqual((2, "git-back-merge-fetch-failed"), (code, out["code"]))


class AzureListing(unittest.TestCase):
    def test_the_open_pr_is_read_by_branches_without_the_fork(self):
        repository = {"webUrl": "https://dev.azure.com/o/p/_git/r"}
        rows = [{"pullRequestId": 4, "repository": repository, "forkSource": {"name": "x"}},
                {"pullRequestId": 5, "repository": repository}]
        with mock.patch.object(pull, "_provider", return_value="azure-boards"), \
                mock.patch.object(backmerge, "azure_repository", return_value=[]), \
                mock.patch.object(pull, "_az", return_value=(0, json.dumps(rows), "")) as az:
            found = backmerge.open_pr("/x", "main", "develop")
        self.assertEqual((5, "https://dev.azure.com/o/p/_git/r/pullrequest/5"), found)
        self.assertIn("--source-branch=main", az.call_args.args)
        self.assertIn("--target-branch=develop", az.call_args.args)


if __name__ == "__main__":
    unittest.main()
