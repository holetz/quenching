"""`cq git commit --path --spec --task --renew`: one call stages the named paths, commits, ticks
the task and renews the reservation; each failure leaves a state the payload names."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import main as git_main
from quenching.specs import claims
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli
from quenching.git import pull as _pull  # noqa: F401  — imported before `open_backend` is patched
import _preimport

_preimport.command_modules()  # before `open_backend` is patched, or the mock is what gets restored

SPEC = """---
title: S
date: 2026-10-25
---
## Problem
x

## Tasks

- [ ] 1.1 First
      files: a.txt
      verify: true
- [x] 1.2 Done
      files: b.txt
- [ ] 1.3 Piped
      files: c.txt
      verify: false | tail
"""
SUBJECT = "plan/1-x: 1.1 First"
BIN = str(pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin")


def git(cwd, *argv) -> str:
    return subprocess.run(["git", *argv], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout.strip()


class CommitCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="quenching-commit-task-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(os.chdir, os.getcwd())
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "plan/1-x")
        for key, value in (("user.email", "t@example.com"), ("user.name", "t"),
                           ("commit.gpgsign", "false"), ("core.autocrlf", "false")):
            git(self.repo, "config", key, value)
        self.write("seed.txt")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "seed")
        os.chdir(self.repo)
        self.backend = MemoryBackend()
        self.backend.create_spec("plans", SPEC)
        opened = lambda *a, **k: (self.backend, {})  # noqa: E731
        for target in ("quenching.specs.backends.open_backend",
                       "quenching.specs.commands.task.open_backend",
                       "quenching.git.pull.open_backend"):
            patcher = mock.patch(target, side_effect=opened)
            patcher.start()
            self.addCleanup(patcher.stop)

    def write(self, name, text="x\n"):
        with open(os.path.join(self.repo, name), "w", encoding="utf-8") as handle:
            handle.write(text)

    def hook(self, name, body):
        path = os.path.join(self.repo, ".git", "hooks", name)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(f"#!/bin/sh\n{body}\n")
        os.chmod(path, 0o755)

    def commit(self, *argv, subject=SUBJECT):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            try:
                code = git_main(["commit", "--subject", subject, *argv, "--json"])
            except SystemExit as exc:      # argparse's usage error
                code = exc.code
        text = out.getvalue()
        return code, json.loads(text) if text else {"usage": err.getvalue()}

    def head(self):
        return git(self.repo, "rev-parse", "HEAD")

    def index(self):
        return git(self.repo, "ls-files", "-s")

    def task(self, ident="1.1"):
        return next(t for t in self.backend.read_spec(1)[0]["tasks"] if t["id"] == ident)


class Paths(CommitCase):
    def test_only_the_named_paths_are_staged_and_listed(self):
        self.write("a.txt")
        self.write("stray.txt")
        self.write("seed.txt", "changed\n")
        code, out = self.commit("--path", "a.txt")
        self.assertEqual((0, ["a.txt"]), (code, out["paths"]))
        self.assertEqual("M seed.txt\n?? stray.txt",
                         git(self.repo, "status", "--porcelain").strip())

    def test_a_glob_is_a_file_name_and_a_removal_is_named_too(self):
        self.write("a.txt")
        code, out = self.commit("--path", "*.txt")
        self.assertEqual((2, "git-commit-path"), (code, out["code"]))
        os.remove("seed.txt")
        code, out = self.commit("--path", "seed.txt")
        self.assertEqual((0, ["seed.txt"]), (code, out["paths"]))

    def test_a_removal_already_staged_is_committed(self):
        git(self.repo, "rm", "-q", "seed.txt")
        code, out = self.commit("--path", "seed.txt")
        self.assertEqual((0, ["seed.txt"]), (code, out.get("paths")))

    def test_nothing_staged_names_the_argument_of_the_surface_that_called(self):
        for tool, named in ((False, "with --path,"), (True, "with `paths`,")):
            with mock.patch("quenching.mcp.server.in_tool_call", return_value=tool):
                code, out = self.commit()
            self.assertEqual(2, code, out)
            self.assertIn(named, out["message"])

    def test_what_another_session_left_staged_refuses_and_stays(self):
        self.write("theirs.txt")
        git(self.repo, "add", "theirs.txt")
        self.write("a.txt")
        before = (self.head(), self.index())
        code, out = self.commit("--path", "a.txt")
        self.assertEqual((2, "git-commit-staged-outside", ["theirs.txt"]),
                         (code, out["code"], out["paths"]))
        self.assertEqual(before, (self.head(), self.index()))

    def test_the_root_a_blank_and_an_outside_path_are_refused(self):
        self.write("a.txt")
        before = self.index()
        for value in (".", "", self.repo, "../elsewhere", ".git/.."):
            code, _ = self.commit("--path", value)
            self.assertEqual(2, code, value)
        self.assertEqual(before, self.index())

    def test_a_forgotten_value_is_refused(self):
        self.write("a.txt")
        before = (self.head(), self.index())
        for argv in (("--path",), ("--path", "--spec", "1"), ("--spec",), ("--spec", "--task", "1.1"),
                     ("--spec", "1", "--task"), ("--spec", "1"), ("--task", "1.1"),
                     ("--spec", "", "--task", "1.1"), ("--renew",)):
            code, _ = self.commit(*argv)
            self.assertEqual(2, code, argv)
        self.assertEqual(before, (self.head(), self.index()))

    def test_a_refusing_hook_puts_the_index_back_and_ticks_nothing(self):
        self.write("a.txt")
        self.write("b.txt")
        git(self.repo, "add", "b.txt")
        self.write("b.txt", "unstaged edit\n")
        self.hook("pre-commit", "echo no >&2; exit 1")
        before = (self.head(), self.index())
        code, out = self.commit("--path", "a.txt", "--path", "b.txt", "--spec", "1",
                                "--task", "1.1")
        self.assertEqual(1, code, out)
        self.assertEqual(before, (self.head(), self.index()))
        self.assertEqual(" ", self.task()["state"])


class Interrupted(CommitCase):
    ARGS = ("--path", "a.txt", "--spec", "1", "--task", "1.1")

    def setUp(self):
        super().setUp()
        self.write("a.txt")

    def other_commit(self):
        return ('git update-ref HEAD "$(git commit-tree "HEAD^{tree}" -p HEAD -m other)"')

    @unittest.skipIf(os.name == "nt", "a hook cannot signal its grandparent there")
    def test_sigint_after_the_commit_keeps_the_index_and_answers_with_the_sha(self):
        self.hook("post-commit", 'kill -INT "$(ps -o ppid= -p $PPID | tr -d " ")"; sleep 1')
        code = ("import sys; sys.path.insert(0, sys.argv.pop(1)); "
                "from quenching.git import main; sys.exit(main(sys.argv[1:]))")
        done = subprocess.run(
            [sys.executable, "-c", code, BIN, "commit", "--subject", SUBJECT,
             "--path", "a.txt", "--json"],
            cwd=self.repo, capture_output=True, text=True, timeout=60,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        self.assertEqual(130, done.returncode, done.stdout + done.stderr)
        self.assertEqual(self.head(), json.loads(done.stdout)["sha"])
        self.assertEqual("", git(self.repo, "status", "--porcelain"))

    def test_an_interrupt_at_a_later_step_prints_the_sha_and_the_call(self):
        with mock.patch("quenching.git.commit._tick", side_effect=KeyboardInterrupt):
            code, out = self.commit(*self.ARGS)
        self.assertEqual((130, self.head()), (code, out["sha"]), out)
        self.assertIn(f"--commit {self.head()}", out["retry"])

    def assert_unclear(self, code, out):
        self.assertEqual((1, "head-unclear", " "), (code, out["reason"], self.task()["state"]), out)
        self.assertNotIn("sha", out)
        self.assertNotIn("retry", out)
        self.assertIn("git reflog", out["message"])

    def reflog(self, ref="HEAD"):
        return git(self.repo, "reflog", "show", "-1", "--format=%gs", ref)

    def test_a_plain_commit_leaves_the_reflog_text_git_writes(self):
        self.assertEqual(0, self.commit(*self.ARGS[:2])[0])
        self.assertEqual(f"commit: {SUBJECT}", self.reflog())

    def test_the_first_commit_of_a_branch_is_recognised(self):
        git(self.repo, "checkout", "-q", "--orphan", "fresh")
        git(self.repo, "rm", "-rq", "--cached", ".")
        code, out = self.commit(*self.ARGS[:2])
        self.assertEqual((0, self.head()), (code, out.get("sha")), out)
        self.assertEqual(f"commit (initial): {SUBJECT}", self.reflog("fresh"))

    def test_a_merge_in_progress_is_recognised_with_its_parents(self):
        git(self.repo, "checkout", "-qb", "side")
        self.write("side.txt")
        git(self.repo, "add", "side.txt")
        git(self.repo, "commit", "-qm", "side")
        git(self.repo, "checkout", "-q", "plan/1-x")
        git(self.repo, "merge", "-q", "--no-ff", "--no-commit", "side")
        parents = f"{self.head()} {git(self.repo, 'rev-parse', 'side')}"
        code, out = self.commit()
        self.assertEqual((0, self.head()), (code, out.get("sha")), out)
        self.assertEqual(parents, git(self.repo, "log", "-1", "--format=%P"))
        self.assertEqual(f"commit (merge): {SUBJECT}", self.reflog())

    def test_a_commit_a_post_commit_hook_amends_is_ticked_amended(self):
        self.hook("post-commit", '[ -n "$AMENDING" ] || { echo b > b.txt; git add b.txt; '
                                 'AMENDING=1 git commit -q --amend --no-edit; }')
        code, out = self.commit(*self.ARGS)
        self.assertEqual((0, self.head()), (code, out.get("sha")), out)
        self.assertEqual(self.head(), self.task()["commit"])

    def test_a_pre_commit_that_commits_and_refuses_is_unclear_and_keeps_the_index(self):
        self.hook("pre-commit", f"{self.other_commit()}; exit 1")
        self.assert_unclear(*self.commit(*self.ARGS))
        self.assertIn("a.txt", git(self.repo, "ls-files"))

    def test_another_commit_on_top_is_unclear(self):
        self.hook("post-commit", self.other_commit())
        self.assert_unclear(*self.commit(*self.ARGS))

    def test_a_post_commit_reset_to_where_head_was_is_not_committed(self):
        self.hook("post-commit", 'git reset -q --soft "HEAD~1"')
        before = (self.head(), self.index())
        code, out = self.commit(*self.ARGS)
        self.assertEqual((1, " "), (code, self.task()["state"]), out)
        self.assertIn("something undid it", out["message"])
        self.assertEqual(before, (self.head(), self.index()))

    def test_a_reset_past_where_head_was_is_unclear(self):
        self.write("seed.txt", "two\n")
        git(self.repo, "commit", "-qam", "second")
        self.hook("post-commit", 'git reset -q --soft "HEAD~2"')
        self.assert_unclear(*self.commit(*self.ARGS))

    def test_a_post_commit_checkout_is_unclear_and_keeps_its_reflog_text(self):
        git(self.repo, "branch", "side")
        for target in ("side", "-b copy"):
            with self.subTest(target):
                git(self.repo, "checkout", "-qf", "plan/1-x")
                self.write("a.txt", f"{target}\n")
                self.hook("post-commit", f"git checkout -q {target}")
                self.assert_unclear(*self.commit(*self.ARGS))
                self.assertEqual(f"checkout: moving from plan/1-x to {target.split()[-1]}",
                                 self.reflog())

    def test_a_rewritten_subject_answers_a_plain_call_as_develop_does(self):
        self.hook("commit-msg", 'echo "T-1 rewritten" > "$1"')
        code, out = self.commit(*self.ARGS[:2])
        self.assertEqual((0, {"ok": True, "sha": self.head(), "subject": "T-1 rewritten",
                              "subjectMatches": False, "paths": ["a.txt"]}), (code, out))

    def test_a_rewritten_subject_leaves_the_task_and_names_the_call_that_ticks_it(self):
        self.hook("commit-msg", 'echo "T-1 rewritten" > "$1"')
        code, out = self.commit(*self.ARGS)
        self.assertEqual((1, "head-unclear", " "), (code, out["reason"], self.task()["state"]), out)
        self.assertIn("a hook changed the subject", out["message"])
        self.assertEqual(f".agents/quenching/bin/cq specs task 1 --check 1.1 "
                         f"'--subject=T-1 rewritten' --commit {self.head()}", out["retry"])
        self.assertIn(out["retry"], out["message"])

    def test_a_failed_git_commit_never_vouches_for_a_rewritten_subject(self):
        self.hook("pre-commit", f"{self.other_commit()}; exit 1")
        code, out = self.commit(*self.ARGS[:2])
        self.assertEqual((1, "head-unclear"), (code, out["reason"]), out)

    def test_a_plain_call_over_another_parent_a_reset_or_a_checkout_stays_unclear(self):
        self.write("seed.txt", "two\n")
        git(self.repo, "commit", "-qam", "second")
        git(self.repo, "branch", "side")
        for hook in (self.other_commit(), 'git reset -q --soft "HEAD~2"', "git checkout -q side"):
            with self.subTest(hook):
                git(self.repo, "checkout", "-qf", "plan/1-x")
                self.write("a.txt", f"{hook}\n")
                self.hook("post-commit", hook)
                code, out = self.commit(*self.ARGS[:2])
                self.assertEqual((1, "head-unclear"), (code, out["reason"]), out)

    def test_a_head_that_cannot_be_read_leaves_the_index_and_says_so(self):
        self.hook("pre-commit", "exit 1")
        before = ("refs/heads/plan/1-x", self.head())
        with mock.patch("quenching.git.commit._head", side_effect=[before, None]):
            code, out = self.commit(*self.ARGS)
        self.assert_unclear(code, out)
        self.assertIn("is unreadable", out["message"])
        self.assertIn("a.txt", git(self.repo, "ls-files"))

    def test_an_interrupt_before_the_commit_lands_puts_the_index_back(self):
        real, before = subprocess.run, (self.head(), self.index())

        def run(argv, *a, **k):
            if argv[:2] == ["git", "commit"]:
                raise KeyboardInterrupt
            return real(argv, *a, **k)

        with mock.patch("quenching.git.commit.subprocess.run", side_effect=run), \
                self.assertRaises(KeyboardInterrupt):
            self.commit(*self.ARGS)
        self.assertEqual(before, (self.head(), self.index()))


class UserConfig(CommitCase):
    """What the verb reads back must not change with the user's git configuration."""

    def sign_and_decorate(self):
        key = os.path.join(self.tmp, "key")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "t", "-f", key],
                       check=True, capture_output=True)
        signers = os.path.join(self.tmp, "signers")
        public = pathlib.Path(f"{key}.pub").read_text(encoding="utf-8")
        pathlib.Path(signers).write_text(f"t@example.com {public}", encoding="utf-8")
        for name, value in (("gpg.format", "ssh"), ("user.signingkey", key),
                            ("user.email", "t@example.com"), ("commit.gpgsign", "true"),
                            ("gpg.ssh.allowedSignersFile", signers), ("log.showSignature", "true"),
                            ("log.showRoot", "false"), ("log.mailmap", "true"),
                            ("format.pretty", "fuller"), ("color.ui", "always"),
                            ("i18n.logOutputEncoding", "ISO-8859-1")):
            git(self.repo, "config", name, value)

    @unittest.skipUnless(shutil.which("ssh-keygen"), "no ssh-keygen to sign with")
    def test_a_signed_commit_shown_with_its_signature_is_read_clean(self):
        self.sign_and_decorate()
        subject = "plan/1-x: ação"
        self.write("a.txt")
        code, out = self.commit("--path", "a.txt", subject=subject)
        self.assertEqual((0, {"ok": True, "sha": self.head(), "subject": subject,
                              "subjectMatches": True, "paths": ["a.txt"]}), (code, out))
        self.assertIn("Good", git(self.repo, "log", "-1", "--format=%P"))   # the pollution is real
        self.write("b.txt")
        code, out = self.commit("--path", "b.txt", "--spec", "1", "--task", "1.1")
        self.assertEqual((0, True, self.head()), (code, out.get("ticked"), out.get("sha")), out)

    def test_the_first_commit_lists_its_paths_with_show_root_off(self):
        git(self.repo, "config", "log.showRoot", "false")
        git(self.repo, "checkout", "-q", "--orphan", "fresh")
        git(self.repo, "rm", "-rq", "--cached", ".")
        self.write("a.txt")
        code, out = self.commit("--path", "a.txt")
        self.assertEqual((0, ["a.txt"]), (code, out.get("paths")), out)

    def test_a_staged_path_outside_the_named_ones_is_seen_with_diff_relative(self):
        git(self.repo, "config", "diff.relative", "true")
        self.write("out.txt")
        git(self.repo, "add", "out.txt")
        os.mkdir(os.path.join(self.repo, "sub"))
        self.write("sub/a.txt")
        here = os.getcwd()
        os.chdir(os.path.join(self.repo, "sub"))
        self.addCleanup(os.chdir, here)
        code, out = self.commit("--path", "a.txt")
        self.assertEqual(2, code, out)
        self.assertIn("out.txt", out["message"])

    def test_a_rewritten_subject_starting_with_a_dash_prints_a_call_that_parses(self):
        self.hook("commit-msg", 'echo "-1 rewritten" > "$1"')
        self.write("a.txt")
        code, out = self.commit("--path", "a.txt", "--spec", "1", "--task", "1.1")
        self.assertEqual((1, "head-unclear"), (code, out["reason"]), out)
        parsed = cli.build_parser()[0].parse_args(shlex.split(out["retry"])[2:])
        self.assertEqual(("-1 rewritten", self.head()), (parsed.subject, parsed.commit))

    def test_a_refused_commit_never_owns_a_commit_with_its_subject(self):
        self.hook("pre-commit", 'git update-ref HEAD "$(git commit-tree "HEAD^{tree}" -p HEAD '
                                f"-m '{SUBJECT}')\"; exit 1")
        self.write("a.txt")
        for argv in ((), ("--spec", "1", "--task", "1.1")):
            with self.subTest(argv):
                code, out = self.commit("--path", "a.txt", *argv)
                self.assertEqual((1, "head-unclear", " "),
                                 (code, out.get("reason"), self.task()["state"]), out)
                self.assertNotIn("sha", out)

    def test_a_commit_encoding_setting_does_not_garble_the_subject(self):
        git(self.repo, "config", "i18n.commitEncoding", "ISO-8859-1")
        subject = "plan/1-x: ação"
        self.write("a.txt")
        code, out = self.commit("--path", "a.txt", subject=subject)
        self.assertEqual((0, subject, True), (code, out.get("subject"), out.get("subjectMatches")), out)
        self.write("b.txt")
        code, out = self.commit("--path", "b.txt", "--spec", "1", "--task", "1.1", subject=subject)
        self.assertEqual((0, True, subject), (code, out.get("ticked"), self.task()["subject"]), out)

    def test_a_subject_a_hook_writes_in_the_commit_encoding_is_read_by_it(self):
        git(self.repo, "config", "i18n.commitEncoding", "ISO-8859-1")
        self.hook("commit-msg", "printf 'a\\347\\343o\\n' > \"$1\"")
        self.write("a.txt")
        code, out = self.commit("--path", "a.txt")
        self.assertEqual((0, "ação"), (code, out.get("subject")), out)

    def submodule(self, key, value):
        """A declared submodule with a new commit staged, then the setting that hides it."""
        inner = os.path.join(self.repo, "sub")
        git(self.repo, "init", "-q", "sub")
        identity = ("-c", "user.email=t@e", "-c", "user.name=t", "-c", "commit.gpgsign=false")
        git(inner, *identity, "commit", "-q", "--allow-empty", "-m", "one")
        self.write(".gitmodules", '[submodule "sub"]\n\tpath = sub\n\turl = ./sub\n')
        git(self.repo, "add", ".gitmodules", "sub")
        git(self.repo, "commit", "-qm", "submodule")
        git(inner, *identity, "commit", "-q", "--allow-empty", "-m", "two")
        git(self.repo, "add", "sub")
        git(self.repo, "config", key, value)

    def test_a_staged_submodule_outside_the_named_paths_is_seen(self):
        for key in ("diff.ignoreSubmodules", "submodule.sub.ignore"):
            with self.subTest(key):
                self.setUp()
                self.submodule(key, "all")
                self.write("a.txt")
                before = self.head()
                code, out = self.commit("--path", "a.txt")
                self.assertEqual((2, before), (code, self.head()), out)
                self.assertIn("sub", out["message"])

    def test_a_named_submodule_is_committed_and_listed(self):
        for key in ("diff.ignoreSubmodules", "submodule.sub.ignore"):
            with self.subTest(key):
                self.setUp()
                self.submodule(key, "all")
                code, out = self.commit("--path", "sub")
                self.assertEqual((0, ["sub"]), (code, out.get("paths")), out)


