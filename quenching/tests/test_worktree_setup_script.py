"""`scripts/worktree_setup.py` syncs the worktree's own `.venv` and never a linked one."""

from __future__ import annotations

import contextlib
import io
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import worktree_setup  # noqa: E402


class Setup(unittest.TestCase):
    def run_setup(self, root: pathlib.Path):
        with mock.patch.object(worktree_setup.subprocess, "call", return_value=7) as call, \
                contextlib.redirect_stderr(io.StringIO()):
            return worktree_setup.main(root), call

    def test_a_missing_or_own_venv_is_synced_and_the_exit_is_uv_s(self):
        with tempfile.TemporaryDirectory() as tmp:
            for make in (lambda: None, (pathlib.Path(tmp) / ".venv").mkdir):
                make()
                code, call = self.run_setup(pathlib.Path(tmp))
                self.assertEqual(7, code)
                self.assertEqual(["uv", "sync", "--frozen"], call.call_args.args[0])

    @unittest.skipIf(os.name == "nt", "a symlink needs a privilege on Windows")
    def test_a_linked_venv_leaves_the_primary_environment_unwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            primary, tree = pathlib.Path(tmp) / "primary", pathlib.Path(tmp) / "tree"
            (primary / ".venv").mkdir(parents=True)
            tree.mkdir()
            (tree / ".venv").symlink_to(primary / ".venv", target_is_directory=True)
            code, call = self.run_setup(tree)
            self.assertEqual(0, code)
            call.assert_not_called()
            self.assertEqual([], list((primary / ".venv").iterdir()))


if __name__ == "__main__":
    unittest.main()
