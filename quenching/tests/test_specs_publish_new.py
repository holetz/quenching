"""A capture reserves only its number on the remote: the id is not handed out twice, and no text of
the spec leaves the clone before a push."""
import contextlib
import io
import json
import os
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_git_backend as fixture
from test_specs_cards import FakeCard
from quenching.common.git import deadline
from quenching.specs import backends
from quenching.specs.backends.git import COUNTER_PATH, CREATE_DEADLINE_S, GitBackend
from quenching.specs.commands import cli

canonical = fixture.canonical


class ReservedAtCreation(fixture.GitStoreFixture):
    def _seeded(self, *clones: str) -> list[GitBackend]:
        backends_ = [GitBackend(self.clone(name)) for name in clones]
        backends_[0].create_spec("plans", canonical._case_doc("Seed"))
        return backends_

    def _create(self, backend: GitBackend, name: str) -> str:
        backend.provisional = None
        return backend.create_spec("plans", canonical._case_doc(name), push="alone")

    def _remote_paths(self) -> list[str]:
        return fixture._sh(self.remote, "ls-tree", "-r", "--name-only", "quenching").split()

    def _new(self, root: str, name: str) -> dict:
        os.makedirs(os.path.join(root, ".agents"), exist_ok=True)
        with open(os.path.join(root, ".agents", "quenching.json"), "w", encoding="utf-8") as config:
            json.dump({"backend": "git", "specs": {"card": {"provider": "none"}}}, config)
        with mock.patch.dict(backends._BACKEND_CACHE, clear=True), \
                mock.patch("sys.stdin", io.StringIO("## Problem\n\nsecret text\n")), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", root, "new", name, "--json"])
        self.assertEqual(0, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_new_sends_the_counter_and_no_title_text_or_event(self):
        ids = [self._new(self.clone(clone), name)["id"]
               for clone, name in (("a", "Hidden title"), ("b", "Other title"))]
        self.assertEqual([1, 2], ids)
        self.assertEqual([COUNTER_PATH], self._remote_paths())
        self.assertEqual("3\n", self.remote_file(COUNTER_PATH))
        self.assertRegex(self.remote_log()[0], r"^\[skip ci\] specs: reserve 2 [0-9a-f]{16}$")
        self.assertEqual(1, len(self.remote_log()))

    def test_creations_at_once_from_clones_and_worktrees_get_distinct_ids(self):
        roots = [self.clone(name) for name in "abc"]
        GitBackend(roots[0]).create_spec("plans", canonical._case_doc("Seed"))
        for name in ("w1", "w2"):
            path = os.path.join(self.tmp, name)
            fixture._sh(roots[0], "-c", "init.defaultBranch=main", "worktree", "add", "--quiet",
                        "--orphan", "-b", name, path)
            roots.append(path)
        writers = [GitBackend(roots[i % len(roots)]) for i in range(24)]
        found, errors, start = {}, [], threading.Barrier(len(writers))

        def run(n, backend):
            start.wait()
            try:
                with deadline(CREATE_DEADLINE_S):
                    found[n] = (self._create(backend, f"Spec {n}"), backend.provisional)
            except Exception as exc:        # a thread's own failure must fail the test
                errors.append(repr(exc))

        threads = [threading.Thread(target=run, args=a) for a in enumerate(writers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([], errors)
        self.assertEqual([None] * 24, [why for _, why in found.values()])
        self.assertEqual(24, len({path for path, _ in found.values()}))
        for root in roots[:3]:
            GitBackend(root).push()
        for n, (path, _) in found.items():
            self.assertIn(f"Spec {n}", self.remote_file(path.split(":", 1)[1]))

    def test_the_text_stays_pending_until_the_push_and_takes_later_writes(self):
        one, = self._seeded("a")
        one.create_spec("plans", canonical._case_doc("Held"), push=False)
        self.assertEqual("quenching:specs/3.md", self._create(one, "Mine"))
        self.assertEqual(["specs/.next-id", "specs/1.md"],
                         [p for p in self._remote_paths() if not p.startswith("specs/events/")])
        self.assertEqual("4\n", self.remote_file(COUNTER_PATH))
        info = one.read_spec(3)[0]
        one.write_spec(info, info["text"] + "\nlater\n")
        one.push()
        self.assertIn("Held", self.remote_file("specs/2.md"))
        self.assertIn("later", self.remote_file("specs/3.md"))

    def test_a_pending_conflict_does_not_block_the_capture_and_stays_as_it_was(self):
        one, two = self._seeded("a", "b")
        for backend, line in ((one, "mine"), (two, "theirs")):
            info = backend.read_spec(1)[0]
            backend.write_spec(info, info["text"] + f"\n{line}\n")
        two.push()
        self.assertEqual("quenching:specs/2.md", self._create(one, "Free"))
        self.assertIsNone(one.provisional)
        info = one.read_spec(2)[0]
        one.write_spec(info, info["text"] + "\nlater\n")
        self.assertIn("later", one.read_spec(2)[0]["text"])
        self.assertIn("mine", one.read_spec(1)[0]["text"])
        self.assertEqual([1, 2], one.pending_state()["specs"])
        one.push(drop=(1,))
        self.assertIn("later", self.remote_file("specs/2.md"))
        self.assertIn("theirs", self.remote_file("specs/1.md"))

    def test_a_counter_that_is_missing_garbage_or_low_yields_to_the_highest_id(self):
        one, = self._seeded("a")
        one.create_spec("plans", canonical._case_doc("Five"), spec_id=5)
        for n, held in enumerate((None, "garbage\n", "2\n")):
            with self.subTest(held=held):
                one._store(lambda _view: ({COUNTER_PATH: held}, None), "break the counter")
                self.assertEqual(f"quenching:specs/{6 + n}.md", self._create(one, f"n{n}"))
                self.assertEqual(f"{7 + n}\n", self.remote_file(COUNTER_PATH))
                one.push()

    def test_an_unreachable_remote_still_captures_and_says_the_id_is_provisional(self):
        one, = self._seeded("a")
        fixture._sh(one.repo_root, "remote", "set-url", "origin",
                    os.path.join(self.tmp, "gone.git"))
        self.assertEqual("quenching:specs/2.md", self._create(one, "Offline"))
        self.assertIn("could not fetch", one.provisional)
        self.assertEqual([2], one.pending_state()["specs"])

    def test_an_id_that_came_from_the_card_sends_nothing(self):
        backend = GitBackend(self.clone("a"), card=FakeCard())
        self._create(backend, "Carded")
        self.assertEqual("", self.remote_tip())
        self.assertIsNone(backend.provisional)


if __name__ == "__main__":
    unittest.main()
