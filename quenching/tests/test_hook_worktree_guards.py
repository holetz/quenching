"""The primary-checkout marker, its denial, the inactive-githooks warning and the ephemeral-write
warning: the three hook bodies run as the deployment runs them (a process, stdin JSON, stdout JSON)."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HOOKS = PLUGIN_ROOT / "assets" / "hooks"


def run(body: str, payload: dict, cwd=None) -> dict:
    done = subprocess.run([sys.executable, str(HOOKS / f"{body}.py")], input=json.dumps(payload),
                          capture_output=True, text=True, encoding="utf-8", cwd=cwd)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": __import__("os").environ["PATH"],
                        "HOME": str(cwd)})


class Linked(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name).resolve()
        self.primary = base / "primary"
        self.primary.mkdir()
        git("init", "-q", cwd=self.primary)
        (self.primary / "a.txt").write_text("a", encoding="utf-8")
        git("add", "a.txt", cwd=self.primary)
        git("commit", "-qm", "x", cwd=self.primary)
        self.tree = base / "tree"
        git("worktree", "add", "-q", "-b", "w", str(self.tree), cwd=self.primary)
        self.base = base


class ThePrimaryGuard(Linked):
    def edit(self, path):
        return run("guard-edits", {"tool_name": "Edit", "cwd": str(self.tree), "tool_input": {
            "file_path": str(path), "old_string": "a", "new_string": "b"}})

    def test_the_hook_marks_the_primary_only_in_a_linked_worktree(self):
        run("adopt-worktree", {"cwd": str(self.tree)})
        marker = next((self.primary / ".git" / "worktrees").iterdir()) / "quenching-primary"
        self.assertEqual(str(self.primary), marker.read_text(encoding="utf-8"))
        run("adopt-worktree", {"cwd": str(self.primary)})
        self.assertFalse((self.primary / ".git" / "quenching-primary").exists())

    def test_an_edit_in_the_primary_is_denied_and_in_the_worktree_passes(self):
        self.assertEqual({}, self.edit(self.primary / "a.txt"))  # no marker yet
        run("adopt-worktree", {"cwd": str(self.tree)})
        out = self.edit(self.primary / "a.txt")
        inner = out["hookSpecificOutput"]
        self.assertEqual("deny", inner["permissionDecision"])
        self.assertNotIn(str(self.base), inner["permissionDecisionReason"])
        self.assertEqual({}, self.edit(self.tree / "a.txt"))


SPAWNLESS = """
import os, runpy, subprocess, sys

def refuse(*args, **kwargs):
    raise RuntimeError("guard-edits spawned a process")

subprocess.Popen = refuse
os.system = refuse
for name in ("posix_spawn", "posix_spawnp", "fork", "execv", "execvp"):
    if hasattr(os, name):
        setattr(os, name, refuse)
runpy.run_path(sys.argv[1], run_name="__main__")
"""


class TheNoMatchPathSpawnsNothing(Linked):
    """`guard-edits` starts on every edit, so its no-match path may cost one interpreter and no
    child process: the answer is `{}` with Popen, os.system and the spawn calls all refusing."""

    def spawnless(self, cwd, path):
        event = {"tool_name": "Edit", "cwd": str(cwd), "tool_input": {
            "file_path": str(path), "old_string": "a", "new_string": "b"}}
        done = subprocess.run([sys.executable, "-c", SPAWNLESS, str(HOOKS / "guard-edits.py")],
                              input=json.dumps(event), capture_output=True, text=True,
                              encoding="utf-8", cwd=str(cwd), env={"PATH": ""}, timeout=30)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_a_plain_edit_in_the_primary_answers_empty_with_no_child_process(self):
        self.assertEqual({}, self.spawnless(self.primary, self.primary / "a.txt"))

    def test_a_plain_edit_in_a_marked_worktree_answers_empty_with_no_child_process(self):
        run("adopt-worktree", {"cwd": str(self.tree)})
        self.assertEqual({}, self.spawnless(self.tree, self.tree / "a.txt"))

    def test_the_denial_path_spawns_nothing_either(self):
        run("adopt-worktree", {"cwd": str(self.tree)})
        out = self.spawnless(self.tree, self.primary / "a.txt")
        self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])


class TheInactiveHooksWarning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name).resolve()
        git("init", "-q", cwd=self.root)

    def ship(self):
        (self.root / ".agents/quenching/assets/githooks").mkdir(parents=True)

    def test_shipped_githooks_without_the_key_warn_and_with_it_stay_quiet(self):
        self.ship()
        out = run("warn-hooks-inactive", {"cwd": str(self.root)})
        context = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("core.hooksPath .agents/quenching/assets/githooks", context)
        self.assertNotIn(str(self.root), context)
        git("config", "core.hooksPath", "scripts/githooks", cwd=self.root)
        self.assertEqual({}, run("warn-hooks-inactive", {"cwd": str(self.root)}))

    def test_no_shipped_githooks_is_quiet(self):
        self.assertEqual({}, run("warn-hooks-inactive", {"cwd": str(self.root)}))


class TheEphemeralWarning(Linked):
    def write(self, path):
        return run("guard-edits", {"tool_name": "Write", "cwd": str(self.primary), "tool_input": {
            "file_path": str(path), "content": "x"}})

    def test_a_write_outside_root_and_scratchpad_warns_without_blocking(self):
        out = self.write(self.base.parent / "loose.txt")
        self.assertIn("ephemeral-writes.md", out["systemMessage"])
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])
        self.assertNotIn(str(self.base), out["systemMessage"])

    def test_the_root_and_a_scratchpad_are_quiet(self):
        self.assertEqual({}, self.write(self.primary / "new.txt"))
        scratch = self.base.parent / "scratchpad"
        self.assertEqual({}, self.write(scratch / "x.txt"))


if __name__ == "__main__":
    unittest.main()
