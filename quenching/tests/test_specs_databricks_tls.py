"""`database status` says the TLS a token login really uses."""
import argparse
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
from _fake_databricks import ENDPOINT, FakeDatabricks
from _pg_repo import SECRET, PgRepo

from quenching.specs import databricks_login
from quenching.specs.commands import database
from quenching.specs.commands.output import Emitter
from quenching.specs.store import postgres_address


class Tls(PgRepo):
    def setUp(self):
        super().setUp()
        self.fake = FakeDatabricks(self.top / "bin", token=self.server.password, userName=self.server.user)
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path})
        env.start()
        self.addCleanup(env.stop)
        del os.environ[SECRET]
        for held in (databricks_login._TOKENS, databricks_login._USERS):
            patch = mock.patch.dict(held, clear=True)
            patch.start()
            self.addCleanup(patch.stop)

    def at(self, host: str) -> None:
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            "source": "databricks", "profile": "team", "host": host}}}}), encoding="utf-8")
        self.declare(host=host, endpoint=ENDPOINT)

    def test_status_on_this_machine_says_the_mode_of_the_connection(self):
        self.at(self.server.host)
        self.assertEqual("prefer", self.ok("specs", "database", "status")["address"]["tls"])
        self.assertIn("TLS prefer", self.raw("specs", "database", "status").stdout)

    def test_status_of_a_remote_host_says_the_mode_its_login_connects_with(self):
        self.at("db.example.com")
        address, repository, refusal = postgres_address(self.root)
        self.assertEqual({}, refusal)
        self.assertEqual({"sslmode": "verify-full", "sslrootcert": "system"}, address.logging_in().options)
        held = {"user": "ana", "server": "18", "step": 0, "writer": None, "schema": False, "registered": False,
                "state": None, "origin": None, "denied": []}
        said = []
        out = Emitter.__new__(Emitter)
        out.emit = lambda as_json, obj, human: said.append((obj, human))
        with mock.patch.object(database, "read_database", return_value=held):
            database._status(argparse.Namespace(json=True), self.root, out, address, repository)
        self.assertEqual("verify-full", said[0][0]["address"]["tls"])
        self.assertIn("TLS verify-full", said[0][1])


if __name__ == "__main__":
    unittest.main()
