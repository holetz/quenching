"""A store read whole and written whole (`read_whole`, `put_once`), from git to Postgres and back."""
import unittest

import _paths  # noqa: F401
import _postgres
from _pg_repo import PgRepo

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import open_git_to_move
from quenching.specs.backends.postgres import PostgresBackend, open_postgres_to_move

DOCUMENT = "---\ntitle: {0}\ndate: 2026-01-02\n---\n\n# {0}\n\n## Problem\n\nx\n"
MARK = {"state": "receiving", "from": "git", "move": "m"}
#: What a hand edit or an older `cq` may leave, and both stores have to give back as it was.
ODD = {
    "specs/1.md": DOCUMENT.format("One").encode(),
    "specs/2.md": "no heading, ação, 'quoted' \\ \u2028 :name\r\nand no end".encode(),
    "specs/3.md": b"---\nnever: closed\n## Problem\n## Problem\n",
    "specs/4.md": b"",
    "specs/archive/5.md": b"---\ntitle: F\n---\n## Tasks\n\n- [x] 1.1 Do\n      files: a\n",
    "specs/.next-id": b"12\n",
    "specs/loose.txt": b"kept $move$ as it is",
    "specs/artifacts/1/a.md": "é\n".encode(),
    "specs/artifacts/_notes/2026-01-02.abc.jsonl": b'{"id": "a"}\n\n{"id": "b", "t": "\xff"}\n',
    "specs/events/2026/01/02.abc.jsonl": b'{"id": "e"}\n',
    "quenching.json": b'{"specs": {"card": "none"}, "other": 1}',
    ".migration.json": b"{}",
}


class Copy(PgRepo):
    def setUp(self):
        super().setUp()
        self.branch = self.opened(open_git_to_move)
        self.database = self.opened(open_postgres_to_move)
        self.addCleanup(self.database.close)

    def opened(self, door):
        store, refusal = door(self.root)
        self.assertEqual({}, refusal)
        return store

    def test_every_byte_goes_there_and_back(self):
        empty = self.branch.read_whole()
        self.assertEqual((None, {}), (empty.state, empty.files))
        self.assertTrue(self.branch.put_once(empty, MARK, ODD))
        first = self.branch.read_whole()
        self.assertEqual((MARK, ODD), (first.mark, first.files))
        self.assertEqual([], self.database._unheld(first.files))
        self.assertTrue(self.database.put_once(self.database.read_whole(), MARK, first.files))
        there = self.database.read_whole()
        self.assertEqual(("receiving", MARK, ODD, first.versions),
                         (there.state, there.mark, there.files, there.versions))
        self.assertTrue(self.branch.put_once(first, MARK, {}))
        self.assertTrue(self.branch.put_once(self.branch.read_whole(), None, there.files))
        last = self.branch.read_whole()
        self.assertEqual(("open", {}, first.versions), (last.state, last.mark, last.versions))

    def test_a_remote_that_takes_no_rewrite_gets_one_commit_more_and_keeps_the_lease(self):
        self.git("config", "receive.denyNonFastForwards", "true", cwd=self.origin)
        self.assertTrue(self.branch.put_once(self.branch.read_whole(), None, ODD))
        held = self.branch.read_whole()
        self.assertTrue(self.branch.put_once(held, MARK))
        self.assertEqual("2", self.git("rev-list", "--count", "quenching", cwd=self.origin))
        self.assertFalse(self.branch.put_once(held, None, {}), "written over a newer tip")
        self.assertEqual((MARK, ODD), (self.branch.read_whole().mark, self.branch.read_whole().files))

    def test_what_was_there_is_replaced_and_the_counter_with_it(self):
        self.assertTrue(self.database.put_once(self.database.read_whole(), MARK, ODD))
        fewer = {"specs/archive/1.md": ODD["specs/1.md"],
                 "specs/artifacts/_notes/2026-01-02.abc.jsonl": b'{"id": "c"}\n'}
        self.assertTrue(self.database.put_once(self.database.read_whole(), MARK, fewer))
        self.assertEqual(fewer, self.database.read_whole().files)

    def test_a_store_that_moved_since_it_was_read_is_left_alone(self):
        held = self.database.read_whole()
        self.assertTrue(self.database.put_once(held, MARK, ODD))
        now = self.database.read_whole()
        self.assertFalse(self.database.put_once(held, MARK, {}))
        self.assertEqual(now, self.database.read_whole())

    def test_a_database_that_is_being_filled_takes_no_ordinary_write(self):
        self.assertTrue(self.database.put_once(self.database.read_whole(), MARK, ODD))
        with self.assertRaises(BackendRefusal) as caught:
            self.database.create_spec("plans", DOCUMENT.format("New"))
        self.assertIn("marked `receiving`", caught.exception.err["message"])

    def test_what_postgres_cannot_give_back_is_named(self):
        bad = {"specs/1.md": b"a\0b", "specs/2.md": b"\xff", "specs/03.md": b"x", "specs/4.md": b"x",
               "specs/archive/4.md": b"y", "specs/.next-id": b"7", "specs/99999999999.md": b"x",
               "specs/artifacts/_reads/abc.jsonl": b'{"id": "a"}', "specs/events/2026/01/02.abc.jsonl": b""}
        self.assertEqual(sorted(set(bad) - {"specs/4.md"}), [path for path, _ in self.database._unheld(bad)])
        before = self.database.read_whole()
        with self.assertRaises(BackendRefusal) as caught:
            self.database.put_once(before, MARK, bad)
        self.assertEqual("sp-move-unheld", caught.exception.err["code"])
        self.assertEqual(before, self.database.read_whole())

    def test_a_heading_the_index_refuses_leaves_nothing(self):
        import random
        long = "".join(random.Random(1).choices("abcdefghijklmnopqrstuvwxyz0123456789", k=9000))
        before = self.database.read_whole()
        with self.assertRaises(BackendRefusal) as caught:
            self.database.put_once(before, MARK, {**ODD, "specs/9.md": f"## {long}\n".encode()})
        self.assertIn("spec 9", caught.exception.err["message"])
        self.assertEqual(before, self.database.read_whole())

    def test_it_is_written_in_several_calls_of_one_transaction(self):
        from quenching.specs.backends import postgres
        from unittest import mock
        with mock.patch.object(postgres, "PART_BYTES", 10):
            self.assertTrue(self.database.put_once(self.database.read_whole(), MARK, ODD))
        self.assertEqual(ODD, self.database.read_whole().files)
        name = _postgres.literal(self.repository)
        self.assertEqual("receiving", self.server.ask(f"select state from quenching.repository where name = {name}"))
        self.assertIsInstance(self.database, PostgresBackend)


if __name__ == "__main__":
    unittest.main()
