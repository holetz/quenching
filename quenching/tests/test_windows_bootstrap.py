"""The per-user setup started on Windows by the two files a person calls there: the deployed `cq.cmd`
and the old `bootstrap.cmd`.

Stdlib only: the Windows job runs it. Only the check runs: a write would set the real user's `Path` in the
registry, which no temporary home redirects.
"""
from __future__ import annotations

import contextlib
import io
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.deploy import forwarder  # noqa: E402
from quenching.deploy.cli import main as deploy_main  # noqa: E402

VERB = r".agents\quenching\bin\cq.cmd bootstrap"
OLD = forwarder.CMD.replace("/", "\\")


@unittest.skipUnless(os.name == "nt", "cmd.exe")
class TheCheckOnWindows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo, cls.home = pathlib.Path(tmp.name, "my repo"), pathlib.Path(tmp.name, "home")
        cls.repo.mkdir()
        cls.home.mkdir()
        subprocess.run(["git", "-C", str(cls.repo), "init", "-q"], check=True, capture_output=True)
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(cls.repo), "--write", "--harness", "claude", "--json"])
        if code:
            raise AssertionError(out.getvalue())
        kept = {key: value for key, value in os.environ.items()
                if key.upper() not in ("CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME")}
        cls.env = {**kept, "USERPROFILE": str(cls.home), "HOME": str(cls.home)}

    def cmd(self, line, folder=""):
        """The run of `line`, with the second in the name of the backup folder taken out of its report."""
        done = subprocess.run(f"cmd /d /c {line}", cwd=self.repo / folder, env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True)
        done.stdout = re.sub(rb"\d{8}T\d{6}", b"<when>", done.stdout)
        return done

    def test_the_deployed_launcher_reports_and_writes_nothing(self):
        done = self.cmd(f"{VERB} --check")
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn(b"todo   launcher", done.stdout)
        self.assertEqual([], list(self.home.iterdir()))

    def test_the_old_cmd_gives_the_same_report_and_names_the_verb(self):
        verb = self.cmd(f"{VERB} --check")
        for line, folder in ((OLD, ""), ("bootstrap.cmd", forwarder.DIR)):
            done = self.cmd(f"{line} --check", folder)
            self.assertEqual((verb.returncode, verb.stdout), (done.returncode, done.stdout), done.stderr)
            self.assertIn(b"cq bootstrap", done.stderr)
        self.assertEqual([], list(self.home.iterdir()))

    def test_both_hand_back_the_exit_code_of_a_malformed_line(self):
        for line in (VERB, OLD):
            self.assertEqual(3, self.cmd(f"{line} --no-such-flag").returncode, line)


if __name__ == "__main__":
    unittest.main()
