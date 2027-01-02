"""A deploy message that names the source `cq` names a command that runs: the file is not
executable, so the interpreter comes before its path."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401

REPO = Path(__file__).resolve().parents[2]


class TheSourceCommand(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "`python3` is the POSIX name")
    def test_the_command_a_source_with_no_skills_names_runs_as_written(self):
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder)
            for part in ("assets", "references"):
                shutil.copytree(REPO / "quenching" / part, top / "source/quenching" / part,
                                ignore=shutil.ignore_patterns("__pycache__", "evals", "tests"))
            target = top / "target"
            target.mkdir()
            subprocess.run(["git", "init", "-q", str(target)], check=True)
            env = {**os.environ, "HOME": str(top), "PYTHONDONTWRITEBYTECODE": "1"}
            done = subprocess.run([sys.executable, str(top / "source/quenching/assets/bin/cq"),
                                   "deploy", "--target", str(target), "--modules", "specs"], capture_output=True,
                                  text=True,
                                  env=env)
            self.assertEqual(2, done.returncode, done.stdout + done.stderr)
            named = re.search(r"run `([^`]*cq deploy)`", done.stdout + done.stderr)
            self.assertIsNotNone(named, done.stdout + done.stderr)
            command = named.group(1).replace("<quenching checkout>", str(REPO))
            ran = subprocess.run(f"{command} --target '{target}'", shell=True, capture_output=True,
                                 text=True, env=env)
            self.assertIn(ran.returncode, (0, 1), ran.stdout + ran.stderr)   # 1: a dry run with changes
            self.assertIn("create   .agents/skills/quenching-specs/SKILL.md", ran.stdout)


if __name__ == "__main__":
    unittest.main()
