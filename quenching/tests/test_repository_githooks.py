"""This repository's own hooks (`scripts/githooks/`) refuse a leak by declaration: they run the
shipped ones once, and `.agents/quenching.json` says `shared.git.leakCheck: block` (spec 3181).

No secret here is real: the value is assembled at run time from pieces no scanner reads as a token."""
from __future__ import annotations

import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401

REPOSITORY = pathlib.Path(__file__).resolve().parents[2]
CQ = REPOSITORY / "quenching" / "assets" / "bin" / "cq"
INVENTED = "AKIA" + "INVENTED" * 2
COPIED = (".agents/quenching.json", "scripts/githooks/pre-commit", "scripts/githooks/pre-push",
          "quenching/assets/githooks/pre-commit", "quenching/assets/githooks/pre-push")


@unittest.skipIf(os.name == "nt" or shutil.which("sh") is None, "POSIX sh githooks")
class RepositoryHooks(unittest.TestCase):
    """A real `git commit` and `git push` in a scratch repository that carries this repository's
    declaration and hooks as they are."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name)
        self.root = base / "repo"
        for name in COPIED:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPOSITORY / name, self.root / name)
        launcher = self.root / ".agents" / "quenching" / "bin" / "cq"
        launcher.parent.mkdir(parents=True)
        launcher.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(CQ))} "$@"\n',
                            encoding="utf-8")
        launcher.chmod(0o755)
        (base / "home").mkdir()
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "QUENCHING_"))}
        self.env = {**clean, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(base / "home"),
                    "XDG_CONFIG_HOME": str(base / "home"), "PYTHONDONTWRITEBYTECODE": "1"}
        self.git("init", "-q", "-b", "feat/1-scratch")      # the real declaration protects develop and main
        self.git("config", "user.email", "scratch@users.noreply.github.com")
        self.git("config", "user.name", "Scratch")
        self.git("config", "commit.gpgsign", "false")
        self.git("init", "-q", "--bare", str(base / "remote.git"))
        self.git("remote", "add", "origin", str(base / "remote.git"))
        self.git("config", "core.hooksPath", "scripts/githooks")

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True,
                              text=True, encoding="utf-8", timeout=30)

    def stage(self, name: str, text: str):
        (self.root / name).write_text(text, encoding="utf-8")
        self.git("add", name)

    def assert_refused(self, done: subprocess.CompletedProcess, place: str):
        self.assertNotEqual(0, done.returncode, done.stderr)
        self.assertEqual(1, done.stderr.count("leak check: refused"), done.stderr)  # one scan
        self.assertIn(f"{place}:1: [aws-access-key-id]", done.stderr)
        self.assertNotIn(INVENTED, done.stderr)

    def test_a_leak_is_refused_at_the_commit_and_at_the_push(self):
        self.stage("a.txt", INVENTED)
        self.assert_refused(self.git("commit", "-q", "-m", "leak"), "a.txt")
        self.assertNotEqual(0, self.git("rev-parse", "--verify", "HEAD").returncode)
        self.git("commit", "-q", "--no-verify", "-m", "leak")
        self.assert_refused(self.git("push", "-q", "origin", "feat/1-scratch"), "(diff)")
        self.assertEqual("", self.git("ls-remote", "origin").stdout)

    def test_clean_content_is_committed_and_pushed(self):
        self.stage("a.txt", "clean\n")
        done = self.git("commit", "-q", "-m", "clean")
        self.assertEqual(0, done.returncode, done.stderr)
        done = self.git("push", "-q", "origin", "feat/1-scratch")
        self.assertEqual(0, done.returncode, done.stderr)


if __name__ == "__main__":
    unittest.main()
