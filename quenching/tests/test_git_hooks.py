"""`cq git hooks` previews by default, writes the local `core.hooksPath` with `--write`, and never
overwrites another one (spec 2427)."""
from __future__ import annotations

import argparse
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

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.git.hooks import cmd_hooks

SHIPPED = ".agents/quenching/assets/githooks"


class Hooks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name, "repo")
        self.root.mkdir()
        empty = pathlib.Path(tmp.name, "gitconfig")
        empty.write_text("", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": str(empty),
                                             "GIT_CONFIG_NOSYSTEM": "1"})
        patch.start()
        self.addCleanup(patch.stop)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)

    def deploy(self):
        (self.root / SHIPPED).mkdir(parents=True)

    def configured(self) -> str:
        done = subprocess.run(["git", "-C", str(self.root), "config", "--local", "core.hooksPath"],
                              capture_output=True, text=True)
        return done.stdout.strip()

    def run_hooks(self, write=False):
        out, err = io.StringIO(), io.StringIO()
        previous = os.getcwd()
        os.chdir(self.root)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cmd_hooks(argparse.Namespace(write=write, json=True))
        finally:
            os.chdir(previous)
        text = out.getvalue() or err.getvalue()
        return code, json.loads(text)

    def test_the_preview_writes_nothing(self):
        self.deploy()
        code, payload = self.run_hooks()
        self.assertEqual(0, code)
        self.assertFalse(payload["written"])
        self.assertIn(SHIPPED, payload["command"])
        self.assertEqual("", self.configured())

    def test_write_sets_the_local_hooks_path(self):
        self.deploy()
        code, payload = self.run_hooks(write=True)
        self.assertEqual(0, code)
        self.assertTrue(payload["written"])
        self.assertEqual(SHIPPED, self.configured())

    def test_an_active_shipped_path_is_left_alone(self):
        self.deploy()
        subprocess.run(["git", "-C", str(self.root), "config", "core.hooksPath", SHIPPED],
                       check=True)
        code, payload = self.run_hooks(write=True)
        self.assertEqual(0, code)
        self.assertFalse(payload["written"])
        self.assertTrue(payload["active"])

    def test_a_foreign_hooks_path_is_refused_and_unchanged(self):
        self.deploy()
        subprocess.run(["git", "-C", str(self.root), "config", "core.hooksPath", "own/hooks"],
                       check=True)
        code, payload = self.run_hooks(write=True)
        self.assertEqual(2, code)
        self.assertEqual("git-hooks-path-foreign", payload["code"])
        self.assertIn(SHIPPED, payload["remedy"])
        self.assertEqual("own/hooks", self.configured())

    def test_a_clone_without_the_shipped_githooks_is_refused(self):
        code, payload = self.run_hooks(write=True)
        self.assertEqual(2, code)
        self.assertEqual("git-hooks-not-deployed", payload["code"])
        self.assertEqual("", self.configured())


if __name__ == "__main__":
    unittest.main()
