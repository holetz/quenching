"""`validate_spec` warns on an open task whose `verify:` hands a test runner a missing path.

Spec 304 of a target approved `uv run pytest tests/unit/catalogdocs tests/unit/cli -q` with
`tests/unit/cli` absent: validate said nothing and pytest exited 4 only at execute, after
`## Tasks` had frozen. The rule reads only pytest and `unittest discover -s/-t`, warns, and
excuses a path some task of the spec declares in `files:`."""
import os
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.validate import validate_spec
from quenching.specs.schema import capture_form

CODE = "sp-verify-path-missing"


class VerifyPath(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = self._tmp.name
        for rel in ("tests/unit/catalogdocs/test_a.py", "pkg/tests/test_b.py"):
            os.makedirs(os.path.join(self.repo, os.path.dirname(rel)), exist_ok=True)
            open(os.path.join(self.repo, rel), "w").close()

    def tearDown(self):
        self._tmp.cleanup()

    def _findings(self, tasks_body: str, repo: str | None = "") -> list[dict]:
        doc = (capture_form().replace("<SLUG>", "alpha").replace("<TITLE>", "Alpha")
               .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))
        doc += "\n## Tasks\n\n### 1. Build\n\n" + tasks_body + "\n"
        b = MemoryBackend()
        b.create_spec("plans", doc)
        found = validate_spec(b, b.list_specs()[0], repo=self.repo if repo == "" else repo)
        return [f for f in found if f["code"] == CODE]

    def _task(self, verify: str, files: str = "src/x.py", box: str = " ", extra: str = "") -> str:
        return f"- [{box}] 1.1 Prova\n      files: {files}\n{extra}      verify: {verify}\n"

    def test_the_304_verify_is_warned(self):
        found = self._findings(self._task("uv run pytest tests/unit/catalogdocs tests/unit/cli -q"))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["severity"], "warn")
        self.assertEqual(found[0]["task"], "1.1")
        self.assertEqual(found[0]["paths"], ["tests/unit/cli"])

    def test_existing_paths_and_node_ids_are_silent(self):
        self.assertEqual(self._findings(self._task(
            "python3 -m pytest tests/unit/catalogdocs/test_a.py::T::test_x tests/unit -q")), [])

    def test_option_values_globs_and_variables_are_not_paths(self):
        self.assertEqual(self._findings(self._task(
            "pytest -k a/b --ignore=nope/x tests/unit $DIR/t.py tests/*/gone.py -p no/plugin")), [])

    def test_a_path_a_task_declares_is_silent(self):
        self.assertEqual(self._findings(self._task(
            "pytest tests/new/test_c.py tests/new", files="tests/new/test_c.py (new)")), [])

    def test_unittest_discover_start_directory(self):
        found = self._findings(self._task("python3 -m unittest discover -s gone/tests -p x.py"))
        self.assertEqual(found[0]["paths"], ["gone/tests"])
        self.assertEqual(self._findings(self._task(
            "python3 -m unittest discover -s pkg/tests -p test_b.py")), [])

    def test_cwd_and_cd_move_the_base(self):
        self.assertEqual(self._findings(self._task("pytest tests/test_b.py",
                                                   extra="      cwd: pkg\n")), [])
        self.assertEqual(self._findings(self._task("cd pkg && pytest tests/test_b.py")), [])
        found = self._findings(self._task("cd pkg && pytest tests/unit/catalogdocs"))
        self.assertEqual(found[0]["paths"], ["pkg/tests/unit/catalogdocs"])

    def test_other_commands_are_not_read(self):
        self.assertEqual(self._findings(self._task("grep -q x gone/file.py && bash gone/run.sh")), [])

    def test_a_checked_task_and_a_repo_less_call_are_silent(self):
        verify = "pytest tests/unit/cli"
        self.assertEqual(self._findings(self._task(verify, box="x")), [])
        self.assertEqual(self._findings(self._task(verify), repo=None), [])


if __name__ == "__main__":
    unittest.main()
