"""A second deploy over a target with an old deploy manifest changes nothing (spec 3241)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.deploy.cli import main as deploy_main

MANIFEST = ".agents/.quenching-deploy.json"
# the keys an old manifest had; every later one is dropped from the fixture
OLD_KEYS = ("version", "harnesses", "modules", "files")


class OldDeployManifest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name, "target")
        self.target.mkdir()
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(tmp.name, "xdg"),
                                           "OPENCODE_CONFIG": ""})
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        for patcher in (env, precompile):
            patcher.start()
            self.addCleanup(patcher.stop)

    def deploy(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(deploy_main(["--target", str(self.target), *argv, "--write", "--json"]), 0)

    def tree(self) -> dict[str, bytes]:
        return {p.relative_to(self.target).as_posix(): p.read_bytes()
                for p in self.target.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(self.target).parts}

    def test_the_second_deploy_leaves_the_tree_equal(self):
        self.deploy("--modules", "core")
        path = self.target / MANIFEST
        manifest = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({k: manifest[k] for k in OLD_KEYS}), encoding="utf-8")

        self.deploy()
        first = self.tree()
        self.deploy()

        self.assertEqual(self.tree(), first)


if __name__ == "__main__":
    unittest.main()
