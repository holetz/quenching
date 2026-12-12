"""`cq doctor` prints one line when the deployed surface is of another version than the base's
(spec 2428), and never changes its exit code for it."""
from __future__ import annotations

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
from quenching.common import doctor, surface_version

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t"}


class SurfaceVersion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        empty = pathlib.Path(tmp.name, "gitconfig")
        empty.write_text("", encoding="utf-8")
        patch = mock.patch.dict(os.environ, {**ENV, "GIT_CONFIG_GLOBAL": str(empty),
                                             "GIT_CONFIG_NOSYSTEM": "1"})
        patch.start()
        self.addCleanup(patch.stop)
        base = pathlib.Path(tmp.name)
        self.remote = base / "remote"
        self.root = base / "repo"
        self.remote.mkdir()
        self.git(self.remote, "init", "-q", "-b", "main")
        self.write(self.remote, "8.5.0")
        self.git(self.remote, "add", "-A")
        self.git(self.remote, "commit", "-qm", "x")
        self.git(base, "clone", "-q", str(self.remote), str(self.root))

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def write(self, root, version):
        path = pathlib.Path(root, ".agents", "quenching", "VERSION")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(version, encoding="utf-8")

    def doctor(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = doctor.run(True, str(self.root))
        return code, json.loads(out.getvalue())

    def test_the_line_appears_when_the_versions_differ(self):
        self.write(self.root, "8.3.0")
        found = surface_version.report(str(self.root))
        self.assertEqual({"local": "8.3.0", "base": "8.5.0", "ref": "origin/main"}, found)
        self.assertIn("8.3.0", surface_version.line(found))
        _code, payload = self.doctor()
        self.assertEqual(found, payload["surfaceVersion"])

    def test_nothing_appears_when_they_match(self):
        self.assertIsNone(surface_version.report(str(self.root)))
        _code, payload = self.doctor()
        self.assertNotIn("surfaceVersion", payload)

    def test_the_exit_code_does_not_move(self):
        _same, _ = self.doctor()
        self.write(self.root, "8.3.0")
        differs, _ = self.doctor()
        self.assertEqual(_same, differs)


if __name__ == "__main__":
    unittest.main()
