"""`cq git pr create` reads the head on the remote before it opens a PR.

Local bare remotes and a faked `gh`/`az` only: no real host is ever reached."""
from __future__ import annotations

import _paths  # noqa: F401
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin"))

from quenching.git import pull

HEAD = "plan/1-x"
URL = "https://github.com/o/r/pull/42"
LAG = ("pull request create failed: GraphQL: Head sha can't be blank, Base sha can't be blank, "
       f"No commits between main and {HEAD}, Head ref must be a branch (createPullRequest)")


class PrCreateHead(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        self.tmp = tmp.name
        env = mock.patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_CONFIG_GLOBAL": os.devnull})
        env.start()
        self.addCleanup(env.stop)
        self.repo = os.path.join(self.tmp, "repo")
        self.git("init", "-q", "-b", "main", self.repo, cwd=self.tmp)
        self.commit("first")
        self.git("checkout", "-q", "-b", HEAD)
        self.commit("work")
        os.chdir(self.repo)
        self.calls: list[tuple] = []
        self.creates: list[tuple[int, str, str]] = []
        self.open_prs: tuple[int, str, str] = (0, "[]", "")

    def git(self, *argv, cwd=None):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               *argv], cwd=cwd or self.repo, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, message):
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def remote(self, name, push=None):
        bare = os.path.join(self.tmp, f"{name}.git")
        self.git("init", "-q", "--bare", bare, cwd=self.tmp)
        self.git("remote", "add", name, bare)
        for branch in push or ():
            self.git("push", "-q", name, branch)
        return bare

    def fake_gh(self, *argv, stdin=None):
        self.calls.append(argv)
        if argv[:2] == ("pr", "list"):
            return self.open_prs
        return self.creates.pop(0) if self.creates else (0, URL + "\n", "")

    def fake_az(self, *argv):
        self.calls.append(argv)
        return 0, json.dumps({"pullRequestId": 7, "repository": {
            "webUrl": "https://dev.azure.com/o/p/_git/r"}}), ""

    def create(self, provider="github"):
        args = SimpleNamespace(action="create", base="main", head=HEAD, title="t", body="b",
                               spec=None, json=True, work_item=None, transition_work_items=False,
                               delete_source_branch=False)
        with mock.patch.object(pull, "_provider", return_value=provider), \
                mock.patch.object(pull, "boards_gate", return_value={}), \
                mock.patch.object(pull, "azure_repository", return_value=[]), \
                mock.patch.object(pull, "sync_store", return_value={"ok": True}), \
                mock.patch.object(pull, "_gh", side_effect=self.fake_gh), \
                mock.patch.object(pull, "_az", side_effect=self.fake_az), \
                mock.patch.object(pull, "time") as clock, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = pull.cmd_pr(args)
        self.sleep = clock.sleep   # `pull`'s own clock: the global one also paces `subprocess`
        return code, json.loads(out.getvalue())

    def verbs(self):
        return [call[1] if call[0] == "pr" else call[2] for call in self.calls]

    def test_a_head_that_was_never_pushed_is_refused_with_the_push_call(self):
        bare = self.remote("origin", push=["main"])
        for provider in ("github", "azure-boards"):
            code, got = self.create(provider)
            self.assertEqual((code, got["code"]), (2, "git-pr-head-not-on-remote"), got)
            self.assertIn(f'git_external(verb="push", branch="{HEAD}")', got["remedy"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.git("branch", "--list", HEAD, cwd=bare), "", "it never pushes")

    def test_a_pushed_head_opens_the_pr_once_with_no_warning(self):
        self.remote("origin", push=["main", HEAD])
        for provider in ("github", "azure-boards"):
            self.calls.clear()
            code, got = self.create(provider)
            self.assertEqual((code, self.verbs()), (0, ["create"]), got)
            self.assertNotIn("warnings", got)

    def test_a_remote_head_older_than_the_local_one_is_one_warning(self):
        self.remote("origin", push=["main", HEAD])
        self.commit("unpushed")
        code, got = self.create()
        self.assertEqual(code, 0, got)
        (warning,) = got["warnings"]
        self.assertIn("behind", warning)

    def test_the_lag_refusal_is_retried_once(self):
        self.remote("origin", push=["main", HEAD])
        self.creates = [(1, "", LAG)]
        code, got = self.create()
        self.assertEqual((code, got["number"], self.verbs()), (0, 42, ["create", "list", "create"]))
        self.sleep.assert_called_once_with(pull.RETRY_PAUSE_S)

    def test_a_second_lag_refusal_is_final(self):
        self.remote("origin", push=["main", HEAD])
        self.creates = [(1, "", LAG), (1, "", LAG)]
        code, got = self.create()
        self.assertEqual((code, got["reason"], self.verbs()),
                         (1, "create-refused", ["create", "list", "create"]), got)

    def test_an_open_pr_of_the_head_is_adopted_never_a_second_one(self):
        self.remote("origin", push=["main", HEAD])
        self.creates = [(1, "", LAG)]
        self.open_prs = (0, json.dumps([{"number": 9, "url": "https://github.com/o/r/pull/9",
                                         "isCrossRepository": False}]), "")
        code, got = self.create()
        self.assertEqual((code, got["number"], got["adopted"], self.verbs()),
                         (0, 9, True, ["create", "list"]), got)

    def test_no_retry_when_the_open_prs_cannot_be_listed(self):
        self.remote("origin", push=["main", HEAD])
        self.creates = [(1, "", LAG)]
        self.open_prs = (1, "", "boom")
        code, got = self.create()
        self.assertEqual((code, self.verbs()), (1, ["create", "list"]), got)
        self.assertIn("not retried", got["message"])

    def test_any_other_refusal_is_not_retried(self):
        self.remote("origin", push=["main", HEAD])
        self.creates = [(1, "", "pull request create failed: No commits between main and x")]
        code, got = self.create()
        self.assertEqual((code, self.verbs()), (1, ["create"]), got)

    def test_a_head_only_on_a_fork_is_not_called_missing(self):
        self.remote("origin", push=["main"])
        self.remote("fork", push=[HEAD])
        code, got = self.create()
        self.assertEqual(code, 0, got)
        self.calls.clear()
        self.creates = [(1, "", LAG)]
        code, got = self.create()
        self.assertEqual((code, self.verbs()), (1, ["create"]), got)
        self.assertIn("is on remote fork, not on origin", got["message"])

    def test_a_sole_remote_not_named_origin_is_the_one_read(self):
        self.remote("upstream", push=["main"])
        code, got = self.create()
        self.assertEqual((code, got["code"]), (2, "git-pr-head-not-on-remote"), got)
        self.assertIn(f"cq git push --branch {HEAD} --remote upstream", got["remedy"])
        self.git("push", "-q", "upstream", HEAD)
        code, got = self.create()
        self.assertEqual(code, 0, got)

    def test_an_unreadable_remote_is_said_and_never_read_as_a_missing_branch(self):
        self.git("remote", "add", "origin", os.path.join(self.tmp, "gone.git"))
        code, got = self.create()
        self.assertEqual(code, 0, got)
        (warning,) = got["warnings"]
        self.assertIn("could not read remote origin", warning)
        self.calls.clear()
        self.creates = [(1, "", LAG)]
        code, got = self.create()
        self.assertEqual((code, got["reason"], self.verbs()), (1, "create-refused", ["create"]))
        self.assertIn("could not read remote origin", got["message"])
        self.assertNotIn("is not on remote", got["message"])


if __name__ == "__main__":
    unittest.main()
