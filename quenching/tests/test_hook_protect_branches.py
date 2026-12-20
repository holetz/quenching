"""`protect-branches.py` — the body the shipped `pre-commit` and `pre-push` githooks run where
`shared.git.protectBranches` is on."""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

from _hook_rules import install, rules  # noqa: E402,F401
import _paths  # noqa: F401

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLER = PLUGIN_ROOT / "assets" / "hooks" / "protect-branches.py"
ZERO = "0" * 40
SHA = "1" * 40


class ProtectBranches(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        (self.root / ".agents").mkdir()
        (self.root / ".git").mkdir()
        self.declare(protectBranches=True, integrationBranch="develop", releaseBranch="main")
        self.head("plan/1-a")

    def head(self, branch: str, git: pathlib.Path | None = None):
        (git or self.root / ".git").joinpath("HEAD").write_text(f"ref: refs/heads/{branch}\n")

    def declare(self, **block):
        install(self.root, git=block)

    def run_hook(self, mode: str, lines: str = "", **env) -> subprocess.CompletedProcess:
        clean = {k: v for k, v in os.environ.items() if k != "QUENCHING_RELEASE"}
        return subprocess.run([sys.executable, "-I", str(HANDLER), mode], cwd=self.root,
                              input=lines, capture_output=True, text=True, env={**clean, **env})

    def commit_on(self, branch: str, **env) -> int:
        self.head(branch)
        return self.run_hook("pre-commit", **env).returncode

    def push(self, ref: str, local: str = SHA, **env) -> subprocess.CompletedProcess:
        return self.run_hook("pre-push", f"refs/heads/x {local} {ref} {ZERO}\n", **env)

    def test_without_the_key_nothing_is_judged(self):
        for block in ({}, {"protectBranches": False, "integrationBranch": "develop"}):
            self.declare(**block)
            self.assertEqual(0, self.commit_on("develop"))
            self.assertEqual(0, self.push("refs/heads/main").returncode)

    def test_a_value_that_is_not_a_boolean_warns_and_protects_nothing(self):
        self.declare(protectBranches="yes", integrationBranch="develop")
        self.head("develop")
        done = self.run_hook("pre-commit")
        self.assertEqual(0, done.returncode)
        self.assertIn("not a boolean", done.stderr)

    def test_the_commit_is_refused_on_the_long_lived_branches_only(self):
        self.assertEqual(1, self.commit_on("develop"))
        self.assertEqual(1, self.commit_on("main"))
        self.assertEqual(1, self.commit_on("quenching"))
        self.assertEqual(0, self.commit_on("plan/1-a"))

    def test_the_release_exemption_opens_the_release_branch_only(self):
        env = {"QUENCHING_RELEASE": "1"}
        self.assertEqual(0, self.commit_on("main", **env))
        self.assertEqual(1, self.commit_on("develop", **env))
        self.assertEqual(1, self.commit_on("quenching", **env))
        self.assertEqual(0, self.push("refs/heads/main", **env).returncode)
        self.assertEqual(1, self.push("refs/heads/develop", **env).returncode)

    def test_a_push_updating_or_deleting_a_protected_ref_is_refused_and_tags_pass(self):
        refused = self.push("refs/heads/develop")
        self.assertEqual(1, refused.returncode)
        self.assertIn("integration branch", refused.stderr)
        self.assertEqual(1, self.push("refs/heads/main", local=ZERO).returncode)
        self.assertEqual(0, self.push("refs/tags/v1").returncode)
        self.assertEqual(0, self.push("refs/heads/plan/1-a").returncode)

    def test_a_push_updating_or_deleting_the_store_branch_is_refused(self):
        updated = self.push("refs/heads/quenching")
        self.assertEqual(1, updated.returncode)
        self.assertIn("spec store branch", updated.stderr)
        deleted = self.run_hook("pre-push", f"(delete) {ZERO} refs/heads/quenching {SHA}\n")
        self.assertEqual(1, deleted.returncode)
        self.assertEqual(1, self.push("refs/heads/quenching", QUENCHING_RELEASE="1").returncode)
        self.assertEqual(0, self.push("refs/heads/quenching-notes").returncode)

    def test_the_trunk_release_defaults_to_origin_head_then_main(self):
        self.declare(protectBranches=True)
        self.assertEqual(1, self.commit_on("main"))
        self.assertEqual(0, self.commit_on("develop"))
        origin = self.root / ".git" / "refs" / "remotes" / "origin"
        origin.mkdir(parents=True)
        (origin / "HEAD").write_text("ref: refs/remotes/origin/trunk\n")
        self.assertEqual(1, self.commit_on("trunk"))
        self.assertEqual(0, self.commit_on("main"))

    def test_a_linked_worktree_reads_its_head_and_the_common_origin_head(self):
        self.declare(protectBranches=True)
        common = self.root / "store"
        linked = common / "worktrees" / "one"
        linked.mkdir(parents=True)
        (linked / "commondir").write_text("../..\n")
        (common / "refs" / "remotes" / "origin").mkdir(parents=True)
        (common / "refs" / "remotes" / "origin" / "HEAD").write_text(
            "ref: refs/remotes/origin/trunk\n")
        shutil.rmtree(self.root / ".git")
        (self.root / ".git").write_text(f"gitdir: {linked}\n")
        self.head("trunk", linked)
        self.assertEqual(1, self.run_hook("pre-commit").returncode)
        self.head("plan/1-a", linked)
        self.assertEqual(0, self.run_hook("pre-commit").returncode)

    def test_an_unreadable_configuration_lets_the_commit_through(self):
        (self.root / rules.PATH).write_text("{")
        self.head("develop")
        done = self.run_hook("pre-commit")
        self.assertEqual(0, done.returncode)
        self.assertIn("not judged", done.stderr)


if __name__ == "__main__":
    unittest.main()
