"""A capture that cannot reserve its id says how to leave the provisional one, and a push that gets
no answer asks for another number instead of holding or refusing the capture."""
import io
import json
import os
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_create_collapse import _Args
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import COUNTER_PATH, GitBackend
from quenching.specs.commands import create as create_module
from quenching.specs.commands.output import Emitter

DOC = "---\ntitle: Captured\ndate: 2026-12-24\n---\n\n# Captured\n\n## Problem\n\nP.\n"


class TheProvisionalWarning(GitStoreFixture):
    def test_it_says_how_to_leave_a_provisional_id(self):
        root = self.clone("a")
        _sh(root, "remote", "set-url", "origin", os.path.join(self.tmp, "gone.git"))
        backend, out = GitBackend(root), io.StringIO()
        stdin = io.StringIO("## Problem\n\nP.\n")
        stdin.isatty = lambda: False
        with mock.patch.object(create_module, "open_backend", lambda _r: (backend, {})), \
                mock.patch.object(create_module, "load_config", return_value={
                    "backend": "git", "subjects": {}, "azurePlacement": {},
                    "workItemTypes": {}}), \
                mock.patch("sys.stdin", stdin), redirect_stdout(out):
            create_module.cmd_new(_Args(title="Captured"), root, Emitter())
        warning = json.loads(out.getvalue())["warning"]
        for part in ("`cq specs push`", "git cat-file", "`cq specs push --drop 1`",
                     "capture it again"):
            self.assertIn(part, warning)


class TheUnansweredPush(GitStoreFixture):
    """The remote's hook sleeps past the capture's limit, before or after it applies the push."""

    def hang(self, hook: str, body: str):
        path = os.path.join(self.remote, "hooks", hook)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"#!/bin/sh\n{body}\n")
        os.chmod(path, 0o755)
        return path

    def capture(self) -> GitBackend:
        backend = GitBackend(self.clone("a"))
        with mock.patch.object(git_mod, "FRESH_FETCH_S", 2):
            self.assertEqual(f"quenching:specs/2.md",
                             backend.create_spec("plans", DOC, push="alone"))
        return backend

    def test_a_lost_answer_takes_another_number(self):
        for hook, body in (("post-receive", "[ -e slept ] && exit 0\n: > slept\nsleep 4"),
                           ("pre-receive", "[ -e slept ] && exit 0\n: > slept\nsleep 4\nexit 1")):
            with self.subTest(hook=hook):
                self.setUp()
                path = self.hang(hook, body)
                backend = self.capture()
                os.remove(path)
                self.assertIsNone(getattr(backend, "provisional", None))
                self.assertEqual("3\n", self.remote_file(COUNTER_PATH))
                backend.push()
                self.assertEqual(DOC, self.remote_file("specs/2.md"))
                self.assertEqual("", _sh(self.remote, "ls-tree", "--name-only", "quenching",
                                         "specs/1.md"))

    def test_a_remote_that_never_answers_leaves_the_capture_provisional(self):
        hook = self.hang("pre-receive", "sleep 4\nexit 1")
        start = time.monotonic()
        backend = self.capture()
        self.assertLess(time.monotonic() - start, 7)
        self.assertTrue(backend.provisional)
        self.assertEqual("", self.remote_tip())
        os.remove(hook)
        backend.push()
        self.assertEqual(DOC, self.remote_file("specs/2.md"))


if __name__ == "__main__":
    unittest.main()
