"""The deploy copies neither `quenching/.mcp.json` nor `integrations/node-check.mjs` into a target:
the two files are dead residue of the Claude plugin, and removing them changes no target."""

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

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.deploy.cli import main as deploy_main  # noqa: E402


class DeployCopiesNoResidue(unittest.TestCase):
    def test_a_full_deploy_carries_neither_dead_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = pathlib.Path(tmp, "target")
            target.mkdir()
            subprocess.run(["git", "-C", str(target), "init", "-q"], check=True,
                           capture_output=True)
            env = {"XDG_CONFIG_HOME": str(pathlib.Path(tmp, "xdg")), "OPENCODE_CONFIG": ""}
            with mock.patch.dict(os.environ, env), \
                    mock.patch("quenching.deploy.cli._precompile", return_value=None), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                code = deploy_main(["--target", str(target), "--write", "--json"])
            self.assertEqual(0, code)
            files = [p for p in target.rglob("*") if p.is_file() and ".git" not in p.parts]
            self.assertTrue(files)
            self.assertEqual([], [p for p in files if "node-check" in p.name])
            for path in files:
                if path.name == ".mcp.json":
                    # the deploy-generated registration, never the plugin's own file
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn("CLAUDE_PLUGIN_ROOT", text)
                    self.assertEqual("mcp", json.loads(text)["mcpServers"]["quenching"]["args"][-1])
            for rel in (".mcp.json", "integrations/node-check.mjs"):
                self.assertFalse((target / "quenching" / rel).exists())


if __name__ == "__main__":
    unittest.main()
