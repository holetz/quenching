"""What a move of the store says and leaves: what was copied, what stays behind, and what it may write."""
import json
import os
import unittest
from datetime import date
from unittest import mock

import _paths  # noqa: F401
import _postgres
from _mark_repo import GIT, MarkRepo
from _move_repo import MoveRepo

from quenching.specs import claims
from quenching.specs.backends import postgres
from quenching.specs.backends.pg_transport import Psql, Unanswered
from quenching.specs.commands import move_store


class Tells(MoveRepo):
    def on_the_branch(self, files: dict[str, str]) -> None:
        """Commit `files` on the store branch, as another clone would."""
        other = self.top / "hand"
        self.git("clone", "-q", "-b", "quenching", str(self.origin), str(other), cwd=self.top)
        for path, text in files.items():
            (other / path).parent.mkdir(parents=True, exist_ok=True)
            (other / path).write_bytes(text.encode())
        self.git("add", "-A", cwd=other)
        self.git("-c", "user.name=Bia", "-c", "user.email=bia@example.com", "commit", "-q", "-m", "By hand", cwd=other)
        self.git("push", "-q", "origin", "quenching", cwd=other)

    def test_a_database_that_goes_away_after_the_copy_to_git_is_not_nothing_moved(self):
        self.move("postgres", "--write")
        read, asked = postgres.PostgresClaims.read_all, []

        def gone(door):
            asked.append(door)
            if len(asked) > 1:          # the first is asked before the copy
                raise claims.ClaimError("the database gave no answer; nothing was read or written, and nothing is "
                                        "queued", code="sp-pg-unreachable")
            return read(door)

        with mock.patch.object(postgres.PostgresClaims, "read_all", gone):
            said = self.move("git", "--write", code=2)
        self.assertNotIn("nothing was", said["message"])
        self.assertIn("holds a copy of the specs and stays closed", said["message"])
        self.assertTrue(self.move("git", "--write")["config"]["applied"])

    def test_a_lost_answer_of_the_opening_is_not_said_as_a_closed_store(self):
        run, send, lost = postgres.run_script, Psql.send, []

        def opening(address, sql):
            run(address, sql)
            if "set state = 'open' where name" in sql.rstrip().splitlines()[-1]:     # committed, and no answer
                lost.append(True)
                raise Unanswered({"code": "sp-pg-unanswered", "exit": 2, "message": "gave no answer"})

        def gone(psql, *given):
            if lost:
                raise Unanswered({"code": "sp-pg-unanswered", "exit": 2, "message": "gave no answer"})
            return send(psql, *given)

        with mock.patch.object(postgres, "run_script", opening), mock.patch.object(Psql, "send", gone):
            said = self.move("postgres", "--write", code=2)
        self.assertNotIn("stays closed", said["message"])
        self.assertIn("whether it opened is not known", said["message"])
        self.assertIn("cq specs move-store --to postgres --write", said["message"])
        self.assertTrue(self.move("postgres", "--write")["config"]["applied"])
        self.assertEqual("open", self.states()["postgres"])

    def test_a_credential_lost_during_a_move_is_said_as_it_is(self):
        run = move_store.Move.run

        def lose(move):
            seen = run(move)
            (self.top / "user.json").write_text("{}", encoding="utf-8")
            return seen

        with mock.patch.object(move_store.Move, "run", lose):
            said = self.move("postgres", "--write", code=1)
        self.assertEqual("sp-move-config-not-set", said["code"])
        self.assertIn("how to log in", said["message"])
        self.assertNotIn("put `specs.store.postgres` back", said["message"])

    @unittest.skipIf(os.name == "nt", "a link needs a privilege there")
    def test_a_file_that_is_a_link_stays_one(self):
        named, shared = self.repo / ".agents" / "quenching.json", self.top / "shared.json"
        named.rename(shared)
        named.symlink_to(shared)
        self.assertTrue(self.move("postgres", "--write")["config"]["applied"])
        self.assertTrue(named.is_symlink())
        self.assertEqual("postgres", json.loads(shared.read_text(encoding="utf-8"))["backend"])

    def test_the_files_of_the_branch_that_do_not_move_are_named(self):
        self.on_the_branch({"README.md": "by hand\n"})
        said = self.move("postgres", "--write")
        self.assertEqual(["README.md"], said["stay"])
        self.assertIn("README.md", move_store._lines(said))

    def test_a_dry_run_marks_nothing(self):
        self.declare()              # the file names postgres, and the specs are still on the branch
        self.move("postgres")
        self.assertFalse((self.repo / ".git" / "quenching-postgres").exists())

    def test_a_batch_of_more_than_the_database_answers_at_once_moves(self):
        self.on_the_branch({f"specs/artifacts/1/{n}.txt": f"{n}" * 95_000_000 for n in range(3)})
        self.move("postgres", "--write")
        self.assertEqual("open", self.whole("postgres").state)

    def test_a_file_larger_than_the_database_gives_back_is_refused_before_any_write(self):
        self.on_the_branch({"specs/artifacts/1/big.txt": "x" * 2000})
        with mock.patch.object(postgres, "LARGEST_FILE", 1000, create=True):
            said = self.move("postgres", "--write", code=2)
        self.assertIn("specs/artifacts/1/big.txt", said["message"])
        self.assertEqual({}, self.whole("postgres").files)

    def test_a_file_of_lines_larger_than_the_database_gives_back_is_refused_before_any_write(self):
        path = f"specs/events/{date.today():%Y-%m}/big.jsonl"
        self.on_the_branch({path: "x" * 200_000 + "\n"})
        with mock.patch.object(postgres, "LARGEST_FILE", 100_000):
            said = self.move("postgres", "--write", code=2)
        self.assertIn(path, said["message"])
        self.assertEqual({}, self.whole("postgres").files)

    def test_a_large_file_does_not_join_a_call_that_already_holds_others(self):
        changes = {f"specs/artifacts/1/{name}.txt": name.encode() * size for name, size in (("a", 60), ("b", 90))}
        with mock.patch.object(postgres, "PART_BYTES", 100), self.opened("postgres") as store:
            parts = [[held["path"] for held in part["files"]] for part in store._parts(changes)]
        self.assertEqual([["specs/artifacts/1/a.txt"], ["specs/artifacts/1/b.txt"]], parts)


