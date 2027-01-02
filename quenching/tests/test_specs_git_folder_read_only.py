"""A write to a clone whose git folder cannot be written is refused with its code, not a traceback."""
import json
import os
import stat
import subprocess
import sys
import unittest
from pathlib import Path

import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture

CQ = Path(__file__).resolve().parents[1] / "assets/bin/cq"


class GitFolderReadOnly(GitStoreFixture):
    def run_cq(self, root: str, *argv: str):
        return subprocess.run([sys.executable, str(CQ), "specs", *argv, "--json"], cwd=root,
                              capture_output=True, text=True)

    def writable(self, root: str, on: bool) -> None:
        for folder, _dirs, files in os.walk(os.path.join(root, ".git")):
            for name in [".", *files]:
                path = os.path.join(folder, name)
                mode = os.stat(path).st_mode
                os.chmod(path, mode | stat.S_IWUSR if on else mode & ~0o222)

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "needs a folder that refuses its owner")
    def test_a_creation_is_refused_and_names_the_folder(self):
        root = self.clone("a")
        first = self.run_cq(root, "new", "one")
        self.assertEqual(0, first.returncode, first.stdout + first.stderr)
        self.writable(root, False)
        self.addCleanup(self.writable, root, True)
        done = self.run_cq(root, "new", "two")
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
        said = json.loads(done.stdout)
        self.assertEqual("sp-git-read-only", said["code"])
        self.assertIn(os.path.join(".git", "objects"), said["message"])
        self.assertIn("give your user write access", said["message"])


if __name__ == "__main__":
    unittest.main()
