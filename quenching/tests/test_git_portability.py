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
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_backends as canonical
from quenching import git as git_cli
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend

DOC = canonical._case_doc()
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
        from quenching.common.worktree_list import worktree_list
        self.assertEqual(worktree_list(self.main)[1]["locked"], "linha 1\nlinha \"2\" · é")


class NeverAnotherFolder(Portability):
    """The folder `alvo` exists; a worktree is named `alvo`, a line break and a tail. Read line by
    line, that path is `alvo`, so every verb that removes or reads a worktree must refuse."""

    def setUp(self):
        super().setUp()
        self.victim = os.path.join(self.base, "alvo")
        os.mkdir(self.victim)
        pathlib.Path(self.victim, "guardado.txt").write_text("x")
        self.broken = self.victim + "\nfim"
        self.merged("side", self.broken)

    def standing(self):
        self.assertTrue(os.path.isfile(os.path.join(self.victim, "guardado.txt")))
        self.assertTrue(os.path.isdir(self.broken))

    def test_without_z_every_verb_refuses_and_names_the_folder(self):
        self.fake(NO_Z)
        for argv in (("worktree", "slots"), ("stale",),
                     ("worktree", "release", "--path", self.victim, "--base", "main"),
                     ("worktree", "retire", "--path", self.victim, "--branch", "side",
                      "--base", "main"),
                     ("prune", "--worktree", self.victim, "--confirm-inactive"),
                     ("audit", "--worktree", self.victim, "--branch", "side", "--base", "main")):
            with self.subTest(argv=argv[:2]):
                code, out = self.cq(*argv)
                self.assertEqual((code, out["code"]), (2, "git-worktree-list-failed"), out)
                self.assertIn("fim", out["message"])
                self.standing()

    def test_with_z_the_path_is_whole_and_the_neighbour_is_not_a_worktree(self):
        self.fake("")
        code, out = self.cq("worktree", "retire", "--path", self.victim, "--branch", "side",
                            "--base", "main")
        self.assertEqual((code, out["code"]), (2, "git-worktree-retire-unregistered"), out)
        self.standing()
        code, out = self.cq("worktree", "retire", "--path", self.broken, "--branch", "side",
                            "--base", "main")
        self.assertEqual((code, out["path"], out["worktreeRemoved"]), (0, self.broken, True), out)
        self.assertTrue(os.path.isdir(self.victim))

    def test_stale_reports_no_folder_that_git_does_not_register(self):
        from quenching.git import stale

        shutil.rmtree(self.broken)
        shutil.rmtree(self.victim)
        self.assertEqual(stale._orphan_worktrees(self.main),
                         [{"path": self.broken, "branch": "side"}])

    def test_the_handoff_facts_and_the_slot_release_after_an_archive_do_not_fail(self):
        from quenching.specs.commands import handoff, reconcile

        self.fake(NO_Z)
        self.assertEqual(handoff.inflight(self.main)["worktrees"], [])
        got = reconcile._release_slot(self.main, {"work": "side", "base": "main"}, "origin")
        self.assertEqual((got["released"], "fim" in got["message"]), (False, True), got)
        self.assertIn("fim", reconcile._release_archived_holders(
            None, self.main, "origin", True)["unreadable"])


