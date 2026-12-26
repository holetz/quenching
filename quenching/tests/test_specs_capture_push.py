"""A capture that cannot reserve its id says how to leave the provisional one, and a push that gets
no answer asks for another number instead of holding or refusing the capture."""
import contextlib
import io
import json
import os
import subprocess
import time
from types import SimpleNamespace
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _timing import SIGNAL_WAIT_S, limit_counts_from
from test_git_timeout import _alive
from test_specs_create_collapse import _Args
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs import backends
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import COUNTER_PATH, GitBackend
from quenching.specs.commands import cli
from quenching.specs.commands import create as create_module
from quenching.specs.commands.output import Emitter

DOC = "---\ntitle: Captured\ndate: 2026-12-24\n---\n\n# Captured\n\n## Problem\n\nP.\n"


@contextlib.contextmanager
def fake_network(answer):
    """The store's network runner on a fake clock: `answer(argv, timeout, now, run)` decides each
    call, so no answer depends on how fast this machine is. `run()` is the real command."""
    now, real = [time.monotonic()], git_mod.common_git.run_network
    clock = SimpleNamespace(monotonic=lambda: now[0], time=time.time, sleep=lambda _seconds: None)

    def network(argv, *, timeout, **kwargs):
        return answer(argv, timeout, now, lambda limit=SIGNAL_WAIT_S: real(argv, timeout=limit, **kwargs))

    with mock.patch.object(git_mod.common_git, "run_network", network), \
            mock.patch.object(git_mod, "time", clock), \
            mock.patch.object(git_mod.common_git, "time", clock):
        yield now


def lose(argv, timeout: float, now: list):
    """The answer that never arrives: the whole limit goes by and the command is cut."""
    now[0] += timeout
    raise subprocess.TimeoutExpired(argv, timeout)


class TheProvisionalWarning(GitStoreFixture):
    def test_it_says_how_to_leave_a_provisional_id(self):
        root = self.clone("a")
        _sh(root, "remote", "set-url", "origin", os.path.join(self.tmp, "gone.git"))
        backend, out = GitBackend(root), io.StringIO()
        stdin = io.StringIO("## Problem\n\nP.\n")
        stdin.isatty = lambda: False
        with mock.patch.object(create_module, "open_backend", lambda _r: (backend, {})), \
                mock.patch.object(create_module, "load_config", return_value={
                    "backend": "git", "subjects": {}, "azurePlacement": {},
                    "workItemTypes": {}}), \
                mock.patch("sys.stdin", stdin), redirect_stdout(out):
            create_module.cmd_new(_Args(title="Captured"), root, Emitter())
        warning = json.loads(out.getvalue())["warning"]
        for part in ("`cq specs push`", "git cat-file", "`cq specs push --drop 1`",
                     "capture it again"):
            self.assertIn(part, warning)


