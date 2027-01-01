"""Two repositories with the same ids in one database: neither reads nor changes the other."""
import json
import unittest
import uuid

import _paths  # noqa: F401
from _pg_repo import forget
from _pg_two import TwoRepositories

import _postgres

from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal

FINDING = ("--severity", "low", "--effect", "Somebody reads a wrong answer", "--recommendation", "Nothing", "--stage", "session")


class Isolation(TwoRepositories):
    def setUp(self):
        super().setUp()
        for run, name in ((self.ok, "Alpha"), (self.there, "Beta")):
            self.assertEqual(1, int(run("specs", "new", f"{name} spec")["id"]))
            run("specs", "claim", "acquire", "1")
            run("specs", "finding-new", "--title", f"{name} finding", *FINDING)
            run("specs", "milestone-set", "shared", "--name", f"{name} milestone")

    def test_each_command_reads_and_writes_its_own_repository_alone(self):
        before = self.rows(self.other)
        self.assertEqual(["Alpha spec"], [s["title"] for s in self.ok("specs", "list")["specs"]])
        self.ok("specs", "title", "1", "Alpha renamed")
        self.ok("specs", "discover", "1", "--text", "decision: a line of alpha")
        self.ok("specs", "claim", "release", "1")
        self.ok("specs", "milestone-set", "shared", "--name", "Alpha again")
        self.ok("specs", "database", "rebuild", "--write")
        listed = json.dumps(self.ok("specs", "findings"))
        self.assertEqual((True, False), ("Alpha finding" in listed, "Beta finding" in listed), listed)
        self.assertEqual(before, self.rows(self.other))
        self.assertEqual(["Beta spec"], [s["title"] for s in self.there("specs", "list")["specs"]])
        self.assertNotIn("alpha", json.dumps(self.there("specs", "show", "1", "--full")).lower())

    def _call(self, repository: str, read: dict, changes: dict) -> dict:
        given = ", ".join(_postgres.literal(value) for value in
                          (repository, str(uuid.uuid4()), json.dumps(read), json.dumps(changes)))
        return json.loads(self.server.ask(f"select quenching.store_write({given})"))

    def test_the_function_of_the_database_writes_the_repository_it_is_given_alone(self):
        """Every object of a change names the other repository: there is no place where that is heard."""
        store = open_backend(self.root)[0]
        changes = store._encoded({
            "specs/1.md": "---\ntitle: Taken\ndate: 2026-01-02\n---\n\n## Problem\n\nx\n",
            "specs/artifacts/1/x.txt": "taken",
            "specs/events/2026/01/02-abc.jsonl": b'{"id": "e1", "kind": "x", "at": "2026-01-02T00:00:00Z"}\n',
            "specs/9.md": "## Problem\n\nnew\n"})
        forget()
        def naming(value):
            if isinstance(value, dict):
                return {**{k: naming(v) for k, v in value.items()}, "repository": self.other}
            return [naming(v) for v in value] if isinstance(value, list) and value and \
                isinstance(value[0], dict) else value
        before, mine = self.rows(self.other), self.rows(self.repository)
        self.assertIn("revision", self._call(self.repository, {}, naming(changes)))
        self.assertEqual(before, self.rows(self.other))
        self.assertNotEqual(mine, self.rows(self.repository))
        self.server.run(f"select quenching.store_rebuild({_postgres.literal(self.repository)}, "
                        f"{_postgres.literal(json.dumps(naming(changes)))})")
        self.assertEqual(before, self.rows(self.other))
        # what was read of the other is nothing here
        theirs = self.server.ask("select phase || ':' || version from quenching.spec where repository = "
                                 f"{_postgres.literal(self.other)} and id = 1")
        self.assertIn("lost", self._call(self.repository, {"specs": {"1": theirs}}, naming(changes)))
        self.assertEqual(before, self.rows(self.other))

    def test_a_repository_read_from_beside_takes_no_write(self):
        sibling = open_backend(self.root)[0].sibling(self.other)
        self.assertEqual("Beta spec", sibling.read_specs([1])["1"]["frontmatter"]["title"])
        before = self.rows(self.other)
        sibling = open_backend(self.root)[0].sibling(self.other)
        with self.assertRaises(BackendRefusal) as caught:
            sibling.create_spec("plans", "## Problem\n\nx\n")
        self.assertEqual("sp-pg-foreign", caught.exception.err["code"])
        self.assertEqual(before, self.rows(self.other))


if __name__ == "__main__":
    unittest.main()
