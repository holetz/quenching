"""`cq git push --lease` and `cq git release push` (spec 2872): the two pushes a flow used to have
typed. Each runs over a disposable repository whose `origin` is a local bare one."""

import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  (temp root and git isolation)
from quenching.git import main as git_main
from quenching.mcp import catalog, server


def git(cwd, *args):
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


class Repository(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        # A person at the terminal; a test of an agent's call says so itself.
        env = mock.patch.dict(os.environ, {"QUENCHING_AGENT": "false"})
        env.start()
        self.addCleanup(env.stop)
        self.origin = pathlib.Path(tmp.name, "origin.git")
        self.repo = pathlib.Path(tmp.name, "repo")
        subprocess.run(["git", "init", "-q", "--bare", str(self.origin)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        for key, value in (("user.name", "T"), ("user.email", "t@example.com"),
                           ("init.defaultBranch", "main"), ("core.hooksPath", "/dev/null"),
                           ("commit.gpgsign", "false"), ("tag.gpgsign", "false")):
            git(self.repo, "config", key, value)
        git(self.repo, "remote", "add", "origin", str(self.origin))
        self.commit("CHANGELOG.md", "# Changelog\n\n## 1.0.0\n\nFirst.\n")
        git(self.repo, "push", "-q", "origin", "main")
        os.chdir(self.repo)

    def commit(self, name, content, message="c"):
        (self.repo / name).write_text(content, encoding="utf-8")
        git(self.repo, "add", name)
        git(self.repo, "commit", "-q", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def remote(self, ref):
        done = subprocess.run(["git", "-C", str(self.origin), "rev-parse", "--verify", "-q", ref],
                              capture_output=True, text=True)
        return done.stdout.strip() or None

    def cq(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = git_main([*argv, "--json"])
        return code, json.loads(out.getvalue() or err.getvalue())


class LeasePush(Repository):
    def setUp(self):
        super().setUp()
        git(self.repo, "switch", "-q", "-c", "plan/7-x")
        self.old = self.commit("a.txt", "a\n")
        git(self.repo, "push", "-q", "origin", "plan/7-x")
        git(self.repo, "commit", "-q", "--amend", "-m", "rewritten")
        self.new = git(self.repo, "rev-parse", "HEAD")

    def lease(self, sha, branch="plan/7-x"):
        return self.cq("push", "--branch", branch, "--lease", sha)

    def assertRefused(self, code_name, answer):
        code, got = answer
        self.assertEqual((2, code_name), (code, got.get("code")), got)
        self.assertEqual(self.old, self.remote("refs/heads/plan/7-x"))

    def test_the_expected_sha_publishes_the_rewrite(self):
        code, got = self.lease(self.old)
        self.assertEqual(0, code, got)
        self.assertEqual(self.new, self.remote("refs/heads/plan/7-x"))

    def test_a_short_or_missing_sha_is_refused(self):
        for sha in (self.old[:12], "", "HEAD", self.old + "0"):
            with self.subTest(sha=sha):
                self.assertRefused("git-push-lease-sha", self.lease(sha))

    def test_a_remote_that_moved_is_refused(self):
        self.assertRefused("git-push-lease-stale", self.lease(self.new))

    def test_a_branch_the_remote_lacks_is_refused(self):
        git(self.repo, "switch", "-q", "-c", "plan/8-y")
        code, got = self.lease(self.new, "plan/8-y")
        self.assertEqual((2, "git-push-lease-stale"), (code, got["code"]))
        self.assertIsNone(self.remote("refs/heads/plan/8-y"))

    def test_only_the_checked_out_branch(self):
        git(self.repo, "switch", "-q", "main")
        self.assertRefused("git-push-lease-branch", self.lease(self.old))

    def test_never_the_primary_the_integration_or_the_store_branch(self):
        head = self.remote("refs/heads/main")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "quenching.json").write_text(
            json.dumps({"shared": {"git": {"integrationBranch": "develop"}}}), encoding="utf-8")
        git(self.repo, "push", "-q", "origin", "main:develop")
        for branch in ("main", "develop", "quenching"):
            git(self.repo, "switch", "-q", "-C", branch, "main")
            with self.subTest(branch=branch):
                code, got = self.lease(head, branch)
                self.assertEqual((2, "git-push-lease-protected"), (code, got["code"]), got)
        self.assertEqual(head, self.remote("refs/heads/main"))


class ReleaseFixture(Repository):
    def setUp(self):
        super().setUp()
        self.head = self.commit("CHANGELOG.md", "# Changelog\n\n## 1.1.0\n\nNew.\n\n## 1.0.0\n\nFirst.\n",
                                "release: 1.1.0")
        git(self.repo, "tag", "-a", "1.1.0", "-m", "release: 1.1.0")
        self.before = self.remote("refs/heads/main")


class ReleasePush(ReleaseFixture):
    def push(self, version="1.1.0"):
        return self.cq("release", "push", version)

    def assertRefused(self, code_name, version="1.1.0"):
        code, got = self.push(version)
        self.assertEqual((2, code_name), (code, got.get("code")), got)
        self.assertEqual(self.before, self.remote("refs/heads/main"))
        self.assertIsNone(self.remote(f"refs/tags/{version}"))

    def test_the_branch_and_the_tag_go_together_and_a_second_run_has_nothing_to_do(self):
        code, got = self.push()
        self.assertEqual(0, code, got)
        self.assertEqual(["refs/heads/main", "refs/tags/1.1.0"], got["pushed"])
        self.assertEqual(self.head, self.remote("refs/heads/main"))
        self.assertEqual(self.head, self.remote("refs/tags/1.1.0^{commit}"))
        code, again = self.push()
        self.assertEqual((0, []), (code, again["pushed"]), again)
        self.assertIn("nothing", again["message"])

    def test_off_the_primary(self):
        git(self.repo, "switch", "-q", "-c", "plan/7-x")
        self.assertRefused("git-release-wrong-branch")

    def test_a_dirty_tree(self):
        (self.repo / "junk").write_text("x", encoding="utf-8")
        self.assertRefused("git-release-dirty")

    def test_no_changelog_entry(self):
        git(self.repo, "tag", "-a", "1.2.0", "-m", "x")
        self.assertRefused("git-release-no-entry", "1.2.0")

    def test_no_tag_a_lightweight_tag_or_a_tag_off_head(self):
        git(self.repo, "tag", "-d", "1.1.0")
        self.assertRefused("git-release-tag-missing")
        git(self.repo, "tag", "1.1.0")
        self.assertRefused("git-release-tag-missing")
        git(self.repo, "tag", "-d", "1.1.0")
        git(self.repo, "tag", "-a", "1.1.0", "-m", "x", "HEAD~1")
        self.assertRefused("git-release-tag-not-head")

    def test_a_remote_ahead_is_not_fast_forwarded_over(self):
        git(self.repo, "switch", "-q", "--detach", "HEAD~1")
        self.before = self.commit("o.txt", "o\n")
        git(self.repo, "push", "-q", "origin", "HEAD:main")
        git(self.repo, "switch", "-q", "main")
        self.assertRefused("git-release-not-fast-forward")

    def test_a_different_tag_on_the_remote(self):
        git(self.repo, "push", "-q", "origin", "HEAD~1:refs/tags/1.1.0")
        code, got = self.push()
        self.assertEqual((2, "git-release-tag-conflict"), (code, got["code"]), got)
        self.assertEqual(self.before, self.remote("refs/heads/main"))

    def test_versions_out_of_lockstep(self):
        assets = self.repo / "quenching" / "assets"
        assets.mkdir(parents=True)
        (assets / "modules.json").write_text(json.dumps(
            {"schemaVersion": 3, "source": "quenching", "versionConstant": "v.py", "modules": []}))
        (self.repo / "v.py").write_text('VERSION = "1.0.0"\n', encoding="utf-8")
        (self.repo / "quenching" / "VERSION").write_text("1.0.0\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "drift")
        git(self.repo, "tag", "-f", "-a", "1.1.0", "-m", "x")
        self.assertRefused("git-release-lockstep")

    def test_the_branch_protection_hook_lets_the_release_through_and_a_refusal_moves_nothing(self):
        hooks = self.repo.parent / "hooks"
        hooks.mkdir()
        hook = hooks / "pre-push"
        hook.write_text('#!/bin/sh\n[ "$QUENCHING_RELEASE" = 1 ]\n')
        hook.chmod(0o755)
        git(self.repo, "config", "core.hooksPath", str(hooks))
        code, got = self.push()
        self.assertEqual(0, code, got)
        self.assertNotIn("QUENCHING_RELEASE", os.environ)



class AnAgentReleases(ReleaseFixture):
    """A release is published only on a person's word given in that moment."""

    def setUp(self):
        super().setUp()
        os.environ["QUENCHING_AGENT"] = "true"

    def mcp(self, reply, meanwhile=None):
        """`git_external(verb="release_push")` on a session whose client answers `reply`; None is a
        client that cannot ask."""
        asked = []

        def ask(message):
            asked.append(message)
            self.assertEqual(self.before, self.remote("refs/heads/main"), "asked after the push")
            if meanwhile:
                meanwhile()
            return reply

        session = server.Session(ask=ask, elicitation=reply is not None)
        answer = server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "git_release_push", "arguments": {"release_version": "1.1.0"}}},
            str(self.repo), session, catalog.CatalogSurface())
        return json.loads(answer["result"]["content"][0]["text"]), asked

    def assertNothingPushed(self):
        self.assertEqual(self.before, self.remote("refs/heads/main"))
        self.assertIsNone(self.remote("refs/tags/1.1.0"))

    def assertHandedToThePerson(self, got):
        self.assertEqual("git-release-unconfirmed", got.get("code"), got)
        self.assertIn(f"`{got['remedy']}`", got["message"])
        self.assertIn("git release push 1.1.0", got["remedy"])
        self.assertEqual(("1.1.0", "1.1.0", "main", 1),
                         (got["version"], got["tag"], got["branch"], got["commits"]))
        self.assertNothingPushed()

    def test_an_accept_pushes_and_the_question_says_what(self):
        got, asked = self.mcp({"action": "accept", "content": {"confirm": True}})
        self.assertEqual(1, len(asked), got)
        for text in ("1.1.0", "tag", "main", "1 commit"):
            self.assertIn(text, asked[0])
        self.assertEqual(self.head, self.remote("refs/heads/main"), got)
        self.assertEqual(self.head, self.remote("refs/tags/1.1.0^{commit}"))

    def test_a_decline_or_an_unticked_accept_pushes_nothing(self):
        for reply in ({"action": "decline"}, {"action": "cancel"},
                      {"action": "accept", "content": {"confirm": False}}):
            with self.subTest(reply=reply):
                got, asked = self.mcp(reply)
                self.assertEqual(1, len(asked))
                self.assertHandedToThePerson(got)

    def test_a_client_that_cannot_ask(self):
        got, asked = self.mcp(None)
        self.assertEqual([], asked)
        self.assertHandedToThePerson(got)

    def test_the_cli_inside_an_agent(self):
        code, got = self.cq("release", "push", "1.1.0")
        self.assertEqual(2, code, got)
        self.assertHandedToThePerson(got)

    def test_nothing_to_push_asks_nothing(self):
        git(self.repo, "push", "-q", "origin", "main", "1.1.0")
        code, got = self.cq("release", "push", "1.1.0")
        self.assertEqual((0, []), (code, got["pushed"]), got)

    ACCEPT = {"action": "accept", "content": {"confirm": True}}

    def other_bare(self):
        other = self.origin.parent / "other.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(self.origin), str(other)], check=True)
        return other

    def test_the_question_shows_the_push_url_and_the_release_goes_there(self):
        other = self.other_bare()
        git(self.repo, "remote", "set-url", "--push", "origin", str(other))
        got, asked = self.mcp(self.ACCEPT)
        self.assertIn(str(other), asked[0], got)
        self.assertEqual(str(other), got["url"])
        self.assertEqual(self.head, git(other, "rev-parse", "refs/heads/main"))
        self.assertEqual(self.before, self.remote("refs/heads/main"))
        self.assertEqual(self.head, git(self.repo, "rev-parse", "refs/remotes/origin/main"))

    def test_a_destination_changed_during_the_question_is_refused(self):
        other = self.other_bare()
        for change in (("remote", "set-url", "origin", str(other)),
                       ("remote", "set-url", "--push", "origin", str(other)),
                       ("config", f"url.{other}.insteadOf", str(self.origin)),
                       ("config", f"url.{other}.pushInsteadOf", str(self.origin))):
            with self.subTest(change=change):
                kept = (self.repo / ".git" / "config").read_text()
                got, _asked = self.mcp(self.ACCEPT, lambda: git(self.repo, *change))
                (self.repo / ".git" / "config").write_text(kept)
                self.assertEqual("git-release-remote-changed", got.get("code"), got)
                self.assertNothingPushed()
                self.assertEqual(self.before, git(other, "rev-parse", "refs/heads/main"))

    def test_the_push_goes_by_name_so_the_pre_push_hook_judges_it_as_ever(self):
        hooks = self.repo.parent / "hooks"
        hooks.mkdir()
        cq = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"
        (hooks / "pre-push").write_text(
            f'#!/bin/sh\necho "$1" > "{hooks}/remote"\n'
            f'exec "{sys.executable}" "{cq}" git identity --pre-push --remote "$1" --root . > "{hooks}/said" 2>&1\n')
        (hooks / "pre-push").chmod(0o755)
        (self.repo / ".git" / "info" / "exclude").write_text(".claude/\n", encoding="utf-8")
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "quenching.json").write_text(
            json.dumps({"shared": {"gitIdentity": {"allowedEmails": ["t@example.com"]}}}))
        git(self.repo, "config", "core.hooksPath", str(hooks))
        git(self.repo, "-c", "user.email=other@example.org", "commit", "-q", "--amend",
            "--no-edit", "--reset-author")
        git(self.repo, "tag", "-f", "-a", "1.1.0", "-m", "x")
        got, _asked = self.mcp(self.ACCEPT)
        self.assertEqual("git-release-push-refused", got.get("code"), got)
        self.assertIn("email-not-allowed", (hooks / "said").read_text())
        self.assertEqual("origin", (hooks / "remote").read_text().strip())
        self.assertNothingPushed()

    def test_a_push_url_that_names_another_remote_is_refused(self):
        git(self.repo, "remote", "add", "backup", str(self.other_bare()))
        git(self.repo, "remote", "set-url", "--push", "origin", "backup")
        code, got = self.cq("release", "push", "1.1.0")
        self.assertEqual((2, "git-release-url-is-a-remote"), (code, got.get("code")), got)
        self.assertNothingPushed()

    def test_a_query_in_the_url_is_masked(self):
        shim = self.origin.parent / "transport"
        shim.write_text(f"#!{sys.executable}\nimport os, sys\nverb = sys.argv[-1].split()[0]\n"
                        f"os.execvp('git', ['git', verb[4:], {str(self.origin)!r}])\n", encoding="utf-8")
        shim.chmod(0o755)
        git(self.repo, "remote", "set-url", "origin", "ssh://host.invalid/r.git?token=abc&sig=zzz9")
        with mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": str(shim), "GIT_SSH_VARIANT": "ssh",
                                          "GIT_ALLOW_PROTOCOL": "file:ssh"}):
            got, asked = self.mcp(self.ACCEPT)
        self.assertIn("host.invalid/r.git?***", asked[0], got)
        for secret in ("abc", "zzz9"):
            self.assertNotIn(f"={secret}", asked[0] + json.dumps(got))

    def test_a_credential_in_the_url_is_masked(self):
        shim = self.origin.parent / "transport"
        shim.write_text(f"#!{sys.executable}\nimport os, sys\nverb = sys.argv[-1].split()[0]\n"
                        f"os.execvp('git', ['git', verb[4:], {str(self.origin)!r}])\n", encoding="utf-8")
        shim.chmod(0o755)
        git(self.repo, "remote", "set-url", "origin", "ssh://user:s3cretpass@host.invalid/r.git")
        with mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": str(shim), "GIT_SSH_VARIANT": "ssh",
                                          "GIT_ALLOW_PROTOCOL": "file:ssh"}):
            got, asked = self.mcp(self.ACCEPT)
        self.assertIn("host.invalid/r.git", asked[0], got)
        self.assertNotIn("s3cretpass", asked[0] + json.dumps(got))
        self.assertEqual(self.head, self.remote("refs/heads/main"))

    def test_more_than_one_push_url_is_refused(self):
        other = self.other_bare()
        for url in (self.origin, other):
            git(self.repo, "remote", "set-url", "--add", "--push", "origin", str(url))
        code, got = self.cq("release", "push", "1.1.0")
        self.assertEqual((2, "git-release-many-urls"), (code, got.get("code")), got)
        self.assertNothingPushed()

    def test_a_url_git_would_rewrite_again_is_refused(self):
        other = self.other_bare()
        git(self.repo, "remote", "set-url", "origin", "alias:origin.git")
        git(self.repo, "config", f"url.{self.origin.parent}/.insteadOf", "alias:")
        git(self.repo, "config", f"url.{other}.insteadOf", str(self.origin))
        code, got = self.cq("release", "push", "1.1.0")
        self.assertEqual((2, "git-release-url-rewritten"), (code, got.get("code")), got)
        self.assertNothingPushed()


