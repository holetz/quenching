"""The surface-version warning: the body runs as the deployment runs it (a process, stdin JSON)."""
from __future__ import annotations

import _paths  # noqa: F401
import json
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile
import unittest

BODY = pathlib.Path(__file__).resolve().parent.parent / "assets" / "hooks" / "warn-surface-version.py"
ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t", "PATH": os.environ["PATH"]}


def run(cwd) -> dict:
    done = subprocess.run([sys.executable, str(BODY)], input=json.dumps({"cwd": str(cwd)}),
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


class SurfaceVersion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name).resolve()
        self.remote = base / "remote"
        self.tree = base / "tree"
        self.remote.mkdir()
        self.git(self.remote, "init", "-q", "-b", "main")
        self.write(self.remote, ".agents/quenching/VERSION", "8.5.0")
        self.git(self.remote, "add", "-A")
        self.git(self.remote, "commit", "-qm", "x")
        self.git(base, "clone", "-q", str(self.remote), str(self.tree))

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                       env={**ENV, "HOME": str(cwd)})

    def write(self, root, rel, text):
        path = pathlib.Path(root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def local(self, version):
        self.write(self.tree, ".agents/quenching/VERSION", version)

    def test_older_worktree_warns_with_both_versions(self):
        self.local("8.3.0")
        out = run(self.tree)["hookSpecificOutput"]
        self.assertEqual("SessionStart", out["hookEventName"])
        self.assertIn("8.3.0", out["additionalContext"])
        self.assertIn("8.5.0", out["additionalContext"])
        self.assertIn("origin/main", out["additionalContext"])

    def test_the_printed_commands_never_run_what_the_branch_name_holds(self):
        self.local("8.3.0")
        branch = "x$(id)`id`;id"
        self.git(self.tree, "update-ref", f"refs/remotes/origin/{branch}", "HEAD")
        self.write(self.tree, ".agents/quenching.json",
                   json.dumps({"shared": {"git": {"integrationBranch": branch}}}))
        text = run(self.tree)["hookSpecificOutput"]["additionalContext"]
        word = shlex.quote(f"origin/{branch}")
        self.assertIn(f"`git merge {word}` or `git rebase {word}`", text)

    def test_equal_versions_are_silent(self):
        self.assertEqual({}, run(self.tree))

    def test_unreadable_base_is_silent(self):
        self.local("8.3.0")
        self.git(self.tree, "remote", "set-url", "origin", str(self.tree / "none"))
        self.git(self.tree, "update-ref", "-d", "refs/remotes/origin/main")
        self.assertEqual({}, run(self.tree))

    def test_no_deployed_surface_is_silent(self):
        self.git(self.tree, "rm", "-q", "-r", ".agents")
        self.assertEqual({}, run(self.tree))

    def test_source_repository_with_matching_version_is_silent(self):
        self.local("8.3.0")
        self.write(self.tree, "quenching/VERSION", "8.3.0")
        self.assertEqual({}, run(self.tree))

    def test_integration_branch_names_the_base(self):
        self.local("8.3.0")
        self.git(self.remote, "checkout", "-q", "-b", "develop")
        self.write(self.remote, ".agents/quenching/VERSION", "8.4.0")
        self.git(self.remote, "commit", "-qam", "y")
        self.git(self.tree, "fetch", "-q", "origin")
        self.write(self.tree, ".agents/quenching.json", json.dumps(
            {"shared": {"git": {"integrationBranch": "develop"}}}))
        text = run(self.tree)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("origin/develop", text)
        self.assertIn("8.4.0", text)

    def test_no_repository_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual({}, run(tmp))


if __name__ == "__main__":
    unittest.main()
