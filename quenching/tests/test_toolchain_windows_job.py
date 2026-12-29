"""The Windows job runs when the selector names a focused test, and never passes on no test."""

from __future__ import annotations

import _paths  # noqa: F401
import contextlib
import io
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from scripts.toolchain import affected, windows_job  # noqa: E402

# The source and test files of the merge of PR #1641, which read no release policy on Windows.
PR_1641 = [
    "quenching/assets/bin/quenching/common/ecosystems.py",
    "quenching/assets/bin/quenching/common/revision.py",
    "quenching/assets/bin/quenching/git/release_status.py",
    "quenching/assets/bin/quenching/toolchain/cli.py",
    "quenching/assets/bin/quenching/toolchain/outdated.py",
    "quenching/assets/bin/quenching/toolchain/sources.py",
    "quenching/tests/test_git_release_status.py",
    "quenching/tests/test_toolchain_outdated.py",
]


def _selection(*tests: str, complete: bool = False) -> affected.Selection:
    return affected.Selection("base", (), tests, (), complete)


class TheSelection(unittest.TestCase):
    def test_a_focused_test_starts_the_job(self):
        for name in ("test_windows_tools", "test_session_live", "test_windows_links",
                     "test_windows_bootstrap", "test_toolchain_slots"):
            test = f"quenching/tests/{name}.py"
            self.assertEqual([test], windows_job.needed(_selection(test)))

    def test_any_other_selection_does_not(self):
        self.assertEqual([], windows_job.needed(_selection("quenching/tests/test_git.py")))
        self.assertEqual([], windows_job.needed(_selection()))

    def test_the_whole_suite_and_a_missing_base_start_it(self):
        self.assertTrue(windows_job.needed(_selection(complete=True)))
        self.assertTrue(windows_job.select(REPO_ROOT, ""))

    def test_an_unreadable_base_starts_it(self):
        self.assertTrue(windows_job.select(REPO_ROOT, "0" * 40))

    def test_the_diff_of_pr_1641_starts_it(self):
        whole = affected.select(REPO_ROOT, files=PR_1641)
        self.assertTrue(windows_job.needed(whole))
        # Without `common/`, which alone answers the whole suite, the focused tests are named.
        rest = affected.select(REPO_ROOT, files=[p for p in PR_1641 if "/common/" not in p])
        self.assertFalse(rest.complete, rest.reasons)
        self.assertIn("quenching/tests/test_toolchain_outdated.py", windows_job.needed(rest))

    def test_every_pattern_names_a_test_file(self):
        for pattern in windows_job.FOCUSED:
            self.assertTrue(list((REPO_ROOT / affected.TESTS_DIR).glob(pattern)), pattern)

    def test_the_command_prints_one_output_line(self):
        for reasons, line in (([], "run=false\n"), (["x"], "run=true\n")):
            out = io.StringIO()
            with mock.patch.object(windows_job, "select", return_value=reasons), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(0, windows_job.main(["select", "--base", "base"]))
            self.assertEqual(line, out.getvalue())


class TheRun(unittest.TestCase):
    def _run(self, body: str | None) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            tests = pathlib.Path(tmp) / affected.TESTS_DIR
            tests.mkdir(parents=True)
            if body is not None:
                (tests / "test_x.py").write_text(
                    "import unittest\n\nclass T(unittest.TestCase):\n"
                    f"    def test_x(self):\n        {body}\n", encoding="utf-8")
            raw = io.BytesIO()
            out = io.TextIOWrapper(raw, encoding="utf-8")
            with mock.patch.object(windows_job, "FOCUSED", ("test_x.py",)), \
                    contextlib.redirect_stdout(out):
                code = windows_job.run(pathlib.Path(tmp))
            out.flush()
            return code, raw.getvalue().decode("utf-8", "replace")

    def test_every_focused_pattern_runs_in_order(self):
        ran = []

        def popen(argv, **_):
            ran.append(argv[-1])
            proc = mock.MagicMock(stdout=[b"Ran 1 test\n"], returncode=0)
            proc.__enter__.return_value = proc
            return proc

        out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with mock.patch.object(windows_job.subprocess, "Popen", popen), \
                contextlib.redirect_stdout(out):
            self.assertEqual(0, windows_job.run(REPO_ROOT))
        self.assertEqual(list(windows_job.FOCUSED), ran)

    def test_green_red_and_no_test_at_all(self):
        self.assertEqual(0, self._run("pass")[0])
        self.assertNotEqual(0, self._run("self.fail('red')")[0])
        # Said by name: from 3.12 `unittest` also exits non-zero on its own, 3.11 does not.
        code, out = self._run(None)
        self.assertNotEqual(0, code)
        self.assertIn("FAILED: test_x.py: ran no test", out)


if __name__ == "__main__":
    unittest.main()
