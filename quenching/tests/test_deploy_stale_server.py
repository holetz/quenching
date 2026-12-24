"""What `cq deploy --write` leaves for a running MCP server: a marker while it writes, and the word
to reopen the sessions when it wrote over the code (spec 2946)."""

import _paths  # noqa: F401
import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.deploy import cli  # noqa: E402

BIN = ".agents/quenching/assets/bin"


class DeployAndTheRunningServer(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.target = pathlib.Path(temporary.name)
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True,
                       capture_output=True)
        precompile = mock.patch.object(cli, "_precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["--target", str(self.target), "--harness", "none", "--write", "--json"])
        return json.loads(out.getvalue())

    def reopen(self, payload):
        return [w for w in payload["warnings"] if "reopen the agent sessions" in w]

    def test_only_a_write_over_the_code_says_to_reopen(self):
        self.assertEqual([], self.reopen(self.deploy()))    # a first install has no session
        self.assertEqual([], self.reopen(self.deploy()))    # nothing changed
        source = self.target / BIN / "quenching" / "mcp" / "server.py"
        source.unlink()
        self.assertEqual(1, len(self.reopen(self.deploy())))

    def test_the_marker_covers_the_write_and_outlives_one_that_dies(self):
        self.deploy()
        marker = self.target / BIN / ".deploying"
        self.assertFalse(marker.exists())
        seen = []
        with mock.patch.object(cli, "_write_mcp", side_effect=lambda *_: seen.append(
                marker.exists())):
            self.deploy()
        self.assertEqual([True], seen)
        with mock.patch.object(cli, "_write_mcp", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            self.deploy()
        self.assertTrue(marker.exists())
        self.deploy()
        self.assertFalse(marker.exists())
        ignored = (self.target / ".agents/quenching/.gitignore").read_text(encoding="utf-8")
        self.assertIn(".deploying", ignored.split())


if __name__ == "__main__":
    unittest.main()
