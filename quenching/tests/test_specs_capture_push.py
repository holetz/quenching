"""A capture that cannot be sent says how to leave the provisional id, and a push that gets no
answer does not hold it for the general git timeout."""
import io
import json
import os
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_specs_create_collapse import _Args
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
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
        for part in ("`cq specs push`", "git cat-file", "`cq specs push --drop 1`",
                     "only if the remote's spec 1 is another document", "already there"):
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


class TheRemoteMovedBeforeTheCheck(GitStoreFixture):
    """The push got no answer and the check reads a branch that is not the one it sent."""

    MINE = DOC.replace("Captured", "mine")
    THEIRS = DOC.replace("Captured", "theirs")

    def hang_once(self, hook: str):
        path = os.path.join(self.remote, "hooks", hook)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("#!/bin/sh\n[ -e slept ] && exit 0\n: > slept\nsleep 6\n")
        os.chmod(path, 0o755)

    def capture(self, meanwhile=None):
        """Capture "mine" from clone `a`; `meanwhile` runs in clone `b` once the remote has it."""
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))

        def other():
            while not self.remote_tip():
                time.sleep(0.05)
            meanwhile(b)

        thread = threading.Thread(target=other)
        with mock.patch.object(git_mod, "FRESH_FETCH_S", 3):
            if meanwhile:
                thread.start()
            try:
                a.create_spec("plans", self.MINE, push="alone")
            finally:
                if meanwhile:
                    thread.join()
        return a

    def specs(self) -> list[str]:
        return [p for p in _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching").split()
                if p.endswith(".md")]

    def test_another_capture_in_between_does_not_send_mine_twice(self):
        self.hang_once("post-receive")
        a = self.capture(lambda b: b.create_spec("plans", self.THEIRS, push="alone"))
        self.assertIsNone(getattr(a, "provisional", None))
        a.push()
        self.assertEqual(["specs/1.md", "specs/2.md"], self.specs())
        self.assertEqual(self.MINE, self.remote_file("specs/1.md"))

    def test_a_push_that_lands_after_the_check_keeps_its_id(self):
        self.hang_once("pre-receive")
        a = self.capture()
        self.assertTrue(a.provisional)
        deadline = time.monotonic() + 20
        while not self.remote_tip() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(["specs/1.md"], self.specs())
        a.push()
        self.assertEqual(["specs/1.md"], self.specs())

    def test_mine_edited_in_between_is_never_recaptured(self):
        self.hang_once("post-receive")

        def edit(b):
            info, _ = b.read_spec(1)
            b.write_spec(info, info["text"] + "edited\n")
            b.push()

        with self.assertRaises(BackendRefusal) as caught:
            self.capture(edit)
        self.assertEqual("sp-git-capture-unconfirmed", caught.exception.err["code"])
        self.assertIn("already there", caught.exception.err["message"])
        a = GitBackend(os.path.join(self.tmp, "a"))
        self.assertIsNone(a._pending())
        self.assertEqual(["specs/1.md"], self.specs())


if __name__ == "__main__":
    unittest.main()
