"""The views of `quenching_v1` over two repositories with the same ids."""
import json
import unittest
import uuid

import _paths  # noqa: F401
from _pg_derived import as_role
from _pg_repo import forget
from _pg_two import TwoRepositories

FINDING = ("--severity", "low", "--effect", "Somebody reads a wrong answer", "--recommendation", "Nothing", "--stage", "session")


class ViewsOfMany(TwoRepositories):
    def setUp(self):
        super().setUp()
        for run, name, members in ((self.ok, "Alpha", 1), (self.there, "Beta", 2)):
            run("specs", "new", f"{name} epic")
            for number in range(2, 2 + members):
                run("specs", "new", f"{name} member {number}")
                run("specs", "link", "add", "1", str(number))
            run("specs", "depends", "2", "--add", "1")
            run("specs", "finding-new", "--title", f"{name} finding", *FINDING)
            run("specs", "milestone-set", "shared", "--name", f"{name} milestone")
        self.ok("specs", "link", "add", "1", f"{self.other}#1")

    def view(self, reader, name: str) -> list:
        both = f"('{self.repository}', '{self.other}')"
        return json.loads(reader.ask(f"select coalesce(jsonb_agg(to_jsonb(q)), '[]') from (select * from "
                                     f"quenching_v1.{name} where repository in {both}) q"))

    def test_each_row_says_its_repository_and_joins_inside_it(self):
        role = f"reader_{uuid.uuid4().hex[:8]}"
        self.server.run(f"create role {role} login password 'reader-secret'")
        self.addCleanup(self.server.run, f"drop role {role}", False)
        self.addCleanup(self.server.run, f"drop owned by {role}")
        self.ok("specs", "database", "prepare", "--write", "--reader", role)
        forget()
        reader = as_role(self.server, role)
        a, b = self.repository, self.other

        def of(name, *columns):
            return sorted(tuple(row[c] for c in columns) for row in self.view(reader, name))

        self.assertEqual(sorted([(a, 1, "Alpha epic"), (a, 2, "Alpha member 2"), (b, 1, "Beta epic"),
                                 (b, 2, "Beta member 2"), (b, 3, "Beta member 3")]),
                         of("spec", "repository", "id", "title"))
        # a member of another repository of the database is listed, with no phase joined from this one
        self.assertEqual(sorted([(a, "2", "plans"), (a, f"{b}#1", None), (b, "2", "plans"), (b, "3", "plans")],
                                key=repr), sorted(of("composition", "repository", "member", "member_phase"),
                                                  key=repr))
        self.assertEqual({(a, 2), (b, 2)}, {(r, s) for r, s in of("dependency", "repository", "spec")})
        self.assertEqual(2, len(of("finding", "repository")))
        self.assertEqual(sorted([(a, "shared", "Alpha milestone"), (b, "shared", "Beta milestone")]),
                         of("milestone", "repository", "id", "name"))
        self.assertEqual({a, b}, {r for r, in of("activity", "repository")})


if __name__ == "__main__":
    unittest.main()
