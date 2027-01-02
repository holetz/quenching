"""A clone is marked when it used Postgres, not when it read a file that names it (spec 3411)."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
from _fake_databricks import ENDPOINT, FakeDatabricks
from _mark_repo import POSTGRES, MarkRepo
from _pg_repo import SECRET, PgRepo, forget

from quenching.mcp.server import dispatch
from quenching.specs.backends import postgres
from quenching.specs.commands.cli import main


class ATrial(MarkRepo):
    """A linked worktree tries Postgres at a port that does not answer; the repository is only on git."""

    def test_reading_the_file_of_a_trial_marks_nothing_and_the_main_tree_goes_on(self):
        self.assertEqual((0, None), self.said("specs", "new", "One"))
        beside = self.top / "beside"
        self.git("worktree", "add", "-q", "--detach", str(beside))
        path = self.write(POSTGRES, beside)
        user = self.top / "user.json"
        user.write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "env", "user": "u", "env": "QUENCHING_MARK_SECRET"}}}}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"QUENCHING_MARK_SECRET": "x"}):
            for argv in (("config", "show"), ("specs", "list"), ("specs", "teams"), ("git", "state")):
                with self.subTest(argv):
                    self.cq(*argv, cwd=beside)
                    self.assertEqual([], self.marks())
            for argv in (["list", "--json"], ["teams", "--json"]):
                dispatch(main, argv, cwd=str(beside))
            self.assertEqual([], self.marks())
        path.unlink()
        user.unlink()
        self.assertFalse((self.repo / ".git" / "quenching-postgres").exists())
        code, answer = self.cq("specs", "list")
        self.assertEqual((0, ["One"]), (code, [spec["title"] for spec in answer["specs"]]))
        self.assertEqual((0, None), self.said("specs", "new", "Two"))


class AUse(PgRepo):
    """The same rule over a database that is there."""

    def marks(self) -> list:
        folder = self.repo / ".git" / "quenching-postgres"
        return sorted(folder.iterdir()) if folder.is_dir() else []

    def test_a_command_that_read_the_store_marks_the_clone(self):
        self.ok("specs", "list")
        self.assertEqual(1, len(self.marks()))

    def test_a_login_turned_away_or_a_repository_nobody_registered_marks_nothing(self):
        with mock.patch.dict(os.environ, {SECRET: "wrong"}):
            self.assertEqual(2, self.cq("specs", "list")[0])
        self.declare(repository="acme/nobody")
        self.assertEqual(2, self.cq("specs", "list")[0])
        self.assertEqual([], self.marks())

    def test_a_databricks_login_that_is_missing_or_refused_marks_nothing(self):
        fake = FakeDatabricks(self.top / "bin", token="not-the-password", userName=self.server.user)
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "databricks", "profile": "team", "host": self.server.host}}}}), encoding="utf-8")
        self.declare(endpoint=ENDPOINT)
        with mock.patch.dict(os.environ, {"PATH": fake.path + os.pathsep + os.path.dirname(self.server.psql)}):
            for name, state in (("refused", {}), ("missing", {"stderr": "Error: cannot configure default credentials"})):
                with self.subTest(name):
                    fake.set(**state)
                    self.assertEqual(2, self.cq("specs", "list")[0])
                    self.assertEqual([], self.marks())
            fake.set(stderr="", token=self.server.password)
            self.ok("specs", "list")
        self.assertEqual(1, len(self.marks()))

    def test_a_move_dry_run_of_a_repository_on_git_marks_nothing(self):
        config = self.declaration()
        del config["backend"]
        self.declare(config)
        self.ok("specs", "new", "One")
        self.ok("specs", "push")
        self.assertTrue(self.ok("specs", "move-store", "--to", "postgres")["dryRun"])
        self.assertEqual([], self.marks())
        self.ok("specs", "move-store", "--to", "postgres", "--write")
        self.assertEqual(1, len(self.marks()))

    def test_a_process_that_stays_open_marks_once_and_again_after_the_mark_was_taken(self):
        writes = []
        real = open

        def counted(path, mode="r", *args, **kwargs):
            if "quenching-postgres" in str(path) and "w" in mode:
                writes.append(path)
            return real(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", counted):
            for _ in range(2):
                self.assertEqual(0, dispatch(main, ["list", "--json"], cwd=self.root)[0])
            self.assertEqual(1, len(writes))
            self.marks()[0].unlink()
            self.assertEqual(0, dispatch(main, ["list", "--json"], cwd=self.root)[0])
        self.assertEqual(1, len(self.marks()))
        self.assertTrue(postgres._OPENED)       # the store was held open all along
        forget()


if __name__ == "__main__":
    unittest.main()
