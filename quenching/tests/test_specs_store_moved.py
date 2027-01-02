"""A store that moved, or is being filled, is refused: when it opens, and on each tip a sync fetches."""
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
import _postgres
from _pg_repo import PgRepo

from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend

DOCUMENT = "---\ntitle: {}\ndate: 2026-01-02\n---\n\n# {}\n\n## Problem\n\nx\n"


def git(cwd, *argv, stdin=None) -> str:
    return subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True, text=True,
                          input=stdin).stdout.strip()


class OnTheBranch(unittest.TestCase):
    """Two clones of one repository: `late` wrote before the mark and had not sent it."""

    def setUp(self):
        top = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.top = pathlib.Path(top.name)
        env = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.top / "cache"), "GIT_CONFIG_GLOBAL": os.devnull,
                                           "GIT_CONFIG_NOSYSTEM": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.origin = self.top / "origin.git"
        git(self.top, "init", "-q", "--bare", str(self.origin))
        self.mover, self.late = self.clone("mover"), self.clone("late")
        self.backend(self.mover).create_spec("plans", DOCUMENT.format("One", "One"))
        self.waiting = self.backend(self.late)
        info, _ = self.waiting.read_spec(1)
        self.waiting.write_spec(info, info["text"].replace("\nx\n", "\nwaiting\n"))

    def clone(self, name):
        path = self.top / name
        git(self.top, "clone", "-q", str(self.origin), str(path))
        for key, value in (("user.name", name), ("user.email", f"{name}@example.com")):
            git(path, "config", key, value)
        return path

    def backend(self, clone) -> GitBackend:
        return GitBackend(str(clone), remote_url=str(self.origin))

    def mark(self, text: str) -> str:
        """Put `moved.json` on top of the store branch of the remote, as a move does."""
        tip = git(self.origin, "rev-parse", "quenching")
        blob = git(self.origin, "hash-object", "-w", "--stdin", stdin=text)
        listing = git(self.origin, "ls-tree", tip) + f"\n100644 blob {blob}\tmoved.json\n"
        tree = git(self.origin, "mktree", stdin=listing)
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "m", "GIT_AUTHOR_EMAIL": "m@example.com",
                                          "GIT_COMMITTER_NAME": "m", "GIT_COMMITTER_EMAIL": "m@example.com"}):
            commit = git(self.origin, "commit-tree", tree, "-m", "move")
        git(self.origin, "update-ref", "refs/heads/quenching", commit)
        return commit

    def refused(self, call) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            call()
        self.assertEqual("sp-store-moved", caught.exception.err["code"], caught.exception.err)
        return caught.exception.err

    def test_the_sync_of_a_clone_that_did_not_fetch_refuses_and_keeps_what_waits(self):
        for text in ('{"state": "moved"}', '{"state": "receiving"}', '{"state": "someday"}', "not json", "[]"):
            with self.subTest(text):
                marked = self.mark(text)
                self.refused(lambda: self.backend(self.late).push())
                self.assertEqual(marked, git(self.origin, "rev-parse", "quenching"), "written over the mark")
                self.assertIn("waiting", git(self.late, "show", f"{self.waiting.pending_ref}:specs/1.md"))

    def test_a_clone_that_has_the_mark_neither_reads_nor_writes(self):
        self.mark('{"state": "moved"}')
        fresh = self.backend(self.clone("fresh"))
        self.assertEqual("moved", self.refused(lambda: fresh.list_specs())["state"])
        self.refused(lambda: fresh.create_spec("plans", DOCUMENT.format("Two", "Two")))

    def test_an_open_mark_refuses_nothing(self):
        self.mark('{"state": "open"}')
        self.backend(self.late).push()
        self.assertIn("waiting", self.backend(self.clone("after")).read_spec(1)[0]["text"])


class InPostgres(PgRepo):
    def state(self, value: str) -> None:
        self.server.run(f"update quenching.repository set state = {_postgres.literal(value)} "
                        f"where name = {_postgres.literal(self.repository)}")

    def test_a_repository_that_is_not_open_does_not_open(self):
        for state in ("moved", "receiving"):
            with self.subTest(state):
                self.state(state)
                code, answer = self.cq("specs", "list")
                self.assertEqual((2, "sp-store-moved", state), (code, answer["code"], answer["state"]), answer)
        self.state("open")
        self.ok("specs", "list")

    def test_a_write_after_the_mark_is_refused_by_the_database(self):
        store = open_backend(self.root)[0]
        self.state("moved")
        with self.assertRaises(BackendRefusal) as caught:
            store.create_spec("plans", DOCUMENT.format("One", "One"))
        self.assertIn("marked `moved`", caught.exception.err["message"])


if __name__ == "__main__":
    unittest.main()