class TheWholeCreation(GitStoreFixture):
    """One limit covers `new`: a remote that never lets it reserve still leaves the spec saved."""

    def hook(self, name: str, body: str) -> str:
        path = os.path.join(self.remote, "hooks", name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"#!/bin/sh\n{body}\n")
        os.chmod(path, 0o755)
        return path

    def cli(self, root: str, *argv: str, stdin: str = "") -> dict:
        piped = io.StringIO(stdin)
        piped.isatty = lambda: not stdin
        with mock.patch.dict(backends._BACKEND_CACHE, clear=True), mock.patch("sys.stdin", piped), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            code = cli.main(["--root", root, *argv, "--json"])
        self.assertEqual(0, code, out.getvalue())
        return json.loads(out.getvalue())

    def project(self) -> str:
        root = self.clone("a")
        os.makedirs(os.path.join(root, ".agents"), exist_ok=True)
        with open(os.path.join(root, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"backend": "git", "specs": {"card": {"provider": "none"}}}, fh)
        return root

    def test_a_remote_that_rejects_every_push_as_stale(self):
        root = self.project()
        self.cli(root, "new", "Seed")
        # A hook's refusal reads "[remote rejected]" and is final; a stale lease is retried.
        pushes = []
        with fake_network(lambda _argv, _timeout, _now, run: run()) as now, \
                mock.patch.object(git_mod, "CREATE_DEADLINE_S", 1):
            def rejected(*_args, **_kwargs):
                pushes.append(now[0])
                now[0] += 0.4
                return 1, "! [rejected] (stale info)"

            with mock.patch.object(GitBackend, "_push", rejected):
                answer = self.cli(root, "new", "Racing", stdin="## Problem\n\nkept text\n")
        self.assertEqual(3, len(pushes), "the retries stop at the limit")
        self.assertTrue(answer["idProvisional"])
        for part in ("is saved on this machine", "time limit", "rejected"):
            self.assertIn(part, answer["warning"])
        self.assertNotIn("nothing was written", answer["warning"])
        self.assertIn("kept text", self.cli(root, "section", str(answer["id"]), "Problem")["body"])

    def test_a_remote_that_takes_9s_per_answer_is_cut_at_the_limit(self):
        root = self.project()
        self.cli(root, "new", "Seed")
        now, limits, real = [time.monotonic()], [], git_mod.common_git.run_network
        start = now[0]

        def slow(argv, *, timeout, **kwargs):
            limits.append(round(timeout))
            now[0] += min(timeout, 9)
            if timeout < 9:
                raise subprocess.TimeoutExpired(argv, timeout)
            if "push" in argv:
                return subprocess.CompletedProcess(argv, 1, b"! [rejected] (stale info)", b"")
            return real(argv, timeout=30, **kwargs)

        clock = SimpleNamespace(monotonic=lambda: now[0], time=time.time, sleep=lambda _seconds: None)
        with mock.patch.object(git_mod.common_git, "run_network", slow), \
                mock.patch.object(git_mod, "time", clock), \
                mock.patch.object(git_mod.common_git, "time", clock):
            answer = self.cli(root, "new", "Slow", stdin="## Problem\n\nkept text\n")
        self.assertEqual([10, 10, 10, 3], limits)
        self.assertLessEqual(now[0] - start, 30.5)
        self.assertTrue(answer["idProvisional"])

    def test_a_push_cut_by_the_limit_that_landed_sends_the_spec_once(self):
        root = self.project()

        def landed(argv, timeout, now, run):
            result = run()
            if "push" in argv:
                lose(argv, timeout, now)
            return result

        with fake_network(landed):
            answer = self.cli(root, "new", "Slow", stdin="## Problem\n\nkept text\n")
        self.assertTrue(answer["idProvisional"])
        self.assertNotIn("nothing was written", answer["warning"])
        self.assertTrue(self.remote_tip(), "the cut push had already landed")
        GitBackend(root).push()
        specs = [p for p in _sh(self.remote, "ls-tree", "-r", "--name-only", "quenching").split()
                 if p.startswith("specs/") and p[6:-3].isdigit()]
        self.assertEqual([f"specs/{answer['id']}.md"], specs)
        self.assertIn("kept text", self.remote_file(specs[0]))

    @unittest.skipIf(os.name == "nt", "the fake ssh is a shell script")
    def test_a_hanging_ssh_leaves_no_process_behind(self):
        root = self.project()
        self.cli(root, "new", "Seed")
        pids, ssh = os.path.join(self.tmp, "pids"), os.path.join(self.tmp, "ssh")
        with open(ssh, "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nsleep 20 &\necho "$$ $!" >> "{pids}"\nwait\n')
        os.chmod(ssh, 0o755)
        _sh(root, "remote", "set-url", "origin", "ssh://nowhere.invalid/store.git")
        def cut(argv, timeout, now, run):
            try:
                return run(timeout)
            except subprocess.TimeoutExpired:
                now[0] += timeout
                raise

        started = limit_counts_from(lambda _process: os.path.exists(pids) and os.path.getsize(pids),
                                    lambda argv: git_mod.common_git.network_command(tuple(argv)))
        with mock.patch.dict(os.environ, {"GIT_SSH_COMMAND": ssh, "GIT_SSH_VARIANT": "ssh"}), \
                fake_network(cut), started, mock.patch.object(git_mod, "CREATE_DEADLINE_S", 1):
            answer = self.cli(root, "new", "Hung", stdin="## Problem\n\nkept\n")
        self.assertTrue(answer["idProvisional"])
        with open(pids, encoding="utf-8") as fh:
            found = [int(pid) for pid in fh.read().split()]
        self.assertTrue(found)
        bound = time.monotonic() + SIGNAL_WAIT_S
        while any(_alive(pid) for pid in found) and time.monotonic() < bound:
            time.sleep(0.01)
        self.assertEqual([], [pid for pid in found if _alive(pid)])

    def test_new_then_link_add(self):
        root = self.project()
        epic = self.cli(root, "new", "Epic", "--level", "epic")["id"]
        child = self.cli(root, "new", "Child")["id"]
        self.cli(root, "link", "add", str(epic), str(child))
        self.assertIn(f"#{child}", self.cli(root, "show", str(epic), "--full")["document"])


class TheUnansweredPush(GitStoreFixture):
    """A push of the capture gets no answer, whether or not the remote applied it."""

    def capture(self, applied: bool, lost: int) -> tuple[GitBackend, list]:
        """Capture while the first `lost` pushes go unanswered; returns their limits."""
        backend, limits = GitBackend(self.clone("a")), []

        def silent(argv, timeout, now, run):
            if "push" not in argv or len(limits) >= lost:
                return run()
            limits.append(timeout)
            if applied:
                run()
            lose(argv, timeout, now)

        with fake_network(silent):
            self.assertEqual("quenching:specs/2.md",
                             backend.create_spec("plans", DOC, push="alone"))
        return backend, limits

    def test_a_lost_answer_takes_another_number(self):
        for applied in (True, False):
            with self.subTest(applied=applied):
                self.setUp()
                backend, limits = self.capture(applied, lost=1)
                self.assertEqual(1, len(limits))
                self.assertIsNone(getattr(backend, "provisional", None))
                self.assertEqual("3\n", self.remote_file(COUNTER_PATH))
                backend.push()
                self.assertEqual(DOC, self.remote_file("specs/2.md"))
                self.assertEqual("", _sh(self.remote, "ls-tree", "--name-only", "quenching",
                                         "specs/1.md"))

    def test_a_remote_that_never_answers_leaves_the_capture_provisional(self):
        backend, limits = self.capture(applied=False, lost=100)
        self.assertTrue(limits)
        self.assertLess(len(limits), 100, "the capture gave up")
        self.assertLessEqual(max(limits), git_mod.FRESH_FETCH_S, "a capture waits no longer")
        self.assertTrue(backend.provisional)
        self.assertEqual("", self.remote_tip())
        backend.push()
        self.assertEqual(DOC, self.remote_file("specs/2.md"))


if __name__ == "__main__":
    unittest.main()
