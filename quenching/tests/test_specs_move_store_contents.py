"""What goes with the specs when they move: milestones, configuration and the rows of the views; and what
does not change, another repository of the same database."""
import json
import unittest

import _paths  # noqa: F401
from _move_repo import MoveRepo
from _pg_derived import Filled
from _pg_two import TwoRepositories

import _postgres

READS = (("milestones",), ("okrs",), ("projects",), ("steps",), ("areas",), ("teams",), ("roles",), ("findings",),
         ("activity", "--since", "2000-01-01"), ("rank",))


class Contents(MoveRepo, Filled):
    def setUp(self):
        super().setUp()
        self.fill()
        for key, value in (("areas", [{"id": "web", "name": "Web", "globs": ["web/**"]}]),
                           ("teams", [{"id": "core", "name": "Core"}])):
            self.ok("config", "set", "--layer", "branch", f"specs.{key}", json.dumps(value))
        self.ok("specs", "push")

    def said(self) -> dict:
        return {" ".join(argv): self.ok("specs", *argv) for argv in READS}

    def test_they_read_the_same_after_each_direction(self):
        before = self.said()
        self.assertIn("First release", json.dumps(before["milestones"]))
        self.assertIn("Core", json.dumps(before["teams"]))
        self.assertIn("Web", json.dumps(before["areas"]))
        for to in ("postgres", "git"):
            self.move(to, "--write")
            after = self.said()
            for verb, answer in before.items():
                with self.subTest(to=to, verb=verb):
                    self.assertEqual(self.plain(answer), self.plain(after[verb]))

    @staticmethod
    def plain(answer: dict) -> str:
        """An answer but for the name of the store in the address of a spec."""
        return json.dumps({key: value for key, value in answer.items() if key != "backend"},
                          sort_keys=True).replace("postgres:", "quenching:")

    def test_the_rows_of_the_views_are_those_a_rebuild_makes(self):
        self.move("postgres", "--write")
        self.assertNotIn("sp-pg-derived-stale", json.dumps(self.cq("specs", "doctor")[1]))
        moved = self.rows()
        self.assertIn("First release", moved["element"])
        self.ok("specs", "database", "rebuild", "--write")
        self.assertEqual(moved, self.rows())


class Shared(TwoRepositories):
    """A database that holds another repository too."""

    def test_the_other_repository_is_left_as_it_was(self):
        self.there("specs", "new", "Theirs")
        kept = self.rows(self.other)
        config = self.declaration()
        del config["backend"]
        self.declare(config)
        self.ok("specs", "new", "Mine")
        self.ok("specs", "push")
        for to in ("postgres", "git", "postgres"):
            with self.subTest(to=to):
                self.ok("specs", "move-store", "--to", to, "--write")
                self.assertEqual(kept, self.rows(self.other))
        self.assertEqual(["Theirs"], [spec["title"] for spec in self.there("specs", "list")["specs"]])

    def test_a_name_registered_from_another_origin_takes_nothing(self):
        self.server.run("update quenching.repository set origin = 'https://example.com/acme/theirs.git' where name = "
                        + _postgres.literal(self.repository))
        config = self.declaration()
        del config["backend"]
        self.declare(config)
        self.ok("specs", "new", "Mine")
        self.ok("specs", "push")
        kept = self.rows(self.repository)
        code, said = self.cq("specs", "move-store", "--to", "postgres", "--write")
        self.assertEqual((2, "sp-pg-repository-origin"), (code, said["code"]), said)
        self.assertEqual(kept, self.rows(self.repository))
        self.assertEqual(["Mine"], [spec["title"] for spec in self.ok("specs", "list")["specs"]])


if __name__ == "__main__":
    unittest.main()
