"""A clone that used Postgres with a `databricks` login keeps its mark (spec 3379 over spec 3408)."""
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
from _fake_databricks import ENDPOINT, FakeDatabricks
from _mark_repo import GIT, SILENT
from _pg_repo import SECRET, PgRepo


class DatabricksMark(PgRepo):
    def setUp(self):
        super().setUp()
        # a `quenching` branch from before the move, so that a command on git would have one to move
        self.declare({"backend": "git"})
        self.commit("Specs on git")
        self.ok("specs", "new", "Before the move")
        self.fake = FakeDatabricks(self.top / "bin", token=self.server.password, userName=self.server.user)
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path + os.pathsep + os.path.dirname(self.server.psql)})
        env.start()
        self.addCleanup(env.stop)
        del os.environ[SECRET]
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "databricks", "profile": "team", "host": self.server.host}}}}), encoding="utf-8")
        self.file = self.repo / ".agents" / "quenching.json"
        self.declare(endpoint=ENDPOINT)
        self.commit("Specs in Postgres")
        self.ok("specs", "list")
        self.assertEqual(1, self.fake.minted())
        self.assertTrue(self.marked())
        self.branch = self.refs()
        self.assertTrue(self.branch)

    def commit(self, subject: str) -> None:
        self.git("add", "-A", ".agents")
        self.git("commit", "-q", "-m", subject)

    def marked(self) -> bool:
        folder = self.repo / ".git" / "quenching-postgres"
        return folder.is_dir() and any(folder.iterdir())

    def refs(self) -> list[str]:
        return [self.git("for-each-ref", "refs/heads/quenching", "refs/remotes/origin/quenching", cwd=at)
                for at in (self.repo, self.origin)]

    def refused(self, code: str) -> None:
        calls = len(self.fake.calls())
        for argv in (("list",), ("new", "Another"), ("push",)):
            status, answer = self.cq("specs", *argv)
            self.assertEqual((2, code), (status, answer.get("code")), (argv, answer))
        self.assertEqual((self.branch, calls), (self.refs(), len(self.fake.calls())))
        self.assertTrue(self.marked())

    def test_a_deleted_file_asks_for_no_token_before_and_after_the_deletion_is_committed(self):
        self.file.unlink()
        self.refused("sp-store-config-lost")
        self.commit("Drop the file")
        self.refused("sp-store-was-postgres")

    def test_a_broken_file_or_one_that_names_no_store_is_refused(self):
        for name, text in SILENT.items():
            with self.subTest(name):
                self.file.write_text(text, encoding="utf-8")
                self.refused("sp-store-was-postgres")

    def test_a_file_that_says_git_opens_the_branch_and_clears_the_mark(self):
        self.file.write_text(GIT, encoding="utf-8")
        listed = self.ok("specs", "list")
        self.assertIn("Before the move", json.dumps(listed))
        self.assertFalse(self.marked())
        self.assertEqual(1, self.fake.minted())


if __name__ == "__main__":
    unittest.main()
