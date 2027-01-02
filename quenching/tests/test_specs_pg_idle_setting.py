"""`specs.store.postgres.idleSeconds`: its default, what it refuses, and the MCP server under it."""
import json
import os
import queue
import subprocess
import sys
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401
from _fake_databricks import ENDPOINT, FakeDatabricks
from _pg_repo import CQ, SECRET, PgRepo
from test_specs_pg_idle import wait_until

from quenching.specs.store import postgres_address


class IdleSetting(PgRepo):
    def setUp(self):
        super().setUp()
        self.fake = FakeDatabricks(self.top / "bin", token=self.server.password, userName=self.server.user)
        env = mock.patch.dict(os.environ, {"PATH": self.fake.path})
        env.start()
        self.addCleanup(env.stop)

    def log_in(self, source: str) -> None:
        entry = {"source": source, "user": self.server.user, "env": SECRET} if source == "env" else \
            {"source": source, "profile": "team"}
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": {
            **entry, "host": [self.server.host]}}}}), encoding="utf-8")

    def idle(self, **declared) -> float:
        self.declare(endpoint=ENDPOINT, **declared)
        address, _, refusal = postgres_address(self.root)
        self.assertEqual({}, refusal)
        return address.idle

    def test_60_for_databricks_0_for_a_password_and_what_is_declared_for_both(self):
        for source, default in (("databricks", 60), ("env", 0)):
            with self.subTest(source=source):
                self.log_in(source)
                self.assertEqual(default, self.idle())
                for declared in (0, 30, 86400):
                    self.assertEqual(declared, self.idle(idleSeconds=declared))

    def test_what_is_not_a_number_of_seconds_is_refused_as_the_neighbours_are(self):
        self.log_in("env")
        for value in ("60", "x", "env:IDLE", -1, 86401, 10 ** 30, 1.5, True, None, [60]):
            with self.subTest(value=value):
                self.declare(idleSeconds=value)
                address, _, refusal = postgres_address(self.root)
                self.assertIsNone(address)
                self.assertEqual(("sp-store-invalid", "specs.store.postgres.idleSeconds", 2),
                                 (refusal["code"], refusal["key"], refusal["exit"]))

    def connections(self) -> int:
        return int(self.server.ask("select count(*) from pg_stat_activity where application_name = 'cq' "
                                   "and datname = current_database()"))

    def test_the_mcp_server_lets_go_and_the_next_write_is_stored_once(self):
        self.log_in("databricks")
        self.declare(endpoint=ENDPOINT, idleSeconds=2)
        server = Mcp(self)
        server.tool("specs_read", verb="list")
        self.assertEqual(1, self.connections())
        asked = len(self.fake.calls())
        wait_until(lambda: self.connections() == 0)
        written = server.tool("specs_write", verb="create", name="After the pause")
        self.assertNotIn("sp-pg-unanswered", json.dumps(written))
        self.assertEqual(1, self.connections())
        self.assertEqual("1", self.server.ask("select count(*) from quenching.spec where repository = "
                                              f"'{self.repository}'"))
        wait_until(lambda: self.connections() == 0)
        server.tool("specs_read", verb="list")
        self.assertEqual(asked, len(self.fake.calls()), "the held token was not used again")
        self.assertEqual("", server.end())


class Mcp:
    """`cq mcp` of the repository. Every line of its standard output has to be the protocol."""

    def __init__(self, case: PgRepo):
        self.case, self.sent, self.lines = case, 0, queue.Queue()
        self.process = subprocess.Popen([sys.executable, CQ, "mcp"], cwd=case.repo, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        case.addCleanup(self.end)
        self.reader = threading.Thread(target=lambda: [self.lines.put(line) for line in self.process.stdout],
                                       daemon=True)
        self.reader.start()
        self.call("initialize", capabilities={})

    def call(self, method: str, **params) -> dict:
        self.sent += 1
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.sent, "method": method,
                                             "params": params}) + "\n")
        self.process.stdin.flush()
        reply = json.loads(self.lines.get(timeout=120))
        self.case.assertEqual(self.sent, reply["id"], reply)
        return reply["result"]

    def tool(self, called: str, **arguments) -> dict:
        result = self.call("tools/call", name=called, arguments=arguments)
        self.case.assertFalse(result.get("isError"), result)
        return result

    def end(self) -> str:
        """What it said on stderr, and nothing left on stdout."""
        if self.process.stdin.closed:
            return ""
        self.process.stdin.close()
        self.process.wait(60)
        self.reader.join(60)
        said = self.process.stderr.read()
        for stream in (self.process.stdout, self.process.stderr):
            stream.close()
        self.case.assertTrue(self.lines.empty(), "a line nobody asked for on stdout")
        return said


if __name__ == "__main__":
    unittest.main()
