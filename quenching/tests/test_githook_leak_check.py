"""The shipped `pre-commit` and `pre-push` look for leaked secrets in what is being committed or
pushed (`cq git leak`, and for a commit `cq git identity --staged --leak`): they warn by default, refuse under `shared.git.leakCheck: block`, and let
the operation through, in one line, when the check itself cannot run (spec 3166).

No secret here is real: each is assembled at run time from pieces no scanner reads as a token."""
from __future__ import annotations

import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import _paths  # noqa: F401

ASSETS = pathlib.Path(__file__).resolve().parent.parent / "assets"
HOOKS = ASSETS / "githooks"
CQ = ASSETS / "bin" / "cq"
ZERO = "0" * 40
REFUSED = 10     # never 1, which is how Python ends when it breaks
INVENTED = "AKIA" + "INVENTED" * 2      # the shape of a key id, spelling out that it is none


class Repository(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name)
        self.root = base / "repo"
        self.root.mkdir()
        (base / "home").mkdir()
        self.denylist = base / "denylist.txt"
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "QUENCHING_"))}
        self.env = {**clean, "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(base / "home"),
                    "XDG_CONFIG_HOME": str(base / "home"), "PYTHONDONTWRITEBYTECODE": "1",
                    "QUENCHING_DENYLIST_FILE": str(self.denylist)}
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "dev@example.org")
        self.git("config", "user.name", "Dev")
        self.git("config", "commit.gpgsign", "false")

    def run_in(self, *argv, stdin: str = "") -> subprocess.CompletedProcess:
        """A command in the repository; one that hangs fails the test instead of holding it."""
        return subprocess.run([str(a) for a in argv], cwd=self.root, env=self.env, input=stdin,
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def git(self, *args: str) -> subprocess.CompletedProcess:
        return self.run_in("git", *args)

    def leak(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        return self.run_in(sys.executable, CQ, "git", "leak", *args, stdin=stdin)

    def declare(self, text: str):
        path = self.root / ".agents" / "quenching.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def mode(self, value):
        self.declare(json.dumps({"shared": {"git": {"leakCheck": value}}}))

    def stage(self, name: str, text: str):
        (self.root / name).write_text(text, encoding="utf-8")
        self.git("add", name)

    def head(self) -> str:
        return self.git("rev-parse", "HEAD").stdout.strip()


class LeakVerb(Repository):
    def test_a_finding_warns_by_default_naming_the_place_and_never_the_value(self):
        self.stage("a.txt", f"one\nkey {INVENTED}\n")
        done = self.leak("--staged")
        self.assertEqual((0, ""), (done.returncode, done.stdout))
        self.assertIn("a.txt:2: [aws-access-key-id]", done.stderr)
        self.assertIn("shared.git.leakCheck", done.stderr)
        self.assertNotIn(INVENTED, done.stderr)

    def test_a_declared_block_refuses(self):
        self.mode("block")
        self.stage("a.txt", INVENTED)
        done = self.leak("--staged")
        self.assertEqual(REFUSED, done.returncode)
        self.assertIn("refused", done.stderr)
        self.assertNotIn(INVENTED, done.stderr)
        payload = json.loads(self.leak("--staged", "--json").stdout)
        self.assertEqual((False, "block", True, 1), (payload["ok"], payload["leakCheck"],
                                                     payload["judged"], len(payload["findings"])))

    def test_clean_content_is_silent(self):
        self.mode("block")
        self.stage("a.txt", "clean\n")
        done = self.leak("--staged")
        self.assertEqual((0, "", ""), (done.returncode, done.stdout, done.stderr))

    def test_only_what_is_staged_is_judged(self):
        self.mode("block")
        self.stage("old.txt", INVENTED)
        self.git("commit", "-q", "-m", "old")
        (self.root / "loose.txt").write_text(INVENTED, encoding="utf-8")
        self.stage("a.txt", "clean\n")
        self.assertEqual((0, ""), (self.leak("--staged").returncode, self.leak("--staged").stderr))

    def test_only_what_the_push_publishes_is_judged(self):
        self.mode("block")
        self.stage("old.txt", INVENTED)
        self.git("commit", "-q", "-m", "old")
        old = self.head()
        self.stage("a.txt", "clean\n")
        self.git("commit", "-q", "-m", "new")
        ref = f"refs/heads/main {self.head()} refs/heads/main "
        self.assertEqual(0, self.leak("--pre-push", stdin=ref + old + "\n").returncode)
        self.assertEqual(REFUSED, self.leak("--pre-push", stdin=ref + ZERO + "\n").returncode)

    def test_a_check_that_fails_is_one_line_and_never_refuses(self):
        self.mode("block")
        self.stage("a.txt", INVENTED)
        blob = self.git("rev-parse", ":a.txt").stdout.strip()
        (self.root / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
        done = self.leak("--staged")
        self.assertEqual((0, 1), (done.returncode, len(done.stderr.splitlines())), done.stderr)
        self.assertIn("not judged", done.stderr)

    def test_a_denylist_that_cannot_be_read_is_one_line(self):
        self.denylist.write_text("(\n", encoding="utf-8")
        self.stage("a.txt", "clean\n")
        done = self.leak("--staged")
        self.assertEqual((0, 1), (done.returncode, len(done.stderr.splitlines())), done.stderr)
        self.assertIn("not judged", done.stderr)

    def test_the_private_denylist_counts_when_it_exists(self):
        self.denylist.write_text("acme-corp\n", encoding="utf-8")
        self.stage("a.txt", "for acme-corp\n")
        done = self.leak("--staged")
        self.assertIn("[denylist:1]", done.stderr)
        self.assertNotIn("acme-corp", done.stderr)

    def test_a_declaration_that_cannot_judge_is_said_and_only_warns(self):
        self.stage("a.txt", INVENTED)
        for text in ('{"shared": {"git": {"leakCheck": "off"}}}',
                     '{"shared": {"git": {"leakCheck": ["block"]}}}'):
            with self.subTest(text=text):
                self.declare(text)
                done = self.leak("--staged")
                self.assertEqual(0, done.returncode)
                self.assertIn("shared.git.leakCheck", done.stderr.splitlines()[0])
                self.assertIn("a.txt:1:", done.stderr)

    def test_a_file_that_cannot_be_read_counts_as_block_and_is_named_as_the_cause(self):
        for text in ("{", '{"shared": []}', '{"shared": {"git": null}}', None):
            with self.subTest(text=text):
                path = self.root / ".agents" / "quenching.json"
                if text is None:        # a directory where the file goes
                    path.unlink()
                    path.mkdir()
                else:
                    self.declare(text)
                self.stage("a.txt", "clean\n")
                done = self.leak("--staged")
                self.assertEqual((0, 1), (done.returncode, len(done.stderr.splitlines())), done.stderr)
                self.assertIn(".agents/quenching.json cannot be read", done.stderr)
                self.stage("a.txt", INVENTED)
                done = self.leak("--staged")
                self.assertEqual(REFUSED, done.returncode, done.stderr)
                [refusal] = [line for line in done.stderr.splitlines() if "refused:" in line]
                self.assertIn(".agents/quenching.json cannot be read", refusal)

    def test_a_repeated_declaration_is_said(self):
        self.stage("a.txt", "clean\n")
        self.declare('{"shared": {"git": {"leakCheck": "block", "leakCheck": "warn"}}}')
        self.assertIn("more than once", self.leak("--staged").stderr)

    def test_a_local_layer_never_relaxes_the_block(self):
        self.mode("block")
        (self.root / ".agents" / "quenching.local.json").write_text(
            json.dumps({"shared": {"git": {"leakCheck": "warn"}}}), encoding="utf-8")
        self.stage("a.txt", INVENTED)
        self.assertEqual(REFUSED, self.leak("--staged").returncode)


@unittest.skipIf(os.name == "nt" or shutil.which("sh") is None, "POSIX sh githooks")
class ShippedHooks(Repository):
    """A real `git commit` and `git push` through the two shipped hooks."""

    def setUp(self):
        super().setUp()
        self.launcher(f'exec {shlex.quote(sys.executable)} {shlex.quote(str(CQ))} "$@"')
        self.remote = self.root.parent / "remote.git"
        self.git("init", "-q", "--bare", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        self.git("config", "core.hooksPath", str(HOOKS))

    def launcher(self, body: str):
        path = self.root / ".agents" / "quenching" / "bin" / "cq"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def test_the_default_warns_and_lets_the_commit_and_the_push_through(self):
        self.stage("a.txt", INVENTED)
        done = self.git("commit", "-q", "-m", "one")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("a.txt:1: [aws-access-key-id]", done.stderr)
        done = self.git("push", "-q", "origin", "main")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("[aws-access-key-id]", done.stderr)

    def test_a_declared_block_refuses_the_commit_and_the_push(self):
        self.mode("block")
        self.stage("a.txt", INVENTED)
        self.assertNotEqual(0, self.git("commit", "-q", "-m", "one").returncode)
        self.assertNotEqual(0, self.git("rev-parse", "--verify", "HEAD").returncode)
        self.git("commit", "-q", "--no-verify", "-m", "one")
        self.assertNotEqual(0, self.git("push", "-q", "origin", "main").returncode)
        self.assertEqual("", self.git("ls-remote", "origin").stdout)

    def test_a_check_that_is_missing_is_one_line_and_never_refuses(self):
        self.mode("block")
        self.launcher('case "$*" in *leak*) exit 127 ;; esac\n'
                      f'exec {shlex.quote(sys.executable)} {shlex.quote(str(CQ))} "$@"')
        self.stage("a.txt", INVENTED)
        for argv in (("commit", "-q", "-m", "one"), ("push", "-q", "origin", "main")):
            with self.subTest(argv=argv):
                done = self.git(*argv)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertEqual(1, done.stderr.count("leaks were not judged"), done.stderr)

    def test_a_broken_configuration_refuses_in_one_line_until_the_commit_that_repairs_it(self):
        self.stage("a.txt", "clean\n")
        self.assertEqual(0, self.git("commit", "-q", "-m", "one").returncode)
        self.declare("<<<<<<< ours\n{}\n")
        self.stage("a.txt", INVENTED)
        for argv in (("commit", "-q", "-m", "two"), ("push", "-q", "origin", "main")):
            with self.subTest(argv=argv):
                done = self.git(*argv)
                self.assertNotEqual(0, done.returncode)
                said = [line for line in done.stderr.splitlines()
                        if not line.startswith("error: failed to push")]     # git's own line
                self.assertEqual(1, len(said), done.stderr)
                self.assertIn(".agents/quenching.json cannot be checked", said[0])
                self.assertNotIn("leak", done.stderr)
        self.assertEqual("", self.git("ls-remote", "origin").stdout)
        self.declare('{"shared": {"gitIdentity": {"allowedEmails": ["dev@example.org"]}}}')
        self.stage("a.txt", "clean again\n")
        self.git("add", ".agents/quenching.json")
        done = self.git("commit", "-q", "-m", "repair")
        self.assertEqual(0, done.returncode, done.stderr)

    def logged(self, first: str = "") -> pathlib.Path:
        """The real launcher, noting each call it gets; `first` runs before it answers."""
        log = self.root.parent / "calls"
        log.unlink(missing_ok=True)
        self.launcher(f'echo "$2 $3 $4" >> {shlex.quote(str(log))}\n{first}\n'
                      f'exec {shlex.quote(sys.executable)} {shlex.quote(str(CQ))} "$@"')
        return log

    def test_a_commit_asks_cq_once(self):
        log = self.logged()
        self.stage("a.txt", "clean\n")
        self.assertEqual(0, self.git("commit", "-q", "-m", "one").returncode)
        self.assertEqual(["identity --staged --leak"], log.read_text(encoding="utf-8").splitlines())

    def test_an_identity_outside_the_allowlist_refuses_before_the_scan(self):
        self.declare('{"shared": {"gitIdentity": {"allowedEmails": ["other@example.org"]}}}')
        log = self.logged()
        self.stage("a.txt", INVENTED)
        done = self.git("commit", "-q", "-m", "one")
        self.assertNotEqual(0, done.returncode)
        self.assertIn("email-not-allowed", done.stderr)
        self.assertNotIn("leak check", done.stderr)
        self.assertEqual(["identity --staged --leak"], log.read_text(encoding="utf-8").splitlines())

    def test_a_joined_call_with_no_answer_is_asked_again_one_at_a_time(self):
        older = 'case "$*" in *--leak*) exit 3 ;; esac'       # what a `cq` without the flag says
        killed = 'case "$*" in *--leak*) kill -9 $$ ;; esac'
        for number, first in enumerate((older, killed)):
            with self.subTest(first=first):
                self.mode("block")
                log = self.logged(first)
                self.stage("a.txt", INVENTED)
                done = self.git("commit", "-q", "-m", "one")
                self.assertNotEqual(0, done.returncode)
                self.assertIn("refused", done.stderr)
                self.assertEqual(["identity --staged --leak", "identity --staged --root",
                                  "leak --staged --root"],
                                 [" ".join(line.split()[:3]) for line in
                                  log.read_text(encoding="utf-8").splitlines()])
                self.stage("a.txt", f"clean {number}\n")
                done = self.git("commit", "-q", "-m", "two")
                self.assertEqual(0, done.returncode, done.stderr)

    def test_an_identity_that_cannot_run_refuses(self):
        self.launcher("exit 127")
        self.stage("a.txt", "clean\n")
        self.assertNotEqual(0, self.git("commit", "-q", "-m", "one").returncode)

    def test_the_joined_call_is_for_a_commit_and_for_text(self):
        for argv in (("--pre-push", "--leak"), ("--staged", "--leak", "--json")):
            with self.subTest(argv=argv):
                done = self.run_in(sys.executable, CQ, "git", "identity", *argv)
                self.assertEqual((3, ""), (done.returncode, done.stdout))

    def test_a_leak_half_that_raises_before_the_scan_never_reads_as_an_identity_refusal(self):
        self.stage("a.txt", INVENTED)
        program = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                   "import quenching.git.identity as verb; verb.cmd_leak = lambda args: {}['gone']; "
                   "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')")
        done = self.run_in(sys.executable, "-c", program, CQ.parent, CQ, "git", "identity",
                           "--staged", "--leak")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("leaks were not judged", done.stderr)

    def commits_and_pushes_unjudged(self, reason: str = ""):
        """A commit and a push both go on, each saying one line and nothing else."""
        for argv in (("commit", "-q", "-m", "one"), ("push", "-q", "origin", "main")):
            with self.subTest(argv=argv):
                done = self.git(*argv)
                self.assertEqual(0, done.returncode, done.stderr)
                said = [line for line in done.stderr.splitlines()
                        if not line.startswith("identity gate")]
                self.assertEqual(1, len(said), done.stderr)
                self.assertIn("leaks were not judged", said[0])
                self.assertIn(reason, said[0])

    def test_a_check_that_breaks_anywhere_is_one_line_and_never_refuses(self):
        assets = self.root.parent / "assets"
        shutil.copytree(ASSETS / "bin", assets / "bin", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ASSETS / "modules.json", assets)
        shutil.copy(ASSETS.parent / "VERSION", assets.parent)       # what `cq` knows its source by
        del self.env["PYTHONDONTWRITEBYTECODE"]     # the copy is this test's, and compiled once
        broken = assets / "bin" / "quenching" / "common" / "governance.py"
        self.launcher(f'exec {shlex.quote(sys.executable)} {shlex.quote(str(assets / "bin" / "cq"))} "$@"')
        for mode, body in (("warn", None), ("warn", "raise SystemExit(1)"),
                           ("block", "raise ImportError('broken')"), ("block", "import os; os._exit(1)"),
                           ("block", "import os; os.kill(os.getpid(), 9)")):
            with self.subTest(mode=mode, body=body):
                self.mode(mode)
                broken.unlink(missing_ok=True)
                if body:
                    broken.write_text(body + "\n", encoding="utf-8")
                self.stage("a.txt", f"clean {body}\n")
                self.commits_and_pushes_unjudged()

    def test_a_check_that_hangs_is_ended_with_its_children_and_never_refuses(self):
        self.mode("block")
        tools = self.root.parent / "tools"
        tools.mkdir()
        pids = tools / "pids"
        stalled = tools / "git"
        stalled.write_text(
            f'#!/bin/sh\ncase "$1 $2" in\n"cat-file --batch"|"show "*)\n'
            f'  sleep 40.3166 & echo "$$ $!" >> {shlex.quote(str(pids))}; wait;;\nesac\n'
            f'exec {shlex.quote(shutil.which("git"))} "$@"\n', encoding="utf-8")
        stalled.chmod(0o755)
        short = ("import runpy, sys; sys.argv[0] = sys.argv.pop(1); "
                 "sys.path.insert(0, sys.argv.pop(1)); import quenching.git.identity as verb; "
                 "verb.LEAK_SECONDS = 2; runpy.run_path(sys.argv[0], run_name='__main__')")
        cq = " ".join(shlex.quote(str(a)) for a in (CQ, CQ.parent))
        self.launcher(f'case "$*" in *leak*) PATH={shlex.quote(str(tools))}:$PATH ;; esac\n'
                      f'exec {shlex.quote(sys.executable)} -c {shlex.quote(short)} {cq} "$@"')
        self.stage("a.txt", INVENTED)
        self.commits_and_pushes_unjudged("2 s")
        left = [int(pid) for pid in pids.read_text(encoding="utf-8").split()]
        self.assertEqual(4, len(left))
        deadline = time.monotonic() + 5
        while (alive := [pid for pid in left if self.alive(pid)]) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([], alive)

    @staticmethod
    def alive(pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True


if __name__ == "__main__":
    unittest.main()
