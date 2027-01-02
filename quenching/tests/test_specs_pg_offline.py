"""What each group of commands answers when the database is out of reach."""
import pathlib
import unittest

import _paths  # noqa: F401
from _pg_repo import PgRepo

from quenching.git.push import boards_gate
from quenching.specs.backends import pg_transport

HOOKS = pathlib.Path(__file__).resolve().parent.parent / "assets" / "hooks"


class OutOfReach(PgRepo):
    def setUp(self):
        super().setUp()
        self.declare(port=1)
        self.git("commit", "-q", "-am", "A database that does not answer")
        self.git("checkout", "-q", "-b", "work/1")

    def published(self) -> bool:
        return bool(self.git("for-each-ref", "refs/heads/work/1", cwd=self.origin))

    def test_what_reads_or_writes_the_store_is_refused_with_the_way_out(self):
        for argv in (("specs", "list"), ("specs", "new", "Uma spec"), ("specs", "status", "1"), ("specs", "push"),
                     ("specs", "findings"), ("specs", "record", "1", "approved", "--by", "session")):
            with self.subTest(argv):
                code, answer = self.cq(*argv)
                self.assertEqual((2, "sp-pg-unreachable"), (code, answer.get("code")), answer)
                self.assertIn("run the command again", answer["message"])
        self.assertFalse(self.has_store_branch())

    def test_no_code_is_published(self):
        for argv in (("git", "push", "work/1"), ("git", "pr", "merge", "https://github.com/acme/widgets/pull/1")):
            with self.subTest(argv):
                code, answer = self.cq(*argv)
                self.assertEqual((2, "sp-pg-unreachable"), (code, answer.get("code")), answer)
        self.assertFalse(self.published())
        self.assertEqual("sp-pg-unreachable", boards_gate(self.root)["code"])      # what `pr create` asks

    def test_a_reachable_database_publishes(self):
        self.declare()
        self.ok("git", "push", "work/1")
        self.assertTrue(self.published())

    def test_what_answers_from_the_files_says_the_configuration_was_not_read(self):
        for argv in (("git", "state"), ("git", "conventions"), ("config", "check"), ("config", "show")):
            with self.subTest(argv):
                code, answer = self.cq(*argv)
                self.assertIn(code, (0, 1), answer)
                said = answer.get("storeRead") or " ".join(answer["warnings"])
                self.assertIn("the configuration of the store was not read", said)
                self.assertNotIn("\n", said)

    def test_the_wait_to_connect_is_five_seconds(self):
        self.assertEqual(5, pg_transport.CONNECT_TIMEOUT_S)

    def test_no_hook_opens_the_database(self):
        for hook in HOOKS.glob("*.py"):
            with self.subTest(hook.name):
                text = hook.read_text(encoding="utf-8")
                for name in ("quenching.specs", "psql", "artifact_language"):
                    self.assertNotIn(name, text)


if __name__ == "__main__":
    unittest.main()
