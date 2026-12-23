"""`commit-msg.py` — the body of the shipped `commit-msg` githook, which judges a commit message
against `shared.git.subjectPatterns`."""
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
HANDLER = PLUGIN_ROOT / "assets" / "hooks" / "commit-msg.py"
PATTERNS = [r"^plan/[0-9]+-[a-z0-9-]+: [0-9.]+ \S", r"^Merge "]


class CommitMsg(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        (self.root / ".agents").mkdir()
        (self.root / ".git").mkdir()
        self.head("plan/1-a")
        self.declare(PATTERNS)

    def head(self, branch: str, git: pathlib.Path | None = None):
        (git or self.root / ".git").joinpath("HEAD").write_text(f"ref: refs/heads/{branch}\n")

    def declare(self, patterns):
        install(self.root, git={} if patterns is None else {"subjectPatterns": patterns})

    def run_hook(self, message: str, **env) -> subprocess.CompletedProcess:
        path = self.root / "MESSAGE"
        path.write_text(message, encoding="utf-8")
        clean = {k: v for k, v in os.environ.items() if not k.startswith("QUENCHING_ALLOW_")}
        return subprocess.run([sys.executable, "-I", str(HANDLER), str(path)], cwd=self.root,
                              capture_output=True, text=True, env={**clean, **env})

    def assert_refused(self, message: str, fragment: str):
        done = self.run_hook(message)
        self.assertEqual(1, done.returncode, done.stderr)
        self.assertIn(fragment, done.stderr)

    def assert_passes(self, message: str, **env) -> str:
        done = self.run_hook(message, **env)
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stderr

    def test_without_the_key_nothing_is_judged(self):
        self.declare(None)
        self.assertEqual("", self.assert_passes("anything\n\nCo-Authored-By: Claude <x@y>\n"))
        (self.root / rules.PATH).unlink()
        self.assert_passes("anything\n")

    def test_the_subject_must_match_one_pattern(self):
        self.assert_refused("fix(specs): thing\n", "matches none")
        self.assert_passes("# a comment\n\nplan/1-a: 1.1 x\n")
        self.assert_passes("Merge branch 'x'\n")

    def test_a_plan_prefix_must_name_the_checked_out_branch(self):
        self.head("plan/2-b")
        self.assert_refused("plan/1-a: 1.1 x\n", "on branch 'plan/2-b'")
        self.head("plan/1-a")
        self.assert_passes("plan/1-a: 1.1 x\n")
        self.head("develop")
        self.assert_passes("plan/1-a: 1.1 x\n")

    def test_a_typed_branch_refuses_the_prefix_of_another_spec(self):
        self.declare([r"^[a-z]+/[0-9]+-", r"^feat\("])
        self.head("feat/2-b")
        self.assert_refused("plan/1-a: 1.1 x\n", "on branch 'feat/2-b'")
        self.assert_refused("fix/1-a: merge (merge)\n", "on branch 'feat/2-b'")
        for subject in ("feat(git): 1.1 x", "feat/2-b: merge (merge)", "plan/2-a: 1.1 x"):
            self.assert_passes(subject + "\n")
        self.assert_passes("plan/1-a: 1.1 x\n\n(cherry picked from commit " + "a" * 40 + ")\n")
        self.head("plan/2-b")
        self.assert_passes("feat(git): 1.1 x\n")

    def test_a_plan_branch_refuses_the_typed_prefix_of_another_spec(self):
        self.declare([r"^[a-z]+/[0-9]+", r"^feat\("])
        self.head("plan/12-x")
        for subject in ("feat/99-y: merge (merge)", "feat/99: 1.1 x", "plan/12-y: 1.1 x"):
            self.assert_refused(subject + "\n", "on branch 'plan/12-x'")
        self.assert_passes("feat/99-y: merge (merge)\n\n(cherry picked from commit " + "a" * 40 + ")\n")
        self.assert_passes("plan/12-x: merge (merge)\n")
        self.head("feat/12-x")
        self.assert_refused("plan/99: 1.1 x\n", "on branch 'feat/12-x'")

    def test_a_cherry_picked_copy_keeps_its_own_specs_subject(self):
        self.head("plan/2-b")
        trailer = "(cherry picked from commit " + "a" * 40 + ")"
        self.assert_passes(f"plan/1-a: 1.1 x\n\n{trailer}\n")
        self.assert_refused("plan/1-a: 1.1 x\n\n(cherry picked from commit abc)\n",
                            "on branch 'plan/2-b'")
        self.assert_refused(f"plan/1-a: 1.1 x\n\n# {trailer}\n", "on branch 'plan/2-b'")
        self.assert_refused(f"fix(specs): thing\n\n{trailer}\n", "matches none")

    def test_a_linked_worktree_reads_the_head_of_its_gitdir(self):
        gitdir = self.root / "store"
        gitdir.mkdir()
        self.head("plan/2-b", gitdir)
        (self.root / ".git" / "HEAD").unlink()
        (self.root / ".git").rmdir()
        (self.root / ".git").write_text(f"gitdir: {gitdir}\n")
        self.assert_refused("plan/1-a: 1.1 x\n", "on branch 'plan/2-b'")

    def test_agent_coauthorship_from_a_file_is_refused_unless_opted_out(self):
        message = "plan/1-a: 1.1 x\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"
        self.assert_refused(message, "co-authorship")
        self.assert_passes(message, QUENCHING_ALLOW_AGENT_COAUTHOR="1")
        self.assert_passes("plan/1-a: 1.1 x\n\nCo-Authored-By: Ana <ana@example.org>\n")

    def test_the_diff_below_the_scissors_and_the_comments_are_not_the_message(self):
        self.assert_passes("plan/1-a: 1.1 x\n# Co-Authored-By: Claude\n"
                           "# ------------------------ >8 ------------------------\n"
                           "+Co-Authored-By: Claude\n")

    def test_a_long_subject_only_warns(self):
        stderr = self.assert_passes("plan/1-a: 1.1 " + "x" * 80 + "\n")
        self.assertIn("above 72", stderr)

    def test_an_invalid_regex_or_value_warns_and_lets_the_subject_through(self):
        for value in (["("], "^x", []):
            with self.subTest(value=value):
                self.declare(value)
                self.assertIn("not judged", self.assert_passes("anything\n"))
        self.declare(["("])
        self.assert_refused("plan/9-z: 1.1 x\n", "on branch")

    def test_an_unreadable_configuration_fails_open(self):
        (self.root / rules.PATH).write_text("{")
        self.assertIn("not judged", self.assert_passes("anything\n"))


if __name__ == "__main__":
    unittest.main()
