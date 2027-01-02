"""Writers of one clone wait their turn; the compare-and-swap still decides who wrote.

Run one method on its own to see the refusals this file exists for:
``python3 -m scripts.toolchain.test quenching/tests/test_specs_write_turn.py``.
"""

import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_git_backend as fixture
from quenching.common import turn
from quenching.common.git import deadline
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import STATED, BackendRefusal
from quenching.specs.backends.git import GitBackend

canonical = fixture.canonical

_HOLD = """
import sys, time
sys.path.insert(0, sys.argv[1])
from quenching.common.turn import turn
with turn(sys.argv[2]):
    print("held", flush=True)
    time.sleep(300)
"""


class WriteTurn(fixture.GitStoreFixture):
    def _roots(self) -> list[str]:
        """A clone, two worktrees of it and a second clone."""
        first = self.clone("a")
        GitBackend(first).create_spec("plans", canonical._case_doc("Seed"))
        roots = [first, self.clone("b")]
        for name in ("w1", "w2"):
            path = os.path.join(self.tmp, name)
            fixture._sh(first, "-c", "init.defaultBranch=main", "worktree", "add", "--quiet",
                        "--orphan", "-b", name, path)
            roots.append(path)
        return roots

    def _at_once(self, count: int, work) -> list[str]:
        errors, start = [], threading.Barrier(count)

        def run(n):
            start.wait()
            try:
                work(n)
            except Exception as exc:        # a thread's own failure must fail the test
                errors.append(repr(exc))

        threads = [threading.Thread(target=run, args=(n,)) for n in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return errors

    def _hold(self, root: str) -> subprocess.Popen:
        bin_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(turn.__file__))))
        holder = subprocess.Popen([sys.executable, "-c", _HOLD, bin_dir, root],
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(holder.stdout.close)
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        self.assertEqual("held\n", holder.stdout.readline())
        return holder

    def test_twelve_local_writers_all_land_with_distinct_ids(self):
        roots = self._roots()
        writers = [GitBackend(roots[n % len(roots)]) for n in range(12)]
        made: dict[int, str] = {}

        def work(n):
            made[n] = writers[n].create_spec("plans", canonical._case_doc(f"Spec {n}"), push=False)

        self.assertEqual([], self._at_once(12, work))
        for clone in (0, 1):
            mine = {n: at for n, at in made.items() if (n % len(roots) == 1) == bool(clone)}
            self.assertEqual(len(mine), len(set(mine.values())))
            reader = GitBackend(roots[clone])
            for n, at in mine.items():
                spec_id = int(at.rsplit("/", 1)[1].removesuffix(".md"))
                self.assertIn(f"Spec {n}", reader.read_spec(spec_id)[0]["text"])

    def test_a_worktree_and_its_clone_share_one_turn(self):
        roots = self._roots()
        self.assertEqual({turn.turn_file(roots[0])}, {turn.turn_file(r) for r in roots[2:]})
        self.assertNotEqual(turn.turn_file(roots[0]), turn.turn_file(roots[1]))
        below = os.path.join(roots[2], "sub")
        os.makedirs(below)
        self.assertEqual(turn.turn_file(roots[0]), turn.turn_file(below))

    def test_a_held_turn_is_waited_for_and_the_wait_ends(self):
        root = self.clone("a")
        self._hold(root)
        began = time.monotonic()
        with mock.patch.object(turn, "WAIT_S", 0.3), turn.turn(root) as waited:
            self.assertTrue(waited)
        self.assertGreaterEqual(time.monotonic() - began, 0.3)
        backend = GitBackend(root)
        with mock.patch.object(turn, "WAIT_S", 0.3):        # never obtained: written all the same
            backend.create_spec("plans", canonical._case_doc("Late"), push=False)
        self.assertIn("Late", GitBackend(root).read_spec(1)[0]["text"])

    def test_the_thread_deadline_ends_the_wait_sooner(self):
        root = self.clone("a")
        self._hold(root)
        began = time.monotonic()
        with deadline(0.2), turn.turn(root):
            pass
        self.assertLess(time.monotonic() - began, turn.WAIT_S / 2)

    def test_a_killed_holder_blocks_nobody(self):
        root = self.clone("a")
        holder = self._hold(root)
        holder.kill()
        holder.wait()
        with turn.turn(root) as waited:
            self.assertFalse(waited)

    def test_without_a_repository_or_a_lock_the_write_goes_on_at_once(self):
        with turn.turn(os.path.join(self.tmp, "nowhere")) as waited:
            self.assertFalse(waited)
        root = self.clone("a")
        with mock.patch.object(turn, "_try", side_effect=OSError(38, "no locks here")), \
                turn.turn(root) as waited:
            self.assertFalse(waited)

    def test_a_write_that_changes_nothing_is_judged_on_what_the_store_holds(self):
        root = self.clone("a")
        mine, other = GitBackend(root), GitBackend(root)
        ticked = canonical._case_doc("Tick") + "\n## Tasks\n\n- [x] 1.1 the task\n"
        mine.create_spec("plans", ticked, push=False)
        with mock.patch.object(git_mod, "TIP_MEMO_S", 600):     # both writes within one memo
            info, _ = mine.read_spec(1)
            theirs, _ = other.read_spec(1)
            other.write_spec(theirs, theirs["text"].replace("- [x] 1.1", "- [ ] 1.1"))
            info[STATED] = ("Tasks",)
            try:
                mine.write_spec(info, info["text"])             # what `task --check` of a ticked task writes
            except BackendRefusal:
                return                                          # saying it was not written is an answer too
        self.assertIn("- [x] 1.1", GitBackend(root).read_spec(1)[0]["text"])

    def test_synced_writers_of_a_slow_remote_all_land(self):
        roots = self._roots()[:1]
        hook = os.path.join(self.remote, "hooks", "pre-receive")
        with open(hook, "w", encoding="utf-8") as script:
            script.write("#!/bin/sh\nsleep 1\n")
        os.chmod(hook, 0o755)
        writers = [GitBackend(roots[0]) for _ in range(6)]

        def work(n):
            writers[n]._store(lambda view: ({f"specs/probe/{n}.txt": f"{n}\n"}, None), f"probe {n}")

        with mock.patch.object(git_mod, "PUSH_RACE_S", 600):    # a loaded machine is no lost race
            self.assertEqual([], self._at_once(6, work))
        for n in range(6):
            self.assertEqual(f"{n}\n", self.remote_file(f"specs/probe/{n}.txt"))


if __name__ == "__main__":
    unittest.main()
