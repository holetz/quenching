"""`quenching.git.main` — `--root` moves the cwd only for the call; an in-process caller keeps its own."""
from __future__ import annotations

import contextlib
import io
import os
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching import git as cqgit


class MainRestoresCwdTest(unittest.TestCase):
    def test_root_does_not_leave_the_cwd_moved(self):
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                cqgit.main(["base", "--root", tmp, "--json"])
        self.assertEqual(before, os.getcwd())


if __name__ == "__main__":
    unittest.main()
