"""A Lakebase database suspends when idle and closes its connections, and a token lives one hour.

Between `psql` and the local Postgres stands `Suspends`, which cuts every connection and turns the next
ones away, as a database that is waking up does."""
import json
import os
import pathlib
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401
import _postgres
from _fake_databricks import ENDPOINT, FakeDatabricks
from _pg_repo import SECRET, PgRepo

from quenching.specs import databricks_login
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.pg_transport import Psql
from quenching.specs.backends.postgres import open_postgres_backend
from quenching.specs.store import postgres_address


class Suspends(_postgres._Between):
    """`refuse` new connections are closed at once."""

    def __init__(self, at):
        super().__init__(at)
        self.refuse, self.attempts = 0, 0

    def suspend(self, refuse):
        self.refuse = refuse
        for wire in self.wires:
            wire.close()
        self.wires.clear()

    def serve(self, client):
        self.attempts += 1
        if self.refuse:
            self.refuse -= 1
            return client.close()
        server = self.connected()
        server.send(client.startup())
        threading.Thread(target=self._quietly, args=(self._pass, server, client), daemon=True).start()
        self._pass(client, server)

    @staticmethod
    def _pass(source, into):
        try:
            while True:
                into.send(source.read())
        finally:
            into.close()


class Reconnect(PgRepo):
    def setUp(self):
        super().setUp()
        self.between = Suspends(self.server)
        self.addCleanup(self.between.close)
        self.fake = FakeDatabricks(self.top / "bin", token=self.server.password, userName=self.server.user)
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path})
        env.start()
        self.addCleanup(env.stop)
        for held in (databricks_login._TOKENS, databricks_login._USERS):
            patch = mock.patch.dict(held, clear=True)
            patch.start()
            self.addCleanup(patch.stop)
        self.declare(host=self.between.server.host, port=self.between.server.port, endpoint=ENDPOINT)
        self.credential({"source": "databricks", "profile": "team"})

    def credential(self, entry):
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            **entry, "host": [self.between.server.host]}}}}), encoding="utf-8")

    def psql(self) -> Psql:
        address, _, refusal = postgres_address(self.root)
        self.assertEqual({}, refusal)
        client = Psql(address)
        self.addCleanup(client.close)
        return client

    def test_the_first_connection_waits_for_the_database_to_wake(self):
        self.between.suspend(refuse=2)
        self.assertEqual(1, self.psql().ask("select to_jsonb(1)"))
        self.assertEqual(3, self.between.attempts)

    def test_a_database_that_does_not_wake_says_how_long_it_was_waited_for(self):
        self.between.suspend(refuse=1000)
        with mock.patch.object(databricks_login.DatabricksLogin, "wake_s", 1):
            with self.assertRaises(BackendRefusal) as caught:
                self.psql().ask("select to_jsonb(1)")
        err = caught.exception.err
        self.assertEqual("sp-pg-unreachable", err["code"])
        self.assertRegex(err["message"], r"did not wake in \d+ s: run the command again")
        self.assertNotIn(self.server.password, err["message"])

    def test_a_password_login_is_tried_once_as_before(self):
        self.credential({"source": "env", "user": self.server.user, "env": SECRET})
        self.between.suspend(refuse=1000)
        with self.assertRaises(BackendRefusal):
            self.psql().ask("select to_jsonb(1)")
        self.assertEqual(1, self.between.attempts)

    def test_a_token_is_asked_for_again_only_when_less_than_five_minutes_are_left(self):
        for left, asked in ((3600, 1), (200, 2)):
            with self.subTest(left=left):
                databricks_login._TOKENS.clear()
                self.fake.set(ttl=left)
                before = self.fake.minted()
                client = self.psql()
                client.ask("select to_jsonb(1)")
                self.between.suspend(refuse=0)
                client.ask("select to_jsonb(1)")
                self.assertEqual(asked, self.fake.minted() - before)

    def test_a_write_right_after_a_suspension_lands_once(self):
        store, refusal = open_postgres_backend(self.root)
        self.assertEqual({}, refusal)
        self.between.suspend(refuse=2)
        store.create_spec("plans", "---\ntitle: after the sleep\n---\n\n## Problem\n\nwaking\n")
        self.assertEqual("1", self.server.ask("select count(*) from quenching.spec where repository = "
                                              f"{_postgres.literal(self.repository)}"))


if __name__ == "__main__":
    unittest.main()
