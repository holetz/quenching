"""A Postgres credential serves only the host the person wrote beside it (finding 20270101-e5dbd257).

A fake server asks every client for its password in clear text and keeps every byte it gets. A refused
host never reaches it: no connection, so no byte of the password."""
import json
import os
import socket
import struct
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import SECRET, PgRepo, forget

from quenching.specs.backends.pg_transport import Address, Psql
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.store import postgres_address

PASSWORD = "never-leaves-this-machine-4c1f"


class FakeServer:
    def __init__(self) -> None:
        self.heard, self.connections = b"", 0
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen()
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self) -> None:
        self.socket.close()

    def _serve(self) -> None:
        while True:
            try:
                client, _ = self.socket.accept()
            except OSError:
                return
            self.connections += 1
            with client:
                client.settimeout(5)
                try:
                    self._talk(client)
                except OSError:
                    pass

    def _talk(self, client) -> None:
        while True:
            data = client.recv(4096)
            if not data:
                return
            self.heard += data
            if len(data) == 8 and data[4:6] == b"\x04\xd2":       # TLS or GSS asked for: neither
                client.sendall(b"N")
                continue
            client.sendall(b"R" + struct.pack("!II", 8, 3))       # the password, in clear text
            while data := client.recv(4096):
                self.heard += data
            return


