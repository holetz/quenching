"""A capture that cannot be sent says how to leave the provisional id, and a push that gets no
answer does not hold it for the general git timeout."""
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
from quenching.specs.backends.git import GitBackend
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
        for part in ("`cq specs push`", "git cat-file", "`cq specs push --drop 1`"):
            self.assertIn(part, warning)


class TheUnansweredPush(GitStoreFixture):
    """The remote's hook sleeps past the capture's limit, before or after it applies the push."""

    def capture(self, hook: str, body: str):
        root = self.clone("a")
        path = os.path.join(self.remote, "hooks", hook)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"#!/bin/sh\n{body}\n")
        os.chmod(path, 0o755)
        backend = GitBackend(root)
        with mock.patch.object(git_mod, "FRESH_FETCH_S", 1):
            start = time.monotonic()
            backend.create_spec("plans", DOC, push="alone")
            took = time.monotonic() - start
        self.assertLess(took, 3.5)
        return backend, path

    def test_a_push_hung_before_applying_leaves_the_spec_pending(self):
        backend, hook = self.capture("pre-receive", "sleep 4\nexit 1")
        self.assertTrue(backend.provisional)
        self.assertEqual("", self.remote_tip())
        os.remove(hook)
        backend.push()
        self.assertEqual(DOC, self.remote_file("specs/1.md"))

    def test_a_push_hung_after_applying_counts_as_sent(self):
        backend, _ = self.capture("post-receive", "sleep 4")
        self.assertIsNone(getattr(backend, "provisional", None))
        self.assertEqual(DOC, self.remote_file("specs/1.md"))
        self.assertIsNone(backend._pending())


if __name__ == "__main__":
    unittest.main()
