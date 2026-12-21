"""The gate's pytest drops the progress dots of passing tests and keeps every failure visible."""

from __future__ import annotations

import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
HAS_PYTEST = importlib.util.find_spec("pytest") is not None

CASES = """
import pytest

def test_ok_a(): pass
def test_ok_b(): pass
def test_ok_c(): pass
def test_ok_d(): pass

@pytest.mark.skip(reason="r")
def test_skipped(): pass

def test_sub(subtests):
    with subtests.test(i=1):
        pass
    with subtests.test(i=2):
        pass

def test_boom():
    assert 1 == 2, "boom-evidence"
"""


@unittest.skipUnless(HAS_PYTEST, "the case runs pytest")
class QuietProgress(unittest.TestCase):
    def run_pytest(self, *extra: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as tmp:
            case = pathlib.Path(tmp) / "test_cases.py"
            case.write_text(CASES, encoding="utf-8")
            env = dict(os.environ, PYTHONPATH=str(REPO_ROOT), PYTHONDONTWRITEBYTECODE="1")
            return subprocess.run(
                [sys.executable, "-m", "pytest", str(case), "-q", "-p", "no:cacheprovider", "-p", "no:randomly", *extra],
                cwd=tmp, env=env, capture_output=True, text=True, timeout=120,
            )

    def test_passing_progress_is_gone_and_the_failure_stays(self):
        plain = self.run_pytest()
        quiet = self.run_pytest("-p", "scripts.toolchain.quiet_progress")
        self.assertEqual(plain.returncode, 1, plain.stdout)
        self.assertEqual(quiet.returncode, 1, quiet.stdout)
        self.assertRegex(plain.stdout, r"\.\.\.\.")
        self.assertNotRegex(quiet.stdout, r"\.\.\.")
        self.assertIn("F", quiet.stdout.split("FAILURES")[0])
        self.assertIn("boom-evidence", quiet.stdout)
        self.assertIn("1 failed", quiet.stdout)
        self.assertIn("passed", quiet.stdout)


if __name__ == "__main__":
    unittest.main()