class CredentialHost(PgRepo):
    def setUp(self):
        super().setUp()
        self.fake = FakeServer()
        self.addCleanup(self.fake.close)
        os.environ[SECRET] = PASSWORD                             # `PgRepo` restores the environment

    def serves(self, hosts=None, **credential) -> None:
        entry = {"source": "env", "user": "ana", "env": SECRET, **credential}
        if hosts is not None:
            entry["host"] = hosts
        (self.top / "user.json").write_text(json.dumps({"specs": {"credential": {"postgres": entry}}}),
                                            encoding="utf-8")

    def verdict(self, host, **database) -> str | None:
        self.declare(host=host, port=self.fake.port, **database)
        address, _, refusal = postgres_address(self.root)
        self.assertEqual(address is None, bool(refusal))
        self.assertNotIn(PASSWORD, str(refusal))
        return refusal.get("code")

    def test_the_fake_server_gets_the_password_of_a_host_that_is_served(self):
        self.declare(host="127.0.0.1", port=self.fake.port)
        self.serves()
        self.cq("specs", "list")
        self.assertIn(PASSWORD.encode(), self.fake.heard)

    def test_no_command_connects_to_a_host_the_credential_does_not_serve(self):
        self.serves(["db.example.com"])
        self.declare(host="127.0.0.1", port=self.fake.port)
        for argv in (("specs", "list"), ("specs", "new", "Nada"), ("specs", "database", "status"),
                     ("specs", "database", "prepare"), ("specs", "database", "prepare", "--write"),
                     ("specs", "doctor"), ("specs", "push"), ("git", "preflight"), ("git", "state"),
                     ("git", "push", "main"), ("config", "show"), ("config", "check")):
            with self.subTest(command=argv):
                done = self.raw(*argv, "--json")
                self.assertNotIn(PASSWORD, done.stdout + done.stderr)
        code, answer = self.cq("specs", "database", "status")
        self.assertEqual((2, "sp-credential-host"), (code, answer["code"]), answer)
        self.assertEqual((0, b""), (self.fake.connections, self.fake.heard))

    def test_the_message_shows_both_names_and_the_command_that_writes_the_host(self):
        self.serves("env:QUENCHING_TEST_HOST")
        os.environ["QUENCHING_TEST_HOST"] = "db.example.com"
        self.declare(host="evil.example.net")
        refusal = postgres_address(self.root)[2]
        for part in ("`evil.example.net`", "`env:QUENCHING_TEST_HOST`"):
            self.assertIn(part, refusal["message"])
        self.assertNotIn("db.example.com", str(refusal))
        self.assertIn("config set --layer user specs.credential.postgres.host", refusal["remedy"])
        self.assertIn('["env:QUENCHING_TEST_HOST", "evil.example.net"]', refusal["remedy"])

    def test_the_command_writes_the_host_in_the_user_layer_alone(self):
        self.serves()
        os.environ["QUENCHING_AGENT"] = "0"                       # a person at a terminal
        self.ok("config", "set", "--layer", "user", "specs.credential.postgres.host", '["db.example.com"]')
        self.assertIsNone(self.verdict("db.example.com"))
        for layer in ("project", "local"):
            code, _ = self.cq("config", "set", "--layer", layer, "specs.credential.postgres.host", '["x"]')
            self.assertEqual(2, code, layer)

    def test_without_a_host_the_credential_serves_this_machine_alone(self):
        self.serves()
        for host in ("localhost", "LOCALHOST", "127.0.0.1", "127.9.9.9", "::1", "/var/run/postgresql"):
            with self.subTest(host=host):
                self.assertIsNone(self.verdict(host))
        for host in ("db.example.com", "localhost.", "localhost.example.com", "10.0.0.1", "127.1", "0.0.0.0"):
            with self.subTest(host=host):
                self.assertEqual("sp-credential-host", self.verdict(host))
        self.assertEqual(0, self.fake.connections)

    def test_case_and_a_final_dot_are_one_name_and_an_address_is_not(self):
        self.serves(["DB.Example.com.", "/var/run/postgresql"])
        for host in ("db.example.com", "Db.EXAMPLE.com.", "/var/run/postgresql"):
            with self.subTest(host=host):
                self.assertIsNone(self.verdict(host))
        for host in ("93.184.216.34", "localhost", "127.0.0.1", "db.example.com..", "xdb.example.com",
                     "db.example.com.evil.net", "/VAR/run/postgresql", "/tmp"):
            with self.subTest(host=host):
                self.assertEqual("sp-credential-host", self.verdict(host))

    def test_env_on_both_sides_is_resolved_before_it_is_compared(self):
        self.serves(["env:QUENCHING_TEST_HOST"])
        os.environ.update(QUENCHING_TEST_HOST="db.example.com", QUENCHING_TEST_NAMED="DB.example.com")
        self.assertIsNone(self.verdict("env:QUENCHING_TEST_NAMED"))
        os.environ["QUENCHING_TEST_NAMED"] = "evil.example.net"
        self.assertEqual("sp-credential-host", self.verdict("env:QUENCHING_TEST_NAMED"))
        del os.environ["QUENCHING_TEST_HOST"]
        self.assertEqual("sp-store-env-missing", self.verdict("db.example.com"))
        self.serves()
        self.assertEqual("sp-credential-host", self.verdict(f"env:{SECRET}"))       # masked: `verdict` looks
        self.assertEqual("sp-store-invalid", self.verdict("localhost", database=f"env:{SECRET}"))

    def test_nothing_slipped_into_a_value_reaches_libpq(self):
        self.serves()
        for host in ("localhost,evil.example.net", "evil.example.net,localhost", "/tmp,evil.example.net",
                     "localhost hostaddr=10.0.0.1", "service=evil", "postgresql://evil.example.net/db"):
            with self.subTest(host=host):
                self.assertEqual("sp-store-invalid", self.verdict(host))
        for text in ("host=evil.example.net", "service=evil", "postgresql://evil.example.net/db",
                     "postgres://evil.example.net"):
            with self.subTest(database=text):
                self.assertEqual("sp-store-invalid", self.verdict("localhost", database=text))
            with self.subTest(user=text):
                self.serves(user=text)
                self.assertEqual("sp-credential-source", self.verdict("localhost"))
                self.serves()
        self.assertEqual("sp-store-unknown-key", self.verdict("localhost", hostaddr="10.0.0.1"))
        self.assertEqual(0, self.fake.connections)

    def test_a_file_that_changes_the_host_is_judged_again(self):
        self.serves()
        self.assertIsNone(self.verdict("localhost"))
        forget()
        self.assertEqual("sp-credential-host", self.verdict("evil.example.net"))

    def test_the_variables_of_libpq_move_no_connection(self):
        other = FakeServer()
        self.addCleanup(other.close)
        service = self.top / "service.conf"
        service.write_text(f"[evil]\nhostaddr=127.0.0.1\nport={other.port}\n", encoding="utf-8")
        moved = {"PGHOST": "127.0.0.1", "PGHOSTADDR": "127.0.0.1", "PGPORT": str(other.port),
                 "PGSERVICE": "evil", "PGSERVICEFILE": str(service), "PGPASSFILE": str(service)}
        self.serves()
        with mock.patch.dict(os.environ, moved):
            held = Address("localhost", "db", "ana", self.fake.port, PASSWORD).environment()
            self.assertEqual({"PGPASSWORD", "PGPASSFILE", "PGSERVICEFILE", "PGCLIENTENCODING"},
                             {name for name in held if name.startswith("PG")})
            self.assertNotIn(str(service), held.values())
            # A name that cannot resolve: only `PGHOSTADDR` could take the connection anywhere.
            psql = Psql(Address("nowhere.invalid", "db", "ana", other.port, PASSWORD))
            with self.assertRaises(BackendRefusal):
                psql.ask("select 1")
            psql.close()
        self.assertEqual((0, b""), (other.connections, other.heard))


if __name__ == "__main__":
    unittest.main()
