"""The `cq` against a git older than 2.36 and against a git that speaks another language.

A fake `git` first on PATH plays each one: it refuses `worktree list -z` with git's own usage exit
(129), or rewrites the sentence git prints, and hands everything else to the real git. Every
repository, its `origin` and the HOME are throwaway directories, and only the `file` transport is
allowed."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching import git as git_cli
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as store_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend

CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")
REAL_GIT = shutil.which("git") or "git"

NO_Z = '''case " $* " in
  *" worktree list "*" -z "*) echo "error: unknown switch \\`z'" >&2; exit 129 ;;
esac
'''
NO_LIST = '''case " $* " in
  *" worktree list "*) echo "fatal: lista ilegivel" >&2; exit 128 ;;
esac
'''
# The two sentences the store used to look for, as a translated git prints them.
TRANSLATED = '''case " $* " in
  *" fetch "*)
    said=$("$REAL" "$@" 2>&1 >/dev/null); code=$?
    [ -z "$said" ] || printf '%s\\n' "$said" | sed \\
      -e "s/couldn't find remote ref/não foi possível encontrar a referência remota/" \\
      -e "s/cannot lock ref/não foi possível bloquear a referência/" \\
      -e "s/bad object/objeto inválido/" >&2
    exit $code ;;
esac
'''


@unittest.skipIf(os.name == "nt", "the fake git is a shell script")
class Portability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.bin = os.path.join(self.base, "bin")
        self.calls = os.path.join(self.base, "calls.log")
        home = os.path.join(self.base, "home")
        for path in (self.bin, home):
            os.mkdir(path)
        who = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
               for key, value in (("NAME", "fixture"), ("EMAIL", "fixture@example.test"))}
        env = {"HOME": home, "XDG_CACHE_HOME": os.path.join(home, "cache"),
               "XDG_CONFIG_HOME": os.path.join(home, "config"), "GIT_ALLOW_PROTOCOL": "file",
               "GIT_CONFIG_NOSYSTEM": "1", "PATH": self.bin + os.pathsep + os.environ["PATH"],
               **who}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.origin = os.path.join(self.base, "origin.git")
        self.git(self.base, "init", "-q", "--bare", "-b", "main", self.origin)
        self.main = os.path.join(self.base, "repo")
        self.git(self.base, "init", "-q", "-b", "main", self.main)
        os.mkdir(os.path.join(self.main, ".agents"))
        pathlib.Path(self.main, ".agents", "quenching.json").write_text(json.dumps(
            {"shared": {"worktreeSlots": {"min": 1, "max": 3, "waitMinutes": 1, "pollSeconds": 1}}}))
        self.git(self.main, "add", ".")
        self.git(self.main, "commit", "-q", "-m", "init")
        self.git(self.main, "remote", "add", "origin", self.origin)
        self.git(self.main, "push", "-q", "origin", "main")
        cwd = os.getcwd()
        os.chdir(self.main)
        self.addCleanup(os.chdir, cwd)

    def git(self, cwd, *argv):
        return subprocess.run([REAL_GIT, "-C", cwd, *argv], check=True, capture_output=True,
                              text=True).stdout

    def fake(self, body):
        """Put a `git` first on PATH that runs `body`, logs the call and then runs the real one."""
        path = os.path.join(self.bin, "git")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"#!/bin/sh\nREAL={shlex.quote(REAL_GIT)}\n"
                     f"printf '%s\\n' \"$*\" >> {shlex.quote(self.calls)}\n{body}exec \"$REAL\" \"$@\"\n")
        os.chmod(path, 0o755)

    def asked(self, verb):
        """The logged calls that ran `git <verb>`, options before it included."""
        with contextlib.suppress(FileNotFoundError):
            return [line for line in pathlib.Path(self.calls).read_text().splitlines()
                    if verb in line.split()]
        return []

    def cq(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = git_cli.main([*argv, "--json"])
        return code, json.loads(out.getvalue())

    def merged(self, branch, path):
        """A worktree at `path` on `branch`, one commit ahead and already merged into the base."""
        self.git(self.main, "worktree", "add", "-q", "-b", branch, path)
        self.git(path, "commit", "-q", "--allow-empty", "-m", "work")
        self.git(self.main, "merge", "-q", "--ff-only", branch)
        self.git(self.main, "push", "-q", "origin", "main")


class SlotsOnAnOldGit(Portability):
    def test_a_slot_is_taken_listed_reused_and_released(self):
        self.fake(NO_Z)
        code, first = self.cq("worktree", "acquire", "--branch", "plan/1-a", "--base", "main",
                              "--session", "s1")
        self.assertEqual(code, 0, first)
        code, seen = self.cq("worktree", "slots")
        self.assertEqual((code, seen["count"], seen["held"]), (0, 1, 1), seen)
        self.assertEqual(seen["slots"][0]["holder"]["spec"], "plan/1-a")
        self.assertEqual(seen["slots"][0]["holder"]["session"], "s1")
        code, out = self.cq("worktree", "release", "--path", first["path"], "--base", "main")
        self.assertEqual((code, out.get("released")), (0, True), out)
        code, again = self.cq("worktree", "acquire", "--branch", "plan/2-b", "--base", "main",
                              "--session", "s2")
        self.assertEqual((code, again["path"]), (0, first["path"]), again)

    def test_a_current_git_is_asked_once(self):
        self.fake("")
        self.cq("worktree", "slots")
        self.assertEqual(len(self.asked("list")), 1, self.asked("list"))

    def test_a_list_that_fails_both_ways_refuses_and_cuts_nothing(self):
        self.fake(NO_LIST)
        before = sorted(os.listdir(self.base))
        for argv in (("slots",), ("acquire", "--branch", "plan/1-a", "--base", "main"),
                     ("release", "--branch", "plan/1-a", "--base", "main")):
            code, out = self.cq("worktree", *argv)
            self.assertEqual((code, out["code"]), (2, "git-worktree-list-failed"), out)
            self.assertIn("lista ilegivel", out["message"])
        self.assertEqual(sorted({*os.listdir(self.base)} - {"calls.log"}),
                         [name for name in before if name != "calls.log"])

    def test_a_path_with_a_space_and_an_accent_is_read_whole(self):
        self.fake(NO_Z)
        path = os.path.join(self.base, "pasta com ção 'x' \"y\"")
        self.git(self.main, "worktree", "add", "-q", "-b", "side", path)
        self.git(self.main, "worktree", "lock", "--reason", "linha 1\nlinha \"2\" · é", path)
        code, out = self.cq("worktree", "slots")
        self.assertEqual((code, [o["path"] for o in out["others"]]), (0, [path]), out)
        from quenching.git.worktree_list import worktree_list
        self.assertEqual(worktree_list(self.main)[1]["locked"], "linha 1\nlinha \"2\" · é")


if __name__ == "__main__":
    unittest.main()
