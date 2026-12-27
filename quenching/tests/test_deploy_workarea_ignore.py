"""A deploy leaves `.quenching` ignored in the target, through `info/exclude` alone."""
from __future__ import annotations

import contextlib
import io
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

from quenching.deploy.cli import main as deploy_main  # noqa: E402


class WorkAreaIgnored(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name, "target")
        self.target.mkdir()
        self.git("init", "-q")
        # The user's global OpenCode config decides what is written, and a `compileall` is slow.
        for stub in (mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp.name, "OPENCODE_CONFIG": ""}),
                     mock.patch("quenching.deploy.cli._precompile", return_value=None)):
            stub.start()
            self.addCleanup(stub.stop)

    def git(self, *argv):
        return subprocess.run(["git", "-C", str(self.target), *argv], check=True,
                              capture_output=True, text=True).stdout

    def run_deploy(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return deploy_main(["--target", str(self.target), *argv, "--json"])

    def exclude(self) -> list[str]:
        return (self.target / ".git/info/exclude").read_text(encoding="utf-8").splitlines()

    def test_a_write_ignores_the_folder_once_and_leaves_gitignore_alone(self):
        (self.target / ".gitignore").write_text("*.log\n", encoding="utf-8")
        (self.target / ".quenching").mkdir()
        (self.target / ".quenching/kept.md").write_text("kept\n", encoding="utf-8")
        self.git("add", "-f", ".quenching/kept.md")

        self.assertEqual(0, self.run_deploy("--write"))
        self.assertEqual(0, self.run_deploy("--write"))

        self.assertEqual(1, self.exclude().count("/.quenching"))
        self.assertEqual("*.log\n", (self.target / ".gitignore").read_text(encoding="utf-8"))
        status = self.git("status", "--porcelain", "--untracked-files=all", "--", ".quenching")
        self.assertEqual("A  .quenching/kept.md", status.strip())

    def test_a_target_that_already_ignores_it_gets_no_line(self):
        (self.target / ".gitignore").write_text(".quenching/\n", encoding="utf-8")

        self.assertEqual(0, self.run_deploy("--write"))

        self.assertNotIn("/.quenching", self.exclude())


if __name__ == "__main__":
    unittest.main()
