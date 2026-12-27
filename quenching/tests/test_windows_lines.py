"""The lines the tool writes for Windows: the hook command, the manifest path, suggested commands.

Stdlib only: the Windows job runs it, and there the hook line is run by the shells themselves.
"""
from __future__ import annotations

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

from quenching.common import output  # noqa: E402
from quenching.common.deploy import MANIFEST  # noqa: E402
from quenching.deploy.settings import dispatch_command  # noqa: E402
from quenching.mcp.shorten import _cli  # noqa: E402
from quenching.portal.deploy_data import _command  # noqa: E402


class HookLine(unittest.TestCase):
    def test_a_drive_path_is_written_with_forward_slashes(self):
        line = dispatch_command(["a"], [r"C:\Py\python.exe"])
        self.assertTrue(line.startswith("C:/Py/python.exe -I -c "), line)

    def test_a_relative_path_and_a_quoted_one_stay_as_declared(self):
        for prefix in (r".venv\Scripts\python.exe", r"C:\Program Files\python.exe"):
            self.assertIn(prefix, dispatch_command(["a"], [prefix]))

    @unittest.skipUnless(os.name == "nt", "the shells of Windows")
    def test_bash_cmd_and_powershell_run_the_line(self):
        if any(c.isspace() for c in sys.executable):
            self.skipTest("the interpreter path has a space")
        line = dispatch_command(["a"], [sys.executable])
        env = {k: v for k, v in os.environ.items()
               if k not in ("CLAUDE_PROJECT_DIR", "COPILOT_PROJECT_DIR")}
        git_bash = os.path.join(os.environ.get("PROGRAMFILES", ""), "Git", "bin", "bash.exe")
        shells = {"bash": [git_bash if os.path.isfile(git_bash) else "bash", "-c", line],
                  "cmd": f'cmd /d /s /c "{line}"',
                  "powershell": [shutil.which("pwsh") or "powershell", "-NoProfile", "-Command",
                                 line]}
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, ".git"))
            for name, argv in shells.items():
                with self.subTest(shell=name):
                    done = subprocess.run(argv, cwd=tmp, env=env, capture_output=True, text=True,
                                          timeout=60)
                    self.assertEqual((0, "{}"), (done.returncode, done.stdout.strip()),
                                     done.stderr)


class ManifestPath(unittest.TestCase):
    def test_it_is_spelled_with_slashes_on_every_platform(self):
        self.assertEqual(".agents/.quenching-deploy.json", MANIFEST)


class SuggestedLines(unittest.TestCase):
    def test_windows_gets_double_quotes(self):
        with mock.patch.object(output.os, "name", "nt"):
            said = [_cli(None, "specs", "section", "1", "Out of Scope"),
                    _command("C:\\my repo", ["core"])]
        self.assertEqual(['cq specs section 1 "Out of Scope"',
                          'cq deploy --target "C:\\my repo" --modules core --write'], said)


if __name__ == "__main__":
    unittest.main()
