"""The `/docs/` skeleton the deploy ships passes its own gate once copied, and names live flows."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import shutil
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
from quenching.deploy.cli import main as deploy_main
from test_deploy_advice import PLUGIN, dead_flows

INSTALLED = ".agents/quenching/assets/knowledge"


class TheInstalledSkeleton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.target = pathlib.Path(tmp.name)
        subprocess.run(["git", "init", "-q", str(cls.target)], check=True)
        with mock.patch("quenching.deploy.cli._precompile", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(cls.target), "--modules", "core", "--write", "--json"])
        if code != 0:
            raise AssertionError(f"deploy exited {code}")
        # What `/quenching-align knowledge` scaffolds: the installed skeleton, copied to /docs/.
        shutil.copytree(cls.target / INSTALLED, cls.target / "docs")

    def test_it_validates_with_no_finding(self):
        done = subprocess.run([sys.executable, ".agents/quenching/bin/cq", "knowledge", "validate",
                               "--json"], cwd=self.target, capture_output=True, text=True,
                              encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertEqual([], json.loads(done.stdout))

    def test_every_flow_it_names_exists(self):
        dead = [f"{path.name} {name}" for path in sorted((self.target / "docs").rglob("*.md"))
                for name in dead_flows(path.read_text(encoding="utf-8"))]
        self.assertEqual([], dead)

    def test_every_flow_the_installed_molds_name_exists(self):
        molds = sorted((self.target / ".agents/quenching/assets/templates").rglob("*.md"))
        self.assertGreater(len(molds), 10)
        # The README that describes them stays in the plugin: no deploy installs it.
        dead = [f"{path.name} {name}" for path in [*molds, PLUGIN / "assets/README.md"]
                for name in dead_flows(path.read_text(encoding="utf-8"))]
        self.assertEqual([], dead)


if __name__ == "__main__":
    unittest.main()
