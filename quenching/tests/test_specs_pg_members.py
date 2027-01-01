"""A member of another repository, asked of a Postgres store: the database, then git, then unreadable."""
import json
import shutil
import unittest

import _paths  # noqa: F401
from _pg_two import TwoRepositories

import _postgres

from quenching.specs import members
from quenching.specs.backends import open_backend


class Members(TwoRepositories):
    def setUp(self):
        super().setUp()
        self.ok("specs", "new", "The epic")
        self.there("specs", "new", "In the database")
        self.beside = "acme/beside"
        self.beside_dir = self.clone("beside", self.beside, {"backend": "git"})
        self.at(self.beside_dir, "specs", "new", "In git")
        self.at(self.beside_dir, "specs", "push")

    def link(self, key: str) -> tuple[int, dict]:
        return self.cq("specs", "link", "add", "1", key)

    def items(self) -> dict:
        done = self.raw("specs", "status", "1", "--json")
        self.assertEqual(0, done.returncode, done.stderr)
        self.said = done.stderr
        return {item["spec"]: item["status"] for item in json.loads(done.stdout)["composition"]["items"]}

    def unreachable(self) -> None:
        shutil.rmtree(self.top / "stores" / f"{self.beside}.git")
        shutil.rmtree(self.top / "cache", ignore_errors=True)

    def mark(self, mark: dict) -> None:
        """The `moved.json` a move leaves on the `quenching` branch of the git store."""
        work = self.top / "mark"
        shutil.rmtree(work, ignore_errors=True)
        self.git("clone", "-q", "-b", "quenching", str(self.top / "stores" / f"{self.beside}.git"), str(work),
                 cwd=self.top)
        (work / "moved.json").write_text(json.dumps(mark), encoding="utf-8")
        self.git("add", "moved.json", cwd=work)
        self.git("-c", "user.name=Ana", "-c", "user.email=ana@example.com", "commit", "-q", "-m", "Move", cwd=work)
        self.git("push", "-q", "origin", "quenching", cwd=work)
        shutil.rmtree(self.top / "cache", ignore_errors=True)

    def test_one_in_the_database_one_in_git_and_one_unreachable(self):
        inside, beside = f"{self.other}#1", f"{self.beside}#1"
        self.assertEqual((0, 0), (self.link(inside)[0], self.link(beside)[0]))
        code, said = self.link(f"{self.other}#99")
        self.assertEqual((2, "sp-unknown-id"), (code, said["code"]), said)
        shown = self.items()
        self.assertNotIn("unreadable", shown.values(), shown)
        self.assertNotIn("missing", shown.values(), shown)
        self.assertFalse((self.top / "stores" / f"{self.other}.git" / "refs/heads/quenching").exists())
        self.unreachable()
        shown = self.items()
        self.assertEqual("unreadable", shown[beside], shown)
        self.assertNotEqual("unreadable", shown[inside], shown)

    def test_a_member_in_the_database_needs_no_origin(self):
        self.assertEqual(0, self.link(f"{self.other}#1")[0])
        self.git("remote", "remove", "origin")
        self.assertNotIn(self.items()[f"{self.other}#1"], ("unreadable", "missing"))
        self.assertEqual([], [c for c in self.cq("specs", "validate")[1]["byCode"] if str(c).startswith("sp-link")
                              or str(c.get("code", "") if isinstance(c, dict) else "").startswith("sp-link")])

    def test_its_own_name_is_the_declared_one(self):
        self.ok("specs", "new", "A member of this repository")
        self.ok("specs", "link", "add", "1", f"{self.repository}#2")
        self.assertEqual(["2"], list(self.items()))

    def test_a_prepared_repository_that_did_not_move_is_read_in_git(self):
        self.server.run("insert into quenching.repository (name) values ('acme/beside') on conflict do nothing")
        self.addCleanup(self.server.run, "delete from quenching.repository where name = 'acme/beside'")
        self.assertEqual(0, self.link(f"{self.beside}#1")[0])
        self.assertNotIn(self.items()[f"{self.beside}#1"], ("unreadable", "missing"))

    def test_a_row_that_is_not_open_is_not_looked_in(self):
        self.assertEqual(0, self.link(f"{self.other}#1")[0])
        self.server.run(f"update quenching.repository set state = 'moved' where name = "
                        f"{_postgres.literal(self.other)}")
        # its git store has no branch, so nobody can say what it holds
        self.assertEqual("unreadable", self.items()[f"{self.other}#1"])

    def test_a_store_that_moved_says_where(self):
        self.assertEqual(0, self.link(f"{self.beside}#1")[0])
        self.mark({"state": "moved", "to": "postgres"})
        self.assertEqual("unreadable", self.items()[f"{self.beside}#1"])
        self.assertIn(f"the specs of {self.beside} moved to postgres and are not in this database", self.said)
        code, said = self.link(f"{self.beside}#2")
        self.assertEqual((2, "sp-link-member-unreadable"), (code, said["code"]), said)
        self.assertIn("moved to postgres", said["message"])

    def test_a_held_answer_is_dropped_when_the_other_repository_is_written(self):
        backend = open_backend(self.root)[0]
        with members.recording() as read:
            members.read_members(backend, [f"{self.other}#1"], self.root)
        [(key, signature)] = read.items()
        self.assertEqual(signature, members.foreign_signature(key))
        self.there("specs", "title", "1", "Written")
        self.assertNotEqual(signature, members.foreign_signature(key))


if __name__ == "__main__":
    unittest.main()
