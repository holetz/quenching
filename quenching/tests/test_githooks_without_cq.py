"""The shipped `pre-commit` and `pre-push` githooks judge nothing in a repository without
`.agents/quenching/bin/cq` (spec 2346): an `core.hooksPath` injected from the environment — the
OpenCode guard's `GIT_CONFIG_*` — reaches repositories that never adopted quenching, such as a
test's temporary repository, and there the hook must exit 0 instead of `cq: not found` (127)."""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "assets" / "githooks"


@unittest.skipIf(os.name == "nt" or shutil.which("sh") is None, "POSIX sh githooks")
class WithoutCq(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name) / "repo"
        self.repo.mkdir()
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env = {**clean, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                    "GIT_CONFIG_VALUE_0": str(HOOKS), "GIT_CONFIG_NOSYSTEM": "1",
                    "HOME": tmp.name}
        self.git("init", "-q")
        self.git("config", "user.email", "dev@example.org")
        self.git("config", "user.name", "Dev")
        self.git("config", "commit.gpgsign", "false")

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_a_commit_in_a_repository_without_cq_passes(self):
        (self.repo / "a.txt").write_text("a\n")
        self.git("add", "a.txt")
        done = self.git("commit", "-q", "-m", "one")
        self.assertEqual(0, done.returncode, done.stderr)

    def test_the_pre_push_hook_reads_its_refs_and_passes(self):
        done = subprocess.run(["sh", str(HOOKS / "pre-push"), "origin", "url"], cwd=self.repo, env=self.env,
                              input=f"refs/heads/x {'1' * 40} refs/heads/x {'0' * 40}\n",
                              capture_output=True, text=True)
        self.assertEqual(0, done.returncode, done.stderr)


if __name__ == "__main__":
    unittest.main()
