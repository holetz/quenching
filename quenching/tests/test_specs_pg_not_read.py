"""A Postgres store that was not read never looks empty, whatever the reason: a verb whose answer is the
content of the store refuses with the code of the reason, and a verb that answers from the files says in
one line that the store was not read."""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import SECRET, PgRepo
from test_specs_git_read_only import READS

from quenching.specs.commands import cli

#: The reading verbs of `cq specs` that answer from the files, and why each does.
FROM_FILES = {
    "config": "the declared parameters: the file's are read, as `cq config show` reads them",
    "doctor": "a diagnosis reaches its end and reports",
    "tracker-store": "asks the trackers and the file",
    "card-choice": "asks the file",
    "handoff": "`facts` answers from git and says the spec was not read",
}
#: Commands of the other pillars that answer from the files.
OTHER_PILLARS = (("git", "state"), ("git", "conventions"), ("config", "check"), ("config", "show"))


class NotRead(PgRepo):
    def setUp(self):
        super().setUp()
        # a role that may not be asked again by the next command: nothing is kept between processes
        self.git("checkout", "-q", "-b", "work/1")

    @contextlib.contextmanager
    def no_login(self):
        empty = self.top / "empty.json"
        empty.write_text("{}", encoding="utf-8")
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(empty)}):
            yield

    @contextlib.contextmanager
    def no_password(self):
        with mock.patch.dict(os.environ):
            del os.environ[SECRET]
            yield

    @contextlib.contextmanager
    def refused_host(self):
        self.declare(host="db.example.com")
        yield
        self.declare()

    @contextlib.contextmanager
    def no_psql(self):
        binaries = self.top / "bin"
        binaries.mkdir(exist_ok=True)
        if not (binaries / "git").exists():
            os.symlink(shutil.which("git"), binaries / "git")
        with mock.patch.dict(os.environ, {"PATH": str(binaries)}):
            yield

    @contextlib.contextmanager
    def server_down(self):
        self.declare(port=1)
        yield
        self.declare()

    @contextlib.contextmanager
    def unprepared(self):
        name = f"{self.server.database}_bare"
        self.server.run(f"drop database if exists {name} with (force)")
        self.server.run(f"create database {name} encoding 'UTF8' template template0")
        self.declare(database=name)
        try:
            yield
        finally:
            self.declare()
            self.server.run(f"drop database {name} with (force)")

    @contextlib.contextmanager
    def file_lost(self):
        (self.repo / ".agents" / "quenching.json").unlink()
        yield
        self.declare()

    REASONS = ("no_login", "no_password", "refused_host", "no_psql", "server_down", "unprepared", "file_lost")

    def run_verb(self, *argv):
        done = self.raw(*argv, "--json")
        self.assertNotIn("Traceback", done.stderr, (argv, done.stderr))
        try:
            return done.returncode, json.loads(done.stdout), done.stderr
        except ValueError:
            raise AssertionError(f"{argv}: {done.returncode}\n{done.stdout}\n{done.stderr}") from None

    def reason_code(self) -> str:
        code, answer, _ = self.run_verb("specs", "list")
        self.assertEqual(2, code, answer)
        self.assertRegex(answer["code"], r"^sp-(pg|store|credential)-")
        return answer["code"]

    def test_what_answers_from_the_files_says_one_line_and_never_raises(self):
        for reason in self.REASONS:
            with getattr(self, reason)():
                for argv in (*OTHER_PILLARS, ("specs", "config")):
                    if (reason, argv) == ("file_lost", ("config", "check")):
                        continue            # it checks the file, and refuses that there is none
                    with self.subTest(reason=reason, argv=argv):
                        code, answer, _ = self.run_verb(*argv)
                        self.assertIn(code, (0, 1), answer)
                        said = answer.get("storeRead")
                        said = said["message"] if isinstance(said, dict) else said
                        said = said or " ".join(answer.get("warnings", []))
                        self.assertIn("the configuration of the store was not read", said)
                        self.assertNotIn("\n", said)

    def test_every_verb_whose_answer_is_the_store_refuses_with_the_reason(self):
        for reason in self.REASONS:
            with getattr(self, reason)():
                expected = self.reason_code()
                for argv in READS:
                    if argv[0] in FROM_FILES:
                        continue
                    with self.subTest(reason=reason, argv=argv):
                        code, answer, _ = self.run_verb("specs", *argv)
                        self.assertEqual((2, expected), (code, answer.get("code")), answer)

    def test_what_answers_from_the_files_still_answers(self):
        for reason in self.REASONS:
            with getattr(self, reason)():
                for argv in READS:
                    if argv[0] not in FROM_FILES:
                        continue
                    with self.subTest(reason=reason, argv=argv):
                        self.run_verb("specs", *argv)

    def state_says(self, reason: str) -> None:
        with getattr(self, reason)():
            code, answer, _ = self.run_verb("git", "state")
        self.assertEqual(0, code, answer)
        self.assertIn("the configuration of the store was not read", answer.get("storeRead", ""))

    def teams_refuse(self, reason: str) -> None:
        with getattr(self, reason)():
            code, answer, _ = self.run_verb("specs", "teams")
            self.assertEqual((2, self.reason_code()), (code, answer.get("code")), answer)

    def test_git_state_says_a_store_refused_before_the_connection(self):
        self.state_says("no_login")

    def test_git_conventions_says_a_store_with_no_password(self):
        with self.no_password():
            code, answer, _ = self.run_verb("git", "conventions")
        self.assertEqual(0, code, answer)
        self.assertIn("the configuration of the store was not read", answer.get("storeRead", ""))

    def test_git_state_says_a_store_that_did_not_answer(self):
        self.state_says("server_down")

    def test_teams_refuses_when_nobody_can_log_in(self):
        self.teams_refuse("no_login")

    def test_teams_refuses_when_the_server_is_down(self):
        self.teams_refuse("server_down")

    def test_teams_of_a_healthy_store_answers(self):
        self.assertEqual(0, self.run_verb("specs", "teams")[0])

    def test_the_list_of_the_verbs_that_answer_from_the_files(self):
        self.assertEqual(set(cli.FROM_FILES) - {"database", "migrate", "move-store", "verify-ran", "mcp", "serve"},
                         set(FROM_FILES))

    def test_a_healthy_store_says_nothing(self):
        for argv in (*OTHER_PILLARS, ("specs", "config"), ("specs", "teams")):
            with self.subTest(argv=argv):
                code, answer, _ = self.run_verb(*argv)
                self.assertNotIn("was not read", json.dumps(answer))


if __name__ == "__main__":
    unittest.main()
