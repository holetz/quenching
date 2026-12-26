"""A red suite leaves the command that reruns its failures; running it names the intermittent ones."""
import importlib.util
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401

REPO = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
HAS_PYTEST = importlib.util.find_spec("pytest") is not None
if HAS_PYTEST:    # the module under test is a pytest plugin
    from scripts.toolchain import rerun  # noqa: E402

SUITE = """import pathlib

def test_flaky():
    assert not pathlib.Path("loaded").exists(), "first output"

def test_broken():
    assert False

def test_fine():
    pass
"""


@unittest.skipUnless(HAS_PYTEST, "the module under test is a pytest plugin")
class RedThenRerun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        (self.root / "test_suite_here.py").write_text(SUITE)
        (self.root / "pytest.ini").write_text("[pytest]\n")
        (self.root / "loaded").touch()
        self.record = self.root / rerun.RECORD

    def pytest(self, *argv: str, record: bool = False) -> subprocess.CompletedProcess:
        env = {**os.environ, "PYTHONPATH": str(REPO)}
        env.pop(rerun.RECORD_ENV, None)
        if record:
            env[rerun.RECORD_ENV] = str(self.record)
        return subprocess.run([sys.executable, "-m", "pytest", "-p", "scripts.toolchain.rerun", "-q",
                               "-p", "no:randomly", "-p", "no:cacheprovider", *argv],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=300)

    def printed(self) -> str:
        return subprocess.run([sys.executable, "-m", "scripts.toolchain.rerun", str(self.record)],
                              cwd=REPO, capture_output=True, text=True, check=True).stdout

    def test_the_command_names_only_the_failures_and_the_rerun_names_the_intermittent_one(self):
        self.assertEqual(1, self.pytest(record=True).returncode)
        first = self.record.read_text()
        self.assertIn("first output", first)
        tests = rerun.recorded(self.record)
        self.assertEqual(["test_suite_here.py::test_flaky", "test_suite_here.py::test_broken"], tests)
        self.assertIn(rerun.command(tests), self.printed())

        (self.root / "loaded").unlink()
        again = self.pytest(*tests)
        self.assertEqual(1, again.returncode)
        self.assertIn("intermittent: test_suite_here.py::test_flaky", again.stdout)
        self.assertIn("still red: test_suite_here.py::test_broken", again.stdout)
        self.assertEqual(first, self.record.read_text(), "the rerun keeps the first output")

    def test_a_green_run_leaves_no_record_to_print(self):
        self.record.parent.mkdir(parents=True)
        self.record.write_text('{"tests": {"old": ""}}')
        (self.root / "loaded").unlink()
        self.assertEqual(0, self.pytest("-k", "fine", record=True).returncode)
        self.assertFalse(self.record.exists())


if __name__ == "__main__":
    unittest.main()