class Tick(CommitCase):
    ARGS = ("--path", "a.txt", "--spec", "1", "--task", "1.1")

    def setUp(self):
        super().setUp()
        self.write("a.txt")

    def test_one_call_commits_and_ticks_with_gits_own_subject_and_sha(self):
        code, out = self.commit(*self.ARGS)
        self.assertEqual((0, True, []), (code, out["ticked"], out["warnings"]), out)
        task = self.task()
        self.assertEqual(("x", SUBJECT, self.head()),
                         (task["state"], task["subject"], task["commit"]))
        self.assertEqual("", git(self.repo, "status", "--porcelain"))

    def test_what_the_tick_would_refuse_is_refused_before_anything(self):
        before = (self.head(), self.index())
        for spec, task, code_name in (("1", "9.9", "sp-unknown-task"),
                                      ("1", "1.2", "sp-task-already-checked"),
                                      ("1", "1.3", "sp-verify-pipe-masked"),
                                      ("7", "1.1", "git-pr-spec-unknown")):
            code, out = self.commit("--path", "a.txt", "--spec", spec, "--task", task)
            self.assertEqual((2, code_name), (code, out["code"]))
        git(self.repo, "checkout", "-qb", "other")
        code, out = self.commit(*self.ARGS)
        self.assertEqual((2, "git-pr-spec-head-mismatch"), (code, out["code"]))
        self.assertEqual(before, (self.head(), self.index()))

    def test_a_store_that_refuses_the_read_or_the_write_refuses_before_anything(self):
        before = (self.head(), self.index())
        down = BackendRefusal({"code": "sp-gh-api-error", "message": "the store is down"})
        with mock.patch.object(self.backend, "read_spec", side_effect=down):
            code, out = self.commit(*self.ARGS)
        self.assertEqual((2, "sp-gh-api-error"), (code, out["code"]), out)
        with mock.patch.dict(os.environ, {"QUENCHING_SPECS_READ_ONLY": "1"}):
            code, out = self.commit(*self.ARGS)
        self.assertEqual((2, "sp-read-only"), (code, out["code"]), out)
        self.assertEqual(before, (self.head(), self.index()))

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a directory this user cannot write")
    def test_an_unwritable_pending_ref_blocks_the_git_store(self):
        store = GitBackend(self.repo, card=None)
        self.assertIsNone(store.write_blocker())
        folder = os.path.join(self.repo, ".git", "refs", "quenching")
        os.makedirs(folder)
        self.addCleanup(os.chmod, folder, 0o755)
        os.chmod(folder, 0o555)
        self.assertIn("not writable", store.write_blocker())

    def test_a_tick_that_fails_says_so_with_the_sha_and_never_commits_twice(self):
        stale = BackendRefusal({"code": "sp-gh-api", "message": "the store is down"})
        with mock.patch.object(self.backend, "write_spec", side_effect=stale):
            code, out = self.commit(*self.ARGS)
        sha = self.head()
        self.assertEqual((1, "tick-failed", sha, SUBJECT),
                         (code, out["reason"], out["sha"], out["subject"]))
        self.assertEqual(f".agents/quenching/bin/cq specs task 1 --check 1.1 '--subject={SUBJECT}' --commit {sha}",
                         out["retry"])
        code, _ = self.commit(*self.ARGS)
        self.assertEqual((2, sha), (code, self.head()))

    def test_whatever_raises_after_the_commit_still_answers_with_the_sha(self):
        with mock.patch("quenching.git.commit._tick", side_effect=OSError("disk gone")):
            code, out = self.commit(*self.ARGS)
        sha = self.head()
        self.assertEqual((1, "after-commit-failed", sha), (code, out["reason"], out["sha"]), out)
        self.assertIn(f"specs task 1 --check 1.1 '--subject={SUBJECT}' --commit {sha}",
                      out["retry"])
        self.assertIn("task 1.1 not ticked", out["message"])

    def test_a_prefix_a_hook_adds_is_ticked_as_recorded(self):
        self.hook("commit-msg", 'sed -i.bak "1s/^/T-1 /" "$1"')
        code, _ = self.commit(*self.ARGS)
        self.assertEqual((0, f"T-1 {SUBJECT}"), (code, self.task()["subject"]))


