"""`cq specs move-store` in both directions, by the command line, on a repository that declares the database."""
import json
import unittest

import _paths  # noqa: F401
import _postgres
from _move_repo import MoveRepo

from quenching.common import store_mark
from quenching.specs.commands.move_store import with_backend, with_counter


class Key(unittest.TestCase):
    def test_the_key_is_replaced_or_put_first_and_nothing_else_changes(self):
        for text, after in (
                ('{"backend": "git", "x": 1}', '{"backend": "postgres", "x": 1}'),
                ('{\n  "specs": {"backend": "no"}\n}\n',
                 '{\n  "backend": "postgres",\n  "specs": {"backend": "no"}\n}\n'),
                ('{"x": 1}', '{"backend": "postgres", "x": 1}')):
            with self.subTest(text):
                self.assertEqual(after, with_backend(text, "postgres"))
                json.loads(after)

    def test_the_counter_is_above_every_id(self):
        specs = {"specs/3.md": b"", "specs/archive/7.md": b""}
        self.assertEqual(b"8\n", with_counter(specs)["specs/.next-id"])
        self.assertEqual(b"8\n", with_counter({**specs, "specs/.next-id": b"2\n"})["specs/.next-id"])
        kept = {**specs, "specs/.next-id": b"11\n"}
        self.assertIs(kept, with_counter(kept))


class There(MoveRepo):
    def test_a_dry_run_writes_nothing(self):
        before = self.whole("git")
        said = self.move("postgres")
        self.assertEqual((True, 4, 3, 1, False), (said["dryRun"], said["specs"], said["open"], said["archived"],
                                                  said["config"]["applied"]))
        self.assertEqual({"git": "open", "postgres": "open"}, self.states())
        self.assertEqual(before, self.whole("git"))
        self.assertEqual({}, self.whole("postgres").files)
        self.assertIsNone(self.named())

    def test_there_and_back_gives_the_same_bytes(self):
        before = self.whole("git")
        said = self.move("postgres", "--write")
        self.assertTrue(said["config"]["applied"])
        self.assertIn("14.4.0 or older", said["olderClones"])
        self.assertEqual("postgres", self.named())
        self.assertTrue(store_mark.held(self.root))
        self.assertEqual({"git": "moved", "postgres": "open"}, self.states())
        self.assertEqual(before.files, self.whole("postgres").files)
        mark = self.whole("git").mark
        self.assertEqual("postgres", mark["to"])
        self.assertNotIn(str(self.server.host), json.dumps(mark))
        # The verbs that list say the same as before, and the store takes writes.
        listed = self.ok("specs", "list", "--phase", "all")
        self.assertEqual({"1", "2", "3", "4"}, {str(row["id"]) for row in listed["specs"]})
        self.assertEqual(1, len(self.ok("specs", "findings")["findings"]))
        self.assertEqual("5", str(self.ok("specs", "new", "Fifth", stdin="## Problem\n\nlater\n")["id"]))
        there = self.whole("postgres")

        back = self.move("git", "--write")
        self.assertNotIn("olderClones", back)
        self.assertEqual("git", self.named())
        self.assertFalse(store_mark.held(self.root))
        self.assertEqual({"git": "open", "postgres": "moved"}, self.states())
        self.assertEqual(there.files, self.whole("git").files)
        kept = self.whole("git").mark                   # the open store keeps the token, and nothing else
        self.assertEqual({"state": "open", "move": mark["move"]}, kept)
        self.assertEqual(mark["move"], self.whole("postgres").mark["move"])
        self.assertEqual("6", str(self.ok("specs", "new", "Sixth", stdin="## Problem\n\nlater\n")["id"]))
        self.ok("specs", "push")

        self.move("postgres", "--write")            # the third leg replaces what the second one left
        self.assertEqual(self.whole("git").files, self.whole("postgres").files)

    def test_a_move_that_is_done_is_said_and_only_names_the_store(self):
        self.move("postgres", "--write")
        self.assertEqual("name", self.move("postgres", "--write")["stage"])
        config = self.declaration()
        del config["backend"]
        self.declare(config)
        self.assertEqual("sp-store-was-postgres", self.move("git", "--write", code=2)["code"])
        code, said = self.here("list")
        self.assertEqual((2, "sp-store-was-postgres"), (code, said["code"]))
        store_mark.forget(self.root)        # a clone that did not see the move
        code, said = self.here("list")
        self.assertEqual((2, "sp-store-moved", "postgres"), (code, said["code"], said["other"]))
        store_mark.note(self.root)
        self.assertTrue(self.move("postgres", "--write")["config"]["applied"])
        self.assertEqual("postgres", self.named())

    def test_a_branch_with_no_counter_gives_no_id_twice(self):
        with self.opened("git") as store:
            held = store.read_whole()
            fewer = {path: raw for path, raw in held.files.items() if path != "specs/.next-id"}
            self.assertTrue(store.put_once(held, None, fewer))
        self.move("postgres", "--write")
        self.assertEqual("5", str(self.ok("specs", "new", "Fifth", stdin="## Problem\n\nlater\n")["id"]))