class Carries(MoveRepo):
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

    def test_a_repeated_carry_says_only_what_it_carried(self):
        self.there("section", "1", "Proposal", "--write", stdin="from the late clone\n")
        self.there("note", "2", "--subject", "risk", "a note that waited")
        self.move("postgres", "--write")
        self.ok("specs", "section", "1", "Proposal", "--write", stdin="from the database\n")
        first = self.there("move-store", "--carry", "--write", code=1)
        self.assertTrue(first["carried"])
        self.assertEqual([], self.there("move-store", "--carry", "--write", code=1)["carried"])

    def test_writes_do_not_go_to_a_database_of_another_move(self):
        self.there("section", "1", "Proposal", "--write", stdin="waited\n")
        self.move("postgres", "--write")
        name = _postgres.repository()
        other = f"acme/{name}"
        self.server.run(f"update quenching.repository set name = {_postgres.literal(other)} "
                        f"where name = {_postgres.literal(name)}")
        path = self.late / ".agents" / "quenching.json"
        document = json.loads(path.read_text(encoding="utf-8"))
        document["specs"]["store"]["postgres"]["repository"] = other
        path.write_text(json.dumps(document), encoding="utf-8")
        said = self.there("move-store", "--carry", "--write", code=2)
        self.assertEqual("sp-move-destination-used", said["code"])


class Submodule(MarkRepo):
    def test_the_mark_of_a_submodule_goes_with_the_one_of_its_parent(self):
        inner, origin = self.make("inner")
        self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", str(origin), "sub")
        self.commit("Submodule")
        sub = self.repo / "sub"
        self.person(sub)
        self.used_postgres(at=sub)
        self.file.write_text(GIT, encoding="utf-8")
        self.new_process()
        self.assertEqual(0, self.cq("specs", "list")[0])
        self.write("{}", sub)
        self.assertNotEqual("sp-store-was-postgres", self.said("specs", "list", cwd=sub)[1])


if __name__ == "__main__":
    unittest.main()