class Renew(CommitCase):
    ARGS = ("--path", "a.txt", "--spec", "1", "--task", "1.1", "--renew")

    def setUp(self):
        super().setUp()
        remote = os.path.join(self.tmp, "origin.git")
        git(self.tmp, "init", "-q", "--bare", remote)
        git(self.repo, "remote", "add", "origin", remote)
        self.write("a.txt")

    def reserve(self, holder):
        store = claims.Store(self.repo, "origin")
        lease = claims.new_lease("1", holder, None, 45, claims.now())
        self.assertTrue(store.swap("1", store.make(lease), None))

    def test_no_reservation_is_not_an_error(self):
        code, out = self.commit(*self.ARGS)
        self.assertEqual((0, {"ok": True, "renewed": False}), (code, out["claim"]))

    def test_this_machines_reservation_is_renewed(self):
        self.reserve(claims.holder_of(claims.machine_id(self.repo), claims.session_id(None)))
        code, out = self.commit(*self.ARGS)
        self.assertEqual((0, True), (code, out["claim"]["renewed"]), out)

    def test_another_machines_reservation_stops_after_commit_and_tick(self):
        self.reserve("elsewhere:-")
        code, out = self.commit(*self.ARGS)
        self.assertEqual((1, "not-holder", self.head()), (code, out["reason"], out["sha"]))
        self.assertEqual("x", self.task()["state"])


    def test_a_renewal_that_raises_answers_with_the_sha_and_the_call_that_renews(self):
        with mock.patch("quenching.git.commit._renew", side_effect=OSError("disk gone")):
            code, out = self.commit(*self.ARGS)
        self.assertEqual((1, "after-commit-failed", self.head(), True),
                         (code, out["reason"], out["sha"], out["ticked"]), out)
        self.assertEqual(".agents/quenching/bin/cq specs claim renew 1", out["retry"])

    def test_a_git_that_cannot_answer_the_renewal_is_a_warning_with_the_call(self):
        with mock.patch.object(claims.Store, "read", side_effect=claims.ClaimError("no answer")):
            code, out = self.commit(*self.ARGS)
        self.assertEqual((0, False, ".agents/quenching/bin/cq specs claim renew 1"),
                         (code, out["claim"]["renewed"], out["claim"]["retry"]), out)

    def test_an_unclear_head_names_the_renewal_too_and_renews_nothing(self):
        self.hook("commit-msg", 'echo replaced > "$1"')
        with mock.patch("quenching.git.commit._renew") as renew:
            code, out = self.commit(*self.ARGS)
        self.assertEqual((1, "head-unclear"), (code, out["reason"]), out)
        self.assertIn("specs claim renew 1", out["message"])
        renew.assert_not_called()

    def test_a_tick_that_fails_leaves_both_steps_in_the_call(self):
        with mock.patch("quenching.git.commit._tick",
                        return_value={"ok": False, "message": "down"}):
            code, out = self.commit(*self.ARGS)
        self.assertEqual((1, "tick-failed"), (code, out["reason"]), out)
        self.assertTrue(out["retry"].endswith("&& .agents/quenching/bin/cq specs claim renew 1"))