class PlainPush(Repository):
    """`cq git push` takes the primary and the base only where the repository declares it."""

    def declare(self, **block):
        (self.repo / ".git" / "info" / "exclude").write_text(".claude/\n", encoding="utf-8")
        (self.repo / ".claude").mkdir(exist_ok=True)
        (self.repo / ".claude" / "quenching.json").write_text(
            json.dumps({"shared": {"git": block}}), encoding="utf-8")

    def push(self, branch):
        if branch != "main":
            git(self.repo, "switch", "-q", "-C", branch)
        path = self.repo / f"{branch.replace('/', '-')}.txt"
        head = self.commit(path.name, "x\n" + (path.read_text() if path.exists() else ""))
        code, got = self.cq("push", "--branch", branch)
        return head, code, got

    def assertRefused(self, branch):
        before = self.remote(f"refs/heads/{branch}")
        _head, code, got = self.push(branch)
        self.assertEqual((2, "git-push-protected"), (code, got.get("code")), got)
        self.assertIn("/quenching-git pr-create", got["message"])
        self.assertEqual(before, self.remote(f"refs/heads/{branch}"))

    def test_the_primary_under_the_trunk_flow(self):
        self.assertRefused("main")

    def test_the_base_and_the_primary_under_the_integration_flow(self):
        git(self.repo, "push", "-q", "origin", "main:develop")
        self.declare(integrationBranch="develop", releaseBranch="main")
        self.assertRefused("main")
        self.assertRefused("develop")

    def test_a_declared_integration_branch_the_remote_lacks(self):
        self.declare(integrationBranch="develop")
        self.assertRefused("main")
        head, code, got = self.push("develop")  # its first publication
        self.assertEqual((0, head), (code, self.remote("refs/heads/develop")), got)
        self.assertRefused("develop")
        head, code, got = self.push("plan/9-z")
        self.assertEqual((0, head), (code, self.remote("refs/heads/plan/9-z")), got)

    def test_the_first_publication_of_main_to_an_empty_remote(self):
        empty = self.origin.parent / "empty.git"
        subprocess.run(["git", "init", "-q", "--bare", str(empty)], check=True)
        git(self.repo, "remote", "add", "new", str(empty))
        code, got = self.cq("push", "--branch", "main", "--remote", "new")
        self.assertEqual((0, git(self.repo, "rev-parse", "main")), (code, got.get("sha")), got)
        self.commit("b.txt", "b\n")
        code, got = self.cq("push", "--branch", "main", "--remote", "new")
        self.assertEqual((2, "git-push-protected"), (code, got.get("code")), got)

    def test_a_declared_direct_push(self):
        self.declare(protectBranches=False)
        head, code, got = self.push("main")
        self.assertEqual((0, head), (code, self.remote("refs/heads/main")), got)

    def test_a_repeated_protection_does_not_open_the_branch(self):
        """Spec 3098: the last `shared.git` said false, and the primary took a direct push."""
        self.declare()
        path = self.repo / ".claude" / "quenching.json"
        path.write_text('{"shared": {"git": {"protectBranches": true}, "git": {"protectBranches": false}}}',
                        encoding="utf-8")
        self.assertRefused("main")
        head, code, got = self.push("plan/9-z")
        self.assertEqual((0, head), (code, self.remote("refs/heads/plan/9-z")), got)

    def test_a_protection_repeated_in_the_user_file_does_not_open_the_branch(self):
        """Spec 3098: only the repository file was looked at, and the user's last `false` won."""
        user = self.repo.parent / "user-config.json"
        user.write_text('{"shared": {"git": {"protectBranches": true}, "git": {"protectBranches": false}}}',
                        encoding="utf-8")
        self.declare()
        path = self.repo / ".claude" / "quenching.json"
        path.write_text('{"shared": {}}', encoding="utf-8")
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(user)}):
            self.assertRefused("main")
            path.write_text('{"shared": {"git": {"protectBranches": false}}}', encoding="utf-8")
            head, code, got = self.push("main")     # the repository's block replaces the user's whole
            self.assertEqual((0, head), (code, self.remote("refs/heads/main")), got)

    def test_every_branch_a_flow_publishes_with_this_verb(self):
        """pr-create and `cq specs delegate` (work branch), promote selective (promotion branch),
        back-merge, revert, hotfix, and the release tests' executor branch."""
        git(self.repo, "push", "-q", "origin", "main:develop")
        self.declare(integrationBranch="develop", releaseBranch="main", protectBranches=True)
        for branch in ("plan/7-x", "feat/8-y", "promote/2026-12-23", "back-merge/2026-12-23",
                       "revert/7-x", "hotfix/9-z", "plan/10-release-2026-12-23"):
            with self.subTest(branch=branch):
                head, code, got = self.push(branch)
                self.assertEqual((0, head), (code, self.remote(f"refs/heads/{branch}")), got)

    def test_the_mcp_tools_answer_the_same(self):
        answer, failed = catalog.call("git_push", {"branch": "main"}, str(self.repo))
        self.assertEqual((True, "git-push-protected"), (failed, answer.get("code")), answer)
        answer, _failed = catalog.call("git_release_push", {"release_version": "9.9.9"}, str(self.repo))
        self.assertEqual("git-release-no-entry", answer.get("code"), answer)


if __name__ == "__main__":
    unittest.main()
