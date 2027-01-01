"""git started while another thread changes `os.environ` (spec 3406, finding 20270101-37793abf): with no
`env` the child reads the C environment as the writer rewrites it, and execve answers EFAULT."""
import contextlib
import os
import subprocess
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import git
from quenching.specs.backends.git import GitBackend

STARTS = 60
SCRATCH = "QUENCHING_TEST_SPAWN_"


@contextlib.contextmanager
def changing(write):
    """`write(n)` over and over on another thread while the block runs; what it left is removed."""
    stop = threading.Event()

    def run():
        n = 0
        while not stop.is_set():
            write(n)
            n += 1

    thread = threading.Thread(target=run)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        for name in [name for name in os.environ if name.startswith(SCRATCH)]:
            del os.environ[name]


def add_and_delete(n):
    os.environ[f"{SCRATCH}{n % 500}_{'x' * (n % 50)}"] = "v" * (n % 200)
    if n % 500 == 499:
        for name in [name for name in os.environ if name.startswith(SCRATCH)]:
            del os.environ[name]


def clear_and_refill(n):
    with mock.patch.dict(os.environ, {SCRATCH + "ACTOR": "ana"}):      # clears everything on the way out
        pass


class WhileTheEnvironmentChanges(unittest.TestCase):
    def failed(self, write, start):
        with changing(write):
            return [said for said in (start() for _ in range(STARTS)) if said]

    def run_git(self):
        code, _, err = git._git_run(".", "--version")
        return "" if code == 0 else f"{code}: {err}"

    def test_git_starts_beside_a_thread_that_adds_and_deletes_variables(self):
        self.assertEqual([], self.failed(add_and_delete, self.run_git))

    def test_git_starts_beside_a_thread_that_clears_and_refills_the_environment(self):
        self.assertEqual([], self.failed(clear_and_refill, self.run_git))

    def test_the_quiet_reader_starts_git_too(self):
        start = lambda: "" if git._git(".", "--version") else "no answer"  # noqa: E731
        self.assertEqual([], self.failed(add_and_delete, start))

    def test_the_store_backend_starts_git_too(self):
        backend = GitBackend(os.getcwd())

        def start():
            code, _, err = backend._git("--version")
            return "" if code == 0 else f"{code}: {err}"

        self.assertEqual([], self.failed(add_and_delete, start))


class WhatGitIsHanded(unittest.TestCase):
    ALIAS = ("-c", "alias.said=!printf %s \"$QUENCHING_TEST_SPAWN_SAID\"", "said")

    def test_a_variable_set_before_the_call_reaches_git(self):
        with mock.patch.dict(os.environ, {SCRATCH + "SAID": "exported"}):
            self.assertEqual((0, "exported"), git._git_run(".", *self.ALIAS)[:2])

    def test_an_environment_the_caller_gives_is_the_one_git_gets(self):
        given = {**os.environ, SCRATCH + "SAID": "given"}
        with mock.patch.dict(os.environ, {SCRATCH + "SAID": "exported"}):
            self.assertEqual((0, "given"), git._git_run(".", *self.ALIAS, env=given)[:2])

    def test_the_process_never_hands_git_its_live_environment(self):
        with mock.patch.object(subprocess, "Popen", wraps=subprocess.Popen) as spawned:
            git._git(".", "--version")
            git._git_run(".", "--version")
        self.assertEqual([True, True], [call.kwargs.get("env") is not None for call in spawned.call_args_list])


if __name__ == "__main__":
    unittest.main()