class UndeclaredPaths(CommitCase):
    def setUp(self):
        super().setUp()
        self.declare("a.txt")

    def declare(self, files):
        self.backend = self.backend.__class__()
        line = f"\n      files: {files}" if files else ""
        self.backend.create_spec("plans", "---\ntitle: S\ndate: 2026-10-25\n---\n## Problem\nx\n\n"
                                          f"## Tasks\n\n- [ ] 1.1 First{line}\n      verify: true\n")

    def put(self, name, text="x\n"):
        os.makedirs(os.path.dirname(os.path.join(self.repo, name)), exist_ok=True)
        self.write(name, text)

    def named(self, *paths):
        argv = [value for path in paths for value in ("--path", path)]
        code, out = self.commit(*argv, "--spec", "1", "--task", "1.1")
        self.assertEqual((0, True), (code, out["ticked"]), out)
        return [p for w in out["warnings"] if w["code"] == "git-commit-undeclared"
                for p in w["paths"]]

    def test_an_undeclared_path_is_named_and_the_commit_still_passes(self):
        self.put("a.txt")
        self.put("b.txt")
        self.assertEqual(["b.txt"], self.named("a.txt", "b.txt"))

    def test_the_text_output_names_it_too(self):
        names = [f"n{i}.txt" for i in range(6)] + ["(x)/a.txt"]
        for name in names:
            self.put(name)
        argv = [value for name in names for value in ("--path", name)]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = git_main(["commit", "--subject", SUBJECT, *argv, "--spec", "1", "--task", "1.1"])
        self.assertEqual(0, code)
        self.assertIn("warning: task 1.1 of 1 does not declare in `files:`: (x)/a.txt, n0.txt",
                      out.getvalue())
        # The commit is not made again with `--json`: the lists the remedy names are here.
        self.assertIn(f"\n  paths: {json.dumps(sorted(names))}\n  refused: [\"(x)/a.txt\"]\n",
                      out.getvalue())

    def test_a_path_staged_by_hand_is_compared_too(self):
        self.put("b.txt")
        git(self.repo, "add", "b.txt")
        self.assertEqual(["b.txt"], self.named())

    def test_a_commit_with_no_task_warns_nothing(self):
        self.put("b.txt")
        code, out = self.commit("--path", "b.txt")
        self.assertEqual((0, False), (code, "warnings" in out), out)

    def test_a_task_with_no_files_declares_nothing(self):
        self.declare("")
        self.put("a.txt")
        self.assertEqual(["a.txt"], self.named("a.txt"))

    def test_a_new_annotation_still_declares_the_path(self):
        self.declare("./a.txt (new)")
        self.put("a.txt")
        self.assertEqual([], self.named("a.txt"))

    def test_a_rename_names_both_sides(self):
        git(self.repo, "mv", "seed.txt", "moved.txt")
        self.assertEqual(["moved.txt", "seed.txt"], self.named())

    def test_a_deletion_is_named(self):
        os.remove("seed.txt")
        self.assertEqual(["seed.txt"], self.named("seed.txt"))

    def test_a_folder_given_as_a_path_names_the_files_under_it(self):
        self.declare("d/a.txt")
        self.put("d/a.txt")
        self.put("d/b.txt")
        self.assertEqual(["d/b.txt"], self.named("d"))

    def test_a_generated_mirror_is_left_out_and_a_deleted_one_is_not(self):
        manifest = ".agents/.quenching-deploy.json"
        self.put(".agents/old.py")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "an old mirror")
        os.remove(".agents/old.py")
        self.declare("quenching/a.py")
        self.put("quenching/a.py")
        self.put(".agents/a.py")
        self.put(manifest, json.dumps({"files": {".agents/a.py": "h"}}))
        self.assertEqual([".agents/old.py"],
                         self.named("quenching/a.py", ".agents", manifest))

    # (files:, the committed paths, the ones named)
    ENTRIES = (
        ("lib", ["lib/a/b.md", "libs/a.md"], ["libs/a.md"]),
        ("lib/", ["lib/a/b.md"], []),
        ("lib/", ["lib"], ["lib"]),
        ("a.txt", ["a.txt", "aXtxt"], ["aXtxt"]),
        ("src/*.py", ["src/a.py", "src/c.txt", "src/d/b.py"], ["src/c.txt", "src/d/b.py"]),
        ("src/*", ["src/a.py", "src/d/b.py", "x.py"], ["x.py"]),
        ("src/**/*.py, n?.txt", ["n1.txt", "n10.txt", "src/a.py", "src/d/e/b.py"], ["n10.txt"]),
        ("src/**", ["src/a.py", "src/d/b.py", "srcs/a.py"], ["srcs/a.py"]),
        ("src/**/", ["src/a.py", "src/d/b.py"], []),
        ("src/a**/b.py", ["src/a1/d/b.py", "src/ab.py"], ["src/ab.py"]),
        ("**/b.py", ["b.py", "d/e/b.py", "d/ab.py"], ["d/ab.py"]),
        ("packages/*/", ["packages/a/x.py", "packages/x.py"], ["packages/x.py"]),
        ("packages/*/src", ["packages/a/src/x.py", "packages/a/t/x.py"], ["packages/a/t/x.py"]),
        ("packages\\*\\", ["packages/a/x.py", "packages/x.py"], ["packages/x.py"]),
        ("./src\\a.py (new)", ["src/a.py"], []),
        ("app/[id]/page.tsx", ["app/[id]/page.tsx", "app/i/page.tsx"], ["app/i/page.tsx"]),
        ("app/[id]/*.tsx", ["app/[id]/page.tsx", "app/i/page.tsx"], ["app/i/page.tsx"]),
        (".", ["a.txt", "d/b.txt"], []),
        ("(new)", ["a.txt"], ["a.txt"]),
    )

    def test_what_an_entry_covers(self):
        for files, committed, expected in self.ENTRIES:
            with self.subTest(files=files):
                git(self.repo, "rm", "-rfq", "--ignore-unmatch", ".")
                git(self.repo, "commit", "-qm", "empty", "--allow-empty")
                self.declare(files)
                for name in committed:
                    self.put(name)
                self.assertEqual(expected, self.named(*committed))

    @unittest.skipIf(os.name == "nt", "a file name cannot hold a backslash")
    def test_a_backslash_in_a_committed_name_is_a_character(self):
        self.declare("src/*.py")
        self.put("src\\a.py")
        self.assertEqual(["src\\a.py"], self.named("src\\a.py"))

    def test_without_the_deploy_source_the_generated_files_are_left_out(self):
        self.put(".agents/a.py")
        self.put(".agents/.quenching-deploy.json", json.dumps({"files": {".agents/a.py": "h"}}))
        self.put("hand.txt")
        self.assertEqual(["hand.txt"], self.named(".agents", "hand.txt"))

    def target(self, folder="sub"):
        """A deploy of its own in `folder`, the current directory from here on."""
        self.put(f"{folder}/.agents/.quenching-deploy.json",
                 json.dumps({"files": {".agents/a.py": "h"}}))
        self.put(f"{folder}/.agents/a.py")
        os.chdir(folder)

    def test_a_deploy_in_a_subfolder_leaves_its_generated_files_out(self):
        self.put(".agents/a.py")
        self.put("sub/hand.txt")
        self.target()
        self.assertEqual([".agents/a.py", "sub/hand.txt"],
                         self.named(".agents", "hand.txt", "../.agents/a.py"))

    def test_an_entry_is_read_from_the_target_root(self):
        for folder in ("sub", "a[1]b"):
            with self.subTest(folder=folder):
                os.chdir(self.repo)
                self.declare("app.py, src/*.py")
                for name in ("app.py", f"{folder}/app.py", f"{folder}/src/a.py"):
                    self.put(name, folder)
                self.target(folder)
                self.assertEqual(["app.py"], self.named("app.py", "src", "../app.py"))

    def test_a_target_with_a_configuration_and_no_deploy_is_a_target(self):
        self.declare("app.py")
        self.put("sub/.agents/quenching.json", "{}")
        self.put("sub/app.py")
        os.chdir("sub")
        self.assertEqual([], self.named("app.py"))

    def test_from_a_folder_with_no_deploy_the_toplevel_manifest_is_read(self):
        self.put(".agents/a.py")
        self.put(".agents/.quenching-deploy.json", json.dumps({"files": {".agents/a.py": "h"}}))
        self.put("d/hand.txt")
        os.chdir("d")
        self.assertEqual(["d/hand.txt"], self.named("hand.txt", "../.agents"))

    def warning(self, *names, at="."):
        """The one warning of a commit of `names`, made from the folder `at`."""
        for name in names:
            self.put(name)
        os.chdir(os.path.join(self.repo, at))
        argv = [value for name in names for value in ("--path", os.path.relpath(name, at))]
        code, out = self.commit(*argv, "--spec", "1", "--task", "1.1")
        self.assertEqual((0, True), (code, out["ticked"]), out)
        return out["warnings"][0]

    def test_the_message_counts_the_paths_and_names_at_most_five(self):
        names = [f"n{i:02}.txt" for i in range(12)]
        warning = self.warning(*names)
        self.assertEqual(names, warning["paths"])
        self.assertIn("(12 paths)", warning["message"])
        self.assertEqual(names[:5], [n for n in names if n in warning["message"]])

    def test_five_paths_are_all_named_in_the_message(self):
        names = [f"n{i}.txt" for i in range(5)]
        message = self.warning(*names)["message"]
        self.assertEqual(names, [n for n in names if n in message])
        self.assertNotIn("…", message)

    def task_call(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["task", "1", *argv, "--json"])
        self.assertEqual(0, code, out.getvalue())

    def follow(self, warning, *paths):
        """The remedy as written: uncheck, add the files and check again."""
        self.assertEqual(2, warning["remedy"].count("--reason"), warning["remedy"])
        files = [value for path in paths for value in ("--file", path)]
        self.task_call("--uncheck", "1.1", "--reason", "undeclared")
        self.task_call("--add-files", "1.1", *files, "--reason", "undeclared")
        self.task_call("--check", "1.1", f"--subject={SUBJECT}", "--commit", self.head())
        self.assertEqual(["a.txt", *paths], self.task()["files"])

    def test_the_remedy_followed_word_for_word_declares_the_path(self):
        warning = self.warning("b.txt")
        self.assertNotIn("refused", warning)
        self.assertNotIn("without its leading", warning["remedy"])
        self.follow(warning, "b.txt")

    def test_every_refused_path_is_listed_and_the_rest_can_be_added(self):
        names = [f"(x)/{i}.txt" for i in range(8)]
        warning = self.warning("app/[id]/page.tsx", "b.txt", *names)
        self.assertEqual(names, warning["refused"])
        self.assertIn("`refused`", warning["remedy"])
        self.follow(warning, *[p for p in warning["paths"] if p not in warning["refused"]])

    def test_nothing_to_add_leaves_the_task_checked(self):
        for files, name in (("a.txt", "app/(auth)/page.tsx"), ("(operational)", "b.txt")):
            with self.subTest(files=files):
                self.declare(files)
                remedy = self.warning(name)["remedy"]
                self.assertNotIn("uncheck", remedy)
                self.assertIn("leave the task checked", remedy)

    def test_in_a_subfolder_the_remedy_is_written_from_the_target_root(self):
        self.put("sub/.agents/quenching.json", "{}")
        warning = self.warning("hand.txt", "sub/b.txt", at="sub")
        self.assertEqual((["hand.txt", "sub/b.txt"], ["hand.txt"]),
                         (warning["paths"], warning["refused"]))
        self.assertIn("without its leading `sub/`", warning["remedy"])
        self.follow(warning, "b.txt")
        self.put("sub/b.txt", "again\n")
        self.task_call("--uncheck", "1.1", "--reason", "commit it again")
        self.assertEqual([], self.named("b.txt"))

    def test_a_merge_names_only_what_differs_from_every_parent(self):
        git(self.repo, "checkout", "-qb", "side")
        self.put("brought.txt")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "side")
        git(self.repo, "checkout", "-q", "plan/1-x")
        self.put("mine.txt")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "mine")
        git(self.repo, "merge", "-q", "--no-commit", "side")
        self.put("by-hand.txt")
        git(self.repo, "add", "by-hand.txt")
        self.assertEqual(["by-hand.txt"], self.named())

    def test_a_rewritten_subject_still_names_the_undeclared_path(self):
        self.hook("commit-msg", 'echo rewritten > "$1"')
        self.put("b.txt")
        code, out = self.commit("--path", "b.txt", "--spec", "1", "--task", "1.1")
        self.assertEqual((1, "head-unclear", ["b.txt"]),
                         (code, out["reason"], out["warnings"][0]["paths"]), out)
        self.assertNotIn("uncheck", out["warnings"][0]["remedy"])

    def test_a_path_the_refusal_cannot_read_still_leaves_the_list(self):
        self.put("b.txt")
        with mock.patch("quenching.specs.commands.task._path_refusal",
                        side_effect=UnicodeEncodeError("ascii", "ç", 0, 1, "no")):
            self.assertEqual(["b.txt"], self.named("b.txt"))

    def test_from_the_top_what_a_deploy_in_a_subfolder_generates_is_left_out(self):
        self.put("sub/.agents/.quenching-deploy.json",
                 json.dumps({"files": {".agents/a.py": "h"}}))
        self.put("sub/.agents/a.py")
        self.put("sub/hand.txt")
        self.assertEqual(["sub/hand.txt"], self.named("sub"))

    def test_a_comparison_that_fails_leaves_the_commit_as_it_was(self):
        self.put("b.txt")
        with mock.patch("quenching.git.commit._undeclared", side_effect=OSError("unreadable")):
            self.assertEqual([], self.named("b.txt"))


if __name__ == "__main__":
    unittest.main()