class RetireOnAnOldGit(Portability):
    def test_a_path_with_a_space_and_an_accent_is_the_one_removed(self):
        self.fake(NO_Z)
        path = os.path.join(self.base, "pasta com ção")
        neighbour = os.path.join(self.base, "pasta")
        os.mkdir(neighbour)
        self.merged("side", path)
        code, out = self.cq("worktree", "retire", "--path", path, "--branch", "side",
                            "--base", "main")
        self.assertEqual((code, out["path"], out["worktreeRemoved"]), (0, path, True), out)
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.isdir(neighbour))

    def test_a_free_slot_above_the_floor_is_the_one_pruned(self):
        self.fake(NO_Z)
        paths = [self.cq("worktree", "acquire", "--branch", f"plan/{n}-x", "--base", "main",
                         "--session", "s1")[1]["path"] for n in (1, 2)]
        for path in paths:
            self.assertEqual(self.cq("worktree", "release", "--path", path, "--base", "main")[0], 0)
        with mock.patch("quenching.git.stale._open_pr_heads", return_value=set()):
            tip = self.git(paths[1], "rev-parse", "HEAD").strip()
            code, out = self.cq("prune", "--worktree", paths[1], "--expect-tip", tip,
                                "--confirm-inactive")
        self.assertEqual(code, 0, out)
        self.assertEqual([os.path.isdir(p) for p in paths], [True, False])


# The first fetch loses a ref race: it fails with a sentence no English reader would know.
LOST_RACE = '''case " $* " in
  *" fetch "*)
    if [ ! -e "$0.raced" ]; then
      : > "$0.raced"; echo "erro: não foi possível bloquear a referência" >&2; exit 1
    fi ;;
esac
'''


class StoreOnATranslatedGit(Portability):
    def setUp(self):
        super().setUp()
        self.store = GitBackend(self.main)

    def test_the_first_push_creates_the_branch(self):
        self.fake(TRANSLATED)
        self.store.create_spec("plans", DOC)
        self.store.push()
        self.assertIn("refs/heads/quenching", self.git(self.origin, "for-each-ref"))

    def test_a_branch_deleted_on_the_remote_reads_as_absent(self):
        self.store.create_spec("plans", DOC)
        self.store.push()
        self.git(self.origin, "update-ref", "-d", "refs/heads/quenching")
        self.fake(TRANSLATED)
        self.assertIsNone(self.store._fetch())

    def test_a_remote_that_does_not_answer_stays_an_error_and_keeps_the_tracking_ref(self):
        self.store.create_spec("plans", DOC)
        self.store.push()
        tip = self.git(self.main, "rev-parse", self.store.tracking_ref)
        os.rename(self.origin, self.origin + ".down")
        self.fake(TRANSLATED)
        with self.assertRaises(BackendRefusal) as caught:
            self.store._fetch()
        self.assertEqual(caught.exception.err["code"], "sp-git-fetch-failed")
        self.assertEqual(self.git(self.main, "rev-parse", self.store.tracking_ref), tip)

    def test_a_lost_ref_race_is_fetched_again(self):
        self.store.create_spec("plans", DOC)
        self.store.push()
        self.fake(LOST_RACE)
        self.assertTrue(self.store._fetch())
        self.assertEqual(len(self.asked("fetch")), 2)

    def test_a_fetch_that_works_asks_the_remote_nothing_else(self):
        self.store.create_spec("plans", DOC)
        self.store.push()
        self.fake("")
        self.assertTrue(self.store._fetch())
        self.assertEqual((len(self.asked("fetch")), self.asked("ls-remote")), (1, []))


class SlotBaseOnATranslatedGit(Portability):
    def acquire(self):
        return self.cq("worktree", "acquire", "--branch", "plan/1-a", "--base", "main",
                       "--session", "s1")

    def test_a_lost_ref_race_is_fetched_again(self):
        self.fake(LOST_RACE)
        code, out = self.acquire()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.asked("fetch")), 2)

    def test_a_remote_that_does_not_answer_is_asked_once(self):
        os.rename(self.origin, self.origin + ".down")
        self.fake(TRANSLATED)
        code, out = self.acquire()
        self.assertEqual((code, out["code"]), (2, "git-worktree-fetch-failed"), out)
        self.assertEqual(len(self.asked("fetch")), 1)

    def test_a_fetch_that_works_asks_the_remote_nothing_else(self):
        self.fake("")
        self.assertEqual(self.acquire()[0], 0)
        self.assertEqual((len(self.asked("fetch")), self.asked("ls-remote")), (1, []))


if __name__ == "__main__":
    unittest.main()
