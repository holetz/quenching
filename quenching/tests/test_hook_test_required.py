"""`test-required.py` — the body the shipped `commit-msg` githook runs to ask a spec task's commit
for a test beside its code, where `shared.git.testRequired` is declared."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from _hook_rules import install, rules  # noqa: E402,F401
import _paths  # noqa: F401

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLER = PLUGIN_ROOT / "assets" / "hooks" / "test-required.py"
TASK = "plan/1-x: 1.1 add a\n"


class TestRequired(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env = {**clean, "GIT_CONFIG_NOSYSTEM": "1", "HOME": tmp.name}
        self.git("init", "-q", "-b", "plan/1-x")
        self.declare({"code": ["src/**/*.py"], "tests": ["tests/**"], "mode": "block"})

    def git(self, *args: str):
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, capture_output=True, text=True)

    def declare(self, value):
        install(self.root, git={} if value is None else {"testRequired": value})

    def stage(self, *names: str):
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")
        self.git("add", *names)

    def run_hook(self, message: str = TASK) -> subprocess.CompletedProcess:
        path = self.root / "MESSAGE"
        path.write_text(message, encoding="utf-8")
        return subprocess.run([sys.executable, "-I", str(HANDLER), str(path)], cwd=self.root,
                              capture_output=True, text=True, env=self.env)

    def test_block_refuses_code_without_a_test_and_names_the_remediation(self):
        self.stage("src/a.py")
        done = self.run_hook()
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn("refused", done.stderr)
        self.assertIn("tests/**", done.stderr)

    def test_block_passes_code_with_a_test(self):
        self.stage("src/a.py", "tests/test_a.py")
        done = self.run_hook()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertEqual("", done.stderr)

    def test_an_accented_test_beside_code_passes(self):
        self.stage("src/a.py", "tests/test_ação.py")
        done = self.run_hook()
        self.assertEqual((0, ""), (done.returncode, done.stderr))

    def test_an_accented_code_file_alone_is_refused(self):
        self.stage("src/ação.py")
        done = self.run_hook()
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn("src/a", done.stderr)

    @unittest.skipIf(os.name == "nt", "Windows has no newline in a file name")
    def test_a_name_with_a_space_or_a_newline_is_judged(self):
        for name in ("src/a b.py", "src/a\nb.py"):
            with self.subTest(name=name):
                self.stage(name)
                self.assertEqual(1, self.run_hook().returncode)
                self.git("rm", "-q", "--cached", name)

    def test_warn_is_the_default_and_never_refuses(self):
        self.declare({"code": ["src/**/*.py"], "tests": ["tests/**"]})
        self.stage("src/a.py")
        done = self.run_hook()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("warning", done.stderr)
        self.assertIn("tests/**", done.stderr)

    def test_a_commit_of_only_docs_or_only_tests_is_not_judged(self):
        self.stage("notes/a.md", "tests/test_a.py")
        self.assertEqual("", self.run_hook().stderr)

    def test_a_typed_branch_is_judged_in_both_subject_forms(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/feat/1-x")
        self.stage("src/a.py")
        for subject, code in (("feat(api): 1.1 add a\n", 1), ("feat/1-x: 1.1 add a\n", 1),
                              ("feat(api): conclude docs: a\n", 0), ("feat(api): adds a\n", 0)):
            with self.subTest(subject=subject):
                self.assertEqual(code, self.run_hook(subject).returncode)

    def test_the_semantic_form_is_not_judged_on_a_plan_branch(self):
        self.stage("src/a.py")
        self.assertEqual((0, ""), (lambda d: (d.returncode, d.stderr))(self.run_hook("feat(api): 1.1 add a\n")))

    def test_conclude_record_and_merge_subjects_are_not_judged(self):
        self.stage("src/a.py")
        for subject in ("plan/1-x: conclude docs: x\n", "plan/1-x: record approved\n",
                        "Merge pull request #1 from x\n"):
            with self.subTest(subject=subject):
                done = self.run_hook(subject)
                self.assertEqual((0, ""), (done.returncode, done.stderr))

    def test_outside_a_spec_branch_nothing_is_judged(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/develop")
        self.stage("src/a.py")
        done = self.run_hook()
        self.assertEqual((0, ""), (done.returncode, done.stderr))

    def test_without_the_key_nothing_is_judged(self):
        self.declare(None)
        self.stage("src/a.py")
        self.assertEqual((0, ""), tuple(getattr(self.run_hook(), k) for k in ("returncode", "stderr")))
        (self.root / rules.PATH).unlink()
        self.assertEqual(0, self.run_hook().returncode)

    def test_a_malformed_declaration_warns_and_judges_nothing(self):
        self.stage("src/a.py")
        for value in ("yes", {"code": ["src/**"]}, {"code": ["a"], "tests": ["b"], "mode": "strict"}):
            with self.subTest(value=value):
                self.declare(value)
                done = self.run_hook()
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertIn("nothing was judged", done.stderr)

    def test_the_globs_keep_single_stars_inside_a_segment(self):
        self.declare({"code": ["src/*.py"], "tests": ["tests/**"], "mode": "block"})
        self.stage("src/deep/a.py")
        self.assertEqual(0, self.run_hook().returncode)
        self.stage("src/b.py")
        self.assertEqual(1, self.run_hook().returncode)


if __name__ == "__main__":
    unittest.main()
