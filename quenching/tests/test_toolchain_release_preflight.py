"""`scripts/release_preflight.py`: a stale install is reported, and a bump that turns a
version-reading test red is caught in a clone, with the checkout left as it was."""

import contextlib
import importlib.util
import io
import json
import pathlib
import subprocess
import tempfile
import unittest

try:
    import _paths  # noqa: F401 — the suite's temp root and git isolation, before any test runs
except ModuleNotFoundError:
    import sys
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from scripts import release_preflight

HAS_PYTEST = importlib.util.find_spec("pytest") is not None
# Stands for `cq specs release <version>`: bump, commit.
RELEASE_STUB = """import pathlib, subprocess, sys
pathlib.Path("quenching/VERSION").write_text(sys.argv[3] + "\\n")
subprocess.run(["git", "commit", "-qam", "release"], check=True)
"""
MAJOR_LIMIT = """import pathlib


def test_the_major_is_still_allowed():
    version = pathlib.Path(__file__).parents[1].joinpath("VERSION").read_text()
    assert int(version.split(".")[0]) < 15
"""


def write(root: pathlib.Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


def git(root: pathlib.Path, *argv: str) -> str:
    return subprocess.run(["git", *argv], cwd=root, check=True, capture_output=True,
                          text=True).stdout


class Preflight(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)

    def run_check(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.chdir(self.root), contextlib.redirect_stdout(out):
            code = release_preflight.main(list(argv))
        return code, out.getvalue()


class Packages(Preflight):
    def install(self, installed: str) -> tuple[int, str]:
        package = "integrations/band"
        write(self.root, f"{package}/package-lock.json",
              json.dumps({"packages": {"node_modules/dep": {"version": "2.0.0"}}}))
        write(self.root, f"{package}/node_modules/.package-lock.json",
              json.dumps({"packages": {"node_modules/dep": {"version": installed}}}))
        return self.run_check("packages")

    def test_a_changed_lockfile_is_reported_with_its_repair(self):
        code, out = self.install("1.0.0")
        self.assertEqual(1, code)
        self.assertIn("npm ci --prefix integrations/band", out)

    def test_a_matching_install_is_clear(self):
        self.assertEqual((0, ""), self.install("2.0.0"))


class Bump(Preflight):
    def setUp(self):
        super().setUp()
        write(self.root, "quenching/VERSION", "14.0.0\n")
        write(self.root, "quenching/assets/bin/cq", RELEASE_STUB)
        write(self.root / "quenching" / "tests", "test_major_limit.py", MAJOR_LIMIT)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.name", "Release Test")
        git(self.root, "config", "user.email", "release@example.invalid")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "base")
        self.head = git(self.root, "rev-parse", "HEAD")

    def assert_untouched(self):
        self.assertEqual(self.head, git(self.root, "rev-parse", "HEAD"))
        self.assertEqual("", git(self.root, "status", "--porcelain"))

    @unittest.skipUnless(HAS_PYTEST, "the rehearsal runs pytest")
    def test_a_major_a_test_refuses_is_red_and_names_the_test(self):
        code, out = self.run_check("bump", "15.0.0")
        self.assertEqual(1, code, out)
        self.assertIn("test_major_limit.py::test_the_major_is_still_allowed", out)
        self.assert_untouched()

    @unittest.skipUnless(HAS_PYTEST, "the rehearsal runs pytest")
    def test_a_bump_the_tests_accept_is_clear(self):
        code, out = self.run_check("bump", "14.1.0")
        self.assertEqual(0, code, out)
        self.assert_untouched()

    def test_a_python_with_no_pytest_is_not_read_as_a_red_bump(self):
        # `-m pytest` imports from the clone first, so this stands for the missing package.
        write(self.root, "pytest.py", "raise SystemExit('No module named pytest')\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "no pytest")
        self.head = git(self.root, "rev-parse", "HEAD")
        code, out = self.run_check("bump", "14.1.0")
        self.assertEqual(2, code, out)
        self.assertIn("No module named pytest", out)
        self.assert_untouched()

    def test_a_release_that_cannot_run_is_not_read_as_clear(self):
        write(self.root, "quenching/assets/bin/cq", "raise SystemExit(2)\n")
        git(self.root, "commit", "-qam", "a release that refuses")
        self.head = git(self.root, "rev-parse", "HEAD")
        code, out = self.run_check("bump", "14.1.0")
        self.assertEqual(2, code, out)
        self.assert_untouched()


class VersionTests(unittest.TestCase):
    def test_the_test_that_broke_release_14_is_among_those_rehearsed(self):
        found = release_preflight.version_tests(pathlib.Path(__file__).resolve().parents[2])
        self.assertIn("quenching/tests/test_discoveries_retired.py", found)


if __name__ == "__main__":
    unittest.main()
