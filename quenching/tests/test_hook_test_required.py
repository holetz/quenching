"""`test-required.py` — the body the shipped `commit-msg` githook runs to ask a spec task's commit
for a test beside its code, where `shared.git.testRequired` is declared."""
from __future__ import annotations

import importlib.util
import json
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


def body():
    spec = importlib.util.spec_from_file_location("session_test_required", HANDLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SCOPES = {"task": "python3 -m scripts.toolchain.test <path>",
          "close": "QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh",
          "ci": "bash scripts/verify_repo.sh"}


class WhatRuns(unittest.TestCase):
    """`(a test run, wider than the task scope)` of a command."""

    def test_the_forms_of_a_run(self):
        run = body().test_run
        cases = {
            "python3 -m scripts.toolchain.test tests/test_a.py": (True, False),
            ".venv/bin/python3.14 -m scripts.toolchain.test tests": (True, False),
            "python3 -m scripts.toolchain.test --affected": (True, False),
            "python3 -m scripts.toolchain.test": (False, False),
            "bash scripts/verify_repo.sh": (True, True),
            "cd /x && timeout 600 ./scripts/verify_repo.sh 2>&1 | tail": (True, True),
            "bash /repo/scripts/verify_repo.sh": (True, True),
            "QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh": (True, True),
            "sh -c 'bash scripts/verify_repo.sh'": (True, True),
            "bash -n scripts/verify_repo.sh": (False, False),
            "echo 'bash scripts/verify_repo.sh'": (False, False),
            "cq proof run task a.py": (True, False),
            "python3 quenching/assets/bin/cq proof run ci": (True, True),
            "cq.cmd proof run close": (True, True),
            "cq proof doctor": (False, False),
        }
        for command, expected in cases.items():
            with self.subTest(command=command):
                self.assertEqual(expected, run(command, SCOPES))

    def test_a_wide_scope_narrowed_by_a_target_is_not_wide(self):
        run = body().test_run
        scopes = {"task": "npm run unit -- <path>", "ci": "npm test"}
        self.assertEqual((True, True), run("npm test --silent", scopes))
        self.assertEqual((True, False), run("npm test -- a.test.ts", scopes))

    def test_no_task_scope_or_the_same_command_is_never_wide(self):
        run = body().test_run
        self.assertEqual((True, False), run("npm test", {"ci": "npm test"}))
        self.assertEqual((True, False), run("npm test", {"task": "npm test", "ci": "npm test"}))
        self.assertEqual((True, False), run("cq proof run ci", {"ci": "npm test"}))


class Session(unittest.TestCase):
    """The events `dispatch.py` hands the body: the marker, the warning and the one reminder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        (self.root / ".git").mkdir()
        install(self.root, tests={"scopes": SCOPES})
        self.decide = body().decide
        self.marker = self.root / ".git" / "quenching-test-pending"

    def send(self, event: str, **fields) -> dict:
        return self.decide(json.dumps({"hook_event_name": event, "cwd": str(self.root), **fields}))

    def edit(self, rel: str) -> dict:
        return self.send("PostToolUse", tool_name="Edit", tool_input={
            "file_path": str(self.root / rel), "old_string": "a", "new_string": "b"})

    def shell(self, command: str) -> dict:
        return self.send("PreToolUse", tool_name="Bash", tool_input={"command": command})

    def test_a_code_edit_is_reminded_once_at_stop_and_never_blocks(self):
        self.edit("src/a.py")
        out = self.send("Stop")
        self.assertIn(SCOPES["task"], out["systemMessage"])
        self.assertEqual("Stop", out["hookSpecificOutput"]["hookEventName"])
        self.assertEqual(out["systemMessage"], out["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("decision", out)
        self.assertEqual({}, self.send("Stop"))

    def test_a_test_run_clears_the_marker(self):
        self.edit("src/a.py")
        self.assertEqual({}, self.shell("python3 -m scripts.toolchain.test tests/test_a.py"))
        self.assertEqual({}, self.send("Stop"))

    def test_a_wide_run_warns_without_a_permission_decision(self):
        out = self.shell("bash scripts/verify_repo.sh")
        self.assertIn("wider", out["systemMessage"])
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])

    def test_documentation_work_area_and_outside_edits_leave_no_marker(self):
        for rel in ("README.md", ".quenching/x.py", "../elsewhere.py"):
            self.edit(rel)
        self.assertFalse(self.marker.exists())

    def test_the_declared_globs_say_what_code_is(self):
        install(self.root, tests={"scopes": SCOPES},
                git={"testRequired": {"code": ["skills/**/*.md"], "tests": ["tests/**"]}})
        self.decide = body().decide
        self.edit("src/a.py")
        self.assertFalse(self.marker.exists())
        self.edit("skills/a/SKILL.md")
        self.assertTrue(self.marker.exists())

    def test_stop_hook_active_says_nothing(self):
        self.edit("src/a.py")
        self.assertEqual({}, self.send("Stop", stop_hook_active=True))

    def test_without_a_declared_scope_every_event_is_silent(self):
        install(self.root)
        self.decide = body().decide
        self.assertEqual({}, self.edit("src/a.py"))
        self.assertEqual({}, self.shell("bash scripts/verify_repo.sh"))
        self.assertEqual({}, self.send("Stop"))
        self.assertFalse(self.marker.exists())

    def test_a_linked_worktree_keeps_the_marker_in_its_git_dir(self):
        store = self.root / "store"
        store.mkdir()
        (self.root / ".git").rmdir()
        (self.root / ".git").write_text("gitdir: store\n")
        self.edit("src/a.py")
        self.assertTrue((store / "quenching-test-pending").is_file())


if __name__ == "__main__":
    unittest.main()
