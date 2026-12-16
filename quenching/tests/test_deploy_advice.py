"""The advice `cq deploy` prints can be followed: doing what it says makes the warning go away."""
from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import pathlib
import re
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


class Advice(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name) / "target"
        self.config = pathlib.Path(tmp.name) / "xdg" / "opencode"
        self.config.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.target)], check=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.config.parent),
                                           "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)

    def warnings(self, modules: str = "specs") -> list[str]:
        out = io.StringIO()
        with mock.patch("quenching.deploy.cli._precompile", return_value=None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, deploy_main(["--target", str(self.target), "--modules", modules,
                                             "--write", "--json"]))
        return json.loads(out.getvalue())["warnings"]


class TheGlobalDepth(Advice):
    def depth(self, **files: dict) -> list[str]:
        for name, experimental in files.items():
            (self.config / f"opencode.{name}").write_text(
                json.dumps({"experimental": experimental}), encoding="utf-8")
        found = [w for w in self.warnings() if "subagent_depth" in w]
        self.assertNotIn("experimental", json.loads((self.target / "opencode.json").read_text()))
        return found

    def test_following_the_advice_removes_the_warning(self):
        [warning] = self.depth(json={"todo": True})
        self.assertIn('add "subagent_depth": 4', warning)
        self.assertEqual([], self.depth(json={"todo": True, "subagent_depth": 4}))

    def test_a_higher_depth_is_enough(self):
        self.assertEqual([], self.depth(json={"todo": True, "subagent_depth": 6}))

    def test_a_lower_depth_is_named(self):
        [warning] = self.depth(json={"todo": True, "subagent_depth": 2})
        self.assertIn('"subagent_depth": 2; raise it to 4', warning)

    def test_only_the_file_that_still_needs_the_edit_is_named(self):
        [warning] = self.depth(json={"todo": True, "subagent_depth": 4},
                               jsonc={"subagent_depth": 1})
        self.assertIn("opencode.jsonc sets", warning)
        self.assertIn('"subagent_depth": 1; raise it to 4', warning)
