"""A capture publishes its own document at once, so its id is not handed out twice: two clones of
one bare remote, an unreachable remote and an unrelated pending conflict."""
import contextlib
import io
import json
import os
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_git_backend as fixture
from quenching.specs import backends
from quenching.specs.backends.git import COUNTER_PATH, GitBackend
from quenching.specs.commands import cli

canonical = fixture.canonical


class PublishedAtCreation(fixture.GitStoreFixture):
    def _two(self) -> tuple[GitBackend, GitBackend]:
        one = GitBackend(self.clone("a"))
        one.create_spec("plans", canonical._case_doc("Seed"))
        return one, GitBackend(self.clone("b"))

    def _create(self, backend: GitBackend, name: str) -> str:
        backend.provisional = None
        return backend.create_spec("plans", canonical._case_doc(name), push="alone")

    def _new(self, root: str, name: str) -> dict:
        os.makedirs(os.path.join(root, ".agents"), exist_ok=True)
        with open(os.path.join(root, ".agents", "quenching.json"), "w", encoding="utf-8") as config:
            json.dump({"backend": "git", "specs": {"card": {"provider": "none"}}}, config)
        with mock.patch.dict(backends._BACKEND_CACHE, clear=True), \
                mock.patch("sys.stdin", io.StringIO("## Problem\n\nx\n")), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", root, "new", name, "--json"])
        self.assertEqual(0, code, out.getvalue())
        return json.loads(out.getvalue())

    def test_cq_specs_new_in_two_clones_never_hands_out_one_id_twice(self):
        ids = [self._new(self.clone(clone), name)["id"] for clone, name in (("a", "one"), ("b", "two"))]
        self.assertEqual([1, 2], ids)

    def test_two_clones_creating_at_once_get_different_ids(self):
        one, two = self._two()
        for backend in (one, two):
            backend.list_specs()            # both read the same tip before either creates
        found, start = {}, threading.Barrier(2)

        def run(name, backend):
            start.wait()
            found[name] = self._create(backend, name)

        threads = [threading.Thread(target=run, args=a) for a in (("One", one), ("Two", two))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual({"quenching:specs/2.md", "quenching:specs/3.md"}, set(found.values()))
        for name, path in found.items():
            self.assertIn(name, self.remote_file(path.split(":", 1)[1]))
        self.assertEqual((None, None), (one.provisional, two.provisional))

    def test_other_pending_writes_stay_pending_and_their_ids_are_taken(self):
        one, _ = self._two()
        one.create_spec("plans", canonical._case_doc("Held"), push=False)
        self.assertEqual("quenching:specs/3.md", self._create(one, "Sent"))
        self.assertEqual([2], one.pending_state()["specs"])
        self.assertEqual("4\n", self.remote_file(COUNTER_PATH))
        self.assertNotIn("specs/2.md", fixture._sh(self.tmp, "--git-dir", self.bare_dir(),
                                                   "ls-tree", "-r", "--name-only", "quenching"))
        one.push()
        self.assertIn("Held", self.remote_file("specs/2.md"))
        self.assertIn("Sent", self.remote_file("specs/3.md"))

    def bare_dir(self) -> str:
        return fixture._sh(self.clone("probe"), "remote", "get-url", "origin").strip()

    def test_an_unreachable_remote_still_captures_and_says_the_id_is_provisional(self):
        one, _ = self._two()
        fixture._sh(one.repo_root, "remote", "set-url", "origin",
                    os.path.join(self.tmp, "gone.git"))
        self.assertEqual("quenching:specs/2.md", self._create(one, "Offline"))
        self.assertIn("could not fetch", one.provisional)
        self.assertEqual([2], one.pending_state()["specs"])

    def test_an_unrelated_pending_conflict_blocks_neither_the_capture_nor_its_writes(self):
        one, two = self._two()
        for backend, line in ((one, "mine"), (two, "theirs")):
            info = backend.read_spec(1)[0]
            backend.write_spec(info, info["text"] + f"\n{line}\n")
        two.push()
        self.assertEqual("quenching:specs/2.md", self._create(one, "Free"))
        self.assertIsNone(one.provisional)
        self.assertIn("Free", self.remote_file("specs/2.md"))
        info = one.read_spec(2)[0]
        one.write_spec(info, info["text"] + "\nlater\n")
        self.assertIn("later", one.read_spec(2)[0]["text"])
        self.assertEqual([1, 2], one.pending_state()["specs"])


if __name__ == "__main__":
    unittest.main()
