"""`cq specs move-store --carry`: what another clone had not sent when the branch was left."""
import json
import unittest
from unittest import mock

import _paths  # noqa: F401
from _move_repo import MoveRepo

from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.tree import TreeBackend

PENDING = "refs/quenching/pending/quenching"


class Carry(MoveRepo):
    """`late` writes on the branch before it is left; `repo` moves the store."""

    def setUp(self):
        super().setUp()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Name the database")
        self.git("push", "-q", "origin", "main")
        self.late = self.top / "late"
        self.git("clone", "-q", str(self.origin), str(self.late), cwd=self.top)
        for key, value in (("user.name", "Bia"), ("user.email", "bia@example.com")):
            self.git("config", key, value, cwd=self.late)

    def there(self, *argv, stdin=None, code: int = 0) -> dict:
        got, said = self.cq("specs", *argv, stdin=stdin, cwd=self.late)
        self.assertEqual(code, got, said)
        return said

    def carry(self, *more, code: int = 0) -> dict:
        return self.there("move-store", "--carry", *more, code=code)

    def waits(self) -> str:
        return self.git("for-each-ref", "--format=%(objectname)", PENDING, cwd=self.late)

    def text(self, number: int) -> str:
        return self.whole("postgres").files[f"specs/{number}.md"].decode()

    def test_every_kind_of_write_lands_once_and_nothing_waits_after(self):
        self.there("section", "1", "Proposal", "--write", stdin="waited\n")
        self.there("note", "2", "--subject", "risk", "a note that waited")
        self.there("artifact", "write", "3", "--name", "a.md", "--from", str(self.repo / ".agents" / "quenching.json"))
        self.there("finding-new", "--title", "Another", "--severity", "low", "--effect", "late", "--recommendation",
                   "r", "--stage", "build")
        self.move("postgres", "--write")
        self.ok("specs", "note", "2", "--subject", "risk", "a note made after the move")
        refused = self.there("push", code=2)
        self.assertIn("cq specs move-store --carry", refused["message"])
        waiting = self.waits()
        dry = self.carry()
        self.assertEqual((True, True), (dry["ok"], dry["dryRun"]))
        self.assertEqual(waiting, self.waits())
        self.assertNotIn("waited", self.text(1))

        said = self.carry("--write")
        self.assertEqual((True, []), (said["ok"], said["conflicts"]))
        self.assertIn("spec 1", said["carried"])
        self.assertEqual("", self.waits())
        self.assertIn("## Proposal\n\nwaited\n", self.text(1))
        notes = self.ok("specs", "notes")
        self.assertIn("a note that waited", json.dumps(notes))
        self.assertIn("a note made after the move", json.dumps(notes))
        self.assertEqual(2, len(self.ok("specs", "findings")["findings"]))
        self.assertIn("specs/artifacts/3/a.md", self.whole("postgres").files)
        self.assertEqual([], self.carry("--write")["waiting"])

    def test_a_document_that_changed_is_refused_and_both_texts_are_kept(self):
        self.there("section", "1", "Proposal", "--write", stdin="from the late clone\n")
        self.there("section", "2", "Proposal", "--write", stdin="alone\n")
        self.move("postgres", "--write")
        self.ok("specs", "section", "1", "Proposal", "--write", stdin="from the database\n")
        said = self.carry("--write", code=1)
        self.assertEqual(("sp-move-carry-conflict", [1], ["spec 2"]),
                         (said["code"], [c["id"] for c in said["conflicts"]], said["carried"]))
        self.assertIn("from the database", self.text(1))
        self.assertNotIn("late clone", self.text(1))
        self.assertIn("alone", self.text(2))
        mine = next(entry for entry in said["conflicts"][0]["discards"] if entry["path"] == "specs/1.md")
        self.assertIn("from the late clone", self.git("cat-file", "-p", mine["blob"], cwd=self.late))
        again = self.carry("--write", code=1)
        self.assertEqual((["spec 1"], []), (again["waiting"], again["carried"]))
        self.assertTrue(said["remedy"].endswith(PENDING))
        self.git(*said["remedy"].split()[1:], cwd=self.late)
        self.assertEqual([], self.carry("--write")["waiting"])

    def test_a_process_that_died_between_the_two_stores_sends_nothing_twice(self):
        self.there("note", "2", "--subject", "risk", "only once")
        self.there("section", "1", "Proposal", "--write", stdin="waited\n")
        self.move("postgres", "--write")
        self.root, mine = str(self.late), self.root
        with mock.patch.object(GitBackend, "settle", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.here("move-store", "--carry", "--write")
        self.assertNotEqual("", self.waits())
        before = self.whole("postgres").files
        self.assertEqual(0, self.here("move-store", "--carry", "--write")[0])
        self.assertEqual("", self.waits())
        self.root = mine
        self.assertEqual(before, self.whole("postgres").files)

    def test_a_write_made_meanwhile_is_judged_again(self):
        self.there("section", "1", "Proposal", "--write", stdin="waited\n")
        self.move("postgres", "--write")
        land, done = TreeBackend.land_waiting, []

        def land_waiting(store, changes, seen):
            if not done:
                done.append(True)
                self.ok("specs", "section", "1", "Design", "--write", stdin="meanwhile\n")
            return land(store, changes, seen)
        self.root = str(self.late)
        with mock.patch.object(TreeBackend, "land_waiting", land_waiting):
            code, said = self.here("move-store", "--carry", "--write")
        self.assertEqual((1, [1]), (code, [c["id"] for c in said["conflicts"]]))
        self.assertIn("meanwhile", self.text(1))
        self.assertNotIn("waited", self.text(1))

    def test_a_branch_in_force_carries_nothing(self):
        self.there("discover", "1", "decision: waits")
        self.assertEqual("sp-move-carry-nowhere", self.carry("--write", code=2)["code"])
        self.assertNotEqual("", self.waits())


if __name__ == "__main__":
    unittest.main()
