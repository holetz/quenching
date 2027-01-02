"""The plugin's own repository runs the deployed surface from the source, not from a copy."""
from __future__ import annotations

import contextlib
import io
import json
import os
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
from quenching.deploy import forwarder
from quenching.deploy.cli import main as deploy_main
from quenching.deploy.cli import write_bootstrap

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
PAYLOAD_BIN = ".agents/quenching/assets/bin"
KEPT = f"{PAYLOAD_BIN}/quenching/common/leak_patterns.py"


class SelfHosted(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name, "repo")
        # A source repository in miniature: the marker the deploy reads, and the source it would run.
        shutil.copytree(PLUGIN_ROOT / "assets", self.target / "quenching/assets",
                        ignore=shutil.ignore_patterns("__pycache__", "evals", "checks"))
        shutil.copy(PLUGIN_ROOT / "VERSION", self.target / "quenching/VERSION")
        subprocess.run(["git", "init", "-q", str(self.target)], check=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": tmp.name, "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(self.target), *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def files(self, folder: str) -> list[str]:
        return sorted(p.relative_to(self.target).as_posix() for p in (self.target / folder).rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts)

    def test_the_runtime_is_not_copied_and_every_door_runs_the_source(self):
        code, payload = self.deploy("--write")
        self.assertEqual(0, code, payload)
        self.assertEqual([KEPT], self.files(PAYLOAD_BIN))
        server = json.loads((self.target / ".mcp.json").read_text())["mcpServers"]["quenching"]
        self.assertEqual("quenching/assets/bin/cq", server["args"][0])
        opencode = json.loads((self.target / "opencode.json").read_text())
        self.assertEqual("quenching/assets/bin/cq", opencode["mcp"]["quenching"]["command"][1])
        for door in ([".agents/quenching/bin/cq", "--version"], [forwarder.SCRIPT, "--help"]):
            done = subprocess.run([sys.executable, *door], cwd=self.target, capture_output=True,
                                  text=True, timeout=120)
            self.assertEqual(0, done.returncode, f"{door}: {done.stderr}")
        self.assertIn("..\\..\\..\\quenching\\assets\\bin\\cq",
                      (self.target / ".agents/quenching/bin/cq.cmd").read_text())
        code, payload = self.deploy("--check")
        self.assertEqual((0, []), (code, payload["changes"]))

    def test_only_the_runtime_leaves_the_payload(self):
        def payload(hosted):
            with mock.patch("quenching.deploy.tree.self_hosted", return_value=hosted):
                self.assertEqual(0, self.deploy("--write")[0])
            return {rel for rel in self.files(".agents/quenching") if not rel.startswith(PAYLOAD_BIN)}
        vendored = payload(False)
        self.assertEqual(vendored, payload(True))

    def test_a_worktree_gets_the_forwarder_that_runs_its_own_source(self):
        write_bootstrap(self.target)
        line = next(line for line in (self.target / forwarder.SCRIPT).read_text().splitlines()
                    if line.startswith("CQ = "))
        self.assertNotIn(".agents", line)

    def test_the_copy_an_earlier_deploy_left_is_removed(self):
        with mock.patch("quenching.deploy.tree.self_hosted", return_value=False):
            self.assertEqual(0, self.deploy("--write")[0])
        self.assertIn(f"{PAYLOAD_BIN}/cq", self.files(PAYLOAD_BIN))
        code, payload = self.deploy("--write")
        self.assertEqual(0, code, payload)
        self.assertEqual([KEPT], self.files(PAYLOAD_BIN))


if __name__ == "__main__":
    unittest.main()
