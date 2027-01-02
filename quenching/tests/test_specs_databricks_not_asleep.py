"""A failure that trying again cannot mend is not said to be a database that did not wake.

A stand-in for `psql` says what libpq says of each one and ends, and counts how often it was started."""
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401
from _fake_databricks import ENDPOINT, FakeDatabricks
from _pg_repo import PgRepo

from quenching.specs import databricks_login
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Psql
from quenching.specs.store import postgres_address

HOST = "db.example.com"
AT = f'psql: error: connection to server at "{HOST}" (192.0.2.1), port 5432 failed: '
NAME = f'psql: error: could not translate host name "{HOST}" to address: '


@unittest.skipIf(os.name == "nt", "the stand-in is a shell script")
class NotAsleep(PgRepo):
    def setUp(self):
        super().setUp()
        self.fake = FakeDatabricks(self.top / "bin")
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path, "WHERE": HOST})
        env.start()
        self.addCleanup(env.stop)
        for held in (databricks_login._TOKENS, databricks_login._USERS):
            patch = mock.patch.dict(held, clear=True)
            patch.start()
            self.addCleanup(patch.stop)
        wake = mock.patch.object(databricks_login.DatabricksLogin, "wake_s", 1)
        wake.start()
        self.addCleanup(wake.stop)
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "databricks", "profile": "team", "host": HOST}}}}), encoding="utf-8")

    def says(self, words: str, host: str = HOST) -> tuple[dict, int]:
        """`(refusal, starts of psql)` of one statement while `psql` says `words`."""
        (self.top / "words").write_text(words + "\n", encoding="utf-8")
        starts = self.top / "starts"
        starts.write_text("", encoding="utf-8")
        program = pathlib.Path(self.fake.folder, "psql")
        program.write_text(f"#!/bin/sh\necho x >> '{starts}'\ncat '{self.top / 'words'}' >&2\nexit 2\n",
                           encoding="utf-8")
        program.chmod(0o755)
        self.declare(host=host, endpoint=ENDPOINT)
        address, _, refusal = postgres_address(self.root)
        self.assertEqual({}, refusal)
        client = Psql(address)
        self.addCleanup(client.close)
        with self.assertRaises(BackendRefusal) as caught:
            client.ask("select 1")
        return caught.exception.err, len(starts.read_text(encoding="utf-8").split())

    def test_a_host_name_that_does_not_resolve_is_tried_once_and_named(self):
        for host in (HOST, "env:WHERE"):
            with self.subTest(host=host):
                err, starts = self.says(NAME + "Name or service not known", host)
                self.assertEqual(("sp-pg-unreachable", 1), (err["code"], starts), err)
                self.assertIn("does not resolve", err["message"])
                self.assertNotIn("wake", err["message"])

    def test_a_psql_with_no_ssl_is_a_client_to_install(self):
        err, starts = self.says('psql: error: sslrootcert value "system" invalid when SSL support is not '
                                "compiled in")
        self.assertEqual(("sp-pg-client", 1), (err["code"], starts), err)
        self.assertIn("SSL", err["message"])
        self.assertNotIn("wake", err["message"])

    def test_a_refused_certificate_and_a_wrong_sslmode_are_tried_once(self):
        for words in (AT + "SSL error: certificate verify failed",
                      AT + 'server certificate for "other" does not match host name "db.example.com"',
                      'psql: error: invalid sslmode value: "bogus"'):
            with self.subTest(words=words):
                err, starts = self.says(words)
                self.assertEqual(("sp-pg-denied", 1), (err["code"], starts), err)
                self.assertNotIn("wake", err["message"])

    def test_what_may_be_the_database_waking_is_still_tried_again(self):
        for words in (AT + "Connection refused", NAME + "Temporary failure in name resolution",
                      AT + "server closed the connection unexpectedly"):
            with self.subTest(words=words):
                err, starts = self.says(words)
                self.assertEqual("sp-pg-unreachable", err["code"])
                self.assertGreater(starts, 1)
                self.assertIn("did not wake", err["message"])


if __name__ == "__main__":
    unittest.main()
