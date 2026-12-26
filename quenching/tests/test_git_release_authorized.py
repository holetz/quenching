"""`shared.git.agentRelease` (spec 3012): an agent publishes a release with no person only where the
remote's default branch declares it and names the published branch as its release branch. Real git
over a bare `origin`."""
from __future__ import annotations

import json
import os
import subprocess
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_git_typed_push_verbs import ReleaseFixture, git

CONFIG = ".agents/quenching.json"
ALLOWED = json.dumps({"shared": {"git": {"agentRelease": True}}})


class AuthorizedByTheRepository(ReleaseFixture):
    def setUp(self):
        super().setUp()
        os.environ["QUENCHING_AGENT"] = "true"
        self.default("main")

    def default(self, branch: str):
        git(self.origin, "symbolic-ref", "HEAD", f"refs/heads/{branch}")

    def tag_head(self):
        self.head = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "tag", "-f", "-a", "1.1.0", "-m", "release: 1.1.0")

    def declare(self, **keys) -> str:
        return json.dumps({"shared": {"git": {"agentRelease": True, **keys}}})

    def release(self, on_remote: str | None, local: str | None = None):
        """Publish 1.1.0 with `on_remote` as the config of the remote's `main`, and `local` as the
        config of the commit being released."""
        (self.repo / ".agents").mkdir(exist_ok=True)
        if on_remote is not None:
            self.commit(CONFIG, on_remote, "config")
            git(self.repo, "push", "-q", "origin", "main")
        if local is not None:
            self.commit(CONFIG, local, "local config")
        self.head = self.commit("note.txt", f"{on_remote}{local}\n", "release: 1.1.0 again")
        git(self.repo, "tag", "-f", "-a", "1.1.0", "-m", "release: 1.1.0")
        self.before = self.remote("refs/heads/main")
        return self.cq("release", "push", "1.1.0")

    def assertPublished(self, code, got, authorized):
        self.assertEqual(0, code, got)
        self.assertEqual(authorized, got["authorized"], got)
        self.assertEqual(self.head, self.remote("refs/heads/main"))
        self.assertEqual(self.head, self.remote("refs/tags/1.1.0^{commit}"))

    def assertAsked(self, code, got):
        self.assertEqual((2, "git-release-unconfirmed"), (code, got.get("code")), got)
        self.assertIn("shared.git.agentRelease", got["message"])
        self.assertEqual(self.before, self.remote("refs/heads/main"))
        self.assertIsNone(self.remote("refs/tags/1.1.0"))

    def test_true_on_the_remote_publishes(self):
        code, got = self.release(ALLOWED)
        self.assertPublished(code, got, "repository")
        self.assertIn("authorized by the repository", got["message"])

    def test_true_only_in_the_commit_being_pushed(self):
        self.assertAsked(*self.release(None, local=ALLOWED))

    def test_true_only_in_the_working_tree_a_personal_file_or_the_environment(self):
        # ignored, so the tree stays clean
        (self.repo / ".git" / "info" / "exclude").write_text(".agents/\n", encoding="utf-8")
        (self.repo / ".agents").mkdir()
        (self.repo / CONFIG).write_text(ALLOWED, encoding="utf-8")
        personal = self.origin.parent / "personal.json"
        personal.write_text(ALLOWED, encoding="utf-8")
        os.environ.update(QUENCHING_USER_CONFIG=str(personal), QUENCHING_AGENT_RELEASE="true")
        self.addCleanup(os.environ.pop, "QUENCHING_AGENT_RELEASE", None)
        self.addCleanup(os.environ.pop, "QUENCHING_USER_CONFIG", None)
        self.assertAsked(*self.cq("release", "push", "1.1.0"))

    def test_a_value_that_is_not_one_literal_true_asks(self):
        for text in ('{"shared": {"git": {"agentRelease": "true"}}}',
                     '{"shared": {"git": {"agentRelease": 1}}}',
                     '{"shared": {"git": {"agentRelease": false, "agentRelease": true}}}',
                     '{"shared": {"git": {"agentRelease": true}, "git": {"agentRelease": true}}}',
                     '{"shared": {"git": {"agentRelease": true}}',
                     '[true]'):
            with self.subTest(config=text):
                self.assertAsked(*self.release(text))

    def test_a_replace_ref_does_not_swap_the_remotes_config(self):
        (self.repo / ".agents").mkdir()
        self.commit(CONFIG, "{}", "config")
        git(self.repo, "push", "-q", "origin", "main")
        held = git(self.repo, "rev-parse", "HEAD")
        self.commit(CONFIG, ALLOWED, "local config")
        git(self.repo, "replace", held, "HEAD")
        git(self.repo, "tag", "-f", "-a", "1.1.0", "-m", "release: 1.1.0")
        self.before = held
        self.assertAsked(*self.cq("release", "push", "1.1.0"))

    def test_an_agent_cannot_name_its_own_branch_as_the_release(self):
        # the default branch declares nothing: the agent writes a config on a branch of its own,
        # names it as the release branch there and in the checkout, and pushes that branch first
        git(self.repo, "switch", "-q", "-c", "feat/x")
        (self.repo / ".agents").mkdir()
        self.commit(CONFIG, self.declare(releaseBranch="feat/x"), "mine")
        git(self.repo, "push", "-q", "origin", "feat/x")
        self.commit("note.txt", "x\n", "release: 1.1.0 again")
        self.tag_head()
        held = self.remote("refs/heads/feat/x")
        code, got = self.cq("release", "push", "1.1.0")
        self.assertEqual((2, "git-release-unconfirmed"), (code, got.get("code")), got)
        self.assertEqual(held, self.remote("refs/heads/feat/x"))
        self.assertIsNone(self.remote("refs/tags/1.1.0"))

    def test_the_default_branch_names_another_release_branch(self):
        self.assertAsked(*self.release(self.declare(releaseBranch="stable"), local="{}"))

    def test_a_release_branch_declared_twice_or_not_a_name(self):
        for text in ('{"shared": {"git": {"agentRelease": true, "releaseBranch": "x", '
                     '"releaseBranch": "main"}}}', self.declare(releaseBranch=None)):
            with self.subTest(config=text):
                self.assertAsked(*self.release(text))

    def test_a_remote_with_no_default_branch(self):
        self.default("gone")
        self.assertAsked(*self.release(ALLOWED))

    def test_a_symlink_is_not_the_configuration(self):
        (self.repo / ".agents").mkdir()
        # a link's blob is its target's text, here a document that would authorize
        (self.repo / CONFIG).symlink_to(ALLOWED)
        git(self.repo, "add", CONFIG)
        git(self.repo, "commit", "-q", "-m", "link")
        git(self.repo, "push", "-q", "origin", "main")
        self.tag_head()
        self.before = self.remote("refs/heads/main")
        code, got = self.cq("release", "push", "1.1.0")
        self.assertEqual((2, "git-release-unconfirmed"), (code, got.get("code")), got)

    def test_the_trunk_flow_reads_main(self):
        self.assertPublished(*self.release(self.declare(releaseBranch="main")), "repository")

    def test_the_integration_flow_reads_develop_and_publishes_main(self):
        (self.repo / ".agents").mkdir()
        self.commit(CONFIG, "{}", "config")
        git(self.repo, "push", "-q", "origin", "main")
        # develop, the default, declares it in a commit this checkout does not hold
        other = self.origin.parent / "server"
        subprocess.run(["git", "clone", "-q", str(self.origin), str(other)], check=True)
        git(other, "switch", "-q", "-c", "develop")
        (other / CONFIG).write_text(self.declare(releaseBranch="main", integrationBranch="develop"),
                                    encoding="utf-8")
        git(other, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "-q",
            "-am", "declare")
        git(other, "push", "-q", "origin", "develop")
        self.default("develop")
        self.commit("note.txt", "x\n", "release: 1.1.0 again")
        self.tag_head()
        self.assertPublished(*self.cq("release", "push", "1.1.0"), "repository")

    def test_a_persons_push_is_authorized_by_the_person(self):
        del os.environ["QUENCHING_AGENT"]
        marks = {key: os.environ.pop(key) for key in list(os.environ)
                 if key.startswith(("CLAUDE", "OPENCODE", "CODEX", "GEMINI", "CURSOR"))
                 or key in ("AGENT", "AI_AGENT")}
        self.addCleanup(os.environ.update, marks)
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.assertPublished(*self.cq("release", "push", "1.1.0"), "person")


if __name__ == "__main__":
    unittest.main()
