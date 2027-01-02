"""The open `psql`: what goes in comes out, and each failure has its own name."""
import os
import pathlib
import socket
import tempfile
import threading
import unittest
from dataclasses import replace
from unittest import mock

import _postgres

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Address, Psql, Unanswered


def address(server: _postgres.Server) -> Address:
    return Address(server.host, server.database, server.user, server.port, server.password, psql=server.psql)


class Refusals(unittest.TestCase):
    def open(self, at: Address, **more) -> Psql:
        psql = Psql(at, **more)
        self.addCleanup(psql.close)
        return psql

    def refused(self, code: str, kind: str, call) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            call()
        self.assertEqual((code, kind), (caught.exception.err["code"], caught.exception.kind),
                         caught.exception.err["message"])
        return caught.exception.err


class Live(Refusals):
    def setUp(self):
        self.server = _postgres.server()
        self.at = address(self.server)
        self.psql = self.open(self.at)

    def pid(self) -> int:
        return self.psql.ask("select to_jsonb(pg_backend_pid())")

    def test_a_text_comes_back_with_the_same_bytes(self):
        text = "a'b\\c\\n\t\r\n$1 :x `id` ção \u2028 \x0b\x7f" + "é'\\\n" * 200_000
        self.assertEqual(text, self.psql.ask("select to_jsonb($1::text)", text))
        self.assertEqual([1, "", "x"], self.psql.ask("select jsonb_build_array($1::int, $2::text, $3::text)",
                                                      "1", "", "x"))

    def test_one_login_serves_every_statement(self):
        self.assertEqual(self.pid(), self.pid())
        self.assertEqual(2, self.psql.statements)

    def test_no_row_and_null_are_none(self):
        self.assertIsNone(self.psql.ask("select null::jsonb"))
        self.assertIsNone(self.psql.ask("select '1'::jsonb where false"))

    def test_a_refused_statement_says_its_state_and_leaves_the_connection(self):
        pid = self.pid()
        err = self.refused("sp-pg-denied", "refused", lambda: self.psql.ask("select to_jsonb(1 / 0)"))
        self.assertEqual("22012", err["sqlstate"])
        self.assertIn("division by zero", err["message"])
        self.assertEqual(pid, self.pid())

    def test_a_nul_is_refused_before_anything_is_sent(self):
        self.refused("sp-pg-nul", "refused", lambda: self.psql.ask("select to_jsonb($1::text)", "a\0b"))
        self.assertEqual(0, self.psql.statements)

    def test_a_refused_login(self):
        for change in ({"password": "wrong-secret"}, {"password": None}, {"database": "nowhere"}):
            with self.subTest(change):
                err = self.refused("sp-pg-denied", "refused",
                                   lambda: self.open(replace(self.at, **change)).ask("select '1'::jsonb"))
                self.assertNotIn("wrong-secret", str(err))

    def test_a_read_over_a_connection_that_ended_opens_another(self):
        pid = self.pid()
        self.server.run(f"select pg_terminate_backend({pid})")
        self.assertNotEqual(pid, self.pid())

    def test_a_write_over_a_connection_that_ended_is_unanswered(self):
        self.server.run(f"select pg_terminate_backend({self.pid()})")
        with self.assertRaises(Unanswered) as caught:
            self.psql.send("select '1'::jsonb")
        self.assertEqual("unanswered", caught.exception.kind)
        self.assertEqual(1, self.psql.send("select '1'::jsonb"))        # and the next one connects again

    def test_a_statement_that_takes_too_long(self):
        slow = self.open(self.at, timeout=0.5)
        slow.ask("select '1'::jsonb")
        with self.assertRaises(Unanswered):
            slow.send("select to_jsonb(pg_sleep(5)::text)")
        self.refused("sp-pg-unreachable", "unreachable", lambda: slow.ask("select to_jsonb(pg_sleep(5)::text)"))
        self.assertEqual(1, slow.ask("select '1'::jsonb"))

    def test_nothing_of_the_person_is_read(self):
        home = tempfile.mkdtemp()
        pathlib.Path(home, ".pgpass").write_text("*:*:*:*:from-the-file\n", encoding="utf-8")
        os.chmod(os.path.join(home, ".pgpass"), 0o600)
        pathlib.Path(home, ".psqlrc").write_text("\\echo from-psqlrc\n", encoding="utf-8")
        theirs = {"HOME": home, "PGHOST": "nowhere.invalid", "PGPORT": "1", "PGUSER": "them", "PGPASSWORD": "theirs",
                  "PGOPTIONS": "-c work_mem=77MB", "PGSERVICE": "x", "PGSSLMODE": "verify-full"}
        with mock.patch.dict(os.environ, theirs):
            self.assertNotEqual("77MB", self.open(self.at).ask("select to_jsonb(current_setting('work_mem'))"))
            for name in ("~/.pgpass", "PGPASSWORD"):        # with no password given, neither is taken
                with self.subTest(name):
                    self.refused("sp-pg-denied", "refused",
                                 lambda: self.open(replace(self.at, password=None)).ask("select '1'::jsonb"))
                os.environ.pop("PGPASSWORD", None)

    def test_the_password_is_in_no_argument(self):
        self.assertNotIn(self.at.password, self.at.conninfo())
        self.assertNotIn(self.at.password, repr(self.at))
        self.pid()
        self.assertFalse([a for a in self.psql._child.args if self.at.password in a])

    def test_two_threads_never_take_each_others_answer(self):
        wrong = []

        def ask(mine: str):
            for _ in range(40):
                if self.psql.ask("select to_jsonb($1::text)", mine) != mine:
                    wrong.append(mine)
        threads = [threading.Thread(target=ask, args=(name,)) for name in "abcd"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual([], wrong)

    def test_a_server_that_is_not_there(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        err = self.refused("sp-pg-unreachable", "unreachable",
                           lambda: self.open(replace(self.at, port=port)).ask("select '1'::jsonb"))
        self.assertIn("nothing is queued", err["message"])


class NoClient(Refusals):
    """What needs no server, so it runs everywhere."""

    def test_no_psql(self):
        at = Address("127.0.0.1", "d", "u", psql=os.path.join(tempfile.mkdtemp(), "psql"))
        err = self.refused("sp-pg-client", "refused", lambda: self.open(at).ask("select 1"))
        self.assertIn("16 or later", err["message"])

    def test_the_variables_that_replace_the_trusted_roots_do_not_reach_psql(self):
        with mock.patch.dict(os.environ, {"SSL_CERT_FILE": "roots.pem", "SSL_CERT_DIR": "roots"}):
            held = Address("db.example.com", "d", "u", password="p").environment()
        self.assertEqual([], [name for name in held if name.upper().startswith("SSL_CERT")])

    @unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
    def test_an_old_psql_gets_no_statement(self):
        folder = tempfile.mkdtemp()
        old, got = os.path.join(folder, "psql"), os.path.join(folder, "got")
        pathlib.Path(old).write_text(f'#!/bin/sh\nread -r _ mark _\necho "$mark 150004"\necho "$mark" >&2\n'
                                     f'cat > {got}\n', encoding="utf-8")
        os.chmod(old, 0o755)
        at = Address("127.0.0.1", "d", "u", psql=old)
        err = self.refused("sp-pg-client", "refused", lambda: self.open(at).ask("select 'never'"))
        self.assertIn("version 15", err["message"])
        self.assertNotIn("never", pathlib.Path(got).read_text() if os.path.exists(got) else "")


if __name__ == "__main__":
    unittest.main()