class Refused(MoveRepo):
    def nothing_moved(self):
        self.assertEqual({"git": "open", "postgres": "open"}, self.states())
        self.assertIsNone(self.named())

    def test_writes_this_clone_has_not_sent_are_named(self):
        self.ok("specs", "discover", "2", "decision: one that waits")
        for more in ((), ("--write",)):
            said = self.move("postgres", *more, code=2)
            self.assertEqual(("sp-move-unsent", [2]), (said["code"], said["specs"]))
        self.nothing_moved()
        self.assertNotIn("backend", said["message"])
        self.declare()                      # a push reads the file, and would say that nothing waits
        self.assertIn('set `"backend": "git"`', self.move("postgres", code=2)["message"])

    def test_a_build_under_way_is_named_on_both_stores(self):
        self.ok("specs", "claim", "acquire", "3", "--label", "the build")
        said = self.move("postgres", "--write", code=2)
        self.assertEqual("sp-move-claimed", said["code"])
        self.assertIn("spec 3 by the build", said["message"])
        self.nothing_moved()
        self.ok("specs", "claim", "release", "3")
        self.move("postgres", "--write")
        self.ok("specs", "claim", "acquire", "3", "--label", "another")
        self.assertIn("spec 3 by another", self.move("git", "--write", code=2)["message"])
        self.assertEqual({"git": "moved", "postgres": "open"}, self.states())

    def test_a_text_the_database_cannot_hold_is_named(self):
        with self.opened("git") as store:
            held = store.read_whole()
            self.assertTrue(store.put_once(held, None, {**held.files, "specs/artifacts/1/b.bin": b"\xff\x00"}))
        for more in ((), ("--write",)):
            said = self.move("postgres", *more, code=2)
            self.assertEqual(("sp-move-unheld", ["specs/artifacts/1/b.bin"]), (said["code"], said["paths"]))
        self.nothing_moved()

    def test_a_destination_with_specs_of_its_own_is_left_alone(self):
        with self.opened("postgres") as store:
            store.create_spec("plans", "---\ntitle: Own\ndate: 2026-01-02\n---\n\n# Own\n")
        before = self.whole("postgres").files
        said = self.move("postgres", "--write", code=2)
        self.assertEqual("sp-move-destination-used", said["code"])
        self.assertIn("spec 1", said["message"])
        self.assertEqual(before, self.whole("postgres").files)
        self.nothing_moved()

    def test_a_branch_written_after_it_was_left_is_not_replaced(self):
        self.move("postgres", "--write")
        with self.opened("git") as store:               # as a `cq` that does not know the mark
            held = store.read_whole()
            self.assertTrue(store.put_once(held, held.mark, {**held.files, "specs/9.md": b"late\n"}))
        said = self.move("git", "--write", code=2)
        self.assertEqual(("sp-move-late-writes", ["specs/9.md"]), (said["code"], said["paths"]))
        self.assertEqual({"git": "moved", "postgres": "open"}, self.states())
        self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.origin)       # the way out it gives
        self.move("git", "--write")
        self.assertEqual({"git": "open", "postgres": "moved"}, self.states())

    def remark(self, kind: str, mark: dict | None) -> None:
        """Give a store the mark of the moves of another source."""
        with self.opened(kind) as store:
            self.assertTrue(store.put_once(store.read_whole(), mark))

    def refused(self, to: str) -> None:
        before = {kind: self.whole(kind) for kind in ("git", "postgres")}
        said = self.move(to, "--write", code=2)
        self.assertEqual("sp-move-destination-used", said["code"], said)
        self.assertIn("the `quenching` branch", said["message"])
        self.assertIn("the Postgres database", said["message"])
        self.assertEqual(before, {kind: self.whole(kind) for kind in ("git", "postgres")})

    def test_an_open_destination_of_another_source_is_not_named(self):
        self.move("postgres", "--write")
        for mark in ({"state": "open", "move": "another"}, None):
            with self.subTest(mark=mark):
                self.remark("postgres", mark)
                self.refused("postgres")                # the same ids, and no common token

    def test_a_destination_left_by_another_source_is_not_replaced(self):
        self.move("postgres", "--write")
        left = self.whole("git").mark
        self.remark("git", {**left, "move": "another"})
        self.refused("git")
        self.remark("git", left)
        self.move("git", "--write")
        there = self.whole("postgres").mark
        self.remark("postgres", {"state": "receiving", "from": "git", "move": "another"})
        self.refused("postgres")                        # a stopped copy of another source
        self.remark("postgres", there)
        self.move("postgres", "--write")
        self.assertEqual(left["move"], self.whole("git").mark["move"])

    def test_a_branch_with_nothing_and_a_file_with_no_address(self):
        self.declare({"backend": "git"})
        said = self.move("postgres", code=2)
        self.assertIn("declare `specs.store.postgres`", said["message"])
        self.declare()
        self.git("update-ref", "-d", "refs/heads/quenching", cwd=self.origin)
        self.assertEqual("sp-move-empty", self.move("postgres", code=2)["code"])
        self.assertEqual("sp-move-empty", self.move("git", code=2)["code"])

    def test_a_file_that_cannot_be_written_is_known_before_the_first_step(self):
        folder = self.repo / ".agents"
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        self.assertEqual("sp-move-config", self.move("postgres", "--write", code=2)["code"])
        folder.chmod(0o700)
        self.nothing_moved()

    def test_an_address_that_is_not_the_one_the_specs_went_to(self):
        self.move("postgres", "--write")
        other = _postgres.repository()
        name = _postgres.literal(other)
        self.server.run(f"update quenching.repository set name = 'acme/' || {name} where name = {name}")
        self.declare(self.declaration(repository=f"acme/{other}"))
        said = self.move("postgres", "--write", code=2)
        self.assertEqual("sp-move-destination-lost", said["code"])
        self.assertIn("lacks spec 1, spec 2, spec 3, spec 4", said["message"])


if __name__ == "__main__":
    unittest.main()
